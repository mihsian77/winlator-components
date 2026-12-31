#!/usr/bin/env python3
"""
自动同步组件的通用脚本
支持从 WCPHub (zstd)、WinNative (XZ) 同步
"""
import os
import io
import re
import hashlib
import json
import datetime
import tarfile
import zstandard as zstd
import lzma
import shutil
import stat
import tempfile
import urllib.request
import urllib.error
import urllib.parse
import subprocess
import sys
import time

from component_config import (
    catalog_defaults, category_names, is_dev_asset, load_config, load_curated,
    nightly_targets, own_repos, wcphub_sources, winnative_sources,
)

TOKEN = os.environ.get("TOKEN", "")
OUR_REPO = "mihsian77/winlator-components"
# 每夜版只保留最近几个，避免天天堆一个新包
NIGHTLY_KEEP = 3
# WinRunner 的 applicationId 与 com.winlator 同为 12 字节，可按原位置换；WCP 解包后要连
# ELF 解释器路径和 Vulkan ICD JSON 里的 /data/data/com.winlator 一起改掉。
APP_ID_FROM = b"com.winlator"
APP_ID_TO = b"com.moon.win"
APP_ID_FROM_UTF16 = "com.winlator".encode("utf-16-le")
APP_ID_TO_UTF16 = "com.moon.win".encode("utf-16-le")
# 缺 digest 的资产默认只告警；显式加 --rehash-missing 才下载整包补算
REHASH_MISSING = "--rehash-missing" in sys.argv
VALID_MODES = {"all", "own", "wcphub", "winnative", "index", "none"}
VALID_FLAGS = {"--rehash-missing"}

def api_get(url, retries=3):
    # 上游偶发 502/504，一次超时不该把整轮同步打挂
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url)
            if TOKEN:
                req.add_header("Authorization", f"token {TOKEN}")
            req.add_header("X-GitHub-Api-Version", "2022-11-28")
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read())
        except Exception as e:
            last = e
            if attempt < retries - 1:
                wait = 3 * (attempt + 1)
                print(f"  api_get failed ({e}), retry in {wait}s")
                time.sleep(wait)
    raise last

def api_get_paginated(url):
    """按 GitHub 默认 100 条一页拉全量列表，避免 Release 超过一页后漏数据。"""
    sep = "&" if "?" in url else "?"
    page = 1
    out = []
    while True:
        batch = api_get(f"{url}{sep}per_page=100&page={page}")
        if not isinstance(batch, list):
            raise RuntimeError(f"分页接口返回的不是数组: {url}")
        out.extend(batch)
        if len(batch) < 100:
            return out
        page += 1


ASSET_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")


def safe_asset_name(name):
    """资产名会直接进本地路径和下载 URL，只允许保守的 ASCII 文件名。"""
    return (isinstance(name, str) and bool(ASSET_NAME_RE.match(name))
            and ".." not in name)


def asset_sha256(asset):
    """取 GitHub API 给出的 sha256 digest；缺失返回 None。"""
    digest = (asset.get("digest") or "").strip()
    if digest.startswith("sha256:") and len(digest) == 7 + 64:
        return digest[7:].lower()
    return None


class AssetDigestError(RuntimeError):
    pass


def sha256_of_asset(asset):
    """兜底：资产缺 GitHub digest 时下载整包算 sha256。只有 --rehash-missing 会走到。"""
    req = urllib.request.Request(asset['url'])
    if TOKEN:
        req.add_header("Authorization", f"token {TOKEN}")
    req.add_header("Accept", "application/octet-stream")
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=600) as resp:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()

def download_file(url, dest, retries=3, expect_sha256=None):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url)
            if TOKEN:
                req.add_header("Authorization", f"token {TOKEN}")
            h = hashlib.sha256()
            total = 0
            with urllib.request.urlopen(req, timeout=60) as resp:
                expected_len = None
                headers = getattr(resp, "headers", None)
                if headers is not None:
                    raw_len = headers.get("Content-Length")
                    if raw_len is not None:
                        try:
                            expected_len = int(raw_len)
                        except (TypeError, ValueError):
                            expected_len = None
                with open(dest, 'wb') as f:
                    while True:
                        chunk = resp.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                        h.update(chunk)
                        total += len(chunk)
            if expected_len is not None and total != expected_len:
                try:
                    os.remove(dest)
                except OSError:
                    pass
                raise IOError(
                    f"Content-Length mismatch for {os.path.basename(dest)}: "
                    f"expected {expected_len}, got {total}")
            if expect_sha256 and h.hexdigest().lower() != expect_sha256.lower():
                try:
                    os.remove(dest)
                except OSError:
                    pass
                raise AssetDigestError(
                    f"sha256 mismatch for {os.path.basename(dest)}: "
                    f"expected {expect_sha256.lower()}, got {h.hexdigest().lower()}")
            return
        except AssetDigestError:
            raise
        except Exception as e:
            last = e
            if attempt < retries - 1:
                print(f"  download failed ({e}), retry in 5s")
                time.sleep(5)
    raise last

