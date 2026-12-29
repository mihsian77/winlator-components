#!/usr/bin/env python3
"""离线校验 input_controls/ Pack v1 的 manifest、文件哈希与跨端兼容白名单。

不依赖 WinRunner / moonlator 源码，只检查清单自洽和两端共同白名单：
类型、形状、绑定、图标范围、仅共同字段、mouseMoveMode 只写 true、
以及 16:9 / 20:9 下的边界与元素重叠。不访问网络。

用法：
  python3 tools/check_input_controls.py
  python3 tools/check_input_controls.py --root /path/to/winlator-components
"""
import argparse
import hashlib
import json
import math
import os
import re
import sys

HEX64 = re.compile(r"^[0-9a-f]{64}$")

COMMON_TYPES = frozenset({"BUTTON", "D_PAD", "STICK", "TRACKPAD"})
COMMON_SHAPES = frozenset({"CIRCLE", "RECT", "ROUND_RECT", "SQUARE"})
COMMON_BINDINGS = frozenset({
    "GAMEPAD_BUTTON_A", "GAMEPAD_BUTTON_B", "GAMEPAD_BUTTON_L1", "GAMEPAD_BUTTON_L2", "GAMEPAD_BUTTON_L3", "GAMEPAD_BUTTON_R1",
    "GAMEPAD_BUTTON_R2", "GAMEPAD_BUTTON_R3", "GAMEPAD_BUTTON_SELECT", "GAMEPAD_BUTTON_START", "GAMEPAD_BUTTON_X", "GAMEPAD_BUTTON_Y",
    "GAMEPAD_DPAD_DOWN", "GAMEPAD_DPAD_LEFT", "GAMEPAD_DPAD_RIGHT", "GAMEPAD_DPAD_UP", "GAMEPAD_LEFT_THUMB_DOWN", "GAMEPAD_LEFT_THUMB_LEFT",
    "GAMEPAD_LEFT_THUMB_RIGHT", "GAMEPAD_LEFT_THUMB_UP", "GAMEPAD_RIGHT_THUMB_DOWN", "GAMEPAD_RIGHT_THUMB_LEFT", "GAMEPAD_RIGHT_THUMB_RIGHT", "GAMEPAD_RIGHT_THUMB_UP",
    "KEY_0", "KEY_1", "KEY_2", "KEY_3", "KEY_4", "KEY_5",
    "KEY_6", "KEY_7", "KEY_8", "KEY_9", "KEY_A", "KEY_ALT_L",
    "KEY_ALT_R", "KEY_APOSTROPHE", "KEY_B", "KEY_BACKSLASH", "KEY_BKSP", "KEY_BRACKET_LEFT",
    "KEY_BRACKET_RIGHT", "KEY_C", "KEY_CAPS_LOCK", "KEY_COMMA", "KEY_CTRL_L", "KEY_CTRL_R",
    "KEY_D", "KEY_DEL", "KEY_DOWN", "KEY_E", "KEY_END", "KEY_ENTER",
    "KEY_ESC", "KEY_F", "KEY_F1", "KEY_F10", "KEY_F11", "KEY_F12",
    "KEY_F2", "KEY_F3", "KEY_F4", "KEY_F5", "KEY_F6", "KEY_F7",
    "KEY_F8", "KEY_F9", "KEY_G", "KEY_GRAVE", "KEY_H", "KEY_HOME",
    "KEY_I", "KEY_INSERT", "KEY_J", "KEY_K", "KEY_KP_0", "KEY_KP_1",
    "KEY_KP_2", "KEY_KP_3", "KEY_KP_4", "KEY_KP_5", "KEY_KP_6", "KEY_KP_7",
    "KEY_KP_8", "KEY_KP_9", "KEY_KP_ADD", "KEY_L", "KEY_LEFT", "KEY_M",
    "KEY_MINUS", "KEY_N", "KEY_NUM_LOCK", "KEY_O", "KEY_P", "KEY_PERIOD",
    "KEY_PG_DOWN", "KEY_PG_UP", "KEY_PRTSCN", "KEY_Q", "KEY_R", "KEY_RIGHT",
    "KEY_S", "KEY_SEMICOLON", "KEY_SHIFT_L", "KEY_SHIFT_R", "KEY_SLASH", "KEY_SPACE",
    "KEY_T", "KEY_TAB", "KEY_U", "KEY_UP", "KEY_V", "KEY_W",
    "KEY_X", "KEY_Y", "KEY_Z", "MOUSE_LEFT_BUTTON", "MOUSE_MIDDLE_BUTTON", "MOUSE_MOVE_DOWN",
    "MOUSE_MOVE_LEFT", "MOUSE_MOVE_RIGHT", "MOUSE_MOVE_UP", "MOUSE_RIGHT_BUTTON", "MOUSE_SCROLL_DOWN", "MOUSE_SCROLL_UP",
    "NONE",
})
ALLOWED_ICONS = frozenset({0, 1, 2, 3, 4, 5})
ELEMENT_FIELDS = {"type", "shape", "bindings", "scale", "x", "y", "toggleSwitch", "text", "iconId", "opacity", "mouseMoveMode"}
REQUIRED_ELEMENT_FIELDS = {"type", "shape", "bindings", "scale", "x", "y", "toggleSwitch", "text", "iconId"}
TOP_FIELDS = {"id", "name", "cursorSpeed", "elements"}
ITEM_FIELDS = {"id", "file", "name", "category", "game", "aliases", "tags", "source", "author", "license",
               "redistributable", "compat", "recommendedAspectRatios", "orientation", "elements",
               "size", "sha256", "notes", "references", "knownIssues"}
