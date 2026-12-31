#!/usr/bin/env python3
"""sync_components.py 关键纯逻辑回归测试，不访问网络。"""
import contextlib
import hashlib
import io
import json
import lzma
import os
import shutil
import sys
import tarfile
import tempfile
import types
import unittest
from unittest import mock

import zstandard

import sync_components as sc
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import patch_appid
import gen_moonlator_catalog
import check_input_controls


class VersionTest(unittest.TestCase):
    def test_parse_version_tuple(self):
        self.assertEqual(sc.parse_version_tuple("turnip-26.1.0.15.tzst"),
                         [26, 1, 0, 15])
        self.assertGreater(
            sc.parse_version_tuple("turnip-26.1.0.15.tzst"),
            sc.parse_version_tuple("turnip-26.1.0.4.tzst"))
        self.assertLess(
            sc.parse_version_tuple("box64-0.7.tzst"),
            sc.parse_version_tuple("box64-0.40.1.tzst"))
        self.assertEqual(sc.parse_version_tuple("VKD3D-RE-FIX.tzst"), [])

    def test_upload_time_of(self):
        a = {"created_at": "2026-12-21T00:00:00Z"}
        self.assertEqual(sc.upload_time_of(a), 1797811200)
        self.assertEqual(sc.upload_time_of({"created_at": "bad"}), 0)
        self.assertEqual(sc.upload_time_of({}), 0)


class UploadTest(unittest.TestCase):
    class FakeResp:
        def __init__(self, status, body):
            self.status = status
            self._body = body

        def read(self):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _run(self, status, stdout, with_token=False):
        seen = {}
        def fake_urlopen(req, timeout=0):
            seen["req"] = req
            return self.FakeResp(status, stdout)
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"hello")
            path = f.name
        try:
            with mock.patch.object(sc, "TOKEN", "secret" if with_token else ""), \
                 mock.patch.object(sc.urllib.request, "urlopen", side_effect=fake_urlopen):
                try:
                    r = sc.upload_asset("https://uploads.example/x", path)
                    return ("ok", r, seen.get("req"), os.path.getsize(path))
                except Exception as e:
                    return ("raise", str(e), seen.get("req"), os.path.getsize(path))
        finally:
            os.remove(path)

    def test_success_uses_header_not_command_line(self):
        st, r, req, size = self._run(201, '{"id": 123}', with_token=True)
        self.assertEqual(st, "ok")
        self.assertEqual(r["id"], 123)
        self.assertEqual(req.get_header("Authorization"), "token secret")
        self.assertEqual(req.get_header("Content-length"), "5")

    def test_http_error(self):
        err = sc.urllib.error.HTTPError(
            "https://uploads.example/x", 422, "Unprocessable", {}, io.BytesIO(b'{"message":"Validation Failed"}'))
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"hello")
            path = f.name
        try:
            with mock.patch.object(sc.urllib.request, "urlopen", side_effect=err):
                with self.assertRaises(RuntimeError) as ctx:
                    sc.upload_asset("https://uploads.example/x", path)
            self.assertIn("HTTP 422", str(ctx.exception))
        finally:
            os.remove(path)

    def test_non_json(self):
        st, msg, _, _ = self._run(201, b"<html>oops</html>")
        self.assertEqual(st, "raise")
        self.assertIn("non-JSON", msg)

    def test_missing_id(self):
        st, msg, _, _ = self._run(201, b'{"message":"Not Found"}')
        self.assertEqual(st, "raise")
        self.assertIn("rejected", msg)


class UpdateIndexGuardTest(unittest.TestCase):
    def _run(self, assets, existing_lines):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "dxvk"))
            if existing_lines is not None:
                with open(os.path.join(d, "dxvk", "index.txt"), "w") as f:
                    f.write("\n".join(existing_lines) + "\n")
            old = os.getcwd()
            os.chdir(d)
            try:
                with mock.patch.object(sc, "list_component_releases", return_value=["dxvk"]), \
                     mock.patch.object(sc, "api_get", return_value={"assets": assets}):
                    sc.update_index()
            finally:
                os.chdir(old)

    def test_empty_remote_assets_refuses_to_overwrite(self):
        with self.assertRaises(RuntimeError) as ctx:
            self._run([], ["dxvk-3.2.1.tzst"])
        self.assertIn("资产列表为空但本地已有索引", str(ctx.exception))

    def test_all_dev_assets_refuses_to_overwrite(self):
        assets = [{"name": "dxvk-3.2.1-dev.tzst", "size": 1,
                   "created_at": "2026-12-20T00:00:00Z", "digest": "sha256:" + "a" * 64}]
        with self.assertRaises(RuntimeError) as ctx:
            self._run(assets, ["dxvk-3.2.1.tzst"])
        self.assertIn("过滤后资产列表为空", str(ctx.exception))

    def test_sudden_drop_refuses_to_commit(self):
        assets = [{"name": f"dxvk-1.0.{i}.tzst", "size": 1,
                   "created_at": "2026-12-20T00:00:00Z", "digest": "sha256:" + "a" * 64}
                  for i in range(6)]
        with self.assertRaises(RuntimeError) as ctx:
            self._run(assets, [f"old-{i}.tzst" for i in range(20)])
        self.assertIn("骤降", str(ctx.exception))


