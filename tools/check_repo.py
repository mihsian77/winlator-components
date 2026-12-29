#!/usr/bin/env python3
"""离线校验组件仓索引一致性。

检查每个 release 分类的四件套（index.txt / sha256.txt / meta.json / catalog.json）
是否互相对得上，以及 input_controls 例外目录是否自洽。不访问网络。

用法：
  python3 tools/check_repo.py
  python3 tools/check_repo.py --root /path/to/winlator-components
"""
import argparse
import json
import os
import re
import sys

HEX64 = re.compile(r"^[0-9a-f]{64}$")
SHA_LINE = re.compile(r"^([0-9a-f]{64})  (.+)$")
RESERVED_DIRS = {"docs", "tools", "tests", ".github", "input_controls", "moonlator", "__pycache__"}
REQUIRED = ["index.txt", "sha256.txt", "meta.json", "catalog.json"]


def read_lines(path):
    with open(path, encoding="utf-8") as f:
        return f.read().splitlines()


def visible_entries(path, errors, label):
    out = []
    for i, line in enumerate(read_lines(path), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if line != s:
            errors.append(f"{label}:{i}: 行首尾有多余空白")
        out.append(s)
    return out


def check_release(root, name, errors, warnings):
    d = os.path.join(root, name)
    for fn in REQUIRED:
        if not os.path.isfile(os.path.join(d, fn)):
            errors.append(f"{name}: 缺少 {fn}")
    if not all(os.path.isfile(os.path.join(d, fn)) for fn in REQUIRED):
        return

    idx = visible_entries(os.path.join(d, "index.txt"), errors, f"{name}/index.txt")
    dups = sorted({x for x in idx if idx.count(x) > 1})
    if dups:
        errors.append(f"{name}/index.txt: 重复条目 {dups[:3]}")
    dev = [x for x in idx if "-dev" in x]
    if dev:
        errors.append(f"{name}/index.txt: 含 -dev 自编包 {dev[:3]}")

    try:
        with open(os.path.join(d, "catalog.json"), encoding="utf-8") as f:
            catalog = json.load(f)
    except Exception as e:
        errors.append(f"{name}/catalog.json: 解析失败 {e}")
        return
    if not isinstance(catalog, dict):
        errors.append(f"{name}/catalog.json: 顶层不是对象")
        return
    if catalog.get("schema") != 2:
        errors.append(f"{name}/catalog.json: schema={catalog.get('schema')!r}，应为 2")
    if catalog.get("category") != name:
        errors.append(f"{name}/catalog.json: category={catalog.get('category')!r} 与目录名不符")
    entries = catalog.get("entries")
    if not isinstance(entries, list):
        errors.append(f"{name}/catalog.json: entries 不是数组")
        return

    cat_files = []
    cat_sha = {}
    ids = []
    keys = []
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            errors.append(f"{name}/catalog.json: entries[{i}] 不是对象")
            continue
        fname = e.get("file")
        if not isinstance(fname, str) or not fname:
            errors.append(f"{name}/catalog.json: entries[{i}] 缺 file")
            fname = ""
        cat_files.append(fname)
        if not isinstance(e.get("id"), str) or not e.get("id"):
            errors.append(f"{name}/catalog.json: {fname or i} 缺 id")
        ids.append(e.get("id"))
        if not isinstance(e.get("version"), list) or not all(
                isinstance(v, int) for v in e.get("version", [])):
            errors.append(f"{name}/catalog.json: {fname or i} 的 version 应为 int[]")
        if not isinstance(e.get("uploadTime"), int):
            errors.append(f"{name}/catalog.json: {fname or i} 的 uploadTime 应为 int")
        sha = e.get("sha256")
        if not isinstance(sha, str) or (sha and not HEX64.match(sha)):
            errors.append(f"{name}/catalog.json: {fname or i} 的 sha256 格式不对")
            sha = sha if isinstance(sha, str) else ""
        cat_sha[fname] = sha
        version = e.get("version") if isinstance(e.get("version"), list) else []
        upload = e.get("uploadTime") if isinstance(e.get("uploadTime"), int) else 0
        keys.append((version, upload, fname))
    if len(ids) != len(set(ids)):
        dup_ids = sorted({x for x in ids if ids.count(x) > 1})
        errors.append(f"{name}/catalog.json: id 重复 {dup_ids[:3]}")
    if keys != sorted(keys):
        errors.append(f"{name}/catalog.json: entries 未按 (version, uploadTime, file) 升序")
    if cat_files != idx:
        only_idx = sorted(set(idx) - set(cat_files))
        only_cat = sorted(set(cat_files) - set(idx))
        if only_idx or only_cat:
            errors.append(
                f"{name}: index.txt 与 catalog 集合不一致 "
                f"(仅index={only_idx[:3]}, 仅catalog={only_cat[:3]})")
        else:
            errors.append(f"{name}: index.txt 与 catalog entries 顺序不一致")
    if len(cat_files) != len(set(cat_files)):
        errors.append(f"{name}/catalog.json: file 重复")

    try:
        with open(os.path.join(d, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
    except Exception as e:
        errors.append(f"{name}/meta.json: 解析失败 {e}")
        meta = None
    if isinstance(meta, dict):
        if set(meta) != set(idx):
            only_idx = sorted(set(idx) - set(meta))
            only_meta = sorted(set(meta) - set(idx))
            errors.append(
                f"{name}/meta.json: 键与 index.txt 不一致 "
                f"(仅index={only_idx[:3]}, 仅meta={only_meta[:3]})")
        for n in idx:
            m = meta.get(n)
            if not isinstance(m, dict):
                continue
            if not isinstance(m.get("size"), int) or m.get("size") <= 0:
                errors.append(f"{name}/meta.json: {n} 的 size 无效")
            if not isinstance(m.get("created"), str) or not m.get("created"):
                errors.append(f"{name}/meta.json: {n} 的 created 为空")
            msha = m.get("sha256", "")
            if not isinstance(msha, str) or (msha and not HEX64.match(msha)):
                errors.append(f"{name}/meta.json: {n} 的 sha256 格式不对")
            elif msha != cat_sha.get(n, ""):
                errors.append(f"{name}: {n} 的 meta.sha256 与 catalog 不一致")
            entry_sha = cat_sha.get(n, "")
            if not entry_sha:
                warnings.append(f"{name}: {n} 缺 sha256（资产 digest 为空）")
    elif meta is not None:
        errors.append(f"{name}/meta.json: 顶层不是对象")

    sha_names = []
    sha_map = {}
    for i, line in enumerate(read_lines(os.path.join(d, "sha256.txt")), 1):
        if not line.strip():
            continue
        m = SHA_LINE.match(line)
        if not m:
            errors.append(f"{name}/sha256.txt:{i}: 格式应为 '<64位sha256>  <文件名>'")
            continue
        h, n = m.groups()
        if n in sha_map:
            errors.append(f"{name}/sha256.txt:{i}: 重复文件 {n}")
        sha_map[n] = h
        sha_names.append(n)
    expected_sha_names = [n for n in idx if cat_sha.get(n)]
    if sha_names != expected_sha_names:
        errors.append(
            f"{name}/sha256.txt: 条目与 index/catalog 对不上 "
            f"(缺={sorted(set(expected_sha_names) - set(sha_names))[:3]}, "
            f"多={sorted(set(sha_names) - set(expected_sha_names))[:3]}, "
            f"顺序不一致={set(sha_names) == set(expected_sha_names)})")
    for n, h in sha_map.items():
        if n in cat_sha and cat_sha[n] and h != cat_sha[n]:
            errors.append(f"{name}: {n} 的 sha256.txt 与 catalog 不一致")


def check_input_controls(root, errors, warnings):
    d = os.path.join(root, "input_controls")
    if not os.path.isdir(d):
        return
    idx_path = os.path.join(d, "index.txt")
    if not os.path.isfile(idx_path):
        errors.append("input_controls: 缺少 index.txt")
        return
    idx = visible_entries(idx_path, errors, "input_controls/index.txt")
    dups = sorted({x for x in idx if idx.count(x) > 1})
    if dups:
        errors.append(f"input_controls/index.txt: 重复条目 {dups[:3]}")
    files = {f for f in os.listdir(d)
             if f.endswith(".icp") and os.path.isfile(os.path.join(d, f))}
    missing = sorted(set(idx) - files)
    unlisted = sorted(files - set(idx))
    if missing:
        errors.append(f"input_controls: index 列了但文件不存在 {missing[:3]}")
    if unlisted:
        errors.append(f"input_controls: 有 .icp 文件未进 index {unlisted[:3]}")
    for extra in ("sha256.txt", "meta.json", "catalog.json"):
        if os.path.exists(os.path.join(d, extra)):
            warnings.append(f"input_controls: 例外目录出现了 {extra}，请确认是否符合预期")
    try:
        from check_input_controls import check_manifest
    except Exception as e:
        errors.append(f"input_controls: 无法加载校验脚本: {e}")
        return
    m_errors, m_warnings = check_manifest(root)
    errors.extend(m_errors)
    warnings.extend(m_warnings)


def check_moonlator(root, errors):
    path = os.path.join(root, "moonlator", "contents.json")
    if not os.path.isfile(path):
        return
    try:
        from gen_moonlator_catalog import build_entries, render
    except Exception as e:
        errors.append(f"moonlator: 无法加载生成脚本: {e}")
        return
    try:
        with open(path, encoding="utf-8") as f:
            current = f.read()
    except Exception as e:
        errors.append(f"moonlator/contents.json: 读取失败 {e}")
        return
    if current != render(build_entries(root)):
        errors.append("moonlator/contents.json 与本地 catalog 不一致，请运行 tools/gen_moonlator_catalog.py")


def find_release_dirs(root):
    names = []
    for name in sorted(os.listdir(root)):
        if name.startswith(".") or name in RESERVED_DIRS:
            continue
        d = os.path.join(root, name)
        if not os.path.isdir(d):
            continue
        if any(os.path.exists(os.path.join(d, f)) for f in REQUIRED):
            names.append(name)
    return names


def main():
    default_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser(description="校验组件仓四件套一致性（离线）")
    ap.add_argument("--root", default=default_root, help="仓库根目录")
    args = ap.parse_args()

    errors = []
    warnings = []
    releases = find_release_dirs(args.root)
    if not releases:
        errors.append("未找到任何 release 分类目录")
    for name in releases:
        check_release(args.root, name, errors, warnings)
    check_input_controls(args.root, errors, warnings)
    check_moonlator(args.root, errors)

    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"FAIL  {e}")
    if errors:
        print(f"\n检查未通过：{len(errors)} 个错误")
        return 1
    print(f"检查通过：{len(releases)} 个 release 分类 + input_controls + moonlator")
    return 0


if __name__ == "__main__":
    sys.exit(main())