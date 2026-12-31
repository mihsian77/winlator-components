#!/usr/bin/env python3
"""categories.json 单一事实源的回归测试。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import component_config as cc


class CategoryConfigTest(unittest.TestCase):
    def setUp(self):
        self.config = cc.load_config(ROOT)

    def test_sources_are_derived_from_config(self):
        wcp = cc.wcphub_sources(self.config)
        self.assertEqual({t for t, c, _, _ in wcp if c == "dxvk"},
                         {"DXVK", "DXVK-ARM64EC", "DXVK-GPLASYNC",
                          "DXVK-GPLASYNC-ARM64EC", "DXVK-SAREK-ASYNC",
                          "DXVK-SAREK-ASYNC-ARM64EC"})
        self.assertEqual({c for _, c, _, _ in wcp if c == "vkd3d"}, {"vkd3d"})
        self.assertEqual(set(cc.winnative_sources(self.config)),
                         {"vkd3d-nightly", "d7vk-nightly", "box64-nightly"})
        self.assertEqual([r for r, _ in cc.own_repos(self.config)],
                         ["mihsian77/box64", "mihsian77/FEX"])
        self.assertEqual(set(cc.nightly_targets(self.config)),
                         {"vkd3d-nightly", "d7vk-nightly", "box64-nightly"})

    def test_moonlator_and_catalog_metadata_are_derived_from_config(self):
        self.assertEqual(set(cc.moonlator_releases(self.config)),
                         {"dxvk", "vkd3d", "vkd3d-nightly", "d7vk", "d7vk-nightly"})
        self.assertEqual(cc.catalog_defaults(self.config, "dxvk")["license"], "Zlib")
        self.assertEqual(cc.catalog_defaults(self.config, "vkd3d")["author"],
                         "HansKristian-Work/vkd3d-proton")
        self.assertEqual(cc.catalog_defaults(self.config, "fex")["description"],
                         "x86/x86_64 二进制翻译层（ARM64EC / WOW64 变体）")

    def test_dev_asset_requires_dev_segment(self):
        self.assertTrue(cc.is_dev_asset("turnip-26.1.0-dev.tzst"))
        self.assertTrue(cc.is_dev_asset("turnip-26.1.0-dev-perf.tzst"))
        self.assertFalse(cc.is_dev_asset("dxvk-devel-1.0.tzst"))
        self.assertFalse(cc.is_dev_asset("dxvk-1.0.tzst"))


if __name__ == "__main__":
    unittest.main()