class PruneNightlyTest(unittest.TestCase):
    ASSETS = [
        {"name": "box64-0.4.4-a.tzst", "id": 1,
         "created_at": "2026-12-29T00:00:00Z"},
        {"name": "box64-0.4.5-a.tzst", "id": 2,
         "created_at": "2026-12-30T00:00:00Z"},
        {"name": "box64-0.4.5-b.tzst", "id": 3,
         "created_at": "2026-12-30T00:00:00Z"},
        {"name": "box64-0.4.5-c.tzst", "id": 4,
         "created_at": "2026-12-31T00:00:00Z"},
    ]

    def test_prune_deletes_only_oldest(self):
        calls = []
        with mock.patch.object(sc, "nightly_targets", return_value=["box64-nightly"]), \
             mock.patch.object(sc, "load_config", return_value={}), \
             mock.patch.object(sc, "api_get", return_value={"assets": list(self.ASSETS)}), \
             mock.patch.object(sc, "api_delete", side_effect=lambda u: calls.append(u)):
            deleted = sc.prune_nightly()
        self.assertEqual(deleted, 1)
        self.assertEqual(calls, [f"https://api.github.com/repos/{sc.OUR_REPO}/releases/assets/1"])

    def test_prune_raises_after_delete_failure(self):
        with mock.patch.object(sc, "nightly_targets", return_value=["box64-nightly"]), \
             mock.patch.object(sc, "load_config", return_value={}), \
             mock.patch.object(sc, "api_get", return_value={"assets": list(self.ASSETS)}), \
             mock.patch.object(sc, "api_delete", side_effect=RuntimeError("HTTP 500")):
            with self.assertRaises(RuntimeError) as ctx:
                sc.prune_nightly()
        self.assertIn("nightly 清理失败", str(ctx.exception))


class CatalogTest(unittest.TestCase):
    def test_order_matches_index_contract(self):
        assets = [
            {"name": "dxvk-3.2.1-zzz.tzst", "size": 10,
             "created_at": "2026-12-19T00:00:00Z",
             "digest": "sha256:" + "b" * 64},
            {"name": "dxvk-3.2.1-aaa.tzst", "size": 11,
             "created_at": "2026-12-21T00:00:00Z",
             "digest": "sha256:" + "a" * 64},
            {"name": "dxvk-2.0.0.tzst", "size": 12,
             "created_at": "2026-12-22T00:00:00Z",
             "digest": "sha256:" + "c" * 64},
        ]
        files = [a["name"] for a in assets]
        digest = {a["name"]: a["digest"].split(":", 1)[1] for a in assets}
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            try:
                c1 = sc.build_catalog("dxvk", files, digest, assets)
                c2 = sc.build_catalog("dxvk", files, digest, assets)
            finally:
                os.chdir(old)
        self.assertEqual(c1, c2)  # 幂等，不能带生成时间戳
        self.assertEqual([e["file"] for e in c1["entries"]], [
            "dxvk-2.0.0.tzst", "dxvk-3.2.1-zzz.tzst", "dxvk-3.2.1-aaa.tzst"])
        self.assertEqual(c1["entries"][0]["version"], [2, 0, 0])
        self.assertEqual(c1["schema"], 2)
        self.assertEqual(c1["category"], "dxvk")


