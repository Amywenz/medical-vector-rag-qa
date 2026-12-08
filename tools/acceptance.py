"""在 Trae 终端执行 Windows/macOS 验收并保存启动、接口和恢复证据。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.request import Request, ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
SERVICES = {"api", "backup", "mongo", "ollama", "qdrant"}
QUESTION = "孕妇胸闷气短怎么办"
POINT_FINGERPRINT = """
from hashlib import sha256
from rag.store import get_store
store = get_store()
offset = None
digest = sha256()
while True:
    points, offset = store.client.scroll(store.collection, offset=offset, limit=512,
                                         with_payload=False, with_vectors=False)
    for point in points:
        digest.update(int(point.id).to_bytes(8, "big"))
    if offset is None:
        break
print(digest.hexdigest())
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, help="Compose 项目名，如 medqa_001")
    parser.add_argument("--restart", action="store_true", help="验证普通 down/up，不删除卷")
    parser.add_argument("--gpu", action="store_true", help="在支持 NVIDIA GPU 的 Docker 上使用 GPU")
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--mobile-https", help="手机可达的可信 HTTPS 地址")
    parser.add_argument("--peer", type=Path, help="另一系统生成的 report.json")
    args = parser.parse_args()
    if not re.fullmatch(r"medqa_[a-z0-9_-]+", args.project):
        parser.error("请使用 medqa_ 开头的课程验收项目名")
    if args.mobile_https and not args.mobile_https.startswith("https://"):
        parser.error("PWA 验收地址需要可信 HTTPS")
    system = platform.system()
    powershell = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
    compose = ["docker", "compose", "-p", args.project]
    env = {**os.environ, "COMPOSE_PROJECT_NAME": args.project, "PYTHONUTF8": "1"}
    if args.gpu:
        env["COMPOSE_FILE"] = os.pathsep.join(("docker-compose.yml", "compose.gpu.yml"))
    batch = ROOT / "evidence" / f"acceptance-{system.lower()}-{datetime.now():%Y%m%d-%H%M%S}"
    batch.mkdir(parents=True)
    report: dict = {"platform": system, "project": args.project, "checks": {}}
    checks = report["checks"]
    opener = build_opener(ProxyHandler({}))

    def command(label, argv, timeout=600):
        path = batch / f"{label}.log"
        try:
            with path.open("wb") as output:
                subprocess.run(argv, cwd=ROOT, env=env, stdout=output,
                               stderr=subprocess.STDOUT, check=True, timeout=timeout)
            return True
        except (OSError, subprocess.SubprocessError) as exc:
            print(f"{label}: {exc}", file=sys.stderr)
            return False

    def endpoint(base, route, payload=None):
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(base.rstrip("/") + route, data=body,
                          headers={"Content-Type": "application/json"})
        with opener.open(request, timeout=15) as response:
            return json.load(response)

    def save(name, value):
        (batch / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False, indent=2),
                                            encoding="utf-8")

    def snapshot():
        health = endpoint(args.base, "/health")
        fingerprint = subprocess.check_output(
            compose + ["exec", "-T", "api", "python", "-c", POINT_FINGERPRINT],
            cwd=ROOT, env=env, timeout=60, text=True,
        ).strip()
        return {"points": health["vector"]["count"],
                "points_sha256": fingerprint,
                "collection": health["vector"]["collection"],
                "mongo": health["mongo"]["ok"], "qa_logs": health["mongo"]["qa_logs"],
                "model": health["embedding"]["model"],
                "installed_models": health["embedding"]["models"]}

    def stage(check, callback):
        try:
            checks[check] = bool(callback())
        except Exception as exc:
            checks[check] = False
            print(f"{check}: {type(exc).__name__}", file=sys.stderr)

    version_paths = [ROOT / file for file in (
        "GUI.py", "config.py", "docker-compose.yml", "compose.gpu.yml", "Dockerfile", "requirements.txt",
        "up.sh", "up.ps1", "verify.sh", "verify.ps1", ".env.example",
    )]
    for directory in ("rag", "kb", "backup", "web", "mobile", "tools", "resource", "data/corpus"):
        version_paths.extend(path for path in (ROOT / directory).rglob("*")
                             if path.is_file() and "__pycache__" not in path.parts)
    digest = hashlib.sha256()
    for path in sorted(version_paths, key=lambda p: p.relative_to(ROOT).as_posix()):
        digest.update(path.relative_to(ROOT).as_posix().encode("utf-8") + b"\0")
        contents = path.read_bytes()
        if path.suffix not in {".png", ".jpg", ".webp"}:
            contents = contents.replace(b"\r\n", b"\n")
        digest.update(hashlib.sha256(contents).digest())
    report["source_sha256"] = digest.hexdigest()
    started = time.monotonic()
    up = powershell + ["up.ps1"] if system == "Windows" else ["bash", "up.sh"]
    verify = powershell + ["verify.ps1"] if system == "Windows" else ["bash", "verify.sh"]
    checks["V3"] = command("startup", up)
    if checks["V3"]:
        if command("containers", compose + ["ps", "--status", "running", "--format",
                                              "{{.Service}} {{.Health}}"], 30):
            actual = (batch / "containers.log").read_text(encoding="utf-8-sig").splitlines()
            checks["V1"] = {line.split()[0] for line in actual if line.endswith(" healthy")} == SERVICES
        else:
            checks["V1"] = False

        def connectivity():
            health = endpoint(args.base, "/health")
            save("health", health)
            return (health["vector"]["backend"] == "qdrant" and health["vector"]["ok"]
                    and health["mongo"]["backend"] == "mongo" and health["mongo"]["ok"]
                    and health["embedding"]["backend"] == "ollama" and health["embedding"]["reachable"]
                    and health["llm_api"]["backend"] == "api" and health["llm_api"]["reachable"])

        stage("V2", connectivity)
        checks["V4"] = command("verify", verify, max(1, 600 - (time.monotonic() - started)))
        report["startup_and_verify_seconds"] = round(time.monotonic() - started, 2)
        checks["V4"] = checks["V4"] and report["startup_and_verify_seconds"] <= 600
        if args.restart:
            def restart():
                before = snapshot()
                save("before-restart", before)
                if not command("down", compose + ["down"], 90) or not command(
                    "restart", compose + ["up", "-d", "--wait", "--wait-timeout", "180"], 190
                ):
                    return False
                after = snapshot()
                save("after-restart", after)
                return before == after and after["points"] > 0
            stage("V6", restart)
        if args.mobile_https:
            def compare_lan():
                local = endpoint(args.base, "/ask", {"question": QUESTION})
                lan = endpoint(args.mobile_https, "/ask", {"question": QUESTION})
                save("web-lan", {"local": local, "lan": lan})
                return all(local[k] == lan[k] for k in ("status", "answer", "evidence"))
            stage("V7_web_lan", compare_lan)
    report.setdefault("startup_and_verify_seconds", round(time.monotonic() - started, 2))
    for check in ("V1", "V2", "V4", "V6", "V7_web_lan"):
        checks.setdefault(check, None)
    checks["V5"] = None
    if args.peer:
        peer = json.loads(args.peer.read_text(encoding="utf-8-sig"))
        parity = ("V1", "V2", "V3", "V4", "V6")
        checks["V5"] = ({system, peer.get("platform")} == {"Darwin", "Windows"}
                        and peer.get("source_sha256") == report["source_sha256"]
                        and all(checks[k] is True and peer["checks"].get(k) is True for k in parity))
    checks["V7"] = None
    checks["V8"] = None
    report["manual"] = ["V7 手机 PWA 安装及原生 APP 同题对照", "V8 评分点证据和 Trae 台账复核"]
    save("report", report)
    print(batch)
    return 0 if all(checks[k] is True for k in ("V1", "V2", "V3", "V4")) else 1


if __name__ == "__main__":
    sys.exit(main())
