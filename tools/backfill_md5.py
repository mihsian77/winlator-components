#!/usr/bin/env python3
"""可选：给 catalog.json 回填 md5（大写）。

GitHub asset digest 只有 sha256，md5 必须下载整包才算得出，所以做成独立的一次性工具，
不进同步主链。跑完把结果写进仓库根 catalog_overrides.json（只写 md5 字段），
下次 update_index 生成 catalog.json 时自动带上。

用法：
  TOKEN=<GitHub token> python3 tools/backfill_md5.py dxvk          # 单分类
  TOKEN=<GitHub token> python3 tools/backfill_md5.py --all        # 全部分类
  TOKEN=<GitHub token> python3 tools/backfill_md5.py dxvk --limit 5  # 试跑

断点续跑：overrides 里已有 md5 的条目跳过；中断后重跑即可。
"""
import hashlib
import json
import os
import sys
import urllib.request

OUR_REPO = "mihsian77/winlator-components"
OVERRIDES = "catalog_overrides.json"
ALL_CATEGORIES = ["dxvk", "vkd3d", "box64", "turnip", "wined3d", "d7vk", "d8vk",
                  "soundfont", "vkd3d-nightly", "d7vk-nightly", "box64-nightly"]


def api_get(url):
    req = urllib.request.Request(url)
    tok = os.environ.get("TOKEN", "")
    if tok:
        req.add_header("Authorization", f"token {tok}")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def load_overrides():
    try:
        with open(OVERRIDES, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_overrides(ov):
    with open(OVERRIDES, "w", encoding="utf-8") as f:
        json.dump(ov, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    limit = 0
    for a in sys.argv[1:]:
        if a.startswith("--limit"):
            # --limit N 或 --limit=N
            if "=" in a:
                limit = int(a.split("=", 1)[1])
            else:
                limit = int(sys.argv[sys.argv.index(a) + 1])
    cats = ALL_CATEGORIES if "--all" in sys.argv else (args or sys.exit("用法见文件头"))

    ov = load_overrides()
    for cat in cats:
        data = api_get(f"https://api.github.com/repos/{OUR_REPO}/releases/tags/{cat}")
        assets = [a for a in data.get("assets", []) if "-dev" not in a["name"]]
        done = 0
        for a in assets:
            name = a["name"]
            entry = ov.setdefault(cat, {}).setdefault(name, {})
            if entry.get("md5"):
                continue
            if limit and done >= limit:
                print(f"  {cat}: --limit {limit} 到了，停")
                break
            print(f"  {cat}/{name} 下载中 …", flush=True)
            req = urllib.request.Request(a["url"])
            tok = os.environ.get("TOKEN", "")
            if tok:
                req.add_header("Authorization", f"token {tok}")
            req.add_header("Accept", "application/octet-stream")
            h = hashlib.md5()
            with urllib.request.urlopen(req, timeout=300) as resp:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    h.update(chunk)
            entry["md5"] = h.hexdigest().upper()  # 大写，对齐 wrappers.json 的 file_checksum
            save_overrides(ov)  # 每算完一个就存，中断不丢
            done += 1
            print(f"    md5={entry['md5']}")
        print(f"{cat}: 完成 {done} 个")
    print("全部结束。下次跑 update_index 时 catalog.json 会带上 md5。")


if __name__ == "__main__":
    main()