def _fill_tar(tar, files):
    for name, data in files.items():
        if data is None:
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            tar.addfile(info)
        elif isinstance(data, tuple) and data[0] == "symlink":
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = data[1]
            tar.addfile(info)
        else:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def _make_zstd_tar(files):
    """把 {name: bytes / None 目录 / ("symlink", target)} 打成 zstd 压缩 tar。"""
    buf = io.BytesIO()
    cctx = zstandard.ZstdCompressor()
    with cctx.stream_writer(buf, closefd=False) as zw:
        with tarfile.open(fileobj=zw, mode="w") as tar:
            _fill_tar(tar, files)
    return buf.getvalue()


def _make_xz_tar(files):
    buf = io.BytesIO()
    with lzma.open(buf, "wb") as xz:
        with tarfile.open(fileobj=xz, mode="w") as tar:
            _fill_tar(tar, files)
    return buf.getvalue()


class AppIdPatchTest(unittest.TestCase):
    def test_patch_tree_regular_file_and_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "box64")
            with open(path, "wb") as f:
                f.write(b"ELF\0/data/data/com.winlator/files/rootfs/lib/ld.so\0")
            os.symlink("/data/data/com.winlator/files/rootfs/lib", os.path.join(d, "lib"))
            replaced, touched = sc.patch_app_id_tree(d)
            self.assertEqual(replaced, 2)
            self.assertEqual(touched, 2)
            with open(path, "rb") as f:
                data = f.read()
            self.assertIn(b"com.moon.win", data)
            self.assertNotIn(b"com.winlator", data)
            self.assertEqual(os.readlink(os.path.join(d, "lib")),
                             "/data/data/com.moon.win/files/rootfs/lib")

    def test_convert_drops_profile_and_patches_utf16(self):
        payload = (b"/data/data/com.winlator/files/rootfs/lib/ld.so"
                   + "com.winlator".encode("utf-16-le"))
        wcp = _make_zstd_tar({
            "profile.json": b'{"type":"Box64"}',
            "usr/local/bin/box64": payload,
        })
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "box64.wcp")
            dst = os.path.join(d, "box64.tzst")
            with open(src, "wb") as f:
                f.write(wcp)
            sc.convert_zstd_wcp_to_tzst(src, dst)
            with open(dst, "rb") as f, zstandard.ZstdDecompressor().stream_reader(f) as zr:
                with tarfile.open(fileobj=zr, mode="r|") as tar:
                    names = []
                    data = b""
                    for m in tar:
                        names.append(m.name)
                        if m.name == "usr/local/bin/box64":
                            data = tar.extractfile(m).read()
            self.assertNotIn("profile.json", names)
            self.assertIn(b"com.moon.win", data)
            self.assertNotIn(b"com.winlator", data)
            self.assertNotIn("com.winlator".encode("utf-16-le"), data)

    def test_convert_zstd_allows_app_data_absolute_symlink(self):
        wcp = _make_zstd_tar({
            "profile.json": b"{}",
            "lib/libfoo.so": ("symlink", "/data/data/com.winlator/files/rootfs/lib/libfoo.so"),
        })
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "x.wcp")
            dst = os.path.join(d, "x.tzst")
            with open(src, "wb") as f:
                f.write(wcp)
            sc.convert_zstd_wcp_to_tzst(src, dst)
            with open(dst, "rb") as f, zstandard.ZstdDecompressor().stream_reader(f) as zr:
                with tarfile.open(fileobj=zr, mode="r|") as tar:
                    members = {m.name: m for m in tar}
            self.assertNotIn("profile.json", members)
            self.assertEqual(members["lib/libfoo.so"].type, tarfile.SYMTYPE)
            self.assertEqual(members["lib/libfoo.so"].linkname,
                             "/data/data/com.moon.win/files/rootfs/lib/libfoo.so")

    def test_convert_xz_allows_app_data_absolute_symlink(self):
        wcp = _make_xz_tar({
            "lib/libbar.so": ("symlink", "/data/data/com.moon.win/files/rootfs/lib/libbar.so"),
        })
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "x.wcp")
            dst = os.path.join(d, "x.tzst")
            with open(src, "wb") as f:
                f.write(wcp)
            sc.convert_xz_wcp_to_tzst(src, dst)
            with open(dst, "rb") as f, zstandard.ZstdDecompressor().stream_reader(f) as zr:
                with tarfile.open(fileobj=zr, mode="r|") as tar:
                    members = {m.name: m for m in tar}
            self.assertEqual(members["lib/libbar.so"].linkname,
                             "/data/data/com.moon.win/files/rootfs/lib/libbar.so")

    def test_convert_rejects_other_absolute_symlink(self):
        wcp = _make_zstd_tar({"evil": ("symlink", "/etc/passwd")})
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "x.wcp")
            dst = os.path.join(d, "x.tzst")
            with open(src, "wb") as f:
                f.write(wcp)
            with self.assertRaises(tarfile.AbsoluteLinkError):
                sc.convert_zstd_wcp_to_tzst(src, dst)

    def test_patch_tzst_file_reports_and_rewrites(self):
        payload = b"prefix/data/data/com.winlator/files/rootfs/lib"
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "turnip.tzst")
            with open(path, "wb") as f:
                f.write(_make_zstd_tar({
                    "usr/share/vulkan/icd.d/freedreno_icd.aarch64.json": payload,
                }))
            baseline, replaced, residual = patch_appid.patch_file(path, check_only=True)
            self.assertEqual((baseline, replaced, residual), (1, 0, 0))
            baseline, replaced, residual = patch_appid.patch_file(path)
            self.assertEqual((baseline, replaced, residual), (1, 1, 0))
            self.assertEqual(patch_appid.patch_file(path, check_only=True), (0, 0, 0))
            with open(path, "rb") as f, zstandard.ZstdDecompressor().stream_reader(f) as zr:
                with tarfile.open(fileobj=zr, mode="r|") as tar:
                    data = b""
                    for m in tar:
                        if m.name == "usr/share/vulkan/icd.d/freedreno_icd.aarch64.json":
                            data = tar.extractfile(m).read()
            self.assertIn(b"com.moon.win", data)


