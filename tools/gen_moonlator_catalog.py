#!/usr/bin/env python3
"""Generate moonlator/contents.json from local release catalogs.

Only appId-neutral Windows-side components are exposed: DXVK, VKD3D and D7VK.
Box64/Turnip archives are patched for WinRunner's com.moon.win and must not be
offered to moonlator builds with different applicationIds.

Usage:
  python3 tools/gen_moonlator_catalog.py
  python3 tools/gen_moonlator_catalog.py --check
"""
import argparse
import json
import os
import sys
from urllib.parse import quote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from component_config import is_dev_asset, load_config, moonlator_releases

OUR_REPO = "mihsian77/winlator-components"


def build_entries(root):
    entries = []
    seen = set()
    releases = moonlator_releases(load_config(root))
    for release, (content_type, channel) in releases.items():
        path = os.path.join(root, release, "catalog.json")
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            catalog = json.load(f)
        for item in catalog.get("entries", []):
            filename = item.get("file", "")
            sha = item.get("sha256", "")
            if not filename or is_dev_asset(filename):
                continue
            if not isinstance(sha, str) or len(sha) != 64:
                continue
            ver_name = filename.rsplit(".", 1)[0]
            key = (content_type.lower(), ver_name.lower())
            if key in seen:
                continue
            seen.add(key)
            entries.append({
                "type": content_type,
                "verName": ver_name,
                "verCode": 0,
                "remoteUrl": f"https://github.com/{OUR_REPO}/releases/download/{release}/{quote(filename)}",
                "id": item.get("id") or ver_name.lower(),
                "name": ver_name,
                "channel": channel,
                "note": "winlator-components",
                "sha256": sha,
            })
    entries.sort(key=lambda e: (e["type"].lower(), e["verName"].lower(), e["id"]))
    return entries


def render(entries):
    return json.dumps(entries, ensure_ascii=False, indent=2) + "\n"


def main():
    ap = argparse.ArgumentParser(description="生成 moonlator/contents.json")
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--check", action="store_true", help="只校验现有文件是否最新")
    args = ap.parse_args()
    entries = build_entries(args.root)
    rendered = render(entries)
    out = os.path.join(args.root, "moonlator", "contents.json")
    if args.check:
        try:
            with open(out, encoding="utf-8") as f:
                current = f.read()
        except OSError:
            current = ""
        if current != rendered:
            print("FAIL moonlator/contents.json 与本地 catalog 不一致，请重新生成")
            return 1
        print(f"OK moonlator/contents.json 共 {len(entries)} 条")
        return 0
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(rendered)
    print(f"写入 {out}：{len(entries)} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())