def upload_asset(upload_url, file_path):
    """用标准库流式上传 Release 资产，token 只放在请求头里，不进命令行。

    上传前确认响应状态码，响应体没有 id 视为失败并抛错，避免静默丢包。
    """
    size = os.path.getsize(file_path)
    headers = {
        "Content-Type": "application/octet-stream",
        "Content-Length": str(size),
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if TOKEN:
        headers["Authorization"] = f"token {TOKEN}"
    try:
        with open(file_path, "rb") as f:
            req = urllib.request.Request(upload_url, data=f, method="POST", headers=headers)
            with urllib.request.urlopen(req, timeout=300) as resp:
                status = getattr(resp, "status", 200)
                raw = resp.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"upload failed (HTTP {e.code}): {body}") from e
    if not (200 <= status < 300):
        raise RuntimeError(f"upload failed (HTTP {status}): {raw.decode('utf-8', 'replace')[:300]}")
    try:
        resp = json.loads(raw)
    except Exception:
        raise RuntimeError(f"upload returned non-JSON: {raw[:300]!r}")
    if 'id' not in resp:
        raise RuntimeError(f"upload rejected: {raw[:300]!r}")
    return resp


def api_delete(url):
    """用标准库 DELETE 请求删除远端资产，token 放在请求头里。"""
    headers = {"X-GitHub-Api-Version": "2022-11-28"}
    if TOKEN:
        headers["Authorization"] = f"token {TOKEN}"
    req = urllib.request.Request(url, method="DELETE", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return getattr(resp, "status", 200)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:200]
        raise RuntimeError(f"HTTP {e.code}: {body}") from e

def parse_version_tuple(filename):
    """从文件名抠版本段数组，用于排序。抠不到返回 []。

    为什么必须靠文件名而不是创建时间：远端资产重新上传后，GitHub 的 created_at
    可能集中在同一批时间且先后乱序，拿它排序不可靠。文件名里的版本号才是内容版本
    的唯一可信来源。
    数组比较天然修掉字符串比较的坑："26.1.0.15" 按字符串比会排在 "26.1.0.4" 前面，
    按段比 [26,1,0,15] > [26,1,0,4] 才对。
    """
    m = re.search(r'\d+(?:\.\d+)+', filename)
    if not m:
        return []
    return [int(x) for x in m.group(0).split('.')]

def patch_app_id_tree(root):
    """把解包目录里的 com.winlator 包名原位替换成 com.moon.win。

    只改普通文件内容和符号链接目标，保持字节长度不变，不改文件名。
    返回 (替换次数, 涉及文件数)。
    """
    if len(APP_ID_FROM) != len(APP_ID_TO):
        raise ValueError("applicationId 必须等长，才能原位替换 ELF 路径")
    replaced = 0
    touched = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            path = os.path.join(dirpath, name)
            if os.path.islink(path):
                target = os.readlink(path)
                if "com.winlator" in target:
                    os.unlink(path)
                    os.symlink(target.replace("com.winlator", "com.moon.win"), path)
                    replaced += target.count("com.winlator")
                    touched += 1
                continue
            if not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                data = f.read()
            n = data.count(APP_ID_FROM) + data.count(APP_ID_FROM_UTF16)
            if not n:
                continue
            data = data.replace(APP_ID_FROM, APP_ID_TO)
            data = data.replace(APP_ID_FROM_UTF16, APP_ID_TO_UTF16)
            with open(path, "wb") as f:
                f.write(data)
            replaced += n
            touched += 1
    return replaced, touched

APP_DATA_FROM = "/data/data/com.winlator"
APP_DATA_TO = "/data/data/com.moon.win"


def _wcp_extract_filter(member, dest_path):
    """允许指向安卓应用数据目录的绝对软链，其余仍套用 tarfile.data_filter。

    WCP 里的 rootfs 软链常用绝对路径 /data/data/com.winlator/...；Python 的
    data_filter 会一律拒绝绝对软链。这里只对应用目录前缀放行并把包名改成
    com.moon.win，同时仍用 data_filter 校验成员路径和元数据。
    """
    if member.issym():
        linkname = member.linkname
        if linkname == APP_DATA_FROM or linkname.startswith(APP_DATA_FROM + "/"):
            rewritten = APP_DATA_TO + linkname[len(APP_DATA_FROM):]
        elif linkname == APP_DATA_TO or linkname.startswith(APP_DATA_TO + "/"):
            rewritten = linkname
        else:
            return tarfile.data_filter(member, dest_path)
        if ".." in rewritten.split("/") or rewritten != os.path.normpath(rewritten):
            raise tarfile.LinkOutsideDestinationError(member, rewritten)
        # 先用安全的相对目标让 data_filter 校验成员路径/权限，再恢复绝对软链目标。
        checked = tarfile.data_filter(
            member.replace(linkname="_wcp_symlink_check", deep=False), dest_path)
        if checked is None:
            return None
        return checked.replace(linkname=rewritten, deep=False)
    return tarfile.data_filter(member, dest_path)


