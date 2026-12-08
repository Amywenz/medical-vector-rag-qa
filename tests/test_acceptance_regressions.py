from pathlib import Path
import shutil
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from backup import backup
from backup.sensitive import scan_text
from kb import auto_add
from rag import embed, ingest, llm, meta, store


@pytest.fixture
def index(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "STORE_DIR", tmp_path)
    monkeypatch.setattr(meta, "JSON_DIR", tmp_path)
    monkeypatch.setattr(meta, "STORE_META_BACKEND", "json")
    monkeypatch.setattr(embed, "EMBED_BACKEND", "local")
    vector_store = store.LocalStore()
    metadata = meta.Meta()
    monkeypatch.setattr(store, "get_store", lambda: vector_store)
    monkeypatch.setattr(ingest, "get_meta", lambda: metadata)
    monkeypatch.setattr(auto_add, "get_meta", lambda: metadata)
    return vector_store


def test_ingest_batches_across_documents_and_replay_skips_encoding(tmp_path: Path, index):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for name in ("甲", "乙", "丙"):
        (corpus / f"{name}.md").write_text(f"# {name}\n\n这是用于验证批量编码入库的示例段落。", encoding="utf-8")
    with patch.object(embed, "encode_docs", wraps=embed.encode_docs) as encode:
        first = ingest.ingest_corpus(corpus, reindex=True)
        assert first["added"] == first["chunks"] == index.count() == 3
        assert encode.call_count == 1
        second = ingest.ingest_corpus(corpus)
        assert second["added"] == 0 and second["skipped"] == 3
        assert encode.call_count == 1


def test_full_corpus_replay_verifies_ids_and_invalidates_changed_files(tmp_path, index, monkeypatch):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    path = corpus / "验收.md"
    path.write_text("# 验收\n\n这是一段验收资料，内容用于测试原哈希。", encoding="utf-8")
    monkeypatch.setattr(ingest, "CORPUS_DIR", corpus)
    assert ingest.ingest_corpus(corpus)["added"] == 1
    with patch.object(ingest, "split_and_tag", side_effect=AssertionError("未变化不应重新切块")):
        assert ingest.ingest_corpus(corpus)["skipped"] == 1
    path.write_text("# 验收\n\n这是更新后的验收资料，内容用于测试新哈希。", encoding="utf-8")
    assert ingest.ingest_corpus(corpus)["added"] == 1
    assert index.count() == 1
    assert ingest.ingest_corpus(corpus)["skipped"] == 1


def test_ollama_requests_run_concurrently_and_preserve_order(monkeypatch):
    requests = Barrier(2, timeout=3)
    monkeypatch.setattr(embed, "EMBED_BATCH", 2)
    monkeypatch.setattr(embed, "EMBED_WORKERS", 2)

    def post(url, body, timeout):
        requests.wait()
        return {"data": [
            {"index": i, "embedding": [float(value)] * embed.EMBED_DIM}
            for i, value in reversed(list(enumerate(body["input"])))
        ]}

    monkeypatch.setattr(embed, "_post", post)
    assert [row[0] for row in embed._ollama_embed(["1", "2", "3"])] == [1, 2, 3]


def test_ollama_failure_cannot_put_hash_vectors_in_qdrant(monkeypatch):
    monkeypatch.setattr(embed, "EMBED_BACKEND", "ollama")
    with patch.object(embed, "_ollama_embed", side_effect=RuntimeError("offline")):
        with pytest.raises(RuntimeError, match="offline"):
            embed.encode_docs(["测试语料"])


def test_inbox_edit_reuses_unchanged_chunks_and_prunes_after_review(tmp_path, index, monkeypatch):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    path = inbox / "watch.md"
    path.touch()
    monkeypatch.setattr(auto_add, "KB_REQUIRE_REVIEW", True)
    scanned = ["保持不变", "修改之前"]
    monkeypatch.setattr(auto_add, "split_and_tag",
                        lambda *_: [{"section": "验收", "text": text} for text in scanned])
    assert auto_add.sync_once(inbox)["review_pending"] == 2
    assert auto_add.sync_once(inbox)["review_pending"] == 0
    assert index.count() == 0
    assert auto_add.approve_pending()["approved"] == 2
    scanned[1] = "修改以后"
    assert auto_add.sync_once(inbox)["review_pending"] == 1
    assert {row["text"] for row in index.all_payloads()} == {"保持不变", "修改之前"}
    assert auto_add.approve_pending() == {"approved": 1, "total_chunks": 2}
    assert {row["text"] for row in index.all_payloads()} == {"保持不变", "修改以后"}
    assert auto_add.sync_once(inbox)["added"] == 0


def test_sensitive_scan_does_not_confuse_sha256_metadata_with_id_card():
    number = "110101" + "199003" + "071234"
    digest = "ab" + number + "cd" * 22
    assert len(digest) == 64
    assert not scan_text(f'{{"source_sha256": "{digest}"}}')
    assert scan_text(f'{{"document": "{number}"}}')[0]["kind"] == "id_card"


def test_online_payload_redacts_both_question_and_evidence(monkeypatch):
    phone = "138" + "0013" + "8000"
    document = "110101" + "199003" + "071234"
    seen = []

    def complete(**kwargs):
        seen.extend(message["content"] for message in kwargs["messages"])
        message = SimpleNamespace(content="根据示例资料可以核对这条记录[1]。")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete)))
    monkeypatch.setattr(llm, "LLM_API_KEY", "test-token")
    monkeypatch.setattr(llm, "_client", lambda: client)
    hit = store.Hit(1, 1.0, {"text": document, "source": "课程验收样例"})
    answer = llm._api_generate(f"请查询手机号{phone}对应的资料", [hit])
    assert "[手机号]" in seen[-1] and "[证件号]" in seen[-1]
    assert phone not in seen[-1] and document not in seen[-1]
    assert llm.citation_coverage_ok(answer, 1)[0]


@pytest.mark.skipif(shutil.which("git") is None, reason="Git is required")
def test_backup_can_push_and_read_previous_version_from_local_remote(tmp_path, monkeypatch):
    git = pytest.importorskip("git")
    remote = tmp_path / "backup-remote"
    repo = git.Repo.init(remote, bare=True)
    monkeypatch.setattr(backup.config, "BACKUP_REPO", remote.as_posix())
    monkeypatch.setattr(backup.config, "BACKUP_REPO_DIR", tmp_path / "backup-worktree")
    monkeypatch.setattr(backup.config, "BACKUP_SSH_KEY", "")
    package = tmp_path / "backup.tar.gz"
    package.write_bytes(b"first")
    first = backup.git_push(package)
    assert first["status"] == "pushed", first
    package.write_bytes(b"second")
    second = backup.git_push(package)
    assert second["status"] == "pushed", second
    assert repo.git.show(f"{first['commit']}:{package.name}") == "first"
    assert repo.git.show(f"{second['commit']}:{package.name}") == "second"
