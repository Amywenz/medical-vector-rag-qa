# -*- coding: utf-8 -*-
"""证据采集脚本（方案 B）：无头浏览器截图 + 接口样本落盘到 evidence/。

前提：服务已在 http://localhost:8000 运行，且已安装 playwright：
    python -m pip install playwright && python -m playwright install chromium

用法：
    python tools/capture_evidence.py
    python tools/capture_evidence.py --base http://127.0.0.1:8000 --out evidence
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.request
from pathlib import Path

# 宿主机的 http_proxy 会把 127.0.0.1 也代理掉，浏览器同理，先摘掉
for _k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "localhost,127.0.0.1"

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(base: str, path: str):
    with _OPENER.open(base + path, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def post(base: str, path: str, payload: dict | None = None):
    data = json.dumps(payload or {}).encode()
    req = urllib.request.Request(base + path, data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    with _OPENER.open(req, timeout=180) as r:
        return json.loads(r.read().decode("utf-8"))


# 六条演示问句覆盖 ok / empty / clarify / safety 四种 status + 药品与检查两类意图
CASES = [
    ("demo-ask", "风热感冒吃什么药"),
    ("demo-check", "感冒需要做什么检查"),
    ("demo-drug", "阿莫西林有什么副作用"),
    ("demo-empty", "量子纠缠怎么影响股票"),
    ("demo-clarify", "那个东西能不能吃"),
    ("demo-safety", "孕妇胸闷气短怎么办"),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--out", default="evidence")
    ap.add_argument("--channel", help="使用已安装的浏览器，如 msedge")
    ap.add_argument("--screenshots-only", action="store_true")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    # 1) 接口样本：每条都记 status / timings / 引用 / 证据，供逐项核对
    samples = {}
    for name, q in (() if args.screenshots_only else CASES):
        r = post(args.base, "/ask", {"question": q, "session_id": "evidence"})
        samples[name] = {
            "question": q, "status": r.get("status"),
            "retrieval_mode": r.get("retrieval_mode"),
            "entities": r.get("entities"),
            "timings": r.get("timings"),
            "citation": r.get("citation"),
            "answer": r.get("answer"),
            "evidence": [{k: e.get(k) for k in ("chunk_id", "score", "source", "section",
                                                "doc_id", "dept")}
                         for e in (r.get("evidence") or [])],
        }
    if not args.screenshots_only:
        artifacts = {"api-samples": samples, "health": api(args.base, "/health"),
                     "kb-stats": api(args.base, "/admin/stats"),
                     "regression": post(args.base, "/admin/regression"),
                     "backup-status": api(args.base, "/admin/backup/status")}
        for name, value in artifacts.items():
            (out / f"{name}.json").write_text(
                json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")

    # 2) 截图
    from playwright.sync_api import expect, sync_playwright

    def ask_in_browser(page, button, question):
        page.fill("#q", question)
        with page.expect_response(lambda response: response.url.endswith("/ask")
                                  and response.request.method == "POST", timeout=120_000) as reply:
            page.click(button)
        response = reply.value
        if not response.ok:
            raise RuntimeError(f"问答 HTTP {response.status}")
        expect(page.locator(button)).to_be_enabled(timeout=10_000)
        return response.json()["status"]

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=args.channel,
                                    args=["--no-proxy-server", "--proxy-bypass-list=*"])
        observed = {}
        page = browser.new_page(viewport={"width": 1280, "height": 1900}, device_scale_factor=2)
        page.goto(args.base, wait_until="domcontentloaded", timeout=60_000)
        observed["demo-web"] = ask_in_browser(page, "#send", "风热感冒吃什么药")
        page.screenshot(path=str(out / "demo-web.png"), full_page=True)

        # 兜底分支逐张留证
        for name, q in CASES[3:]:
            observed[name] = ask_in_browser(page, "#send", q)
            page.screenshot(path=str(out / f"{name}.png"), full_page=False)

        # 移动端（PWA 视口）
        mobile = browser.new_page(viewport={"width": 390, "height": 844},
                                  device_scale_factor=2, is_mobile=True, has_touch=True)
        mobile.goto(args.base + "/", wait_until="domcontentloaded", timeout=60_000)
        observed["demo-mobile"] = ask_in_browser(mobile, "#send", "感冒需要做什么检查")
        mobile.screenshot(path=str(out / "demo-mobile.png"), full_page=True)

        # APP 壳（/mobile）
        app = browser.new_page(viewport={"width": 390, "height": 844},
                               device_scale_factor=2, is_mobile=True, has_touch=True)
        app_responses = {}
        app.on("response", lambda reply: app_responses.update({reply.url: reply.status}))
        app.goto(args.base + "/mobile", wait_until="domcontentloaded", timeout=60_000)
        observed["demo-app"] = ask_in_browser(app, "#send", "阿莫西林有什么副作用")
        if any(app_responses.get(args.base + path) != 200 for path in ("/health", "/demo/cases", "/ask")):
            raise RuntimeError("移动端壳的三个接口未全部返回 HTTP 200")
        app.screenshot(path=str(out / "demo-app.png"), full_page=True)
        browser.close()
        (out / "browser-status.json").write_text(json.dumps(observed, indent=2), encoding="utf-8")

    print(json.dumps({"screenshots": sorted(p.name for p in out.glob("*.png")),
                      "samples": list(samples)}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
