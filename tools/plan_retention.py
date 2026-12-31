#!/usr/bin/env python3
"""输出稳定分类的保留 / 归档建议，只读，不删除任何资产。

用法：
  python3 tools/plan_retention.py
  python3 tools/plan_retention.py --json
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from component_config import load_config

VERSION_RE = re.compile(r"\d+(?:\.\d+)+")
HEX_TOKEN_RE = re.compile(r"^[0-9a-f]{7,}$")


def variant_of(filename, category):
    """从文件名提取变体键：去掉分类名、版本段、构建序号和提交哈希。"""
    stem = filename.rsplit(".", 1)[0].lower()
    m = VERSION_RE.search(stem)
    if m:
        stem = stem[:m.start()] + "-" + stem[m.end():]
    tokens = []
    for token in re.split(r"[-_.]+", stem):
        if not token:
            continue
        if token == category.lower():
            continue
        if token.isdigit():
            continue
        if HEX_TOKEN_RE.match(token) and any(ch.isdigit() for ch in token):
            continue
        tokens.append(token)
    return "-".join(tokens) if tokens else "default"


def plan_category(entries, category, keep):
    groups = {}
    manual = []
    for entry in entries:
        version = entry.get("version") or []
        if not version:
            manual.append(entry.get("file", ""))
            continue
        variant = variant_of(entry.get("file", ""), category)
        groups.setdefault(variant, []).append(entry)

    result = {"groups": [], "manual": sorted(manual)}
    for variant in sorted(groups):
        items = sorted(
            groups[variant],
            key=lambda e: (e.get("version", []), e.get("uploadTime", 0),
                           e.get("file", "")),
            reverse=True,
        )
        result["groups"].append({
            "variant": variant,
            "keep": [e.get("file", "") for e in items[:keep]],
            "archive": [e.get("file", "") for e in items[keep:]],
        })
    return result


def build_plan(root):
    config = load_config(root)
    plan = {"categories": {}}
    for category, meta in config["categories"].items():
        retention = meta.get("retention", {})
        if retention.get("policy") != "stable":
            continue
        path = os.path.join(root, category, "catalog.json")
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            catalog = json.load(f)
        plan["categories"][category] = plan_category(
            catalog.get("entries", []), category,
            int(retention.get("keep", 3)),
        )
    return plan


def render_text(plan):
    lines = []
    for category, result in plan["categories"].items():
        lines.append(f"== {category}")
        for group in result["groups"]:
            lines.append(
                f"  [{group['variant']}] 保留 {len(group['keep'])} / "
                f"建议归档 {len(group['archive'])}"
            )
            for name in group["keep"]:
                lines.append(f"    keep    {name}")
            for name in group["archive"]:
                lines.append(f"    archive {name}")
        if result["manual"]:
            lines.append(f"  [无版本号，需人工确认] {len(result['manual'])}")
            for name in result["manual"]:
                lines.append(f"    manual  {name}")
    return "\n".join(lines) + ("\n" if lines else "")


def main(argv=None):
    ap = argparse.ArgumentParser(description="只读输出稳定分类的保留 / 归档建议")
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)
    plan = build_plan(args.root)
    if args.json:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
    else:
        sys.stdout.write(render_text(plan))
    return 0


if __name__ == "__main__":
    sys.exit(main())