HALF_K = {"CIRCLE": 3.0, "RECT": 4.0, "ROUND_RECT": 4.0, "SQUARE": 2.5}
TOL = 0.002


def _half_wh(e, hfrac):
    t, shape, s = e["type"], e["shape"], float(e["scale"])
    k = 7.0 if t == "D_PAD" else 6.0 if t in ("STICK", "TRACKPAD") else HALF_K.get(shape, 4.0)
    return k * s / 100.0, k * s / 100.0 * hfrac


def _is_circle(e):
    return e["type"] in ("D_PAD", "STICK", "TRACKPAD") or (e["type"] == "BUTTON" and e["shape"] == "CIRCLE")


def _overlap(a, b, hfrac):
    ax, ay = a["x"], a["y"] * hfrac
    bx, by = b["x"], b["y"] * hfrac
    aw, ah = _half_wh(a, hfrac)
    bw, bh = _half_wh(b, hfrac)
    ca, cb = _is_circle(a), _is_circle(b)
    if ca and cb:
        return max(0.0, aw + bw - math.hypot(ax - bx, ay - by))
    if ca and not cb:
        cx = min(max(ax, bx - bw), bx + bw)
        cy = min(max(ay, by - bh), by + bh)
        return max(0.0, aw - math.hypot(ax - cx, ay - cy))
    if cb and not ca:
        cx = min(max(bx, ax - aw), ax + aw)
        cy = min(max(by, ay - ah), ay + ah)
        return max(0.0, bw - math.hypot(bx - cx, by - cy))
    ox = min(ax + aw, bx + bw) - max(ax - aw, bx - bw)
    oy = min(ay + ah, by + bh) - max(ay - ah, by - bh)
    return max(0.0, min(ox, oy))


