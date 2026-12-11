"""下载公开 DWG 机械图纸 → ODA 转 DXF → 构建多风格截图。

数据来源见 ``sota_real_img2cad.data.sources.PUBLIC_DWG``（Autodesk 官方示例文件）。
DWG 为闭源格式，转换依赖 ODA File Converter；默认从本机参考工程探测，
也可用环境变量 ``ODA_FILE_CONVERTER`` 指定。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import urllib.request
from pathlib import Path

from sota_real_img2cad.data.dxf import build_all
from sota_real_img2cad.data.sources import DWG_LICENSE, PUBLIC_DWG
from sota_real_img2cad.paths import PROJECT_ROOT, RAW_DIR, SCREENSHOT_DIR

UA = "Mozilla/5.0 (sota-real-img2cad; local experiment)"


def download(url: str, dst: Path) -> None:
    if dst.is_file() and dst.stat().st_size > 0:
        print(f"[skip] {dst.name} ({dst.stat().st_size} B)")
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as fh:
        shutil.copyfileobj(resp, fh)
    tmp.replace(dst)
    print(f"[get ] {dst.name} ({dst.stat().st_size} B)")


def _oda() -> Path:
    env = os.environ.get("ODA_FILE_CONVERTER")
    if not env:
        raise SystemExit("需设置 ODA_FILE_CONVERTER 指向 ODAFileConverter（见 docs/local_setup.md §2）")
    path = Path(env)
    if not path.is_file():
        raise SystemExit(f"找不到 ODAFileConverter：{path}")
    return path


def convert(dwg_dir: Path, dxf_dir: Path) -> None:
    dxf_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(_oda()), str(dwg_dir), str(dxf_dir), "ACAD2018", "DXF", "0", "1"]
    if shutil.which("xvfb-run") and not os.environ.get("SOTA_REAL_IMG2CAD_NO_XVFB"):
        cmd = ["xvfb-run", "-a"] + cmd
    print("[oda ]", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise SystemExit(f"ODA 转换失败：{proc.stdout[-800:]} {proc.stderr[-800:]}")


def main() -> None:
    ap = argparse.ArgumentParser(description="下载公开 DWG 并转 DXF / 构建截图")
    ap.add_argument("--build", action="store_true", help="转换后立即构建 data/screenshots")
    args = ap.parse_args()

    dwg_dir = RAW_DIR / "dwg"
    dxf_dir = RAW_DIR / "dxf"
    sources: dict[str, dict] = {}
    for key, rec in PUBLIC_DWG.items():
        dst = dwg_dir / rec["file"]
        download(rec["url"], dst)
        sources[key] = {**rec, "dwg": str(dst.relative_to(PROJECT_ROOT)),
                        "dwg_bytes": dst.stat().st_size,
                        "sha256": hashlib.sha256(dst.read_bytes()).hexdigest()[:16],
                        "license": DWG_LICENSE}
    convert(dwg_dir, dxf_dir)
    for key, rec in sources.items():
        dxf = dxf_dir / (Path(rec["file"]).stem + ".dxf")
        if not dxf.is_file():
            raise SystemExit(f"转换后缺少 {dxf}")
        rec["dxf"] = str(dxf.relative_to(PROJECT_ROOT))
        rec["dxf_bytes"] = dxf.stat().st_size
    (RAW_DIR / "SOURCES.json").write_text(json.dumps(sources, indent=1, ensure_ascii=False))
    print(f"[ok  ] {len(sources)} 套 → {dxf_dir}")

    if args.build:
        entries = build_all(sorted(dxf_dir.glob("*.dxf")), dxf_dir, SCREENSHOT_DIR, DWG_LICENSE)
        print(f"[ok  ] {len(entries)} 条截图 → {SCREENSHOT_DIR}")


if __name__ == "__main__":
    main()
