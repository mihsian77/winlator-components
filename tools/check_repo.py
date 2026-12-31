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
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from component_config import category_names, is_dev_asset, load_config

HEX64 = re.compile(r"^[0-9a-f]{64}$")
SHA_LINE = re.compile(r"^([0-9a-f]{64})  (.+)$")
DEFAULT_RESERVED_DIRS = {"docs", "tools", "tests", ".github", "input_controls", "moonlator", "__pycache__"}
REQUIRED = ["index.txt", "sha256.txt", "meta.json", "catalog.json"]
OUR_REPO = "mihsian77/winlator-components"
NON_COMPONENT_RELEASE_PREFIXES = ("input-controls-",)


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
    dev = [x for x in idx if is_dev_asset(x)]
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
    digest_path = os.path.join(d, "release_digest.json")
    if os.path.isfile(digest_path):
        try:
            with open(digest_path, encoding="utf-8") as f:
                digest = json.load(f)
        except Exception as e:
            errors.append(f"input_controls/release_digest.json: 解析失败 {e}")
        else:
            if not isinstance(digest, dict) or digest.get("schema") != 1:
                errors.append("input_controls/release_digest.json: schema 应为 1")
            elif not isinstance(digest.get("release"), str) or not digest.get("release"):
                errors.append("input_controls/release_digest.json: 缺少 release")
            elif not isinstance(digest.get("assets"), dict) or not digest.get("assets"):
                errors.append("input_controls/release_digest.json: 缺少 assets")
            else:
                for name, info in digest["assets"].items():
                    if not isinstance(info, dict):
                        errors.append(f"input_controls/release_digest.json: {name} 不是对象")
                        continue
                    if not isinstance(info.get("size"), int) or info.get("size", 0) <= 0:
                        errors.append(f"input_controls/release_digest.json: {name} 的 size 无效")
                    sha = info.get("sha256")
                    if not isinstance(sha, str) or not HEX64.match(sha):
                        errors.append(f"input_controls/release_digest.json: {name} 的 sha256 格式不对")
    try:
        from check_input_controls import check_manifest
    except Exception as e:
        errors.append(f"input_controls: 无法加载校验脚本: {e}")
        return
    m_errors, m_warnings = check_manifest(root)
    errors.extend(m_errors)
    warnings.extend(m_warnings)


def check_input_release_digest(root, remote_by_tag, errors):
    """核对 input_controls/release_digest.json 与远端发布资产。"""
    path = os.path.join(root, "input_controls", "release_digest.json")
    if not os.path.isfile(path):
        return
    try:
        with open(path, encoding="utf-8") as f:
            digest = json.load(f)
    except Exception:
        return  # 离线结构校验已经报过
    if not isinstance(digest, dict):
        return
    tag = digest.get("release")
    expected = digest.get("assets")
    if not isinstance(tag, str) or not isinstance(expected, dict):
        return
    rel = remote_by_tag.get(tag)
    if rel is None:
        errors.append(f"online: input_controls 发布摘要指向不存在的 Release {tag}")
        return
    actual = {a.get("name", ""): a for a in rel.get("assets", [])}
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    if missing:
        errors.append(f"online: {tag} 缺少摘要记录的资产 {missing[:5]}")
    if extra:
        errors.append(f"online: {tag} 多出摘要未记录的资产 {extra[:5]}")
    for name in sorted(set(expected) & set(actual)):
        info = expected[name] if isinstance(expected[name], dict) else {}
        asset = actual[name]
        if info.get("size") != asset.get("size"):
            errors.append(
                f"online: {tag}/{name} size 不一致 "
                f"(摘要={info.get('size')}, 远端={asset.get('size')})")
        remote_sha = _remote_sha256(asset)
        if not remote_sha:
            errors.append(f"online: {tag}/{name} 远端缺少 sha256 digest")
        elif info.get("sha256", "").lower() != remote_sha:
            errors.append(f"online: {tag}/{name} sha256 与摘要不一致")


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
    reserved = DEFAULT_RESERVED_DIRS
    if os.path.isfile(os.path.join(root, "categories.json")):
        try:
            reserved = set(load_config(root).get("reserved_dirs", DEFAULT_RESERVED_DIRS))
        except Exception:
            pass
    names = []
    for name in sorted(os.listdir(root)):
        if name.startswith(".") or name in reserved:
            continue
        d = os.path.join(root, name)
        if not os.path.isdir(d):
            continue
        if any(os.path.exists(os.path.join(d, f)) for f in REQUIRED):
            names.append(name)
    return names


def _remote_sha256(asset):
    digest = (asset.get("digest") or "").strip()
    if digest.startswith("sha256:") and len(digest) == 7 + 64:
        return digest[7:].lower()
    return ""