class OwnSyncTest(unittest.TestCase):
    def test_canonical_own_asset(self):
        self.assertEqual(sc.canonical_own_asset("box64-0.4.5-3-wl1.tzst"),
                         ("box64", "box64-0.4.5-3-wl1.tzst"))
        self.assertEqual(sc.canonical_own_asset("wowbox64-v0.4.5-3-wl1.tzst"),
                         ("wowbox64", "wowbox64-0.4.5-3-wl1.tzst"))
        # 文档规范顺序：fex-<version>-<variant>[-<build>]
        self.assertEqual(sc.canonical_own_asset("fex-2612-arm64ec-wl2.tzst"),
                         ("fex", "fex-2612-arm64ec-wl2.tzst"))
        self.assertEqual(sc.canonical_own_asset("fex-2612-wow64-wl2.tzst"),
                         ("fex", "fex-2612-wow64-wl2.tzst"))
        # 旧顺序继续兼容
        self.assertEqual(sc.canonical_own_asset("fex-arm64ec-2612-wl2.tzst"),
                         ("fex", "fex-2612-arm64ec-wl2.tzst"))
        self.assertEqual(sc.canonical_own_asset("fex-wow64-2612-wl1.tzst"),
                         ("fex", "fex-2612-wow64-wl1.tzst"))
        self.assertIsNone(sc.canonical_own_asset("dxvk-3.2.1.tzst"))
        self.assertIsNone(sc.canonical_own_asset("fex-26..-arm64ec.tzst"))
        self.assertIsNone(sc.canonical_own_asset("fex-arm64ec-26.1.2..-wl2.tzst"))

    def test_sync_own_uploads_canonical_names_and_skips_existing(self):
        digest = "sha256:" + "a" * 64
        releases = {
            "mihsian77/box64": [{"assets": [
                {"name": "box64-0.4.5-3-wl1.tzst", "browser_download_url": "u-box64", "digest": digest},
                {"name": "wowbox64-v0.4.5-3-wl1.tzst", "browser_download_url": "u-wow", "digest": digest},
            ]}],
            "mihsian77/FEX": [{"assets": [
                {"name": "fex-2612-arm64ec-wl2.tzst", "browser_download_url": "u-fex-arm", "digest": digest},
                {"name": "fex-2612-wow64-wl2.tzst", "browser_download_url": "u-fex-wow", "digest": digest},
            ]}],
        }
        known = {"box64": {"box64-0.4.5-3-wl1.tzst"}}

        def fake_api_get(url):
            for repo, items in releases.items():
                if url == f"https://api.github.com/repos/{repo}/releases?per_page=100&page=1":
                    return items
            raise AssertionError(url)

        def fake_release(tag):
            return 7, known.setdefault(tag, set())

        uploads = []
        def fake_download(url, dest, **kwargs):
            with open(dest, "w") as f:
                f.write(url)

        def fake_upload(upload_url, path):
            with open(path) as f:
                uploads.append((upload_url.split("/releases/")[1], f.read()))
            return {"id": 1}

        with mock.patch.object(sc, "api_get", side_effect=fake_api_get),              mock.patch.object(sc, "get_or_create_release", side_effect=fake_release),              mock.patch.object(sc, "download_file", side_effect=fake_download),              mock.patch.object(sc, "upload_asset", side_effect=fake_upload):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(sc.sync_own(), 3)
        self.assertIn("Downloaded: 3, Uploaded: 3", out.getvalue())
        names = sorted(u.split("?name=")[1] for u, _ in uploads)
        self.assertEqual(names, [
            "fex-2612-arm64ec-wl2.tzst",
            "fex-2612-wow64-wl2.tzst",
            "wowbox64-0.4.5-3-wl1.tzst",
        ])