def _prepare_extracted_wcp(tmpdir):
    """删掉 official-line 不用的 profile.json，并把组件内嵌包名换成 WinRunner 的。"""
    profile_path = os.path.join(tmpdir, 'profile.json')
    if os.path.exists(profile_path):
        os.remove(profile_path)
    return patch_app_id_tree(tmpdir)

def _tar_add_tree(tar, root, arc_prefix=""):
    """按 lstat 打包，保留符号链接和空目录（tar.add 默认会解引用软链）。"""
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name)
        arcname = f"{arc_prefix}/{name}" if arc_prefix else name
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            info = tarfile.TarInfo(arcname)
            info.type = tarfile.SYMTYPE
            info.linkname = os.readlink(path)
            info.mode = st.st_mode & 0o7777
            info.mtime = int(st.st_mtime)
            tar.addfile(info)
        elif stat.S_ISDIR(st.st_mode):
            info = tarfile.TarInfo(arcname)
            info.type = tarfile.DIRTYPE
            info.mode = st.st_mode & 0o7777
            info.mtime = int(st.st_mtime)
            tar.addfile(info)
            _tar_add_tree(tar, path, arcname)
        elif stat.S_ISREG(st.st_mode):
            tar.add(path, arcname=arcname, recursive=False)


def _pack_tzst_tree(tmpdir, tzst_path):
    with open(tzst_path, 'wb') as f:
        cctx = zstd.ZstdCompressor(level=3)
        with cctx.stream_writer(f) as compressor:
            with tarfile.open(fileobj=compressor, mode='w') as tar:
                _tar_add_tree(tar, tmpdir)

def convert_zstd_wcp_to_tzst(wcp_path, tzst_path):
    """WCPHub 的 wcp (zstd) → tzst"""
    import tempfile, shutil
    tmpdir = tempfile.mkdtemp()
    try:
        with open(wcp_path, 'rb') as f:
            dctx = zstd.ZstdDecompressor()
            reader = dctx.stream_reader(f)
            with tarfile.open(fileobj=reader, mode='r:') as tar:
                tar.extractall(tmpdir, filter=_wcp_extract_filter)
        _prepare_extracted_wcp(tmpdir)
        _pack_tzst_tree(tmpdir, tzst_path)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

def convert_xz_wcp_to_tzst(wcp_path, tzst_path):
    """WinNative 的 wcp (XZ) → tzst"""
    import tempfile, shutil
    tmpdir = tempfile.mkdtemp()
    try:
        with lzma.open(wcp_path, 'rb') as f:
            with tarfile.open(fileobj=f, mode='r:') as tar:
                tar.extractall(tmpdir, filter=_wcp_extract_filter)
        _prepare_extracted_wcp(tmpdir)
        _pack_tzst_tree(tmpdir, tzst_path)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

def get_existing_files(release_tag):
    """获取我们仓库某个 release 已有的文件列表。

    API 失败不能当成空集返回：那样会把已经传过的包当成新包重下重传
    （WCPHub 会 --clobber 覆盖，WinNative 会撞 422），直接让上层报错。
    """
    data = api_get(f"https://api.github.com/repos/{OUR_REPO}/releases/tags/{release_tag}")
    return {a['name'] for a in data.get('assets', [])}