def _validate_profile(data, item, file_path, errors):
    label = item["file"]
    if not isinstance(data, dict):
        errors.append(f"input_controls/{label}: 顶层不是 JSON 对象")
        return
    extra = set(data) - TOP_FIELDS
    if extra:
        errors.append(f"input_controls/{label}: 顶层有非共同字段 {sorted(extra)}")
    if not isinstance(data.get("id"), int) or isinstance(data.get("id"), bool):
        errors.append(f"input_controls/{label}: id 必须是整数")
    if data.get("name") != item["name"]:
        errors.append(f"input_controls/{label}: 内部 name 与 manifest 不一致")
    if not isinstance(data.get("cursorSpeed", 1.0), (int, float)):
        errors.append(f"input_controls/{label}: cursorSpeed 必须是数字")
    els = data.get("elements")
    if not isinstance(els, list) or not els:
        errors.append(f"input_controls/{label}: elements 缺失或为空")
        return

    for i, e in enumerate(els):
        tag = f"input_controls/{label}#{i}"
        if not isinstance(e, dict):
            errors.append(f"{tag}: 元素不是对象")
            continue
        missing = REQUIRED_ELEMENT_FIELDS - set(e)
        if missing:
            errors.append(f"{tag}: 缺字段 {sorted(missing)}")
            continue
        extra = set(e) - ELEMENT_FIELDS
        if extra:
            errors.append(f"{tag}: 有非共同字段 {sorted(extra)}")
        t, shape = e.get("type"), e.get("shape")
        if t not in COMMON_TYPES:
            errors.append(f"{tag}: 跨端不支持的类型 {t}")
        if shape not in COMMON_SHAPES:
            errors.append(f"{tag}: 跨端不支持的形状 {shape}")
        bs = e.get("bindings")
        if not isinstance(bs, list) or len(bs) != 4:
            errors.append(f"{tag}: bindings 必须是长度 4 的数组")
        else:
            for b in bs:
                if b not in COMMON_BINDINGS:
                    errors.append(f"{tag}: 跨端不支持的绑定 {b}")
        icon = e.get("iconId")
        if not isinstance(icon, int) or isinstance(icon, bool) or icon not in ALLOWED_ICONS:
            errors.append(f"{tag}: iconId {icon!r} 不在跨端白名单 {sorted(ALLOWED_ICONS)}")
        try:
            x, y = float(e["x"]), float(e["y"])
            scale = float(e["scale"])
        except (TypeError, ValueError):
            errors.append(f"{tag}: x/y/scale 不是数字")
            continue
        if not (0 <= x <= 1 and 0 <= y <= 1):
            errors.append(f"{tag}: x/y 超出 0..1")
        if not (0 < scale <= 8):
            errors.append(f"{tag}: scale 超出合理范围")
        if not isinstance(e.get("toggleSwitch"), bool):
            errors.append(f"{tag}: toggleSwitch 必须是布尔")
        if not isinstance(e.get("text"), str):
            errors.append(f"{tag}: text 必须是字符串")
        if "opacity" in e:
            try:
                if not (0 <= float(e["opacity"]) <= 1):
                    errors.append(f"{tag}: opacity 超出 0..1")
            except (TypeError, ValueError):
                errors.append(f"{tag}: opacity 不是数字")
        if "mouseMoveMode" in e:
            if e["mouseMoveMode"] is not True:
                errors.append(f"{tag}: mouseMoveMode 只允许 true（WinRunner 按 key 是否存在判断）")
            if any(b != "NONE" for b in (bs or [])):
                errors.append(f"{tag}: mouseMoveMode 视角区必须使用全 NONE 绑定")

    if any(e.get("type") not in COMMON_TYPES or e.get("shape") not in COMMON_SHAPES for e in els if isinstance(e, dict)):
        return
    for ratio, hfrac in (("16:9", 9 / 16), ("20:9", 9 / 20)):
        for i, e in enumerate(els):
            hw, hh = _half_wh(e, hfrac)
            x, y = float(e["x"]), float(e["y"]) * hfrac
            if x - hw < -1e-6 or x + hw > 1 + 1e-6 or y - hh < -1e-6 or y + hh > hfrac + 1e-6:
                errors.append(f"input_controls/{label}#{i}: {ratio} 下越界")
        for i in range(len(els)):
            for j in range(i + 1, len(els)):
                pen = _overlap(els[i], els[j], hfrac)
                if pen > TOL:
                    errors.append(f"input_controls/{label}: {ratio} 下元素 {i}/{j} 重叠 {pen * 100:.1f}%W")


