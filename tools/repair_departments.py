"""Repair only disease-as-department FAQ defects and replace corresponding vectors."""
import json
from config import ROOT, CORPUS_DIR
from tools.seed_data import DISEASES
from rag.chunk import split_and_tag
from rag import embed
from rag.store import get_store

def repair():
    manifest = ROOT/"evidence/department-repair-manifest.json"
    if manifest.exists():
        paths = json.loads(manifest.read_text(encoding="utf-8"))["files"]
    else:
        paths, backups = [], {}
        for p in CORPUS_DIR.rglob("*.md"):
            text = p.read_text(encoding="utf-8")
            original = text
            for row in DISEASES:
                text = text.replace(f"建议到{row['name']}就诊", f"建议到{row['dept']}就诊")
            if text != original:
                key = str(p.relative_to(ROOT))
                paths.append(key)
                backups[key] = original
                p.write_text(text,encoding="utf-8")
        manifest.write_text(json.dumps({"files":paths,"original_text":backups},ensure_ascii=False,indent=2),encoding="utf-8")
    st = get_store()
    if st.backend != "qdrant": raise RuntimeError("This targeted repair requires Qdrant")
    from qdrant_client import models
    added = removed = 0
    before = []
    for rel in paths:
        path = ROOT/rel
        # Target FAQ filename must be unique, preventing cross-category deletes.
        if len(list(CORPUS_DIR.rglob(path.name))) != 1: raise RuntimeError("Ambiguous source: "+path.name)
        chunks = split_and_tag(path)
        wanted = {c["chunk_id"] for c in chunks}
        flt = models.Filter(must=[models.FieldCondition(key="source",match=models.MatchValue(value=path.name)),
                                  models.FieldCondition(key="doc_id",match=models.MatchValue(value=path.stem))])
        old, offset = st.client.scroll(st.collection,scroll_filter=flt,limit=256,with_payload=True,with_vectors=True)
        if offset is not None: raise RuntimeError("Unexpected source size")
        current = {int(r.id) for r in old}
        stale = [r for r in old if int(r.id) not in wanted]
        fresh = [c for c in chunks if c["chunk_id"] not in current]
        before.extend({"id":r.id,"payload":r.payload,"vector":r.vector} for r in stale)
        if before:
            (ROOT/"evidence/department-vector-backup.json").write_text(json.dumps(before,ensure_ascii=False),encoding="utf-8")
        if fresh:
            vectors = embed.encode_docs([c["text"] for c in fresh])
            if len(vectors) != len(fresh): raise RuntimeError("Incomplete embeddings")
            for c,v in zip(fresh,vectors): c["dense"] = v
            st.upsert_chunks(fresh)
            added += len(fresh)
        # Delete stale content only after all replacement points exist.
        if wanted != st.exists_many(wanted): raise RuntimeError("Replacement validation failed")
        if stale:
            st.client.delete(st.collection,points_selector=models.PointIdsList(points=[r.id for r in stale]),wait=True)
            removed += len(stale)
    result={"files":len(paths),"added":added,"removed_stale":removed,"count":st.count()}
    (ROOT/"evidence/department-repair-result.json").write_text(json.dumps(result),encoding="utf-8")
    print(json.dumps(result))

if __name__ == "__main__": repair()