def sync_wcphub():
    """同步 WCPHub (稳定版)"""
    print("=== Syncing WCPHub ===")
    # 来源与目标分类由 categories.json 统一维护
    sources = wcphub_sources(load_config())
    
    downloaded = 0
    uploaded = 0
    failures = []
    
    for tag, target_release, fmt, upstream_repo in sources:
        print(f"  Checking {tag}...")
        try:
            data = api_get(f"https://api.github.com/repos/{upstream_repo}/releases/tags/{tag}")
            existing = get_existing_files(target_release)
        except Exception as e:
            print(f"    Error: {e}")
            failures.append(f"{tag}: {e}")
            continue

        for asset in data.get('assets', []):
            wcp_name = asset.get('name', '')
            if not wcp_name.endswith('.wcp'):
                continue
            if not safe_asset_name(wcp_name):
                print(f"    ! 跳过不安全资产名: {wcp_name!r}")
                failures.append(f"{tag}: unsafe asset name {wcp_name!r}")
                continue

            tzst_name = wcp_name[:-4] + '.tzst'
            if tzst_name in existing:
                continue  # 已经存在

            try:
                expected = asset_sha256(asset)
                if not expected:
                    raise RuntimeError("上游资产缺少 sha256 digest，拒绝同步")
                with tempfile.TemporaryDirectory(prefix="wcphub-") as tmpdir:
                    wcp_path = os.path.join(tmpdir, wcp_name)
                    tzst_path = os.path.join(tmpdir, tzst_name)
                    download_file(asset['browser_download_url'], wcp_path,
                                  expect_sha256=expected)
                    if fmt == "zstd":
                        convert_zstd_wcp_to_tzst(wcp_path, tzst_path)
                    # 稳定分类不能用 --clobber 覆盖已发布资产；同名资产应换版本号。
                    subprocess.run([
                        "gh", "release", "upload", target_release,
                        tzst_path, "--repo", OUR_REPO
                    ], env={**os.environ, "GH_TOKEN": TOKEN}, check=True)
            except Exception as e:
                print(f"    Error: {wcp_name}: {e}")
                failures.append(f"{tag}/{wcp_name}: {e}")
                continue

            existing.add(tzst_name)
            downloaded += 1
            uploaded += 1
            print(f"    + {tzst_name}")
    
    print(f"  Downloaded: {downloaded}, Uploaded: {uploaded}")
    if failures:
        raise RuntimeError(
            f"WCPHub 同步失败 {len(failures)} 项: {'; '.join(failures[:3])}")
    return uploaded

def sync_winnative():
    """同步 WinNative (每夜版)"""
    print("=== Syncing WinNative ===")
    config = load_config()
    sync_map = winnative_sources(config)
    repos = {meta.get("source", {}).get("repo")
             for meta in config["categories"].values()
             if meta.get("source", {}).get("type") == "winnative"}
    repos.discard(None)
    if len(repos) != 1:
        raise RuntimeError(f"WinNative 同步需要且只能配置一个上游仓库: {sorted(repos)}")
    winnative_repo = next(iter(repos))
    prefixes = sorted(sync_map, key=len, reverse=True)

    downloaded = 0
    uploaded = 0
    failures = []

    try:
        releases = api_get_paginated(
            f"https://api.github.com/repos/{winnative_repo}/releases")
    except Exception as e:
        print(f"  Error fetching releases: {e}")
        raise

    # API 默认按时间倒序返回（最新在前）。这里反过来遍历，让最后上传的是最新那个：
    # prune 按 asset 的 created_at 保留最近 N 个，按倒序传的话被留下的是最旧的包。
    for release in reversed(releases):
        tag = release['tag_name']

        target = None
        for prefix in prefixes:
            if tag.startswith(prefix + "-"):
                target = sync_map[prefix]
                break
        if target is None:
            continue
        
        print(f"  Checking {tag}...")
        existing = get_existing_files(target)
        
        for asset in release.get('assets', []):
            wcp_name = asset.get('name', '')
            if not wcp_name.endswith('.wcp'):
                continue
            if not safe_asset_name(wcp_name):
                print(f"    ! 跳过不安全资产名: {wcp_name!r}")
                failures.append(f"{tag}: unsafe asset name {wcp_name!r}")
                continue

            tzst_name = wcp_name[:-4] + '.tzst'
            if tzst_name in existing:
                continue

            try:
                expected = asset_sha256(asset)
                if not expected:
                    raise RuntimeError("上游资产缺少 sha256 digest，拒绝同步")
                with tempfile.TemporaryDirectory(prefix="winnative-") as tmpdir:
                    wcp_path = os.path.join(tmpdir, wcp_name)
                    tzst_path = os.path.join(tmpdir, tzst_name)
                    download_file(asset['browser_download_url'], wcp_path,
                                  expect_sha256=expected)
                    # WinNative 是 XZ 格式
                    convert_xz_wcp_to_tzst(wcp_path, tzst_path)

                    # 上传到我们的 release（release id 走 api_get，上传用带失败校验的 curl）
                    release_id = api_get(
                        f"https://api.github.com/repos/{OUR_REPO}/releases/tags/{target}")['id']
                    upload_url = (
                        f"https://uploads.github.com/repos/{OUR_REPO}/releases/"
                        f"{release_id}/assets?name={urllib.parse.quote(tzst_name)}")
                    upload_asset(upload_url, tzst_path)
            except Exception as e:
                print(f"    Error: {wcp_name}: {e}")
                failures.append(f"{tag}/{wcp_name}: {e}")
                continue

            existing.add(tzst_name)
            downloaded += 1
            uploaded += 1
            print(f"    + {tzst_name}")

    print(f"  Downloaded: {downloaded}, Uploaded: {uploaded}")
    if failures:
        raise RuntimeError(
            f"WinNative 同步失败 {len(failures)} 项: {'; '.join(failures[:3])}")
    return uploaded


# 自有构建仓：Box64 / WOWBox64 / FEX。产物已经是 .tzst，只做规范命名后搬进组件仓。


