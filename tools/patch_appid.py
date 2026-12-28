#!/usr/bin/env python3
"""把 .tzst 组件包内嵌的 /data/data/com.winlator 路径改写成 com.moon.win。

WinRunner 的 applicationId 是 com.moon.win，和 com.winlator 一样是 12 字节，
所以 ELF 的 PT_INTERP、ld.so.cache 和 Vulkan ICD JSON 里的路径可以原位替换。
手工上传或历史遗留的 .tzst 用这个脚本处理；sync_components.py 自动同步时
已经在解包目录里改过了。

用法：
  python3 tools/patch_appid.py --check box64-0.4.4.tzst
  python3 tools/patch_appid.py box64-0.4.4.tzst [...]
"""
import argparse
import io
import os
import sys
import tarfile
import tempfile

import zstandard

OLD = b"com.winlator"
NEW = b"com.moon.win"
OLD16 = "com.winlator".encode("utf-16-le")
NEW16 = "com.moon.win".encode("utf-16-le")
PATTERNS = (OLD, OLD16)


def scan_stream(path):
    """统计解压后 tar 流里的旧包名出现次数。"""
    counts = [0, 0]
    overlap = max(len(p) for p in PATTERNS) - 1
    dctx = zstandard.ZstdDecompressor()
    with open(path, "rb") as f, dctx.stream_reader(f) as zr:
        tail = b""
        while True:
            chunk = zr.read(1 << 20)
            if not chunk:
                break
            buf = tail + chunk
            for i, pat in enumerate(PATTERNS):
                counts[i] += buf.count(pat) - tail.count(pat)
            tail = buf[-overlap:]
    return counts


def _rewrite_archive(src_path, dst_path):
    replaced = 0
    dctx = zstandard.ZstdDecompressor()
    cctx = zstandard.ZstdCompressor(level=19)
    with open(src_path, "rb") as fin, dctx.stream_reader(fin) as zr, \
            open(dst_path, "wb") as fout, cctx.stream_writer(fout, closefd=False) as zw, \
            tarfile.open(fileobj=zr, mode="r|") as src, \
            tarfile.open(fileobj=zw, mode="w|") as dst:
        for m in src:
            for attr in ("name", "linkname"):
                v = getattr(m, attr).encode("utf-8", "surrogateescape")
                if OLD in v:
                    replaced += v.count(OLD)
                    setattr(m, attr, v.replace(OLD, NEW).decode("utf-8", "surrogateescape"))
            if m.isreg():
                buf = src.extractfile(m).read()
                hits = buf.count(OLD) + buf.count(OLD16)
                if hits:
                    replaced += hits
                    buf = buf.replace(OLD, NEW).replace(OLD16, NEW16)
                if len(buf) != m.size:
                    raise RuntimeError(f"{m.name}: size changed after patch")
                dst.addfile(m, io.BytesIO(buf))
            else:
                dst.addfile(m)
    return replaced


def patch_file(path, out_path=None, check_only=False):
    """扫描/原地改写一个 .tzst，返回 (baseline, replaced, residual)。

    先写同目录临时文件，替换计数闭合且残留为 0 才原子替换原文件。
    """
    baseline = sum(scan_stream(path))
    if check_only or baseline == 0:
        return baseline, 0, 0
    dst = out_path or path + ".patched"
    try:
        replaced = _rewrite_archive(path, dst)
        residual = sum(scan_stream(dst))
    except Exception:
        if os.path.exists(dst):
            os.remove(dst)
        raise
    if replaced != baseline or residual != 0:
        os.remove(dst)
        raise RuntimeError(
            f"{path}: baseline={baseline} replaced={replaced} residual={residual}")
    if out_path is None:
        os.replace(dst, path)
    return baseline, replaced, residual


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+", help=".tzst 文件")
    ap.add_argument("--check", action="store_true", help="只统计旧包名，不改文件")
    args = ap.parse_args(argv)
    failed = False
    for path in args.files:
        try:
            baseline, replaced, residual = patch_file(path, check_only=args.check)
        except Exception as e:
            failed = True
            print(f"FAIL {path}: {e}", file=sys.stderr)
            continue
        if args.check:
            print(f"{path}: {baseline} occurrence(s)")
        else:
            print(f"{path}: {baseline} -> {replaced} replaced, residual {residual}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
