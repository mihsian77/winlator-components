#!/usr/bin/env python3
"""sync_components.py 关键纯逻辑回归测试，不访问网络。"""
import os
import tempfile
import types
import unittest
from unittest import mock

import sync_components as sc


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
    def _run(self, returncode, stdout, stderr=""):
        res = types.SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)
        with mock.patch.object(sc.subprocess, "run", return_value=res) as m:
            try:
                r = sc.upload_asset_curl("https://uploads.example/x", "/tmp/a.tzst")
                return ("ok", r, m.call_args[0][0])
            except Exception as e:
                return ("raise", str(e), m.call_args[0][0])

    def test_success(self):
        st, r, cmd = self._run(0, '{"id": 123}')
        self.assertEqual(st, "ok")
        self.assertEqual(r["id"], 123)
        self.assertIn("--fail-with-body", cmd)
        self.assertIn("-sS", cmd)

    def test_http_error(self):
        st, msg, _ = self._run(22, '{"message":"Validation Failed"}')
        self.assertEqual(st, "raise")
        self.assertIn("curl exit 22", msg)

    def test_non_json(self):
        st, msg, _ = self._run(0, "<html>oops</html>")
        self.assertEqual(st, "raise")
        self.assertIn("non-JSON", msg)

    def test_missing_id(self):
        st, msg, _ = self._run(0, '{"message":"Not Found"}')
        self.assertEqual(st, "raise")
        self.assertIn("rejected", msg)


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


if __name__ == "__main__":
    unittest.main()