def canonical_own_asset(filename):
    """返回 (目标分类, 规范资产名)；不是可识别的自有资产返回 None。"""
    if not isinstance(filename, str):
        return None
    lower = filename.lower()
    if not lower.endswith(".tzst"):
        return None
    m = re.match(r'^box64-v?([0-9][0-9a-z.\-]*)\.tzst$', lower)
    if m:
        return "box64", "box64-" + m.group(1) + ".tzst"
    m = re.match(r'^wowbox64-v?([0-9][0-9a-z.\-]*)\.tzst$', lower)
    if m:
        return "wowbox64", "wowbox64-" + m.group(1) + ".tzst"
    # 新规范：fex-<version>-<variant>[-<build>].tzst；旧顺序继续兼容读取。
    m = re.match(r'^fex-([0-9]+(?:\.[0-9]+)*)-(arm64ec|wow64)(?:-(wl\d+))?\.tzst$', lower)
    if m:
        version, variant, build = m.groups()
        suffix = "-" + build if build else ""
        return "fex", f"fex-{version}-{variant}{suffix}.tzst"
    m = re.match(r'^fex-(arm64ec|wow64)-([0-9]+(?:\.[0-9]+)*)(?:-(wl\d+))?\.tzst$', lower)
    if m:
        variant, version, build = m.groups()
        suffix = "-" + build if build else ""
        return "fex", f"fex-{version}-{variant}{suffix}.tzst"
    return None


def get_or_create_release(tag):
    """返回 (release_id, 已存在资产名集合)；分类 release 不存在时创建。"""
    url = f"https://api.github.com/repos/{OUR_REPO}/releases/tags/{tag}"
    headers = {"X-GitHub-Api-Version": "2022-11-28"}
    if TOKEN:
        headers["Authorization"] = f"token {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
            return data["id"], {a["name"] for a in data.get("assets", [])}
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    payload = json.dumps({
        "tag_name": tag,
        "name": tag,
        "body": "自动同步的自有组件分类",
        "draft": False,
        "prerelease": False,
    }).encode()
    headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        f"https://api.github.com/repos/{OUR_REPO}/releases",
        data=payload, method="POST", headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())["id"], set()


def sync_own():
    """同步自有 box64 / FEX 仓的稳定 Release。"""
    print("=== Syncing self-hosted Box64 / FEX ===")
    downloaded = 0
    uploaded = 0
    failures = []
    release_cache = {}

    for repo, label in own_repos(load_config()):
        print(f"  Checking {label} ({repo})...")
        try:
            releases = api_get_paginated(
                f"https://api.github.com/repos/{repo}/releases")
        except Exception as e:
            print(f"    Error fetching releases: {e}")
            failures.append(f"{repo}: {e}")
            continue

        unmatched = []
        for release in reversed(releases):
            for asset in release.get("assets", []):
                raw_name = asset.get("name", "")
                if not raw_name.lower().endswith(".tzst"):
                    continue
                if not safe_asset_name(raw_name):
                    print(f"    ! 跳过不安全资产名: {raw_name!r}")
                    failures.append(f"{repo}: unsafe asset name {raw_name!r}")
                    continue
                info = canonical_own_asset(raw_name)
                if info is None:
                    unmatched.append(raw_name)
                    continue
                target, canonical = info
                try:
                    if target not in release_cache:
                        release_cache[target] = get_or_create_release(target)
                    release_id, existing = release_cache[target]
                    if canonical in existing:
                        continue
                    expected = asset_sha256(asset)
                    if not expected:
                        raise RuntimeError("上游资产缺少 sha256 digest，拒绝同步")
                    with tempfile.TemporaryDirectory(prefix="own-") as tmpdir:
                        tmp_path = os.path.join(tmpdir, raw_name)
                        download_file(asset["browser_download_url"], tmp_path,
                                      expect_sha256=expected)
                        upload_url = (
                            f"https://uploads.github.com/repos/{OUR_REPO}/releases/"
                            f"{release_id}/assets?name={urllib.parse.quote(canonical)}")
                        upload_asset(upload_url, tmp_path)
                    existing.add(canonical)
                    downloaded += 1
                    uploaded += 1
                    print(f"    + {target}/{canonical}")
                except Exception as e:
                    print(f"    Error: {target}/{canonical}: {e}")
                    failures.append(f"{repo}:{raw_name}: {e}")
        if unmatched:
            shown = ", ".join(unmatched[:5]) + (" …" if len(unmatched) > 5 else "")
            print(f"  WARN {repo}: {len(unmatched)} 个 .tzst 资产命名未识别，已跳过: {shown}")

    print(f"  Downloaded: {downloaded}, Uploaded: {uploaded}")
    if failures:
        raise RuntimeError(
            f"自有组件同步失败 {len(failures)} 项: {'; '.join(failures[:3])}")
    return uploaded