class SyncWorkflowTest(unittest.TestCase):
    def test_sync_workflows_refresh_moonlator_catalog(self):
        root = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows")
        for name in ("sync-wcphub.yml", "sync-winnative.yml", "sync-own.yml"):
            with open(os.path.join(root, name), encoding="utf-8") as f:
                text = f.read()
            self.assertIn("tools/gen_moonlator_catalog.py", text, name)
            self.assertIn("moonlator/contents.json", text, name)
            self.assertIn("concurrency:", text, name)
            self.assertIn("timeout-minutes:", text, name)
            self.assertIn("continue-on-error: true", text, name)
            self.assertIn("issues: write", text, name)
            self.assertIn("tools/report_sync_failure.py", text, name)

    def test_check_workflow_runs_online_schedule(self):
        path = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "check-repo.yml")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("schedule:", text)
        self.assertIn("cron: '0 6 * * *'", text)
        self.assertIn("check_repo.py --online", text)


class MoonlatorCatalogTest(unittest.TestCase):
    def test_entries_cover_only_windows_side_components(self):
        root = os.path.join(os.path.dirname(__file__), "..")
        entries = gen_moonlator_catalog.build_entries(root)
        self.assertTrue(entries)
        types = {e["type"] for e in entries}
        self.assertEqual(types, {"DXVK", "VKD3D", "D7VK"})
        keys = [(e["type"], e["verName"].lower()) for e in entries]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(all(e["sha256"] and len(e["sha256"]) == 64 for e in entries))
        self.assertTrue(all("-dev" not in e["verName"] for e in entries))

    def test_contents_matches_local_catalogs(self):
        root = os.path.join(os.path.dirname(__file__), "..")
        path = os.path.join(root, "moonlator", "contents.json")
        if not os.path.isfile(path):
            self.skipTest("moonlator/contents.json 尚未生成")
        with open(path, encoding="utf-8") as f:
            current = json.load(f)
        self.assertEqual(current, gen_moonlator_catalog.build_entries(root))


