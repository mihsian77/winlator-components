#!/usr/bin/env python3
"""check_repo --online 的纯逻辑测试，不访问网络。"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import check_repo


def make_repo(root, index, catalog_entries, moon_entries):
    os.makedirs(os.path.join(root, "dxvk"), exist_ok=True)
    os.makedirs(os.path.join(root, "moonlator"), exist_ok=True)
    with open(os.path.join(root, "dxvk", "index.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(index) + "\n")
    with open(os.path.join(root, "dxvk", "catalog.json"), "w", encoding="utf-8") as f:
        json.dump({"schema": 2, "category": "dxvk", "entries": catalog_entries}, f)
    with open(os.path.join(root, "moonlator", "contents.json"), "w", encoding="utf-8") as f:
        json.dump(moon_entries, f)


class OnlineCheckTest(unittest.TestCase):
    def test_aligned_releases_pass(self):
        sha = "a" * 64
        with tempfile.TemporaryDirectory() as d:
            make_repo(
                d, ["dxvk-3.2.1.tzst"],
                [{"file": "dxvk-3.2.1.tzst", "sha256": sha}],
                [{"remoteUrl": "https://github.com/mihsian77/winlator-components/releases/download/dxvk/dxvk-3.2.1.tzst"}])
            releases = [
                {"tag_name": "dxvk", "assets": [
                    {"name": "dxvk-3.2.1.tzst", "digest": "sha256:" + sha},
                    {"name": "dxvk-3.2.2-dev.tzst", "digest": "sha256:" + sha},
                ]},
                {"tag_name": "input-controls-v2", "assets": [{"name": "pack.zip"}]},
            ]
            errors = []
            check_repo.check_online(d, releases, errors, [])
            self.assertEqual(errors, [])

    def test_dangling_and_omitted_and_digest_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            make_repo(
                d, ["dxvk-missing.tzst"],
                [{"file": "dxvk-missing.tzst", "sha256": "b" * 64}],
                [{"remoteUrl": "https://github.com/mihsian77/winlator-components/releases/download/dxvk/dxvk-missing.tzst"}])
            releases = [{"tag_name": "dxvk", "assets": [
                {"name": "dxvk-real.tzst", "digest": "sha256:" + "c" * 64},
            ]}]
            errors = []
            check_repo.check_online(d, releases, errors, [])
            text = "\n".join(errors)
            self.assertIn("引用了远端不存在的资产", text)
            self.assertIn("漏掉远端资产", text)
            self.assertIn("moonlator 条目引用了远端不存在的资产", text)

    def test_remote_missing_local_category(self):
        with tempfile.TemporaryDirectory() as d:
            make_repo(d, ["dxvk-3.2.1.tzst"], [], [])
            releases = [
                {"tag_name": "dxvk", "assets": [{"name": "dxvk-3.2.1.tzst"}]},
                {"tag_name": "fex", "assets": [{"name": "fex-2612-arm64ec-wl2.tzst"}]},
            ]
            errors = []
            check_repo.check_online(d, releases, errors, [])
            self.assertTrue(any("远端 Release 存在但本地没有分类目录" in e for e in errors))
            self.assertTrue(any("缺少 sha256 digest" in e for e in errors))


    def test_input_release_digest_match_and_mismatch(self):
        sha = "a" * 64
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "input_controls"), exist_ok=True)
            with open(os.path.join(d, "input_controls", "release_digest.json"), "w") as f:
                json.dump({"schema": 1, "release": "input-controls-v2",
                           "assets": {"pack.zip": {"size": 5, "sha256": sha}}}, f)
            releases = [{"tag_name": "input-controls-v2", "assets": [
                {"name": "pack.zip", "size": 5, "digest": "sha256:" + sha}]}]
            errors = []
            check_repo.check_input_release_digest(d, {"input-controls-v2": releases[0]}, errors)
            self.assertEqual(errors, [])
            bad = [{"tag_name": "input-controls-v2", "assets": [
                {"name": "pack.zip", "size": 6}, {"name": "extra.zip"}]}]
            errors = []
            check_repo.check_input_release_digest(d, {"input-controls-v2": bad[0]}, errors)
            text = "\n".join(errors)
            self.assertIn("size 不一致", text)
            self.assertIn("缺少 sha256 digest", text)
            self.assertIn("多出摘要未记录的资产", text)


if __name__ == "__main__":
    unittest.main()