def nightly_sort_key(asset):
    """时间相同的批量上传用版本段和文件名兜底，避免保留/删除集合不稳定。"""
    return (upload_time_of(asset), parse_version_tuple(asset.get('name', '')),
            asset.get('name', ''))


def select_nightly_assets(assets, keep=NIGHTLY_KEEP):
    ordered = sorted(assets, key=nightly_sort_key, reverse=True)
    return ordered[:keep], ordered[keep:]


def prune_nightly():
    """每夜版每天一个新包，旧的不删会一直堆在列表里，只保留最近几个"""
    print("=== Pruning nightly ===")
    deleted = 0
    failures = []
    for target in nightly_targets(load_config()):
        try:
            data = api_get(f"https://api.github.com/repos/{OUR_REPO}/releases/tags/{target}")
        except Exception as e:
            print(f"  {target}: Error - {e}")
            failures.append(f"{target}: {e}")
            continue

        keep, remove = select_nightly_assets(data.get('assets', []))
        print(f"  {target}: keep={[a['name'] for a in keep]}")
        for asset in remove:
            try:
                api_delete(f"https://api.github.com/repos/{OUR_REPO}/releases/assets/{asset['id']}")
            except Exception as e:
                print(f"  ! {asset['name']} delete failed: {e}")
                failures.append(f"{target}/{asset['name']}: {e}")
            else:
                print(f"  - {asset['name']}")
                deleted += 1

    print(f"  Deleted: {deleted}")
    if failures:
        raise RuntimeError(f"nightly 清理失败 {len(failures)} 项: {'; '.join(failures[:3])}")
    return deleted


# ==== catalog.json（schema v2）====
# 旧三件套 index.txt / sha256.txt / meta.json 内容与格式一律不动，旧安装器照常读。
# catalog.json 是纯新增的第四个文件，给新消费方提供结构化清单；删掉它也不影响旧链路。
# 字段口径见 docs/SCHEMA.md。分类默认信息从 categories.json 读取，
# 人工补充信息放仓库根 catalog_overrides.json，缺失时静默用默认值。

def extract_version_name(filename):
    """从文件名里抠版本号，抠不到就留空字符串，不猜。"""
    m = re.search(r'\d+(?:\.\d+)+', filename)
    return m.group(0) if m else ""

def upload_time_of(asset):
    """资产上传时间（created_at）的 epoch 秒，解析失败返回 0。"""
    created = asset.get('created_at', '') or ''
    try:
        return int(datetime.datetime.fromisoformat(
            created.replace('Z', '+00:00')).timestamp())
    except Exception:
        return 0

def build_catalog(release, files, digest_of, assets):
    """生成 catalog.json（schema v2）的条目列表。

    id 由文件名去掉扩展名得来，文件不改名 id 就不变；
    version 是从文件名解析出的版本段数组，排序和新旧比较都用它；
    versionName 是给人看的版本串，兜底为空。
    md5 只认 catalog_overrides.json 里大写填好的值：GitHub asset digest 只有
    sha256，拿 md5 必须下载整包，不在这里偷偷下载。sha256 才是下载校验的权威值。
    """
    config = load_config()
    overrides = load_curated()
    per_file = overrides.get(release, {})
    info_of = {a['name']: a for a in assets}
    entries = []
    for fname in files:
        a = info_of.get(fname, {})
        created = a.get('created_at', '') or ''
        upload_time = upload_time_of(a)
        stem = fname.rsplit('.', 1)[0]
        merged = catalog_defaults(config, release)
        merged.update(per_file.get(fname, {}))
        entries.append({
            "id": merged.get("id", stem.lower()),
            "file": fname,
            "name": merged.get("name", stem),
            "description": merged.get("description", ""),
            "author": merged.get("author", ""),
            "license": merged.get("license", ""),
            "gpuTargets": merged.get("gpuTargets", ["all"]),
            # version 是版本段数组（排序主键），不是时间戳：稳定分类的 created_at
            # 在历史重建时被污染成同一天，按它排等于随机。版本段按数组比，
            # 同长度的按段比、不同长度的短的更小（0.4.5 < 0.4.5.0807）。
            "version": merged.get("version", parse_version_tuple(fname)),
            "versionName": merged.get("versionName", extract_version_name(fname)),
            # uploadTime 是资产上传时间（epoch 秒），只做展示/同版本时的次要排序，
            # 不能当版本依据。语义上叫 uploadTime 而不是 buildTime，因为它是上传时间。
            "uploadTime": upload_time,
            "size": a.get('size', 0),
            "created": created,
            "sha256": digest_of.get(fname, ''),
            "md5": str(merged.get("md5", "")).upper(),
        })
    # 排序：版本段升序为主；同版本按上传时间；再按文件名，保证输出确定
    entries.sort(key=lambda e: (e["version"], e["uploadTime"], e["file"]))
    # 注意不写生成时间戳：update_index 每轮都会跑，输出必须确定，
    # 否则没变化也天天产生空提交，"幂等不产生提交"的约定就破了。
    return {"schema": 2, "category": release, "entries": entries}


