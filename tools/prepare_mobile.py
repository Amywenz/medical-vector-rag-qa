"""建立可运行的 Flutter Android/iOS 工程，沿用项目的原生问答界面。"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

ANDROID = "http://schemas.android.com/apk/res/android"
ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "medqa_mobile")
    args = parser.parse_args()
    flutter = shutil.which("flutter")
    if flutter is None:
        parser.error("未找到 Flutter SDK，请先将 flutter 加入 PATH")
    project = args.output.resolve()
    if project.exists():
        parser.error("输出目录已存在，请指定一个新目录，保留现有 Flutter 工程")
    subprocess.run([flutter, "create", "--platforms=android,ios", "--project-name",
                    "medqa_mobile", "--empty", str(project)], check=True)
    shutil.copyfile(ROOT / "mobile" / "main.dart", project / "lib" / "main.dart")
    subprocess.run([flutter, "pub", "add", "http"], cwd=project, check=True)
    manifest = project / "android/app/src/main/AndroidManifest.xml"
    ET.register_namespace("android", ANDROID)
    tree = ET.parse(manifest)
    tree.getroot().insert(0, ET.Element("uses-permission", {
        f"{{{ANDROID}}}name": "android.permission.INTERNET",
    }))
    tree.write(manifest, encoding="utf-8", xml_declaration=True)
    print(project)
    print("flutter run --dart-define=MEDQA_BASE_URL=https://你的验收地址")


if __name__ == "__main__":
    main()