def check_manifest(root):
    """返回 (errors, warnings)。供 check_repo.py 调用，也可独立运行。"""
    errors, warnings = [], []
    d = os.path.join(root, "input_controls")
    mpath = os.path.join(d, "manifest.json")
    if not os.path.isfile(mpath):
        errors.append("input_controls: 缺少 manifest.json")
        return errors, warnings
    try:
        with open(mpath, encoding="utf-8") as f:
            manifest = json.load(f)
    except Exception as exc:
        errors.append(f"input_controls/manifest.json: 解析失败 {exc}")
        return errors, warnings
    if not isinstance(manifest, dict):
        errors.append("input_controls/manifest.json: 顶层不是对象")
        return errors, warnings
    if manifest.get("schemaVersion") != 1:
        errors.append("input_controls/manifest.json: schemaVersion 必须为 1")
    for k in ("pack", "version", "description", "license", "updated"):
        if not isinstance(manifest.get(k), str) or not manifest.get(k).strip():
            errors.append(f"input_controls/manifest.json: 缺少字段 {k}")
    cats = manifest.get("categories")
    cat_ids = set()
    if not isinstance(cats, list) or not cats:
        errors.append("input_controls/manifest.json: categories 缺失或为空")
    else:
        for c in cats:
            if not isinstance(c, dict) or not isinstance(c.get("id"), str) or not isinstance(c.get("title"), str):
                errors.append("input_controls/manifest.json: categories 条目格式错误")
            else:
                cat_ids.add(c["id"])
    items = manifest.get("items")
    if not isinstance(items, list) or not items:
        errors.append("input_controls/manifest.json: items 缺失或为空")
        return errors, warnings

    idx_path = os.path.join(d, "index.txt")
    index_names = []
    if os.path.isfile(idx_path):
        with open(idx_path, encoding="utf-8") as f:
            index_names = [x.strip() for x in f.read().splitlines() if x.strip()]
    else:
        errors.append("input_controls: 缺少 index.txt")

    # names of existing non-manifest profiles, to catch collisions
    manifest_files = set()
    for it in items:
        if isinstance(it, dict) and isinstance(it.get("file"), str):
            manifest_files.add(it["file"])
    other_names = set()
    for fn in os.listdir(d):
        if fn.endswith(".icp") and fn not in manifest_files:
            try:
                with open(os.path.join(d, fn), encoding="utf-8") as f:
                    other_names.add(json.load(f).get("name", ""))
            except Exception:
                pass

    seen_names = {}
    seen_files = set()
    for it in items:
        if not isinstance(it, dict):
            errors.append("input_controls/manifest.json: items 条目不对象")
            continue
        fn = it.get("file")
        if not isinstance(fn, str) or not fn.endswith(".icp") or "/" in fn or "\\" in fn:
            errors.append(f"input_controls/manifest.json: 非法 file {fn!r}")
            continue
        missing_fields = ITEM_FIELDS - set(it)
        if missing_fields:
            errors.append(f"input_controls/{fn}: manifest 缺字段 {sorted(missing_fields)}")
        if fn in seen_files:
            errors.append(f"input_controls/{fn}: manifest 中重复 file")
        seen_files.add(fn)
        if it.get("category") not in cat_ids:
            errors.append(f"input_controls/{fn}: category {it.get('category')!r} 不在 categories")
        nm = it.get("name")
        if not isinstance(nm, str) or not nm.startswith(("[通用]", "[场景]", "[游戏]")):
            errors.append(f"input_controls/{fn}: name 缺少分类前缀")
        if nm in seen_names:
            errors.append(f"input_controls/{fn}: name 与 {seen_names[nm]} 重复")
        elif nm in other_names:
            errors.append(f"input_controls/{fn}: name 与已有配置重名")
        seen_names[nm] = fn
        if not isinstance(fn, str) or fn not in index_names:
            errors.append(f"input_controls/{fn}: 未列入 index.txt")
        path = os.path.join(d, fn)
        if not os.path.isfile(path):
            errors.append(f"input_controls/{fn}: 文件不存在")
            continue
        with open(path, "rb") as f:
            raw = f.read()
        if it.get("size") != len(raw):
            errors.append(f"input_controls/{fn}: size 与文件不一致")
        sha = hashlib.sha256(raw).hexdigest()
        if not isinstance(it.get("sha256"), str) or not HEX64.match(it["sha256"]):
            errors.append(f"input_controls/{fn}: sha256 格式错误")
        elif it["sha256"] != sha:
            errors.append(f"input_controls/{fn}: sha256 与文件不一致")
        if not isinstance(it.get("source"), str) or not it["source"].strip():
            errors.append(f"input_controls/{fn}: source 为空")
        if not isinstance(it.get("author"), str) or not it["author"].strip():
            errors.append(f"input_controls/{fn}: author 为空")
        if not isinstance(it.get("license"), str) or not it["license"].strip():
            errors.append(f"input_controls/{fn}: license 为空")
        if it.get("redistributable") is not True:
            errors.append(f"input_controls/{fn}: redistributable 必须为 true")
        if not isinstance(it.get("aliases"), list) or not isinstance(it.get("tags"), list):
            errors.append(f"input_controls/{fn}: aliases/tags 必须是数组")
        if not isinstance(it.get("references"), list) or not isinstance(it.get("knownIssues"), list):
            errors.append(f"input_controls/{fn}: references/knownIssues 必须是数组")
        if it.get("orientation") != "landscape":
            errors.append(f"input_controls/{fn}: orientation 必须为 landscape")
        if not isinstance(it.get("recommendedAspectRatios"), list) or not it["recommendedAspectRatios"]:
            errors.append(f"input_controls/{fn}: recommendedAspectRatios 缺失")
        if set(it.get("compat") or []) != {"winrunner", "moonlator"}:
            errors.append(f"input_controls/{fn}: compat 必须包含 winrunner 与 moonlator")
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception as exc:
            errors.append(f"input_controls/{fn}: JSON 解析失败 {exc}")
            continue
        if isinstance(data, dict) and data.get("elements") and len(data["elements"]) != it.get("elements"):
            errors.append(f"input_controls/{fn}: elements 数量与 manifest 不一致")
        _validate_profile(data, it, path, errors)
    return errors, warnings


def main():
    default_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser(description="校验 input_controls Pack v1 manifest 与跨端兼容性（离线）")
    ap.add_argument("--root", default=default_root, help="仓库根目录")
    args = ap.parse_args()
    errors, warnings = check_manifest(args.root)
    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"FAIL  {e}")
    if errors:
        print(f"\n检查未通过：{len(errors)} 个错误")
        return 1
    print("检查通过：input_controls manifest 与跨端白名单")
    return 0


if __name__ == "__main__":
    sys.exit(main())