NON_COMPONENT_RELEASE_PREFIXES = ("input-controls-",)


def list_component_releases():
    """从本仓 releases API 拿分类名（tag_name），不手写分类清单。

    input_controls 的独立发布不是组件分类；draft 不处理。
    """
    data = api_get_paginated(f"https://api.github.com/repos/{OUR_REPO}/releases")
    return sorted(r['tag_name'] for r in data
                  if not r.get('draft')
                  and not r['tag_name'].startswith(NON_COMPONENT_RELEASE_PREFIXES))


def update_index():
    """更新所有 index.txt"""
    print("=== Updating index.txt ===")
    
    # 分类清单来自 categories.json；releases API 用于发现实际存在的标签并核对漂移。
    config = load_config()
    known = set(category_names(config))
    releases = list_component_releases()
    unknown = sorted(set(releases) - known)
    if unknown:
        raise RuntimeError(f"远端存在未配置的分类 Release: {unknown[:5]}，请先补 categories.json")
    failed = []
    
    for release in releases:
        try:
            data = api_get(f"https://api.github.com/repos/{OUR_REPO}/releases/tags/{release}")
            assets = data.get('assets', [])
            # 空清单保护：API 正常返回但 assets 为空（release 被删、返回残缺、权限退化）时，
            # 原来会把该分类的 index/sha256/meta 全写成空并提交，一次运行清空整个分类。
            # 这里直接跳过，保留上次的文件不动；真要清空分类请手动操作。
            if not assets:
                local_index = os.path.join(release, "index.txt")
                if os.path.isfile(local_index):
                    raise RuntimeError(
                        f"{release}: 远端资产列表为空但本地已有索引，拒绝覆盖；"
                        "如确认清空分类请手动处理")
                print(f"  ! {release}: 资产列表为空且本地暂无索引，跳过本分类")
                continue
            bad_names = [a.get('name', '') for a in assets
                         if not safe_asset_name(a.get('name', ''))]
            if bad_names:
                raise RuntimeError(f"资产名不安全: {bad_names[:3]!r}")
            digest_of = {}
            for a in assets:
                d = a.get('digest') or ''
                if d.startswith('sha256:'):
                    digest_of[a['name']] = d[7:]
            # 排序与 catalog.json 用同一个三元组：版本段 → uploadTime → 文件名。
            # 只按 (版本段, 文件名) 排的话，同版本多包时会和 catalog 给出不同的“最后一个”
            # （nightly 同版本多个 commit 包实测分叉），两份“最新”口径必须一致。
            upload_of = {a['name']: upload_time_of(a) for a in assets}
            files = sorted((a['name'] for a in assets),
                           key=lambda n: (parse_version_tuple(n), upload_of.get(n, 0), n))

            # 自编译产物统一带 -dev 后缀，只用于本机测试，不进公开列表。
            # build.yml 那边也会过滤一次，但每次每夜同步重写 index 会把它覆盖回来。
            files = [f for f in files if not is_dev_asset(f)]

            if not files:
                local_index = os.path.join(release, "index.txt")
                if os.path.isfile(local_index) and os.path.getsize(local_index) > 0:
                    raise RuntimeError(
                        f"{release}: 过滤后资产列表为空但本地已有索引，拒绝覆盖；"
                        "如确认清空分类请手动处理")
                print(f"  ! {release}: 过滤后无可用资产，跳过本分类")
                continue

            old_count = 0
            try:
                with open(f"{release}/index.txt", encoding="utf-8") as f:
                    old_count = sum(1 for line in f if line.strip())
            except Exception:
                pass
            if old_count >= 4 and len(files) * 2 < old_count:
                raise RuntimeError(
                    f"{release}: 条目从 {old_count} 骤降到 {len(files)}，疑似异常，"
                    "拒绝提交；如确认是批量清理请手动更新索引")

            # 写入临时目录后再落盘，避免固定 /tmp 文件名在并发或失败时互相覆盖。
            with tempfile.TemporaryDirectory(prefix=f"index-{release}-") as tmpdir:
                index_path = os.path.join(tmpdir, "index.txt")
                with open(index_path, 'w') as f:
                    f.write('\n'.join(files) + '\n')

                # 校验清单：<sha256>  <文件名>。安装器下载完据此比对，避免半截包被当成完整包。
                sha_path = os.path.join(tmpdir, "sha256.txt")
                missing = [n for n in files if n not in digest_of]
                if missing:
                    head = ", ".join(missing[:5]) + (" …" if len(missing) > 5 else "")
                    print(f"  ! {release}: {len(missing)} 个资产缺 digest: {head}")
                    if REHASH_MISSING:
                        info = {a['name']: a for a in assets}
                        for n in missing:
                            print(f"    rehash {n} …", flush=True)
                            digest_of[n] = sha256_of_asset(info[n])
                        print(f"  {release}: 已下载重算 {len(missing)} 个")
                    else:
                        print(f"  {release}: sha256.txt 将比 index.txt 少 {len(missing)} 条（加 --rehash-missing 可补算）")
                with open(sha_path, 'w') as f:
                    for n in files:
                        if n in digest_of:
                            f.write(f"{digest_of[n]}  {n}\n")

                # 元数据：安装器用它显示"什么时候出的、多大"，不用为了这两个数去下载整包
                meta = {}
                for a in assets:
                    if a['name'] not in files:
                        continue
                    meta[a['name']] = {
                        "size": a.get('size', 0),
                        "created": a.get('created_at', ''),
                        "sha256": digest_of.get(a['name'], ''),
                    }
                meta_path = os.path.join(tmpdir, "meta.json")
                with open(meta_path, 'w') as f:
                    json.dump(meta, f, ensure_ascii=False, separators=(',', ':'))

                # catalog.json：新格式清单（稳定 id + 版本段 + 校验 + gpuTargets）。
                # 旧安装器只读 index/sha256/meta 三件套，不认这个文件，所以是纯新增，
                # 删了它也只影响新格式消费方。字段说明见 docs/SCHEMA.md。
                catalog = build_catalog(release, files, digest_of, assets)
                catalog_path = os.path.join(tmpdir, "catalog.json")
                with open(catalog_path, 'w') as f:
                    json.dump(catalog, f, ensure_ascii=False, separators=(',', ':'))

                # 先落盘再 add，否则 add 进去的还是上一版内容
                os.makedirs(release, exist_ok=True)
                for src, dst_name in [
                    (index_path, "index.txt"), (sha_path, "sha256.txt"),
                    (meta_path, "meta.json"), (catalog_path, "catalog.json"),
                ]:
                    shutil.copyfile(src, os.path.join(release, dst_name))
            subprocess.run([
                "git", "add", f"{release}/index.txt", f"{release}/sha256.txt",
                f"{release}/meta.json", f"{release}/catalog.json"
            ], check=True)

            print(f"  {release}: {len(files)} files")
        except Exception as e:
            print(f"  {release}: Error - {e}")
            failed.append(f"{release}: {e}")

    if failed:
        raise RuntimeError(f"索引更新失败 {len(failed)} 个分类: {'; '.join(failed[:3])}")

