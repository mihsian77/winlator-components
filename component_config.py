#!/usr/bin/env python3
"""读取仓库根的 categories.json，给同步、目录校验和保留计划共用。"""
import json
import os
import re

ROOT = os.path.dirname(os.path.abspath(__file__))
DEV_RE = re.compile(r"(?:^|[-_.])dev(?:[-_.]|$)", re.IGNORECASE)


def load_config(root=None):
    """加载 categories.json 并做最小结构校验。"""
    path = os.path.join(root or ROOT, "categories.json")
    with open(path, encoding="utf-8") as f:
        config = json.load(f)
    if config.get("schema") != 1 or not isinstance(config.get("categories"), dict):
        raise ValueError("categories.json: 需要 schema=1 和 categories 对象")
    return config


def category_names(config):
    return list(config["categories"])


def own_repos(config):
    return [(item["repo"], item.get("label", item["repo"]))
            for item in config.get("own_repos", [])]


def wcphub_sources(config):
    """按配置顺序返回 (上游 tag, 目标分类, 格式, 上游仓库)。"""
    out = []
    for target, meta in config["categories"].items():
        source = meta.get("source", {})
        if source.get("type") != "wcphub":
            continue
        repo = source["repo"]
        fmt = source.get("format", "zstd")
        for tag in source.get("tags", []):
            out.append((tag, target, fmt, repo))
    return out


def winnative_sources(config):
    """返回 {上游 tag 前缀: 目标分类}。"""
    out = {}
    for target, meta in config["categories"].items():
        source = meta.get("source", {})
        if source.get("type") == "winnative":
            out[source.get("tag_prefix", target)] = target
    return out


def nightly_targets(config):
    """需要执行 nightly 清理的分类，顺序稳定。"""
    return tuple(
        name for name, meta in config["categories"].items()
        if meta.get("retention", {}).get("policy") == "nightly"
    )


def catalog_defaults(config, release):
    return dict(config["categories"].get(release, {}).get("catalog", {}))


def moonlator_releases(config):
    """返回 {分类: (type, channel)}，只包含声明了 moonlator 的分类。"""
    out = {}
    for name, meta in config["categories"].items():
        mapping = meta.get("moonlator")
        if mapping:
            out[name] = (mapping["type"], mapping["channel"])
    return out


def is_dev_asset(filename):
    """只把独立的 -dev 段视为自编测试包，避免把 dxvk-devel 一类误伤。"""
    return bool(DEV_RE.search(filename))


def load_curated(root=None):
    """仓库根 catalog_overrides.json 的人工补充信息。没有就返回空表。"""
    path = os.path.join(root or ROOT, "catalog_overrides.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}