def check_online(root, releases, errors, warnings):
    """拿远端 Release 快照核对本地索引，专门抓“全绿但下载 404”的悬空条目。"""
    local_dirs = set(find_release_dirs(root))
    all_remote = {r["tag_name"]: r for r in releases if not r.get("draft")}
    remote = {
        tag: r for tag, r in all_remote.items()
        if not tag.startswith(NON_COMPONENT_RELEASE_PREFIXES)
    }
    only_remote = sorted(set(remote) - local_dirs)
    only_local = sorted(local_dirs - set(remote))
    if only_remote:
        errors.append(f"online: 远端 Release 存在但本地没有分类目录 {only_remote[:5]}")
    if only_local:
        errors.append(f"online: 本地分类目录没有对应 Release {only_local[:5]}")

    for name in sorted(local_dirs & set(remote)):
        assets = remote[name].get("assets", [])
        by_name = {a.get("name", ""): a for a in assets}
        idx_path = os.path.join(root, name, "index.txt")
        if not os.path.isfile(idx_path):
            continue
        idx = [line.strip() for line in read_lines(idx_path)
               if line.strip() and not line.strip().startswith("#")]
        dangling = sorted(set(idx) - set(by_name))
        if dangling:
            errors.append(f"online: {name}/index.txt 引用了远端不存在的资产 {dangling[:5]}")
        non_dev = {n for n in by_name if not is_dev_asset(n)}
        omitted = sorted(non_dev - set(idx))
        if omitted:
            errors.append(f"online: {name}/index.txt 漏掉远端资产 {omitted[:5]}")
        missing_digest = sorted(n for n in non_dev if not _remote_sha256(by_name[n]))
        if missing_digest:
            errors.append(
                f"online: {name} 远端资产缺少 sha256 digest {missing_digest[:5]}")

        cat_path = os.path.join(root, name, "catalog.json")
        if not os.path.isfile(cat_path):
            continue
        try:
            with open(cat_path, encoding="utf-8") as f:
                catalog = json.load(f)
        except Exception:
            continue
        for entry in catalog.get("entries", []):
            fname = entry.get("file", "")
            asset = by_name.get(fname)
            if not asset:
                continue  # 已由 index 悬空检查覆盖
            local_sha = (entry.get("sha256") or "").lower()
            remote_sha = _remote_sha256(asset)
            if local_sha and remote_sha and local_sha != remote_sha:
                errors.append(
                    f"online: {name}/{fname} catalog sha256 与远端 digest 不一致")

    check_input_release_digest(root, all_remote, errors)

    moon_path = os.path.join(root, "moonlator", "contents.json")
    if os.path.isfile(moon_path):
        try:
            with open(moon_path, encoding="utf-8") as f:
                entries = json.load(f)
        except Exception as e:
            errors.append(f"online: 读取 moonlator/contents.json 失败 {e}")
            entries = []
        for entry in entries:
            url = entry.get("remoteUrl", "")
            path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
            parts = path.split("/")
            if len(parts) < 2:
                errors.append(f"online: moonlator 条目 remoteUrl 无法解析: {url}")
                continue
            tag, fname = parts[-2], parts[-1]
            if tag not in remote:
                errors.append(f"online: moonlator 条目指向不存在的 Release {tag}: {fname}")
                continue
            names = {a.get("name", "") for a in remote[tag].get("assets", [])}
            if fname not in names:
                errors.append(f"online: moonlator 条目引用了远端不存在的资产 {tag}/{fname}")


def fetch_releases(repo, token=""):
    url = f"https://api.github.com/repos/{repo}/releases"
    page = 1
    out = []
    while True:
        req = urllib.request.Request(f"{url}?per_page=100&page={page}")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        if token:
            req.add_header("Authorization", f"token {token}")
        with urllib.request.urlopen(req, timeout=30) as resp:
            batch = json.loads(resp.read())
        if not isinstance(batch, list):
            raise RuntimeError("GitHub Releases API 返回的不是数组")
        out.extend(batch)
        if len(batch) < 100:
            return out
        page += 1


def main():
    default_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser(description="校验组件仓四件套一致性（默认离线）")
    ap.add_argument("--root", default=default_root, help="仓库根目录")
    ap.add_argument("--online", action="store_true",
                    help="额外拉取 GitHub Release 核对悬空/遗漏资产（需网络）")
    ap.add_argument("--repo", default=OUR_REPO, help="--online 使用的 GitHub 仓库")
    args = ap.parse_args()

    errors = []
    warnings = []
    config = None
    if os.path.isfile(os.path.join(args.root, "categories.json")):
        try:
            config = load_config(args.root)
        except Exception as e:
            errors.append(f"categories.json 加载失败: {e}")
    releases = find_release_dirs(args.root)
    if not releases:
        errors.append("未找到任何 release 分类目录")
    if config is not None:
        configured = set(category_names(config))
        unknown = sorted(set(releases) - configured)
        if unknown:
            errors.append(f"分类目录未在 categories.json 配置: {unknown[:5]}")
        missing = sorted(configured - set(releases))
        if missing:
            warnings.append(f"categories.json 已配置但本地暂无分类目录: {missing[:5]}")
    for name in releases:
        check_release(args.root, name, errors, warnings)
    check_input_controls(args.root, errors, warnings)
    check_moonlator(args.root, errors)
    if args.online:
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("TOKEN") or ""
        try:
            remote_releases = fetch_releases(args.repo, token)
        except Exception as e:
            errors.append(f"online: 拉取 GitHub Release 失败: {e}")
        else:
            check_online(args.root, remote_releases, errors, warnings)
            print(f"online: 已核对 {args.repo} 的 {len(remote_releases)} 个 Release")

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