def parse_cli_args(argv):
    unknown_flags = sorted({a for a in argv
                            if a.startswith("--") and a not in VALID_FLAGS})
    if unknown_flags:
        raise SystemExit(f"未知选项: {', '.join(unknown_flags)}")
    modes = [a for a in argv if not a.startswith("--")]
    if len(modes) > 1:
        raise SystemExit(f"只能指定一个模式: {' '.join(modes)}")
    mode = modes[0] if modes else "all"
    if mode not in VALID_MODES:
        raise SystemExit(f"未知模式: {mode}（可用: {', '.join(sorted(VALID_MODES))}）")
    return mode


def main():
    mode = parse_cli_args(sys.argv[1:])
    
    total = 0
    errors = []
    
    if mode in ["all", "own"]:
        try:
            total += sync_own()
        except Exception as e:
            print(f"  ! own sync failed: {e}")
            errors.append("own")

    if mode in ["all", "wcphub"]:
        try:
            total += sync_wcphub()
        except Exception as e:
            print(f"  ! WCPHub sync failed: {e}")
            errors.append("wcphub")
    
    if mode in ["all", "winnative"]:
        try:
            total += sync_winnative()
        except Exception as e:
            print(f"  ! WinNative sync failed: {e}")
            errors.append("winnative")
        else:
            # 上传失败就不清理旧包，否则可能旧包删了、新包又没传上去
            try:
                total += prune_nightly()
            except Exception as e:
                print(f"  ! prune_nightly failed: {e}")
                errors.append("prune_nightly")
    
    # 索引每次都刷新：prune 删掉旧包时 total 是 0，如果只在有新增时才更新，
    # 列表里会一直留着已经被删掉的条目。update_index 是幂等的，没变化不会产生提交。
    # 同步/清理出错也照样刷索引（已上传的包要进列表），最后非零退出让任务变红。
    try:
        update_index()
    except Exception as e:
        print(f"  ! update_index failed: {e}")
        errors.append("update_index")
    
    if total > 0:
        print(f"\n=== Total new files: {total} ===")
    else:
        print("\n=== No new files ===")
    
    if errors:
        print(f"\n=== Failed: {', '.join(errors)} ===")
        sys.exit(1)

if __name__ == '__main__':
    main()
