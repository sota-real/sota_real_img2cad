"""``sota-real-img2cad`` 命令行：构建数据、跑方案、汇总报告。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..data.dxf import build_all
from ..data.sources import DWG_LICENSE
from ..eval.runner import load_manifest, run_method
from ..paths import DOCS_METRICS_RAW, RAW_DIR, SCREENSHOT_DIR, method_outputs_dir, method_results_dir
from ..registry import get_method, get_spec, list_methods


def _cmd_build(args) -> None:
    raw = Path(args.raw) if args.raw else RAW_DIR / "dxf"
    files = sorted(raw.glob("*.dxf"))
    if not files:
        raise SystemExit(f"{raw} 下没有 DXF，请先运行 scripts/fetch_public_dwg.py")
    entries = build_all(files, raw, Path(args.out) if args.out else SCREENSHOT_DIR, DWG_LICENSE)
    print(f"构建 {len(entries)} 条截图 → {args.out or SCREENSHOT_DIR}")


def _cmd_run(args) -> None:
    info = get_method(args.method)
    entries = load_manifest()
    styles = None if args.styles in (None, "all") else args.styles.split(",")
    out = Path(args.out) if args.out else method_outputs_dir(info.name)
    rows = run_method(info.name, entries, out, repeats=args.repeats, styles=styles)
    print(f"{info.name}: {len(rows)} 条，失败 {sum(1 for r in rows if r.get('error'))} → {out}")


def _agg(rows: list[dict]) -> dict:
    def mean(vals):
        vals = [v for v in vals if isinstance(v, (int, float))]
        return round(sum(vals) / len(vals), 4) if vals else None
    # 逐项指标按「有该层输出的样本」求平均；某一层失败不抹掉另一层的成绩
    return {
        "n": len(rows),
        "n_ok": sum(1 for r in rows if not r.get("error")),
        "errors": sum(1 for r in rows if r.get("error")),
        "body_n": sum(1 for r in rows if (r.get("body") or {}).get("f1") is not None),
        "ann_n": sum(1 for r in rows if (r.get("annotation") or {}).get("f1") is not None),
        "body_recall": mean([(r.get("body") or {}).get("recall") for r in rows]),
        "body_precision": mean([(r.get("body") or {}).get("precision") for r in rows]),
        "body_f1": mean([(r.get("body") or {}).get("f1") for r in rows]),
        "ann_recall": mean([(r.get("annotation") or {}).get("recall") for r in rows]),
        "ann_precision": mean([(r.get("annotation") or {}).get("precision") for r in rows]),
        "ann_f1": mean([(r.get("annotation") or {}).get("f1") for r in rows]),
        "combined_f1": mean([(r.get("combined") or {}).get("f1") for r in rows]),
        "inference_s": mean([r.get("inference_s") for r in rows]),
    }


def _metrics_source(name: str) -> Path | None:
    for path in (method_outputs_dir(name) / "metrics.json", method_results_dir(name) / "metrics.json"):
        if path.is_file():
            return path
    return None


def _cmd_report(args) -> None:
    sources = [(info.name, _metrics_source(info.name)) for info in list_methods()]
    sources = [(name, p) for name, p in sources if p is not None]
    if not sources:
        raise SystemExit("methods/<method>/outputs/metrics.json 不存在，请先 run")
    summary = {}
    DOCS_METRICS_RAW.mkdir(parents=True, exist_ok=True)
    for name, p in sources:
        rows = json.loads(p.read_text())
        results_dir = method_results_dir(name)
        results_dir.mkdir(parents=True, exist_ok=True)
        (results_dir / "metrics.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
        by_style = {}
        for style in sorted({r["style"] for r in rows}):
            by_style[style] = _agg([r for r in rows if r["style"] == style])
        by_id = {}
        for image_id in sorted({r["id"] for r in rows}):
            by_id[image_id] = _agg([r for r in rows if r["id"] == image_id])
        summary[name] = {"all": _agg(rows), "by_style": by_style, "by_id": by_id}
    (DOCS_METRICS_RAW / "summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))
    print("| method | body R | body P | body F1 | ann R | ann P | ann F1 | 推理 s |")
    print("|---|---|---|---|---|---|---|---|")
    for m, s in summary.items():
        a = s["all"]
        print(f"| {m} | {a['body_recall']} | {a['body_precision']} | {a['body_f1']} | "
              f"{a['ann_recall']} | {a['ann_precision']} | {a['ann_f1']} | {a['inference_s']} |")


def _cmd_info(args) -> None:
    methods = list_methods()
    for info in methods:
        spec = get_spec(info.name)
        print(f"method : {info.name} ({spec.title}) [{info.status}] -> {info.path}")
        print(f"output : {method_outputs_dir(info.name)}")
    print(f"共 {len(methods)} 个方案（methods/）")


def main() -> None:
    ap = argparse.ArgumentParser(prog="sota-real-img2cad")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="DXF → 多风格截图")
    b.add_argument("--raw", help="DXF 目录（默认 data/raw/dxf）")
    b.add_argument("--out", help="截图输出目录（默认 data/screenshots）")
    b.set_defaults(func=_cmd_build)

    r = sub.add_parser("run", help="跑一个方案")
    r.add_argument("method", help=f"方案名：{', '.join(m.name for m in list_methods()) or '见 methods/'}")
    r.add_argument("--styles", default="all", help="white,white_blur,white_bold,white_soft,white_alt,white_alt2；默认 all")
    r.add_argument("--out", help="输出目录（默认 methods/<method>/outputs）")
    r.add_argument("--repeats", type=int, default=1)
    r.set_defaults(func=_cmd_run)

    p = sub.add_parser("report", help="汇总 methods/<method>/outputs/metrics.json")
    p.set_defaults(func=_cmd_report)

    i = sub.add_parser("info", help="列出发现的方案目录")
    i.set_defaults(func=_cmd_info)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
