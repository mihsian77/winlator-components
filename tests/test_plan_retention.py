#!/usr/bin/env python3
"""保留计划工具的纯逻辑测试。"""
import json
import os
import sys
import tempfile
import unittest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
import plan_retention


class RetentionPlanTest(unittest.TestCase):
    def test_groups_variants_and_keeps_latest_versions(self):
        entries = [
            {"file": "dxvk-3.2.1.tzst", "version": [3, 2, 1], "uploadTime": 10},
            {"file": "dxvk-3.2.tzst", "version": [3, 2], "uploadTime": 9},
            {"file": "dxvk-3.1.1.tzst", "version": [3, 1, 1], "uploadTime": 8},
            {"file": "dxvk-3.1.tzst", "version": [3, 1], "uploadTime": 7},
            {"file": "dxvk-arm64ec-3.2.1.tzst", "version": [3, 2, 1], "uploadTime": 10},
            {"file": "dxvk-gplasync-3.2.1-1.tzst", "version": [3, 2, 1], "uploadTime": 10},
            {"file": "dxvk-gplasync-3.1.1-1.tzst", "version": [3, 1, 1], "uploadTime": 8},
            {"file": "dxvk-gplasync-3.0-1.tzst", "version": [3, 0], "uploadTime": 6},
            {"file": "dxvk-gplasync-2.9-1.tzst", "version": [2, 9], "uploadTime": 5},
            {"file": "VKD3D-RE-FIX.tzst", "version": [], "uploadTime": 1},
        ]
        result = plan_retention.plan_category(entries, "dxvk", keep=3)
        by_variant = {g["variant"]: g for g in result["groups"]}
        self.assertEqual(set(by_variant), {"default", "arm64ec", "gplasync"})
        self.assertEqual(by_variant["default"]["keep"],
                         ["dxvk-3.2.1.tzst", "dxvk-3.2.tzst", "dxvk-3.1.1.tzst"])
        self.assertEqual(by_variant["default"]["archive"], ["dxvk-3.1.tzst"])
        self.assertEqual(by_variant["gplasync"]["archive"],
                         ["dxvk-gplasync-2.9-1.tzst"])
        self.assertEqual(result["manual"], ["VKD3D-RE-FIX.tzst"])

    def test_build_plan_reads_categories_and_skips_nightly(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "dxvk"))
            os.makedirs(os.path.join(d, "dxvk-nightly"))
            with open(os.path.join(d, "categories.json"), "w", encoding="utf-8") as f:
                json.dump({
                    "schema": 1,
                    "categories": {
                        "dxvk": {"retention": {"policy": "stable", "keep": 2}},
                        "dxvk-nightly": {"retention": {"policy": "nightly", "keep": 2}},
                    },
                }, f)
            for cat, entries in {
                "dxvk": [{"file": "dxvk-1.tzst", "version": [1]},
                         {"file": "dxvk-2.tzst", "version": [2]},
                         {"file": "dxvk-3.tzst", "version": [3]}],
                "dxvk-nightly": [{"file": "n.tzst", "version": [1]}],
            }.items():
                with open(os.path.join(d, cat, "catalog.json"), "w", encoding="utf-8") as f:
                    json.dump({"entries": entries}, f)
            plan = plan_retention.build_plan(d)
        self.assertEqual(set(plan["categories"]), {"dxvk"})
        self.assertEqual(plan["categories"]["dxvk"]["groups"][0]["keep"],
                         ["dxvk-3.tzst", "dxvk-2.tzst"])
        self.assertEqual(plan["categories"]["dxvk"]["groups"][0]["archive"],
                         ["dxvk-1.tzst"])


if __name__ == "__main__":
    unittest.main()