class InputControlsPackTest(unittest.TestCase):
    def test_pack_manifest_passes_and_names_unique(self):
        root = os.path.join(os.path.dirname(__file__), "..")
        errors, warnings = check_input_controls.check_manifest(root)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        with open(os.path.join(root, "input_controls", "manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
        self.assertEqual(manifest["schemaVersion"], 2)
        items = manifest["items"]
        self.assertEqual(len(items), 55)
        names = [it["name"] for it in items]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual({it["category"] for it in items}, {"universal", "scenario", "game"})
        files = [it["exportFile"] for it in items]
        self.assertEqual(len(files), len(set(files)))
        self.assertTrue(all(fn.endswith(".icp") for fn in files))
        self.assertTrue(all(it["elements"] > 0 for it in items))

    def test_manifest_duplicate_name_and_missing_index_rejected(self):
        src = os.path.join(os.path.dirname(__file__), "..", "input_controls")
        with tempfile.TemporaryDirectory() as d:
            dst = os.path.join(d, "input_controls")
            shutil.copytree(src, dst)
            mpath = os.path.join(dst, "manifest.json")
            with open(mpath, encoding="utf-8") as f:
                manifest = json.load(f)
            manifest["items"][0]["name"] = manifest["items"][1]["name"]
            with open(mpath, "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False)
            errors, _ = check_input_controls.check_manifest(d)
            self.assertTrue(any("重复" in e for e in errors))
            manifest["items"][0]["name"] = "[通用] 不存在于索引的配置"
            manifest["items"][0]["exportFile"] = "UNLISTED.icp"
            with open(mpath, "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False)
            errors, _ = check_input_controls.check_manifest(d)
            self.assertTrue(any("未列入 index.txt" in e for e in errors))


class HardeningTest(unittest.TestCase):
    def test_safe_asset_name(self):
        self.assertTrue(sc.safe_asset_name("dxvk-3.2.1.tzst"))
        self.assertFalse(sc.safe_asset_name("../evil.tzst"))
        self.assertFalse(sc.safe_asset_name("C:/evil.tzst"))
        self.assertFalse(sc.safe_asset_name("bad name.tzst"))
        self.assertFalse(sc.safe_asset_name(".hidden.tzst"))

    def test_download_file_verifies_digest(self):
        class FakeResp:
            def __init__(self, data, length=None):
                self.data = data
                self.headers = {} if length is None else {"Content-Length": str(length)}
            def read(self, n=-1):
                chunk, self.data = self.data[:n], self.data[n:]
                return chunk
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        data = b"hello"
        good = hashlib.sha256(data).hexdigest()
        with tempfile.TemporaryDirectory() as d:
            dest = os.path.join(d, "x.bin")
            with mock.patch.object(sc.urllib.request, "urlopen", return_value=FakeResp(data)):
                sc.download_file("https://example.test/x", dest, expect_sha256=good)
            with open(dest, "rb") as f:
                self.assertEqual(f.read(), data)
            with mock.patch.object(sc.urllib.request, "urlopen", return_value=FakeResp(data)):
                with self.assertRaises(sc.AssetDigestError):
                    sc.download_file("https://example.test/x", dest, expect_sha256="0" * 64)
            self.assertFalse(os.path.exists(dest))


    def test_download_file_rejects_content_length_mismatch(self):
        class FakeResp:
            headers = {"Content-Length": "10"}
            def __init__(self):
                self.data = b"hello"
            def read(self, n=-1):
                chunk, self.data = self.data[:n], self.data[n:]
                return chunk
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        with tempfile.TemporaryDirectory() as d:
            dest = os.path.join(d, "x.bin")
            with mock.patch.object(sc.urllib.request, "urlopen", return_value=FakeResp()):
                with self.assertRaises(IOError):
                    sc.download_file("https://example.test/x", dest)
            self.assertFalse(os.path.exists(dest))

    def test_pack_tzst_preserves_symlink_and_empty_dir(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "src")
            os.makedirs(os.path.join(src, "empty"))
            with open(os.path.join(src, "file.txt"), "wb") as f:
                f.write(b"x")
            os.symlink("file.txt", os.path.join(src, "link"))
            out = os.path.join(d, "out.tzst")
            sc._pack_tzst_tree(src, out)
            with open(out, "rb") as f, zstandard.ZstdDecompressor().stream_reader(f) as zr:
                with tarfile.open(fileobj=zr, mode="r|") as tar:
                    members = {m.name: m for m in tar}
            self.assertIn("empty", members)
            self.assertEqual(members["empty"].type, tarfile.DIRTYPE)
            self.assertEqual(members["link"].type, tarfile.SYMTYPE)
            self.assertEqual(members["link"].linkname, "file.txt")

    def test_select_nightly_assets_is_deterministic_on_same_timestamp(self):
        ts = "2026-12-31T00:00:00Z"
        assets = [
            {"name": "box64-0.4.4-a.tzst", "created_at": ts},
            {"name": "box64-0.4.5-z.tzst", "created_at": ts},
            {"name": "box64-0.4.5-a.tzst", "created_at": ts},
            {"name": "box64-0.4.5-b.tzst", "created_at": ts},
        ]
        keep, remove = sc.select_nightly_assets(assets, keep=3)
        self.assertEqual([a["name"] for a in keep],
                         ["box64-0.4.5-z.tzst", "box64-0.4.5-b.tzst", "box64-0.4.5-a.tzst"])
        self.assertEqual([a["name"] for a in remove], ["box64-0.4.4-a.tzst"])

    def test_parse_cli_args_rejects_typos(self):
        self.assertEqual(sc.parse_cli_args([]), "all")
        self.assertEqual(sc.parse_cli_args(["index"]), "index")
        self.assertEqual(sc.parse_cli_args(["--rehash-missing"]), "all")
        with self.assertRaises(SystemExit):
            sc.parse_cli_args(["onw"])
        with self.assertRaises(SystemExit):
            sc.parse_cli_args(["--rehsh-missing"])
        with self.assertRaises(SystemExit):
            sc.parse_cli_args(["own", "winnative"])


if __name__ == "__main__":
    unittest.main()