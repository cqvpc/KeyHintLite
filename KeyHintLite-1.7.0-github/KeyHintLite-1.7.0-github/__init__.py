# SPDX-License-Identifier: GPL-3.0-or-later
#
# KeyHintLite - context-aware shortcut hints for Blender 4.2 LTS and newer.
#
# Design notes / version differences
# ---------------------------------
# * This is intentionally a single-file add-on.  It does not ship binaries,
#   use pip, perform network access, or evaluate arbitrary Python source.
# * Shortcuts are read from wm.keyconfigs.user, never from hard-coded defaults.
# * Blender Python has no public "current keyboard modifier state" API.
#   Three listener implementations are therefore provided:
#       MODAL   - a PASS_THROUGH modal operator, auto-started by default.
#       KEYMAP  - experimental add-on keymap bindings for pure modifier keys.
#       MANUAL  - a fully deterministic manual modifier selector.
#   The limits are described in the UI and in the comments below.
# * GPU built-in shader names changed between Blender releases; the HUD
#   rectangle code tries the known names and degrades to text-only if none work.
# * The add-on was written against Blender 4.2.  It avoids bgl (removed), uses
#   only the public bpy/blf/gpu APIs, and uses conservative try/except blocks
#   around version-sensitive calls.  It has NOT been run inside Blender by the
#   author of this file; see the test checklist in the accompanying notes.

bl_info = {
    "name": "KeyHintLite",
    "author": "KeyHintLite contributors",
    "version": (1, 7, 0),
    "blender": (4, 2, 0),
    "location": "3D Viewport > Sidebar (N) > KeyHint",
    "description": "Shows context-aware shortcut hints and filters the HUD by held modifiers",
    "warning": "Modal listener auto-starts by default; Keymap is experimental, Manual is a fallback",
    "category": "Interface",
}

import os
import sys
import time
import traceback

import bpy
import blf
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    StringProperty,
)
from bpy.types import AddonPreferences, Operator, Panel

try:
    import gpu
    from gpu_extras.batch import batch_for_shader
except Exception:  # pragma: no cover - headless / API differences
    gpu = None
    batch_for_shader = None


ADDON_ID = __package__ or "KeyHintLite"
TOGGLE_OP_ID = "keyhint.toggle_hud"
MOD_LISTENER_OP_ID = "keyhint.mod_listener"
KEYCONFIG_REFRESH_INTERVAL = 2.0
UI_ENTRY_LIMIT = 400
HUD_MAX_WIDTH = 720.0

# Shared key labels.  These are display names only; operation names always come
# from the user keymap/operator metadata, never from this table.
KEY_LABELS = {
    "LEFTMOUSE": "LMB",
    "MIDDLEMOUSE": "MMB",
    "RIGHTMOUSE": "RMB",
    "WHEELUPMOUSE": "WheelUp",
    "WHEELDOWNMOUSE": "WheelDown",
    "WHEELINMOUSE": "WheelIn",
    "WHEELOUTMOUSE": "WheelOut",
    "TRACKPADPAN": "TrackpadPan",
    "TRACKPADZOOM": "TrackpadZoom",
    "MOUSEROTATE": "MouseRotate",
    "RET": "Enter",
    "NUMPAD_ENTER": "NumpadEnter",
    "ESC": "Esc",
    "SPACE": "Space",
    "TAB": "Tab",
    "BACK_SPACE": "Backspace",
    "DEL": "Delete",
    "INSERT": "Insert",
    "HOME": "Home",
    "END": "End",
    "PAGE_UP": "PageUp",
    "PAGE_DOWN": "PageDown",
    "CAPS_LOCK": "CapsLock",
    "LEFT_ARROW": "Left",
    "RIGHT_ARROW": "Right",
    "UP_ARROW": "Up",
    "DOWN_ARROW": "Down",
    "LEFT_SHIFT": "Shift",
    "RIGHT_SHIFT": "Shift",
    "LEFT_CTRL": "Ctrl",
    "RIGHT_CTRL": "Ctrl",
    "LEFT_ALT": "Alt",
    "RIGHT_ALT": "Alt",
    "OSKEY": "OS",
    "COMMA": ",",
    "PERIOD": ".",
    "SLASH": "/",
    "BACK_SLASH": "\\",
    "SEMI_COLON": ";",
    "QUOTE": "'",
    "LEFT_BRACKET": "[",
    "RIGHT_BRACKET": "]",
    "MINUS": "-",
    "EQUAL": "=",
    "PLUS": "+",
    "GRLESS": "<",
    "PAUSE": "Pause",
    "PRINT_SCREEN": "PrintScreen",
    "MENU": "Menu",
    "APP": "Menu",
}

MOD_KEY_TYPES = (
    "LEFT_SHIFT",
    "RIGHT_SHIFT",
    "LEFT_CTRL",
    "RIGHT_CTRL",
    "LEFT_ALT",
    "RIGHT_ALT",
)

MOD_SIDE_TO_CATEGORY = {
    "LEFT_SHIFT": "shift",
    "RIGHT_SHIFT": "shift",
    "LEFT_CTRL": "ctrl",
    "RIGHT_CTRL": "ctrl",
    "LEFT_ALT": "alt",
    "RIGHT_ALT": "alt",
}

MOD_ORDER = ("ctrl", "shift", "alt", "oskey")

# Exact modifier combinations supported by the dynamic HUD filter.
# Order in this mapping is the requested priority:
# Ctrl+Shift > Shift > Ctrl > Alt > no modifier.
FILTER_COMBOS = {
    "CTRL_SHIFT": {"ctrl": True, "shift": True, "alt": False},
    "SHIFT": {"ctrl": False, "shift": True, "alt": False},
    "CTRL": {"ctrl": True, "shift": False, "alt": False},
    "ALT": {"ctrl": False, "shift": False, "alt": True},
}

CATEGORY_ORDER = {
    "Mode": 0,
    "UV": 1,
    "Viewport": 2,
    "Global": 3,
    "Other": 4,
}

# Display levels.  The default visibility string enables only ESSENTIAL for
# every mode; COMMON and RARE are intentionally opt-in.
VISIBILITY_LEVELS = (
    ("ESSENTIAL", "Essential"),
    ("COMMON", "Common"),
    ("RARE", "Rare"),
)

VISIBILITY_MODES = (
    ("OBJECT", "Object Mode"),
    ("EDIT_MESH", "Edit Mesh"),
    ("SCULPT", "Sculpt"),
    ("VERTEX_PAINT", "Vertex Paint"),
    ("WEIGHT_PAINT", "Weight Paint"),
    ("TEXTURE_PAINT", "Texture Paint"),
    ("POSE", "Pose"),
    ("EDIT_ARMATURE", "Edit Armature"),
    ("EDIT_CURVE", "Edit Curve"),
    ("UV_EDITOR", "UV Editor"),
    ("GENERIC", "Generic"),
)

DEFAULT_VISIBILITY = "\n".join(
    "%s:ESSENTIAL" % mode_key for mode_key, _label in VISIBILITY_MODES
)

# Heuristic level classification.  It is intentionally simple and based on
# both the actual operator idname (so remapped essential operations stay
# essential) and the physical key (so common defaults are recognized even when
# an operator name changes between Blender versions).
ESSENTIAL_KEYS = {"A", "G", "R", "S", "X", "TAB"}
ESSENTIAL_IDS = {
    "transform.translate",
    "transform.rotate",
    "transform.resize",
    "object.mode_set",
    "object.mode_set_exit",
    "wm.undo",
    "wm.redo",
    "wm.save_mainfile",
    "wm.copy",
    "wm.paste",
    "wm.cut",
}
ESSENTIAL_ID_SUFFIXES = (".delete", ".select_all")

COMMON_KEYS = set("BCDEFHIJKLMNOPQTUVWYZ")
COMMON_IDS = {
    "object.duplicate",
    "object.duplicate_move",
    "object.join",
    "object.separate",
    "object.shade_smooth",
    "object.shade_flat",
    "object.origin_set",
    "mesh.extrude_region_move",
    "mesh.loopcut_slide",
    "mesh.bevel",
    "mesh.inset",
    "mesh.knife_tool",
    "mesh.fill",
    "mesh.bridge_edge_loops",
}


class _Runtime:
    """Small mutable state holder.

    Deliberately module-level: Blender panels/draw handlers are module-global
    anyway, and this keeps register/unregister easy to audit.
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self.prefs = None
        self.registered = False
        self.shutting_down = False
        self.ui_language = "ZH"

        # HUD draw handler
        self.draw_handle = None
        self.draw_handler_fail_time = 0.0
        self.font_id = 0
        self.font_path = ""
        self.font_attempted = False
        self.rect_shader = None
        self.last_draw_error = 0.0
        self.last_draw_error_text = ""

        # HUD draw diagnostics (shown in the N panel)
        self.hud_draw_calls = 0
        self.hud_last_draw_time = 0.0
        self.hud_last_area = "<none>"
        self.hud_last_region = "<none>"
        self.hud_last_font = -1
        self.hud_last_skip = ""
        self.hud_last_error = ""

        # Keymap refresh timer
        self.refresh_timer_active = False

        # Cached keymap contents
        self.base_valid = False
        self.base_key = None
        self.base_spec = None
        self.base_entries = []
        self.base_sig = None
        self.base_generation = 0
        self.base_source = ""
        self.base_available = False

        # Cached filtered view
        self.view_valid = False
        self.view_key = None
        self.view_entries = []
        self.view_combo = "NONE"
        self.view_fallback = False
        self.view_empty_reason = ""

        # Keymap modifier listener
        self.listener_items = []
        self.listener_ok = False
        self.listener_warning = ""
        self.listener_seen = False

        # Modal modifier listener
        self.modal_running = False
        self.modal_instance = None
        self.modal_timer = None
        self.modal_stop_requested = False
        self.auto_modal_attempts = 0

        # Modifier state
        self.held_mods = set()
        self.held_sides = set()
        self.held_oskey = False

        # HUD toggle keymap
        self.toggle_item = None
        self.toggle_warning = ""

        # Misc caches
        self.menu_labels = None
        self.menu_labels_time = 0.0
        self.pinned_version = 0
        self.icon_cache = {}


_runtime = _Runtime()


class _ContextSpec:
    __slots__ = ("key", "label", "space_type", "mode_keymaps", "keymap_names")

    def __init__(self, key, label, space_type, mode_keymaps, keymap_names):
        self.key = key
        self.label = label
        self.space_type = space_type
        self.mode_keymaps = tuple(mode_keymaps)
        self.keymap_names = tuple(keymap_names)


def _make_spec(key, label, space_type, mode_keymaps=()):
    names = []

    def add(name):
        if name and name not in names:
            names.append(name)

    for name in mode_keymaps:
        add(name)
    if space_type == "IMAGE_EDITOR":
        for name in ("UV Editor", "Image", "View2D", "Window"):
            add(name)
    else:
        for name in ("3D View", "3D View Generic", "Window"):
            add(name)
    return _ContextSpec(key, label, space_type, mode_keymaps, names)


CONTEXT_SPECS = {
    "GENERIC": _make_spec("GENERIC", "Generic", "VIEW_3D"),
    "OBJECT": _make_spec(
        "OBJECT", "Object", "VIEW_3D", ("Object Mode", "Object Non-modal")
    ),
    "EDIT_MESH": _make_spec("EDIT_MESH", "Edit Mesh", "VIEW_3D", ("Mesh",)),
    "SCULPT": _make_spec("SCULPT", "Sculpt", "VIEW_3D", ("Sculpt",)),
    "VERTEX_PAINT": _make_spec(
        "VERTEX_PAINT",
        "Vertex Paint",
        "VIEW_3D",
        (
            "Vertex Paint",
            "Paint Face Mask (Weight, Vertex, Texture)",
            "Paint Vertex Selection (Weight, Vertex)",
        ),
    ),
    "WEIGHT_PAINT": _make_spec(
        "WEIGHT_PAINT",
        "Weight Paint",
        "VIEW_3D",
        (
            "Weight Paint",
            "Paint Face Mask (Weight, Vertex, Texture)",
            "Paint Vertex Selection (Weight, Vertex)",
        ),
    ),
    "TEXTURE_PAINT": _make_spec(
        "TEXTURE_PAINT",
        "Texture Paint",
        "VIEW_3D",
        (
            "Image Paint",
            "Paint Face Mask (Weight, Vertex, Texture)",
            "Paint Vertex Selection (Weight, Vertex)",
        ),
    ),
    "POSE": _make_spec("POSE", "Pose", "VIEW_3D", ("Pose",)),
    "EDIT_ARMATURE": _make_spec(
        "EDIT_ARMATURE", "Edit Armature", "VIEW_3D", ("Armature",)
    ),
    "EDIT_CURVE": _make_spec("EDIT_CURVE", "Edit Curve", "VIEW_3D", ("Curve",)),
    "UV_EDITOR": _make_spec(
        "UV_EDITOR", "UV Editor", "IMAGE_EDITOR", ("UV Editor", "Image")
    ),
}

CONTEXT_OVERRIDE_ITEMS = (
    ("AUTO", "Auto (Current Context) / 自动", "Use the active editor and object mode"),
    ("OBJECT", "Object / 物体", "Preview Object Mode keymaps"),
    ("EDIT_MESH", "Edit Mesh / 编辑网格", "Preview Edit Mesh keymaps"),
    ("SCULPT", "Sculpt / 雕刻", "Preview Sculpt keymaps"),
    ("VERTEX_PAINT", "Vertex Paint / 顶点绘制", "Preview Vertex Paint keymaps"),
    ("WEIGHT_PAINT", "Weight Paint / 权重绘制", "Preview Weight Paint keymaps"),
    ("TEXTURE_PAINT", "Texture Paint / 纹理绘制", "Preview Texture Paint keymaps"),
    ("POSE", "Pose / 姿态", "Preview Pose keymaps"),
    ("EDIT_ARMATURE", "Edit Armature / 编辑骨架", "Preview Edit Armature keymaps"),
    ("EDIT_CURVE", "Edit Curve / 编辑曲线", "Preview Edit Curve keymaps"),
    ("UV_EDITOR", "UV Editor / UV 编辑器", "Preview UV Editor keymaps (HUD stays in 3D View)"),
    ("GENERIC", "Generic / 通用", "Preview generic 3D View keymaps"),
)

MODE_TO_SPEC = {
    "OBJECT": "OBJECT",
    "EDIT_MESH": "EDIT_MESH",
    "EDIT_CURVE": "EDIT_CURVE",
    "EDIT_SURFACE": "EDIT_CURVE",
    "EDIT_ARMATURE": "EDIT_ARMATURE",
    "POSE": "POSE",
    "SCULPT": "SCULPT",
    "VERTEX_PAINT": "VERTEX_PAINT",
    "WEIGHT_PAINT": "WEIGHT_PAINT",
    "TEXTURE_PAINT": "TEXTURE_PAINT",
}


class KeyHintEntry:
    __slots__ = (
        "uid",
        "keymap",
        "category",
        "keymap_rank",
        "key",
        "key_type",
        "key_display",
        "label",
        "idname",
        "shift",
        "ctrl",
        "alt",
        "oskey",
        "value",
        "search_blob",
        "mode",
        "level",
    )

    def __init__(
        self,
        uid,
        keymap,
        category,
        keymap_rank,
        key,
        key_type,
        key_display,
        label,
        idname,
        shift,
        ctrl,
        alt,
        oskey,
        value,
        search_blob,
        mode,
        level,
    ):
        self.uid = uid
        self.keymap = keymap
        self.category = category
        self.keymap_rank = keymap_rank
        self.key = key
        self.key_type = key_type
        self.key_display = key_display
        self.label = label
        self.idname = idname
        self.shift = shift
        self.ctrl = ctrl
        self.alt = alt
        self.oskey = oskey
        self.value = value
        self.search_blob = search_blob
        self.mode = mode
        self.level = level


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def _log(message, exc=False):
    try:
        print("[KeyHintLite] " + str(message))
        if exc:
            traceback.print_exc()
    except Exception:
        pass


TRANSLATIONS_ZH = {
    # Panels / common
    "Shortcuts": "快捷键",
    "Settings": "设置",
    "Visibility": "显示筛选",
    "Show shortcuts by mode and level": "按模式和等级显示快捷键",
    "Default: Essential only": "默认仅勾选超级常用",
    "All": "全部",
    "Essential": "超级常用",
    "Common": "次常用",
    "Rare": "基本不用",
    "Level": "等级",
    "Object Mode": "物体模式",
    "current": "当前",
    "No shortcuts in the checked visibility levels for this mode.": "当前模式在勾选的显示等级中没有快捷键。",
    "A shortcut shows only if its level and its own checkbox are both checked.": "快捷键需要同时勾选所属等级和自身复选框才会显示。",
    "Individual list: current mode; switch mode/Context to edit another.": "单条列表只显示当前模式；切换模式或使用 Context 覆盖可编辑其他模式。",
    "Showing first %d shortcuts.": "仅显示前 %d 条快捷键。",
    "No shortcuts match the current filter.": "当前筛选没有匹配的快捷键。",
    "HUD Diagnostics": "HUD 诊断",
    "Common (%d)": "常用（%d）",
    "All matching shortcuts are in Common.": "所有匹配的快捷键都已放入常用。",
    "Showing first %d of %d entries. Use search to narrow the list.": "仅显示前 %d / %d 条，请用搜索缩小范围。",
    "No shortcuts match the search.": "没有匹配搜索的快捷键。",
    "Current: ": "当前：",
    "HUD Hotkey": "HUD 快捷键",
    "License: GPL-3.0-or-later.  No binaries, pip packages or network access.": "许可证：GPL-3.0-or-later。不含二进制、pip 包或网络访问。",
    "Pinned shortcuts are not in the current context.": "常用快捷键不在当前上下文中。",
    "Pin shortcuts to place common functions first.": "用 Pin 固定快捷键后，常用项会显示在最前面。",
    "Find": "搜索",
    "HUD": "HUD",
    "HUD Font": "HUD 字体",
    "Position": "位置",
    "HUD View": "HUD 视图",
    "Font": "字体",
    "Font Size": "字号",
    "Line Spacing": "行距",
    "Max Entries": "最大条目",
    "Background Alpha": "背景透明度",
    "Horizontal Margin": "左右边距",
    "Vertical Margin": "上下边距",
    "Reset HUD Defaults": "恢复 HUD 默认值",
    "Top Left": "左上",
    "Top Right": "右上",
    "Bottom Left": "左下",
    "Bottom Right": "右下",
    "Auto (CJK if available)": "自动（优先 CJK）",
    "Default (BLF)": "默认（BLF）",
    "Auto (Current Context)": "自动（当前上下文）",
    "Keymap (Experimental)": "Keymap（实验）",
    "Modal (Manual Start)": "Modal（手动启动）",
    "Manual": "手动",
    "Custom Template": "自定义模板",
    "Shift Shortcuts": "Shift 快捷键",
    "Keymap": "Keymap",
    "Category": "类别",
    "None": "无",
    "Modifier Filtering": "修饰键筛选",
    "Enable Modifier Filtering": "启用修饰键动态筛选",
    "Listener Mode": "监听方式",
    "Manual Filter": "手动筛选",
    "Merge Left/Right Modifiers": "合并左右修饰键",
    "Combo Title": "组合键标题格式",
    "Title Template": "标题模板",
    "Empty State Text": "空状态文本",
    "Hide Unmodified In Combo Mode": "组合键模式下隐藏无修饰键项",
    "Unmodified Only": "仅显示无修饰键",
    "Unmodified Only (No Modifier)": "无修饰键时仅显示单键",
    "No modifier": "无修饰键",
    "No modifier (single keys)": "无修饰键（仅单键）",
    "No unmodified shortcuts in this context.": "当前上下文没有无修饰键快捷键。",
    "Showing single-key shortcuts; hold Ctrl/Shift/Alt for combos.": "当前仅显示无修饰键的单键快捷键；按住 Ctrl/Shift/Alt 可显示组合键。",
    "Context": "上下文",
    "Detected: ": "检测到：",
    "Actual mode: ": "实际模式：",
    "Source: wm.keyconfigs.user / ": "来源：wm.keyconfigs.user / ",
    "Interface Language": "界面语言",
    "unresolved": "未解析",
    "n/a": "无",
    "See console for details": "详情请查看控制台",
    "Keymap": "Keymap",
    "HUD Diagnostics": "HUD 诊断",
    # Main panel
    "Hide HUD": "隐藏 HUD",
    "Show HUD": "显示 HUD",
    "HUD hotkey: ": "HUD 快捷键：",
    "Add-on keymap entry not active. Use the panel button or retry below.": "Addon Keymap 未激活。可使用面板按钮或点击下方重试。",
    "Register HUD Hotkey": "注册 HUD 快捷键",
    "Group By": "分组方式",
    "unavailable": "不可用",
    "Not registered": "未注册",
    "KeyHintLite preferences unavailable": "KeyHintLite 首选项不可用",
    "KeyHintLite: see console for details": "KeyHintLite：详情请查看控制台",
    "Context: ": "上下文：",
    "Mode: ": "模式：",
    "User keyconfig: ": "用户键位配置：",
    "Filter: ": "筛选：",
    "No matching combo; showing unfiltered list (fallback enabled).": "没有匹配的组合键；已回退显示完整列表。",
    "Modifiers": "修饰键",
    "State: ": "状态：",
    "Filtering disabled": "筛选已关闭",
    "None (full list)": "无（完整列表）",
    " (manual)": "（手动）",
    " (modal running)": "（Modal 运行中）",
    " (modal stopped)": "（Modal 已停止）",
    " (keymap listener unavailable)": "（Keymap 监听不可用）",
    "HUD off (listener inactive)": "HUD 已关闭（监听未激活）",
    "Preferences unavailable": "首选项不可用",
    "Keymap listener: ": "Keymap 监听：",
    "not installed": "未安装",
    "installed": "已安装",
    "events received": "已收到事件",
    "waiting for modifier events": "等待修饰键事件",
    "Modal listener is running (PASS_THROUGH).": "Modal 监听正在运行（PASS_THROUGH）。",
    "Start": "启动",
    "Stop": "停止",
    "Experimental: addon items listen for pure LEFT/RIGHT_SHIFT, CTRL and ALT press/release and return PASS_THROUGH. Existing shortcuts are never removed. If the state does not update, switch to Modal or Manual mode.": "实验性：Addon Keymap 监听纯 LEFT/RIGHT_SHIFT、CTRL、ALT 的按下/释放，并返回 PASS_THROUGH。不会删除已有快捷键。若状态不更新，请切换到 Modal 或 Manual。",
    "Auto Start launches the PASS_THROUGH modal listener when the HUD is enabled. The listener can be stopped manually. Esc requests a stop and is also passed through. If it is unreliable in your Blender build, switch to Manual mode.": "启用 HUD 时自动启动 PASS_THROUGH Modal 监听。也可以手动停止；Esc 会请求停止且继续传递。若在你的 Blender 版本中不可靠，请切换到 Manual。",
    "Manual mode is fully deterministic: choose the filter above. It does not detect real modifier keys and is the safe fallback when neither listener works.": "Manual 模式完全确定：直接选择上面的筛选条件。它不检测真实修饰键，是两种监听都不可靠时的安全降级方案。",
    "Modal (Recommended)": "Modal（推荐）",
    "Modal listener is the recommended default.": "Modal 监听是推荐默认模式。",
    "Modal: No modifier (single keys)": "Modal：无修饰键（仅单键）",
    "Modal: Full list": "Modal：完整列表",
    "Auto Start": "自动启动",
    "Auto Start Modal Listener": "自动启动 Modal 监听",
    "Manual: No modifier (single keys)": "手动：无修饰键（仅单键）",
    "Manual: Full list": "手动：完整列表",
    "Pinned": "常用",
    # Diagnostics
    "Draw handler: ": "绘制处理器：",
    "MISSING": "缺失",
    "Draw callback: %d calls, last %.1fs ago": "绘制回调：%d 次，最近 %.1f 秒前",
    "Draw callback: 0 calls (never reached)": "绘制回调：0 次（从未触发）",
    "Last area/region: %s / %s": "最后区域：%s / %s",
    "Last skip: ": "最后跳过原因：",
    "Last error: ": "最后错误：",
    "Font: %d (%s)": "字体：%d（%s）",
    "Reinstall HUD": "重新安装 HUD",
    "Copy": "复制",
    "default": "默认",
    # Contexts (also used in spec.label)
    "Object": "物体",
    "Edit Mesh": "编辑网格",
    "Sculpt": "雕刻",
    "Vertex Paint": "顶点绘制",
    "Weight Paint": "权重绘制",
    "Texture Paint": "纹理绘制",
    "Pose": "姿态",
    "Edit Armature": "编辑骨架",
    "Edit Curve": "编辑曲线",
    "UV Editor": "UV 编辑器",
    "Generic": "通用",
    "OBJECT": "物体",
    "EDIT_MESH": "编辑网格",
    "SCULPT": "雕刻",
    "VERTEX_PAINT": "顶点绘制",
    "WEIGHT_PAINT": "权重绘制",
    "TEXTURE_PAINT": "纹理绘制",
    "POSE": "姿态",
    "EDIT_ARMATURE": "编辑骨架",
    "EDIT_CURVE": "编辑曲线",
    # Categories / HUD
    "Mode": "模式",
    "Viewport": "视口",
    "Global": "全局",
    "Other": "其他",
    "UV": "UV",
    "no match, fallback": "无匹配，已回退",
    "empty": "空",
    "No shortcuts available.": "没有可用快捷键。",
    "No shortcuts are available in this context.": "当前上下文没有可读取的快捷键。",
    "No shortcuts match the search.": "没有匹配搜索的快捷键。",
    "+%d more": "+%d 更多",
    "shortcut%s": "快捷键",
    # Operators / reports
    "Enable the KeyHint HUD first": "请先启用 KeyHint HUD",
    "KeyHint HUD draw handler reinstalled": "KeyHint HUD 绘制处理器已重新安装",
    "Could not install the 3D View HUD draw handler; see console": "无法安装 3D View HUD 绘制处理器，请查看控制台",
    "HUD diagnostics copied to clipboard": "HUD 诊断信息已复制到剪贴板",
    "Could not access clipboard; diagnostics printed to console": "无法访问剪贴板；诊断信息已输出到控制台",
    "Could not create the add-on 3D View keymap.": "无法创建 Addon 3D View Keymap。",
    "Add-on keyconfig unavailable; HUD hotkey not registered.": "Addon 键位配置不可用；HUD 快捷键未注册。",
    "Ctrl+Alt+K is already used in a 3D View/global keymap; HUD hotkey was not registered. Use the panel button or free the combo, then press 'Register HUD Hotkey'.": "Ctrl+Alt+K 已被 3D View/全局 Keymap 使用；HUD 快捷键未注册。可先使用面板按钮，或释放该组合后点击“注册 HUD 快捷键”。",
    "Modifier listener keymap items could not be installed. Use Modal or Manual mode.": "无法安装修饰键监听 Keymap 项。请使用 Modal 或 Manual 模式。",
    "Could not register HUD hotkey: %s": "无法注册 HUD 快捷键：%s",
}


def _tr(text):
    """Translate a UI string according to the add-on's language preference."""
    if _runtime.ui_language == "ZH":
        return TRANSLATIONS_ZH.get(text, text)
    return text


def _is_zh():
    return _runtime.ui_language == "ZH"


def _count_label(count):
    if _is_zh():
        return "%d 个快捷键" % count
    return "%d shortcut%s" % (count, "" if count == 1 else "s")


def _prefs(context=None):
    """Return this add-on's AddonPreferences, or None in unusual startup states."""
    try:
        ctx = context or bpy.context
        addon = ctx.preferences.addons.get(ADDON_ID)
        if addon is not None:
            prefs = addon.preferences
            if prefs is not None:
                _runtime.prefs = prefs
                try:
                    _runtime.ui_language = prefs.ui_language
                except Exception:
                    pass
                return prefs
    except Exception:
        pass
    return _runtime.prefs


def _icon(name, fallback="NONE"):
    """Return a valid icon identifier.

    Icon names differ slightly across Blender versions and a bad icon passed to
    UILayout raises an exception.  Check the RNA enum once and cache the answer.
    """
    cache_key = (name, fallback)
    cached = _runtime.icon_cache.get(cache_key)
    if cached is not None:
        return cached
    result = fallback
    try:
        enum_items = bpy.types.UILayout.bl_rna.functions["label"].parameters[
            "icon"
        ].enum_items
        if enum_items.get(name) is not None:
            result = name
    except Exception:
        result = fallback
    _runtime.icon_cache[cache_key] = result
    return result


def _tag_redraw():
    try:
        wm = bpy.context.window_manager
        for window in wm.windows:
            screen = window.screen
            if not screen:
                continue
            for area in screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    except Exception:
        pass


def _tag_all_redraw():
    try:
        wm = bpy.context.window_manager
        for window in wm.windows:
            screen = window.screen
            if not screen:
                continue
            for area in screen.areas:
                area.tag_redraw()
    except Exception:
        pass


def _invalidate_view():
    _runtime.view_valid = False
    _runtime.view_key = None


def _invalidate_base():
    _runtime.base_valid = False
    _runtime.base_key = None
    _runtime.base_spec = None
    _runtime.base_entries = []
    _runtime.base_sig = None
    _runtime.base_generation += 1
    _invalidate_view()


def _clear_mod_state(tag=True):
    changed = bool(_runtime.held_mods or _runtime.held_sides or _runtime.held_oskey)
    _runtime.held_mods = set()
    _runtime.held_sides = set()
    _runtime.held_oskey = False
    if changed:
        _invalidate_view()
        if tag:
            _tag_redraw()


def _safe_bool(obj, attr):
    try:
        return bool(getattr(obj, attr))
    except Exception:
        return False


def _safe_str(obj, attr, default=""):
    try:
        value = getattr(obj, attr)
        if value is None:
            return default
        return str(value)
    except Exception:
        return default


def _key_label(key_type):
    if not key_type or key_type == "NONE":
        return ""
    key_type = str(key_type)
    if key_type in KEY_LABELS:
        return KEY_LABELS[key_type]
    if key_type.startswith("NUMPAD_"):
        return "Num" + key_type[7:]
    if len(key_type) == 1:
        return key_type.upper()
    return key_type.replace("_", " ").title()


def _oskey_label():
    if sys.platform == "darwin":
        return "Cmd"
    return "OS"


def _mods_compact(shift, ctrl, alt, oskey):
    parts = []
    if ctrl:
        parts.append("Ctrl")
    if shift:
        parts.append("Shift")
    if alt:
        parts.append("Alt")
    if oskey:
        parts.append(_oskey_label())
    return "+".join(parts)


def _key_display(key_type, shift, ctrl, alt, oskey, value="PRESS"):
    main = _key_label(key_type)
    prefix = _mods_compact(shift, ctrl, alt, oskey)
    text = main if not prefix else prefix + "+" + main
    if value and value not in ("PRESS", "ANY"):
        text += " [" + value.lower() + "]"
    return text


def _operator_prop_string(item, prop):
    try:
        props = item.properties
        if props is None:
            return ""
        value = getattr(props, prop)
        if value is None:
            return ""
        return str(value)
    except Exception:
        return ""


def _build_menu_labels():
    mapping = {}
    try:
        stack = list(bpy.types.Menu.__subclasses__())
        seen = set()
        while stack:
            cls = stack.pop()
            if cls in seen:
                continue
            seen.add(cls)
            try:
                stack.extend(cls.__subclasses__())
            except Exception:
                pass
            try:
                menu_id = getattr(cls, "bl_idname", "")
                label = getattr(cls, "bl_label", "")
                if menu_id and label and menu_id not in mapping:
                    mapping[menu_id] = str(label)
            except Exception:
                pass
    except Exception:
        pass
    return mapping


def _menu_label(menu_id):
    if not menu_id:
        return ""
    if _runtime.menu_labels is None:
        _runtime.menu_labels = _build_menu_labels()
        _runtime.menu_labels_time = time.monotonic()
    label = _runtime.menu_labels.get(menu_id, "")
    if not label and time.monotonic() - _runtime.menu_labels_time > 2.0:
        # Menus from newly enabled add-ons may not exist in the first scan.
        _runtime.menu_labels = _build_menu_labels()
        _runtime.menu_labels_time = time.monotonic()
        label = _runtime.menu_labels.get(menu_id, "")
    return label


def _operator_label(item, idname):
    """Read the operation label from the keymap item, never from a lookup table."""
    item_name = _safe_str(item, "name", "").strip()
    if idname in ("wm.call_menu", "wm.call_menu_pie"):
        menu_id = _operator_prop_string(item, "name")
        label = _menu_label(menu_id)
        if label:
            return label
        if menu_id and (not item_name or item_name.lower() in ("call menu", "menu")):
            return menu_id
    if item_name:
        return item_name
    return idname


def _item_signature(item):
    """Fields included in the keyconfig fingerprint (cheap change detection)."""
    menu_prop = ""
    try:
        if _safe_str(item, "idname") in ("wm.call_menu", "wm.call_menu_pie"):
            menu_prop = _operator_prop_string(item, "name")
    except Exception:
        menu_prop = ""
    return (
        _safe_str(item, "idname"),
        _safe_str(item, "name"),
        _safe_str(item, "type"),
        _safe_str(item, "value"),
        _safe_bool(item, "active"),
        _safe_bool(item, "shift"),
        _safe_bool(item, "ctrl"),
        _safe_bool(item, "alt"),
        _safe_bool(item, "oskey"),
        _safe_bool(item, "any"),
        _safe_str(item, "key_modifier", "NONE"),
        menu_prop,
    )


# ---------------------------------------------------------------------------
# Context / keymap discovery
# ---------------------------------------------------------------------------


def _spec_for_context(context, prefs=None):
    override = "AUTO"
    if prefs is not None:
        try:
            override = prefs.context_override
        except Exception:
            override = "AUTO"
    if override and override != "AUTO":
        spec = CONTEXT_SPECS.get(override)
        if spec is not None:
            return spec

    try:
        area = getattr(context, "area", None)
        if area is not None and getattr(area, "type", "") == "IMAGE_EDITOR":
            space = None
            try:
                space = area.spaces.active
            except Exception:
                space = None
            if getattr(space, "mode", "") == "UV":
                return CONTEXT_SPECS["UV_EDITOR"]
    except Exception:
        pass

    mode = _safe_str(context, "mode", "")
    key = MODE_TO_SPEC.get(mode)
    if not key and mode == "EDIT":
        # A few builds/contexts report the generic EDIT enum instead of
        # EDIT_MESH/EDIT_CURVE/etc.  Resolve with the active object type.
        obj = getattr(context, "active_object", None)
        obj_type = _safe_str(obj, "type", "") if obj is not None else ""
        key = {
            "MESH": "EDIT_MESH",
            "CURVE": "EDIT_CURVE",
            "SURFACE": "EDIT_CURVE",
            "ARMATURE": "EDIT_ARMATURE",
        }.get(obj_type)
    if not key and mode.startswith("EDIT_"):
        key = "GENERIC"
    if not key:
        key = "GENERIC"
    return CONTEXT_SPECS.get(key, CONTEXT_SPECS["GENERIC"])


def _is_modal_keymap(km):
    try:
        return bool(km.is_modal)
    except Exception:
        name = _safe_str(km, "name", "").lower()
        return "modal" in name


def _is_relevant_keymap(km, spec):
    try:
        if _is_modal_keymap(km):
            return False
        name = _safe_str(km, "name", "")
        if not name or name.startswith("KeyHintLite") or name.startswith("KeyHint"):
            return False
        region = _safe_str(km, "region_type", "")
        if region not in ("WINDOW", "EMPTY"):
            return False
        space = _safe_str(km, "space_type", "")
        if spec.key == "UV_EDITOR":
            # Do not pull texture-paint keymaps from the Image Editor into the
            # UV context; only the UV/image/viewport/global names are relevant.
            if space == "IMAGE_EDITOR":
                return name in spec.keymap_names
            if space == "EMPTY":
                return name in spec.keymap_names
            return False
        if space == "VIEW_3D":
            return True
        if space == "EMPTY":
            return name in spec.keymap_names
        return False
    except Exception:
        return False


def _keymap_rank(name, spec):
    try:
        return spec.keymap_names.index(name)
    except ValueError:
        return 50
    except Exception:
        return 50


def _iter_relevant_keymaps(kc, spec):
    result = []
    if kc is None:
        return result
    try:
        for km in kc.keymaps:
            if _is_relevant_keymap(km, spec):
                result.append(km)
    except Exception:
        return []
    result.sort(
        key=lambda km: (
            _keymap_rank(_safe_str(km, "name", ""), spec),
            _safe_str(km, "name", "").casefold(),
        )
    )
    return result


def _category_for_keymap(name, spec):
    if name == "Window":
        return "Global"
    if name in ("3D View", "3D View Generic", "View2D"):
        return "Viewport"
    if spec.key == "UV_EDITOR" and name in ("UV Editor", "Image"):
        return "UV"
    if name in spec.mode_keymaps:
        return "Mode"
    return "Other"


def _compute_signature(spec):
    try:
        wm = bpy.context.window_manager
        kc = getattr(wm.keyconfigs, "user", None)
    except Exception:
        return ()
    if kc is None or spec is None:
        return ()
    out = []
    for km in _iter_relevant_keymaps(kc, spec):
        items = []
        try:
            for item in km.keymap_items:
                items.append(_item_signature(item))
        except Exception:
            pass
        out.append((_safe_str(km, "name", ""), tuple(items)))
    return tuple(out)


def _make_entry(km, item, spec):
    try:
        if not _safe_bool(item, "active"):
            return None
        idname = _safe_str(item, "idname", "").strip()
        if not idname or idname.startswith("keyhint."):
            return None
        if _safe_bool(item, "any"):
            return None
        key_type = _safe_str(item, "type", "")
        if not key_type or key_type == "NONE":
            return None
        value = _safe_str(item, "value", "PRESS")
        if value not in ("PRESS", "CLICK", "DOUBLE_CLICK", "ANY"):
            return None
        key_modifier = _safe_str(item, "key_modifier", "NONE")
        # key_modifier creates a less obvious chained shortcut.  It is left out
        # so the key column is never misleading; the count limitation is noted
        # in the UI/documentation.
        if key_modifier and key_modifier != "NONE":
            return None

        shift = _safe_bool(item, "shift")
        ctrl = _safe_bool(item, "ctrl")
        alt = _safe_bool(item, "alt")
        oskey = _safe_bool(item, "oskey")
        main_key = _key_label(key_type)
        if not main_key:
            return None
        key_display = _key_display(key_type, shift, ctrl, alt, oskey, value)
        label = _operator_label(item, idname).strip() or idname
        km_name = _safe_str(km, "name", "")
        category = _category_for_keymap(km_name, spec)
        rank = _keymap_rank(km_name, spec)
        menu_prop = ""
        if idname in ("wm.call_menu", "wm.call_menu_pie"):
            menu_prop = _operator_prop_string(item, "name")
        uid = "|".join(
            (
                km_name,
                idname,
                key_type,
                str(int(shift)),
                str(int(ctrl)),
                str(int(alt)),
                str(int(oskey)),
                value,
                menu_prop,
            )
        )
        search_blob = " ".join(
            (
                key_display,
                main_key,
                label,
                idname,
                km_name,
                category,
                _oskey_label() if oskey else "",
            )
        ).casefold()
        level = _classify_level(key_type, idname)
        mode = spec.key
        return KeyHintEntry(
            uid=uid,
            keymap=km_name,
            category=category,
            keymap_rank=rank,
            key=main_key,
            key_type=key_type,
            key_display=key_display,
            label=label,
            idname=idname,
            shift=shift,
            ctrl=ctrl,
            alt=alt,
            oskey=oskey,
            value=value,
            search_blob=search_blob,
            mode=mode,
            level=level,
        )
    except Exception:
        return None


def _extract_base(spec):
    try:
        wm = bpy.context.window_manager
        kc = getattr(wm.keyconfigs, "user", None)
    except Exception:
        return [], (), "", False
    if kc is None:
        return [], (), "", False

    source = _safe_str(kc, "name", "User")
    entries = []
    signature = []
    seen = set()
    for km in _iter_relevant_keymaps(kc, spec):
        item_sigs = []
        try:
            items_iter = list(km.keymap_items)
        except Exception:
            items_iter = []
        for item in items_iter:
            try:
                item_sigs.append(_item_signature(item))
                entry = _make_entry(km, item, spec)
                if entry is not None and entry.uid not in seen:
                    seen.add(entry.uid)
                    entries.append(entry)
            except Exception:
                continue
        signature.append((_safe_str(km, "name", ""), tuple(item_sigs)))
    return entries, tuple(signature), source, True


def _ensure_base(context):
    prefs = _prefs(context)
    spec = _spec_for_context(context, prefs)
    try:
        wm = context.window_manager
        kc = getattr(wm.keyconfigs, "user", None)
        source = _safe_str(kc, "name", "User") if kc is not None else "Unavailable"
        pointer = 0
        if kc is not None:
            try:
                pointer = int(kc.as_pointer())
            except Exception:
                pointer = 0
    except Exception:
        source = "Unavailable"
        pointer = 0

    base_key = (spec.key, source, pointer)
    if _runtime.base_valid and _runtime.base_key == base_key:
        return

    entries, signature, source2, available = _extract_base(spec)
    if source2:
        source = source2
    _runtime.base_entries = entries
    _runtime.base_sig = signature
    _runtime.base_key = base_key
    _runtime.base_spec = spec
    _runtime.base_valid = True
    _runtime.base_generation += 1
    _runtime.base_source = source
    _runtime.base_available = available
    _invalidate_view()


# ---------------------------------------------------------------------------
# Filtering and modifier state
# ---------------------------------------------------------------------------


def _pinned_uids(prefs):
    if prefs is None:
        return []
    raw = _safe_str(prefs, "pinned", "")
    result = []
    seen = set()
    for line in raw.splitlines():
        line = line.strip()
        if line and line not in seen:
            seen.add(line)
            result.append(line)
    return result


def _pinned_set(prefs):
    return set(_pinned_uids(prefs))


def _effective_combo(prefs):
    if prefs is None:
        return "NONE"
    try:
        if not prefs.dynamic_filter:
            return "NONE"
        if prefs.listener_mode == "MANUAL":
            combo = prefs.manual_combo
            return combo if combo in FILTER_COMBOS else "NONE"
    except Exception:
        return "NONE"
    held = _runtime.held_mods
    if "ctrl" in held and "shift" in held:
        return "CTRL_SHIFT"
    if "shift" in held:
        return "SHIFT"
    if "ctrl" in held:
        return "CTRL"
    if "alt" in held:
        return "ALT"
    return "NONE"


def _entry_matches_combo(entry, combo):
    required = FILTER_COMBOS.get(combo)
    if required is None:
        return True
    return (
        entry.ctrl == required["ctrl"]
        and entry.shift == required["shift"]
        and entry.alt == required["alt"]
        # The requested priority is Ctrl/Shift/Alt only.  Do not silently hide
        # Cmd/OS from a filtered row; those rows stay in the full list.
        and not entry.oskey
    )


def _classify_level(key_type, idname):
    """Heuristic Essential/Common/Rare classification.

    Essential is deliberately narrow: select-all, move/rotate/scale, delete,
    mode switching, and a few global essentials (undo/save).  Everything else
    is Common or Rare and is hidden until the user enables that level.
    """
    if (
        key_type in ESSENTIAL_KEYS
        or idname in ESSENTIAL_IDS
        or any(idname.endswith(suffix) for suffix in ESSENTIAL_ID_SUFFIXES)
    ):
        return "ESSENTIAL"
    if (
        key_type in COMMON_KEYS
        or idname in COMMON_IDS
        or idname.startswith("mesh.extrude_")
    ):
        return "COMMON"
    return "RARE"


def _level_label(level):
    for key, label in VISIBILITY_LEVELS:
        if key == level:
            return label
    return level


def _visibility_tokens(prefs):
    raw = _safe_str(prefs, "visibility", DEFAULT_VISIBILITY)
    return {line.strip() for line in raw.splitlines() if line.strip()}


def _visibility_enabled(prefs, mode, level):
    return ("%s:%s" % (mode, level)) in _visibility_tokens(prefs)


def _set_visibility_token(prefs, mode, level, enabled):
    tokens = _visibility_tokens(prefs)
    token = "%s:%s" % (mode, level)
    if enabled:
        tokens.add(token)
    else:
        tokens.discard(token)
    prefs.visibility = "\n".join(sorted(tokens))
    _invalidate_view()
    _tag_redraw()


def _set_visibility_all(prefs, enabled):
    if enabled:
        tokens = [
            "%s:%s" % (mode_key, level_key)
            for mode_key, _mode_label in VISIBILITY_MODES
            for level_key, _level_label in VISIBILITY_LEVELS
        ]
    else:
        tokens = []
    prefs.visibility = "\n".join(sorted(tokens))
    _invalidate_view()
    _tag_redraw()


LEVEL_KEYS = {key for key, _label in VISIBILITY_LEVELS}


def _parse_overrides(prefs):
    """Parse per-shortcut overrides.

    Line format: mode<TAB>uid<TAB>level<TAB>visible(0/1).  UIDs may contain
    '|', so tab is used as the field separator.
    """
    raw = _safe_str(prefs, "overrides", "")
    result = {}
    for line in raw.splitlines():
        parts = line.split("\t")
        if len(parts) != 4:
            continue
        mode, uid, level, visible = parts
        if not mode or not uid or level not in LEVEL_KEYS:
            continue
        if visible not in ("0", "1"):
            continue
        result[(mode, uid)] = (level, visible == "1")
    return result


def _serialize_overrides(overrides):
    lines = []
    for (mode, uid), (level, visible) in sorted(overrides.items()):
        lines.append("%s\t%s\t%s\t%s" % (mode, uid, level, "1" if visible else "0"))
    return "\n".join(lines)


def _entry_override(entry, overrides):
    return overrides.get((entry.mode, entry.uid))


def _effective_entry_level(entry, overrides):
    override = _entry_override(entry, overrides)
    return override[0] if override is not None else entry.level


def _entry_individual_visible(entry, overrides):
    override = _entry_override(entry, overrides)
    return True if override is None else override[1]


def _entry_is_visible(entry, tokens, overrides):
    level = _effective_entry_level(entry, overrides)
    if ("%s:%s" % (entry.mode, level)) not in tokens:
        return False
    return _entry_individual_visible(entry, overrides)


def _set_entry_override(prefs, mode, uid, level, visible):
    if prefs is None or not mode or not uid or level not in LEVEL_KEYS:
        return
    overrides = _parse_overrides(prefs)
    overrides[(mode, uid)] = (level, bool(visible))
    prefs.overrides = _serialize_overrides(overrides)
    _invalidate_view()
    _tag_redraw()


def _is_unmodified_entry(entry):
    return not (entry.shift or entry.ctrl or entry.alt or entry.oskey)


def _no_modifier_filter_active(prefs):
    if prefs is None:
        return False
    try:
        if not prefs.dynamic_filter or not prefs.unmodified_only:
            return False
    except Exception:
        return False
    return _effective_combo(prefs) == "NONE"


def _side_text(mod, prefs):
    if prefs is not None and _safe_bool(prefs, "merge_sides"):
        return ""
    sides = _runtime.held_sides
    left = "LEFT_" + mod.upper()
    right = "RIGHT_" + mod.upper()
    has_left = left in sides
    has_right = right in sides
    if has_left and not has_right:
        return "Left "
    if has_right and not has_left:
        return "Right "
    return ""


def _combo_mods_text(prefs, combo):
    required = FILTER_COMBOS.get(combo)
    if required is None:
        return ""
    parts = []
    if required["ctrl"]:
        parts.append(_side_text("ctrl", prefs) + "Ctrl")
    if required["shift"]:
        parts.append(_side_text("shift", prefs) + "Shift")
    if required["alt"]:
        parts.append(_side_text("alt", prefs) + "Alt")
    return " + ".join(parts)


def _combo_prefix(prefs, combo):
    mods = _combo_mods_text(prefs, combo)
    if not mods:
        return ""
    style = "PLUS"
    template = "{mods} +"
    try:
        style = prefs.combo_title_format
        template = prefs.combo_title_template or "{mods} +"
    except Exception:
        pass
    if style == "BRACKET":
        return "[" + mods + "]"
    if style == "SENTENCE":
        return mods + " " + _tr("Shortcuts")
    if style == "CUSTOM":
        custom = template.replace("{mods}", mods).strip()
        return custom or (mods + " +")
    return mods + " +"


def _empty_text(prefs, combo, spec, search_text="", empty_reason=""):
    if search_text:
        return _tr("No shortcuts match the search.")
    if empty_reason == "unmodified":
        return _tr("No unmodified shortcuts in this context.")
    if empty_reason == "visibility":
        return _tr("No shortcuts in the checked visibility levels for this mode.")
    if combo in FILTER_COMBOS:
        mods = _combo_mods_text(prefs, combo)
        zh_default = "当前模式没有 {mods} 组合键"
        en_default = "No {mods} shortcuts in this mode"
        template = zh_default if _is_zh() else en_default
        try:
            stored = prefs.empty_text or ""
        except Exception:
            stored = ""
        if stored and stored not in (zh_default, en_default):
            template = stored
        context_label = _tr(spec.label) if spec is not None else ""
        text = (
            template.replace("{mods}", mods)
            .replace("{mode}", context_label)
            .replace("{context}", context_label)
        ).strip()
        return text or (("当前模式没有 " + mods + " 组合键") if _is_zh() else ("No " + mods + " shortcuts in this mode"))
    if spec is not None:
        return _tr("No shortcuts are available in this context.")
    return _tr("No shortcuts available.")


def _sort_entries(entries, pin_order):
    """Pinned/common entries first, in the order the user pinned them."""
    def key(entry):
        rank = pin_order.get(entry.uid)
        if rank is not None:
            return (
                0,
                rank,
                CATEGORY_ORDER.get(entry.category, 9),
                entry.keymap_rank,
                entry.keymap.casefold(),
                entry.key.casefold(),
                entry.label.casefold(),
                entry.idname,
            )
        return (
            1,
            0,
            CATEGORY_ORDER.get(entry.category, 9),
            entry.keymap_rank,
            entry.keymap.casefold(),
            entry.key.casefold(),
            entry.label.casefold(),
            entry.idname,
        )

    return sorted(entries, key=key)


def _ensure_view(context):
    prefs = _prefs(context)
    _ensure_base(context)
    if prefs is None:
        return
    try:
        search_text = prefs.search.strip()
    except Exception:
        search_text = ""
    combo = _effective_combo(prefs)
    try:
        hide_unmodified = bool(prefs.hide_unmodified)
    except Exception:
        hide_unmodified = True
    pins_text = _safe_str(prefs, "pinned", "")
    visibility_text = _safe_str(prefs, "visibility", DEFAULT_VISIBILITY)
    visibility_tokens = _visibility_tokens(prefs)
    overrides_text = _safe_str(prefs, "overrides", "")
    overrides = _parse_overrides(prefs)

    view_key = (
        _runtime.base_generation,
        search_text.casefold(),
        combo,
        bool(prefs.dynamic_filter),
        bool(prefs.unmodified_only),
        hide_unmodified,
        pins_text,
        visibility_text,
        overrides_text,
    )
    if _runtime.view_valid and _runtime.view_key == view_key:
        return

    terms = [t for t in search_text.casefold().split() if t]
    base = _runtime.base_entries
    searched = []
    for entry in base:
        if terms and not all(term in entry.search_blob for term in terms):
            continue
        searched.append(entry)

    view_combo = combo
    fallback = False
    empty_reason = ""
    items = searched

    if combo in FILTER_COMBOS:
        matching = [e for e in searched if _entry_matches_combo(e, combo)]
        if matching:
            items = matching
        elif hide_unmodified:
            items = []
            empty_reason = "combo"
        else:
            # Deliberate, documented fallback: user opted out of strict hiding.
            items = searched
            fallback = True
            empty_reason = "fallback"
    elif _no_modifier_filter_active(prefs):
        # No modifier held: show only single-key shortcuts by default.
        items = [entry for entry in items if _is_unmodified_entry(entry)]
        if not items:
            empty_reason = "search" if search_text else "unmodified"
    elif not items:
        empty_reason = "search" if search_text else "context"

    if items:
        before_visibility = len(items)
        items = [
            entry
            for entry in items
            if _entry_is_visible(entry, visibility_tokens, overrides)
        ]
        if before_visibility and not items:
            empty_reason = "visibility"
            fallback = False

    pin_order = {uid: index for index, uid in enumerate(_pinned_uids(prefs))}
    items = _sort_entries(items, pin_order)

    _runtime.view_entries = items
    _runtime.view_combo = view_combo
    _runtime.view_fallback = fallback
    _runtime.view_empty_reason = empty_reason
    _runtime.view_key = view_key
    _runtime.view_valid = True


def _set_state_from_event(event):
    """Update held modifier state from a KeymapItem/modal event.

    `event.shift/ctrl/alt/oskey` are booleans available on bpy.types.Event.
    Side information comes from event.type and is used only for the optional
    "Left/Right" labels; filtering itself is side-agnostic.
    """
    changed = False
    old_mods = set(_runtime.held_mods)
    old_sides = set(_runtime.held_sides)
    old_oskey = _runtime.held_oskey

    shift = _safe_bool(event, "shift")
    ctrl = _safe_bool(event, "ctrl")
    alt = _safe_bool(event, "alt")
    oskey = _safe_bool(event, "oskey")

    event_type = _safe_str(event, "type", "")
    event_value = _safe_str(event, "value", "")

    new_mods = set()
    if ctrl:
        new_mods.add("ctrl")
    if shift:
        new_mods.add("shift")
    if alt:
        new_mods.add("alt")

    # Modifier release events are authoritative for their own category.  Some
    # Blender versions/event sources can still report the modifier as down on
    # the release event itself, so do not trust the flags alone here.
    if event_type in MOD_KEY_TYPES:
        category = MOD_SIDE_TO_CATEGORY.get(event_type)
        if event_value == "PRESS":
            _runtime.held_sides.add(event_type)
            if category:
                new_mods.add(category)
        elif event_value == "RELEASE":
            _runtime.held_sides.discard(event_type)
            if category and not any(
                MOD_SIDE_TO_CATEGORY.get(side) == category
                for side in _runtime.held_sides
            ):
                new_mods.discard(category)

    # Reconcile stale side entries if a release event was missed.
    for side in list(_runtime.held_sides):
        category = MOD_SIDE_TO_CATEGORY.get(side)
        if category not in new_mods:
            _runtime.held_sides.discard(side)

    _runtime.held_mods = new_mods
    _runtime.held_oskey = oskey

    if new_mods != old_mods or _runtime.held_sides != old_sides or oskey != old_oskey:
        changed = True
    if changed:
        _invalidate_view()
        _tag_redraw()
    return changed


# ---------------------------------------------------------------------------
# Draw handler, timer and HUD fonts
# ---------------------------------------------------------------------------


def _font_candidates():
    result = []
    try:
        base = bpy.utils.system_resource("DATAFILES")
        fonts_dir = os.path.join(base, "fonts")
        if os.path.isdir(fonts_dir):
            for filename in sorted(os.listdir(fonts_dir)):
                low = filename.lower()
                if not low.endswith((".ttf", ".otf")):
                    continue
                if any(
                    token in low
                    for token in (
                        "cjk",
                        "notosanssc",
                        "notosansjp",
                        "sourcehan",
                        "droidsansfallback",
                        "wqy",
                    )
                ):
                    result.append(os.path.join(fonts_dir, filename))
    except Exception:
        pass

    if sys.platform.startswith("win"):
        fonts_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        for filename in ("msyh.ttc", "msyh.ttf", "simhei.ttf", "simsun.ttc"):
            path = os.path.join(fonts_dir, filename)
            if os.path.isfile(path):
                result.append(path)
    elif sys.platform == "darwin":
        for path in (
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/Library/Fonts/Arial Unicode.ttf",
        ):
            if os.path.isfile(path):
                result.append(path)
    else:
        for path in (
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ):
            if os.path.isfile(path):
                result.append(path)

    unique = []
    seen = set()
    for path in result:
        if path not in seen:
            seen.add(path)
            unique.append(path)
    return unique


def _load_hud_font():
    if _runtime.font_attempted:
        return
    _runtime.font_attempted = True
    prefs = _prefs()
    if prefs is not None and _safe_str(prefs, "hud_font", "AUTO") == "DEFAULT":
        _runtime.font_id = 0
        _runtime.font_path = ""
        return
    for path in _font_candidates():
        try:
            font_id = int(blf.load(path))
            if font_id > 0:
                _runtime.font_id = font_id
                _runtime.font_path = path
                _log("HUD font: " + path)
                return
        except Exception:
            continue
    _runtime.font_id = 0
    _log("No CJK-capable HUD font found; using Blender's default BLF font.")


def _ensure_draw_handler():
    if _runtime.draw_handle is not None:
        return
    # Install the handler FIRST.  Font loading is optional and must never be
    # able to prevent the HUD from being registered.
    try:
        handle = bpy.types.SpaceView3D.draw_handler_add(
            _draw_hud, (), "WINDOW", "POST_PIXEL"
        )
        if handle is None:
            raise RuntimeError("draw_handler_add returned None")
        _runtime.draw_handle = handle
        _runtime.draw_handler_fail_time = 0.0
        _log("HUD draw handler installed")
    except Exception:
        _runtime.draw_handle = None
        _runtime.draw_handler_fail_time = time.monotonic()
        _log("Could not add SpaceView3D draw handler:", exc=True)
        return
    try:
        _load_hud_font()
    except Exception:
        _log("HUD font loading failed (using default BLF font):", exc=True)
    _tag_redraw()


def _remove_draw_handler():
    handle = _runtime.draw_handle
    _runtime.draw_handle = None
    if handle is None:
        return
    try:
        bpy.types.SpaceView3D.draw_handler_remove(handle, "WINDOW")
    except Exception:
        pass


def _ensure_refresh_timer():
    if _runtime.refresh_timer_active:
        return
    try:
        if not bpy.app.timers.is_registered(_keyconfig_refresh_timer):
            bpy.app.timers.register(
                _keyconfig_refresh_timer,
                first_interval=KEYCONFIG_REFRESH_INTERVAL,
                persistent=True,
            )
        _runtime.refresh_timer_active = True
    except Exception:
        _runtime.refresh_timer_active = False
        _log("Could not register keyconfig refresh timer:", exc=True)


def _remove_refresh_timer():
    _runtime.refresh_timer_active = False
    try:
        if bpy.app.timers.is_registered(_keyconfig_refresh_timer):
            bpy.app.timers.unregister(_keyconfig_refresh_timer)
    except Exception:
        pass


def _keyconfig_refresh_timer():
    if _runtime.shutting_down:
        _runtime.refresh_timer_active = False
        return None
    prefs = _prefs()
    if prefs is None or not _safe_bool(prefs, "hud_enabled"):
        _runtime.refresh_timer_active = False
        return None
    if not _runtime.base_valid or _runtime.base_spec is None:
        return KEYCONFIG_REFRESH_INTERVAL
    try:
        signature = _compute_signature(_runtime.base_spec)
        if _runtime.base_sig is not None and signature != _runtime.base_sig:
            _invalidate_base()
            _tag_redraw()
    except Exception:
        # A keymap may be edited while this runs; never let the timer die.
        pass
    return KEYCONFIG_REFRESH_INTERVAL


# ---------------------------------------------------------------------------
# Modifier listeners
# ---------------------------------------------------------------------------


def _get_addon_keymap(name, space_type):
    try:
        wm = bpy.context.window_manager
        kc = getattr(wm.keyconfigs, "addon", None)
        if kc is None:
            return None
        km = kc.keymaps.get(name)
        if km is not None:
            return km
        return kc.keymaps.new(name=name, space_type=space_type, region_type="WINDOW")
    except Exception:
        _log("Could not get/create addon keymap '%s':" % name, exc=True)
        return None


def _combo_in_use(key_type, shift, ctrl, alt, oskey, ignore_idname=None):
    """Conservative conflict check used before adding any add-on hotkey."""
    try:
        wm = bpy.context.window_manager
    except Exception:
        return True
    for kc in (
        getattr(wm.keyconfigs, "user", None),
        getattr(wm.keyconfigs, "addon", None),
    ):
        if kc is None:
            continue
        try:
            keymaps = list(kc.keymaps)
        except Exception:
            continue
        for km in keymaps:
            if _is_modal_keymap(km):
                continue
            if _safe_str(km, "region_type", "") not in ("WINDOW", "EMPTY"):
                continue
            if _safe_str(km, "space_type", "") not in ("VIEW_3D", "EMPTY"):
                continue
            try:
                items = list(km.keymap_items)
            except Exception:
                continue
            for item in items:
                if not _safe_bool(item, "active"):
                    continue
                idname = _safe_str(item, "idname", "")
                if not idname or idname.startswith("keyhint."):
                    continue
                if ignore_idname and idname == ignore_idname:
                    continue
                if _safe_str(item, "key_modifier", "NONE") not in ("NONE", ""):
                    continue
                if _safe_str(item, "type", "") != key_type:
                    continue
                if (
                    _safe_bool(item, "shift") == bool(shift)
                    and _safe_bool(item, "ctrl") == bool(ctrl)
                    and _safe_bool(item, "alt") == bool(alt)
                    and _safe_bool(item, "oskey") == bool(oskey)
                ):
                    return True
    return False


def _listener_should_be_active():
    prefs = _prefs()
    if prefs is None:
        return False
    return (
        _safe_bool(prefs, "hud_enabled")
        and _safe_bool(prefs, "dynamic_filter")
        and _safe_str(prefs, "listener_mode") == "KEYMAP"
    )


def _remove_addon_keymap_items(idname):
    """Remove every add-on keymap item with this operator idname."""
    try:
        kc = bpy.context.window_manager.keyconfigs.addon
    except Exception:
        return
    if kc is None:
        return
    try:
        keymaps = list(kc.keymaps)
    except Exception:
        return
    for km in keymaps:
        try:
            items = list(km.keymap_items)
        except Exception:
            continue
        for item in items:
            if _safe_str(item, "idname") == idname:
                try:
                    km.keymap_items.remove(item)
                except Exception:
                    pass


def _remove_listener_keymap():
    items = _runtime.listener_items
    _runtime.listener_items = []
    for km, item in items:
        try:
            km.keymap_items.remove(item)
        except Exception:
            pass
    # Also sweep the add-on keyconfig in case a reference was lost.
    _remove_addon_keymap_items(MOD_LISTENER_OP_ID)
    _runtime.listener_ok = False
    _clear_mod_state()


def _install_listener_keymap():
    if not _listener_should_be_active():
        return
    if _runtime.listener_items:
        return

    km = _get_addon_keymap("3D View", "VIEW_3D")
    if km is None:
        _runtime.listener_ok = False
        _runtime.listener_warning = "Could not create the add-on 3D View keymap."
        return

    added = []
    skipped = []
    errors = []
    for key_type in MOD_KEY_TYPES:
        # A pre-existing pure-modifier binding is never removed or overridden.
        if _combo_in_use(key_type, False, False, False, False):
            skipped.append(key_type)
            continue
        for value in ("PRESS", "RELEASE"):
            try:
                item = km.keymap_items.new(MOD_LISTENER_OP_ID, key_type, value)
                item.active = True
                item.any = False
                item.shift = False
                item.ctrl = False
                item.alt = False
                item.oskey = False
                added.append((km, item))
            except Exception as exc:
                errors.append("%s/%s: %s" % (key_type, value, exc))

    _runtime.listener_items = added
    _runtime.listener_ok = bool(added)
    _runtime.listener_seen = False
    if skipped:
        _runtime.listener_warning = (
            "Existing pure-modifier bindings prevented listener installation for: "
            + ", ".join(skipped)
            + ". Use Modal/Manual mode."
        )
    elif errors:
        _runtime.listener_warning = (
            "Some modifier listener items could not be installed. " + errors[0]
        )
    elif not added:
        _runtime.listener_warning = (
            "Modifier listener keymap items could not be installed. "
            "Use Modal or Manual mode."
        )
    else:
        _runtime.listener_warning = ""
    _clear_mod_state()


def _on_load_post(*_args):
    """Re-assert HUD ownership after a .blend file is loaded.

    Some Blender builds/workspaces can drop Python draw handlers during file
    loading; re-syncing here is harmless if the handler still exists.
    """
    if _runtime.shutting_down:
        return
    try:
        prefs = _prefs()
        if prefs is not None and _safe_bool(prefs, "hud_enabled"):
            # Force a fresh handler after file load; a stale handle is the one
            # thing the normal idempotent path cannot detect.
            _remove_draw_handler()
        _sync_hud()
        _tag_redraw()
    except Exception:
        _log("Could not re-sync HUD after file load:", exc=True)


def _request_modal_stop():
    if _runtime.modal_running:
        _runtime.modal_stop_requested = True


def _invoke_modal_listener_auto():
    context = bpy.context
    window = getattr(context, "window", None)
    if window is not None:
        bpy.ops.keyhint.mod_listener("INVOKE_DEFAULT")
        return
    manager = getattr(context, "window_manager", None)
    windows = list(manager.windows) if manager is not None else []
    if not windows:
        raise RuntimeError("no Blender window available for the modal listener")
    with context.temp_override(window=windows[0]):
        bpy.ops.keyhint.mod_listener("INVOKE_DEFAULT")


def _auto_start_modal_timer():
    if _runtime.shutting_down:
        return None
    prefs = _prefs()
    if prefs is None:
        return None
    if not (
        _safe_bool(prefs, "hud_enabled")
        and _safe_bool(prefs, "dynamic_filter")
        and _safe_str(prefs, "listener_mode") == "MODAL"
        and _safe_bool(prefs, "auto_start_modal")
    ):
        _runtime.auto_modal_attempts = 0
        return None
    if _runtime.modal_running:
        _runtime.auto_modal_attempts = 0
        return None
    _runtime.auto_modal_attempts += 1
    try:
        _invoke_modal_listener_auto()
    except Exception:
        _log("Auto-start modal listener attempt failed:", exc=True)
    if _runtime.modal_running:
        _runtime.auto_modal_attempts = 0
        _log("Modal listener auto-started")
        return None
    if _runtime.auto_modal_attempts < 8:
        return 0.5
    _runtime.auto_modal_attempts = 0
    _log("Could not auto-start the modal listener; use the Start button")
    _tag_redraw()
    return None


def _schedule_modal_autostart():
    prefs = _prefs()
    if prefs is None:
        return
    if not (
        _safe_bool(prefs, "hud_enabled")
        and _safe_bool(prefs, "dynamic_filter")
        and _safe_str(prefs, "listener_mode") == "MODAL"
        and _safe_bool(prefs, "auto_start_modal")
    ):
        return
    if _runtime.modal_running:
        return
    try:
        if bpy.app.timers.is_registered(_auto_start_modal_timer):
            return
        _runtime.auto_modal_attempts = 0
        bpy.app.timers.register(_auto_start_modal_timer, first_interval=0.35)
    except Exception:
        _log("Could not schedule modal listener auto-start:", exc=True)


def _remove_auto_modal_timer():
    try:
        if bpy.app.timers.is_registered(_auto_start_modal_timer):
            bpy.app.timers.unregister(_auto_start_modal_timer)
    except Exception:
        pass
    _runtime.auto_modal_attempts = 0


def _sync_listener_mode():
    prefs = _prefs()
    if prefs is None:
        return
    mode = _safe_str(prefs, "listener_mode", "MODAL")
    enabled = (
        _safe_bool(prefs, "hud_enabled") and _safe_bool(prefs, "dynamic_filter")
    )
    if enabled and mode == "KEYMAP":
        _install_listener_keymap()
        # A modal listener must never coexist with keymap listener items.
        _request_modal_stop()
    else:
        if _runtime.listener_items:
            _remove_listener_keymap()
        if not (enabled and mode == "MODAL"):
            _request_modal_stop()
        if mode == "MANUAL":
            _clear_mod_state()
    if enabled and mode == "MODAL" and _safe_bool(prefs, "auto_start_modal"):
        _schedule_modal_autostart()
    else:
        _remove_auto_modal_timer()


def _sync_hud():
    prefs = _prefs()
    if prefs is None:
        return
    if _safe_bool(prefs, "hud_enabled"):
        _ensure_draw_handler()
        _ensure_refresh_timer()
    else:
        _request_modal_stop()
        _remove_listener_keymap()
        _remove_draw_handler()
        _remove_refresh_timer()
        _clear_mod_state()
    _sync_listener_mode()


# ---------------------------------------------------------------------------
# HUD hotkey (addon keymap)
# ---------------------------------------------------------------------------


def _toggle_item_valid():
    pair = _runtime.toggle_item
    if not pair:
        return False
    try:
        return _safe_str(pair[1], "idname") == TOGGLE_OP_ID
    except Exception:
        return False


def _toggle_item_text():
    pair = _runtime.toggle_item
    if not pair:
        return _tr("Not registered")
    try:
        item = pair[1]
        return _key_display(
            _safe_str(item, "type", ""),
            _safe_bool(item, "shift"),
            _safe_bool(item, "ctrl"),
            _safe_bool(item, "alt"),
            _safe_bool(item, "oskey"),
            "PRESS",
        )
    except Exception:
        return _tr("Not registered")


def _remove_toggle_item():
    _runtime.toggle_item = None
    try:
        kc = bpy.context.window_manager.keyconfigs.addon
    except Exception:
        return
    if kc is None:
        return
    try:
        keymaps = list(kc.keymaps)
    except Exception:
        return
    for km in keymaps:
        try:
            items = list(km.keymap_items)
        except Exception:
            continue
        for item in items:
            if _safe_str(item, "idname") == TOGGLE_OP_ID:
                try:
                    km.keymap_items.remove(item)
                except Exception:
                    pass


def _add_toggle_keymap():
    _runtime.toggle_warning = ""
    _runtime.toggle_item = None
    try:
        kc = bpy.context.window_manager.keyconfigs.addon
    except Exception:
        kc = None
    if kc is None:
        _runtime.toggle_warning = "Add-on keyconfig unavailable; HUD hotkey not registered."
        return False

    # Adopt an existing item first (e.g. after a script reload).
    try:
        keymaps = list(kc.keymaps)
    except Exception:
        keymaps = []
    for km in keymaps:
        try:
            items = list(km.keymap_items)
        except Exception:
            continue
        for item in items:
            if _safe_str(item, "idname") == TOGGLE_OP_ID:
                _runtime.toggle_item = (km, item)
                return True

    if _combo_in_use("K", False, True, True, False):
        _runtime.toggle_warning = (
            "Ctrl+Alt+K is already used in a 3D View/global keymap; "
            "HUD hotkey was not registered. Use the panel button or free the combo, "
            "then press 'Register HUD Hotkey'."
        )
        return False

    km = _get_addon_keymap("3D View", "VIEW_3D")
    if km is None:
        _runtime.toggle_warning = "Could not create the add-on 3D View keymap."
        return False
    try:
        item = km.keymap_items.new(
            TOGGLE_OP_ID, "K", "PRESS", ctrl=True, alt=True
        )
        item.active = True
        _runtime.toggle_item = (km, item)
        return True
    except Exception as exc:
        _runtime.toggle_warning = "Could not register HUD hotkey: %s" % exc
        _log("Could not register HUD hotkey:", exc=True)
        return False


def _remove_all_our_keymap_items():
    _runtime.toggle_item = None
    _runtime.listener_items = []
    try:
        kc = bpy.context.window_manager.keyconfigs.addon
    except Exception:
        return
    if kc is None:
        return
    try:
        keymaps = list(kc.keymaps)
    except Exception:
        return
    for km in keymaps:
        try:
            items = list(km.keymap_items)
        except Exception:
            continue
        for item in items:
            idname = _safe_str(item, "idname")
            if idname.startswith("keyhint."):
                try:
                    km.keymap_items.remove(item)
                except Exception:
                    pass


# ---------------------------------------------------------------------------
# Property update callbacks
# ---------------------------------------------------------------------------


def _cb_hud(self, context):
    try:
        _sync_hud()
    except Exception:
        _log("Error while syncing HUD:", exc=True)
    _tag_redraw()


def _cb_rebuild(self, context):
    _invalidate_base()
    _tag_redraw()


def _cb_view(self, context):
    _invalidate_view()
    _tag_redraw()


def _cb_listener(self, context):
    try:
        _sync_listener_mode()
    except Exception:
        _log("Error while syncing modifier listener:", exc=True)
    _invalidate_view()
    _tag_redraw()


def _cb_auto_modal(self, context):
    if _safe_bool(self, "auto_start_modal"):
        _schedule_modal_autostart()
    else:
        _remove_auto_modal_timer()
    _tag_redraw()


def _cb_visual(self, context):
    _tag_redraw()


def _cb_language(self, context):
    _runtime.ui_language = _safe_str(self, "ui_language", "ZH")
    _tag_all_redraw()


def _cb_font(self, context):
    # Force a fresh font choice on the next HUD draw.  Switching back to AUTO
    # retries the CJK scan; DEFAULT always falls back to Blender's font 0.
    _runtime.font_id = 0
    _runtime.font_path = ""
    _runtime.font_attempted = False
    try:
        if _safe_str(self, "hud_font", "AUTO") == "AUTO":
            _load_hud_font()
        else:
            _runtime.font_attempted = True
    except Exception:
        _log("Could not switch HUD font:", exc=True)
    _tag_redraw()


def _cb_search(self, context):
    _invalidate_view()
    _tag_redraw()


# ---------------------------------------------------------------------------
# Preferences
# ---------------------------------------------------------------------------


class KeyHintPreferences(AddonPreferences):
    bl_idname = ADDON_ID

    ui_language: EnumProperty(
        name="Interface Language",
        description="Language used by the KeyHint sidebar and settings",
        items=(
            ("ZH", "中文", "Chinese interface"),
            ("EN", "English", "English interface"),
        ),
        default="ZH",
        update=_cb_language,
    )

    hud_enabled: BoolProperty(
        name="Show HUD",
        description="Draw the shortcut HUD in the 3D View",
        default=True,
        update=_cb_hud,
    )
    hud_corner: EnumProperty(
        name="Position",
        description="HUD corner inside the 3D View",
        items=(
            ("TOP_LEFT", "Top Left / 左上", ""),
            ("TOP_RIGHT", "Top Right / 右上", ""),
            ("BOTTOM_LEFT", "Bottom Left / 左下", ""),
            ("BOTTOM_RIGHT", "Bottom Right / 右下", ""),
        ),
        default="TOP_LEFT",
        update=_cb_visual,
    )
    hud_area_mode: EnumProperty(
        name="HUD View",
        description="Which 3D View draws the HUD",
        items=(
            ("LARGEST", "Largest View / 最大视图", "Only the largest 3D View"),
            ("ALL", "All 3D Views / 所有 3D 视图", "Every 3D View (one HUD per view)"),
        ),
        default="LARGEST",
        update=_cb_visual,
    )
    font_size: IntProperty(
        name="Font Size",
        description="HUD font size in pixels",
        default=15,
        min=8,
        max=48,
        update=_cb_visual,
    )
    hud_font: EnumProperty(
        name="HUD Font",
        description=(
            "Default uses Blender's built-in BLF font for reliability; Auto tries "
            "to find a CJK-capable font first so Chinese text renders correctly"
        ),
        items=(
            ("AUTO", "Auto (CJK if available) / 自动", "Try Blender/system CJK fonts first"),
            ("DEFAULT", "Default (BLF) / 默认", "Always use Blender's built-in font"),
        ),
        default="AUTO",
        update=_cb_font,
    )
    line_spacing: FloatProperty(
        name="Line Spacing",
        description="Multiplier applied to the HUD font height",
        default=1.30,
        min=1.0,
        max=3.0,
        update=_cb_visual,
    )
    max_items: IntProperty(
        name="Max Entries",
        description="Maximum number of shortcut rows drawn in the HUD",
        default=12,
        min=1,
        max=60,
        update=_cb_visual,
    )
    bg_alpha: FloatProperty(
        name="Background Alpha",
        description="Opacity of the HUD background rectangle (0 disables it)",
        default=0.0,
        min=0.0,
        max=1.0,
        subtype="FACTOR",
        update=_cb_visual,
    )
    margin_x: IntProperty(
        name="Horizontal Margin",
        description="Left/right distance from the 3D View edges in pixels",
        default=75,
        min=0,
        max=2000,
        update=_cb_visual,
    )
    margin_y: IntProperty(
        name="Vertical Margin",
        description="Top/bottom distance from the 3D View edges in pixels",
        default=124,
        min=0,
        max=2000,
        update=_cb_visual,
    )

    search: StringProperty(
        name="Search",
        description="Filter shortcuts by key, operation, idname or keymap",
        default="",
        maxlen=128,
        update=_cb_search,
    )
    group_mode: EnumProperty(
        name="Group By",
        description="Grouping used by the N-panel list",
        items=(
            ("KEYMAP", "Keymap / 按 Keymap", "Group by keymap name"),
            ("CATEGORY", "Category / 按类别", "Group by Operation category"),
            ("NONE", "None / 无", "Flat list"),
        ),
        default="KEYMAP",
        update=_cb_visual,
    )
    context_override: EnumProperty(
        name="Context",
        description="Override the detected context (useful for previewing UV Editor keymaps)",
        items=CONTEXT_OVERRIDE_ITEMS,
        default="AUTO",
        update=_cb_rebuild,
    )

    dynamic_filter: BoolProperty(
        name="Enable Modifier Filtering",
        description="Filter the HUD by the currently held Ctrl/Shift/Alt combination",
        default=True,
        update=_cb_hud,
    )
    unmodified_only: BoolProperty(
        name="Unmodified Only",
        description=(
            "When no Ctrl/Shift/Alt is held, show only shortcuts without modifiers. "
            "Disable to show the full list in the no-modifier state"
        ),
        default=True,
        update=_cb_view,
    )
    listener_mode: EnumProperty(
        name="Listener Mode",
        description="How modifier state is obtained. Modal is the recommended default",
        items=(
            (
                "MODAL",
                "Modal (Auto Start) / Modal（自动）",
                "PASS_THROUGH modal listener; starts automatically and can be stopped manually",
            ),
            (
                "KEYMAP",
                "Keymap (Experimental) / Keymap（实验）",
                "Addon keymap bindings for pure modifier press/release; PASS_THROUGH, no existing hotkeys removed",
            ),
            (
                "MANUAL",
                "Manual / 手动",
                "Choose the filter combination from the panel; no real-time modifier detection",
            ),
        ),
        default="MODAL",
        update=_cb_listener,
    )
    auto_start_modal: BoolProperty(
        name="Auto Start Modal Listener",
        description="Start the PASS_THROUGH Modal listener automatically when the HUD is enabled",
        default=True,
        update=_cb_auto_modal,
    )
    manual_combo: EnumProperty(
        name="Manual Filter",
        description="Modifier combination used while Manual mode is active",
        items=(
            ("NONE", "None / 无", "No modifier filter"),
            ("SHIFT", "Shift", "Shift only"),
            ("CTRL", "Ctrl", "Ctrl only"),
            ("ALT", "Alt", "Alt only"),
            ("CTRL_SHIFT", "Ctrl+Shift", "Ctrl and Shift"),
        ),
        default="NONE",
        update=_cb_view,
    )
    merge_sides: BoolProperty(
        name="Merge Left/Right Modifiers",
        description="Show generic 'Shift/Ctrl/Alt' labels instead of Left/Right prefixes",
        default=True,
        update=_cb_view,
    )
    hide_unmodified: BoolProperty(
        name="Hide Unmodified In Combo Mode",
        description=(
            "While a modifier combination is active and no matching shortcuts exist, "
            "show the empty state. Turn off to fall back to the unfiltered list"
        ),
        default=True,
        update=_cb_view,
    )
    combo_title_format: EnumProperty(
        name="Combo Title",
        description="Format used for the modifier prefix in the HUD title",
        items=(
            ("PLUS", "Shift +", "Ctrl + Shift +"),
            ("BRACKET", "[Shift]", "[Ctrl + Shift]"),
            ("SENTENCE", "Shift Shortcuts / Shift 快捷键", "Ctrl + Shift Shortcuts"),
            ("CUSTOM", "Custom Template / 自定义模板", "Use the template below"),
        ),
        default="PLUS",
        update=_cb_view,
    )
    combo_title_template: StringProperty(
        name="Title Template",
        description="Custom prefix template; {mods} is replaced by the held modifier names",
        default="{mods} +",
        maxlen=128,
        update=_cb_view,
    )
    empty_text: StringProperty(
        name="Empty State Text",
        description=(
            "Shown when no matching combo exists; {mods}, {mode}, {context} are replaced. "
            "Leave empty to use the built-in localized text"
        ),
        default="",
        maxlen=256,
        update=_cb_view,
    )
    pinned: StringProperty(
        name="Pinned Shortcuts",
        description="Internal newline-separated list of pinned shortcut IDs",
        default="",
        maxlen=16384,
        options={"HIDDEN"},
    )
    visibility: StringProperty(
        name="Visibility Tokens",
        description="Internal mode:level visibility tokens; default is Essential only",
        default=DEFAULT_VISIBILITY,
        maxlen=4096,
        options={"HIDDEN"},
        update=_cb_view,
    )
    overrides: StringProperty(
        name="Shortcut Overrides",
        description="Internal per-shortcut level/visible overrides",
        default="",
        maxlen=200000,
        options={"HIDDEN"},
        update=_cb_view,
    )
    manual_default_version: IntProperty(
        name="Listener Default Migration",
        description="Internal marker: one-time migration to Modal auto-start",
        default=0,
        options={"HIDDEN"},
    )

    def draw(self, context):
        _runtime.ui_language = _safe_str(self, "ui_language", "ZH")
        layout = self.layout
        layout.label(text="KeyHintLite", icon=_icon("INFO"))
        _draw_settings(layout, context, self)
        box = layout.box()
        box.label(text=_tr("HUD Hotkey"), icon=_icon("INFO"))
        box.label(
            text=_tr("Current: ") + _toggle_item_text(),
            icon=_icon("CHECKMARK" if _toggle_item_valid() else "ERROR"),
        )
        if _runtime.toggle_warning:
            box.label(text=_runtime.toggle_warning, icon=_icon("ERROR"))
        box.operator(
            "keyhint.register_hotkey",
            text=_tr("Register HUD Hotkey"),
            icon=_icon("FILE_REFRESH"),
        )
        layout.separator()
        layout.label(
            text=_tr("License: GPL-3.0-or-later.  No binaries, pip packages or network access."),
            icon=_icon("INFO"),
        )


# ---------------------------------------------------------------------------
# UI helpers
# ---------------------------------------------------------------------------


def _draw_note(layout, text, icon="NONE"):
    for line in str(text).splitlines():
        layout.label(text=line, icon=_icon(icon))


def _draw_settings(layout, context, prefs):
    box = layout.box()
    box.label(text=_tr("Interface Language"), icon=_icon("INFO"))
    box.prop(prefs, "ui_language", expand=True)

    box = layout.box()
    box.label(text=_tr("HUD"), icon=_icon("INFO"))
    box.prop(prefs, "hud_enabled", text=_tr("Show HUD"))
    box.prop(prefs, "hud_corner", text=_tr("Position"))
    box.prop(prefs, "hud_area_mode", text=_tr("HUD View"))
    box.prop(prefs, "font_size", text=_tr("Font Size"))
    box.prop(prefs, "hud_font", text=_tr("HUD Font"))
    box.prop(prefs, "line_spacing", text=_tr("Line Spacing"))
    box.prop(prefs, "max_items", text=_tr("Max Entries"))
    box.prop(prefs, "bg_alpha", text=_tr("Background Alpha"), slider=True)
    box.prop(prefs, "margin_x", text=_tr("Horizontal Margin"))
    box.prop(prefs, "margin_y", text=_tr("Vertical Margin"))
    box.operator(
        "keyhint.reset_hud_defaults",
        text=_tr("Reset HUD Defaults"),
        icon=_icon("FILE_REFRESH"),
    )

    box = layout.box()
    box.label(text=_tr("Modifier Filtering"), icon=_icon("INFO"))
    box.prop(prefs, "dynamic_filter", text=_tr("Enable Modifier Filtering"))
    box.prop(prefs, "unmodified_only", text=_tr("Unmodified Only"))
    box.prop(prefs, "listener_mode", text=_tr("Listener Mode"))
    if prefs.listener_mode == "MODAL":
        box.label(
            text=_tr("Modal listener is the recommended default."),
            icon=_icon("CHECKMARK"),
        )
        box.prop(prefs, "auto_start_modal", text=_tr("Auto Start"))
    elif prefs.listener_mode == "MANUAL":
        box.prop(prefs, "manual_combo", text=_tr("Manual Filter"), expand=True)
    box.prop(prefs, "merge_sides", text=_tr("Merge Left/Right Modifiers"))
    box.prop(prefs, "combo_title_format", text=_tr("Combo Title"))
    if prefs.combo_title_format == "CUSTOM":
        box.prop(prefs, "combo_title_template", text=_tr("Title Template"))
    box.prop(prefs, "empty_text", text=_tr("Empty State Text"))
    box.prop(prefs, "hide_unmodified", text=_tr("Hide Unmodified In Combo Mode"))

    box = layout.box()
    box.label(text=_tr("Context"), icon=_icon("INFO"))
    box.prop(prefs, "context_override", text=_tr("Context"))
    spec = _spec_for_context(context, prefs)
    box.label(text=_tr("Detected: ") + _tr(spec.label))
    box.label(text=_tr("Actual mode: ") + _tr(_safe_str(context, "mode", "") or "n/a"))
    box.label(
        text=_tr("Source: wm.keyconfigs.user / ")
        + (_runtime.base_source or _tr("unresolved")),
        icon=_icon("INFO"),
    )


def _draw_entry(layout, entry, pins, overrides=None):
    overrides = overrides or {}
    col = layout.column(align=True)
    row = col.row(align=True)
    row.label(text=entry.key_display)
    row.label(text=entry.label)
    pin = row.operator(
        "keyhint.toggle_pin",
        text="",
        icon=_icon("PINNED" if entry.uid in pins else "UNPINNED"),
    )
    pin.uid = entry.uid
    sub = col.row(align=True)
    sub.label(
        text="id: %s   |   Keymap: %s   |   %s: %s"
        % (
            entry.idname,
            entry.keymap,
            _tr("Level"),
            _tr(_level_label(_effective_entry_level(entry, overrides))),
        )
    )


def _group_entries(entries, group_mode):
    if group_mode == "NONE" or not entries:
        return [("", entries)]
    groups = {}
    for entry in entries:
        if group_mode == "CATEGORY":
            key = entry.category
        else:
            key = entry.keymap
        groups.setdefault(key, []).append(entry)

    def sort_key(item):
        label, entries_in_group = item
        if group_mode == "CATEGORY":
            return (CATEGORY_ORDER.get(label, 9), label.casefold())
        rank = min((e.keymap_rank for e in entries_in_group), default=50)
        return (rank, label.casefold())

    return sorted(groups.items(), key=sort_key)


def _modifier_status_text(prefs):
    if prefs is None:
        return _tr("Preferences unavailable")
    if not prefs.hud_enabled:
        return _tr("HUD off (listener inactive)")
    if not prefs.dynamic_filter:
        return _tr("Filtering disabled")
    combo = _effective_combo(prefs)
    if combo == "NONE":
        if prefs.listener_mode == "MODAL":
            if _no_modifier_filter_active(prefs):
                text = _tr("Modal: No modifier (single keys)")
            else:
                text = _tr("Modal: Full list")
            if not _runtime.modal_running:
                text += _tr(" (modal stopped)")
            return text
        if prefs.listener_mode == "MANUAL":
            if _no_modifier_filter_active(prefs):
                return _tr("Manual: No modifier (single keys)")
            return _tr("Manual: Full list")
        if _no_modifier_filter_active(prefs):
            return _tr("No modifier (single keys)")
        return _tr("None (full list)")
    mods = _combo_mods_text(prefs, combo)
    suffix = ""
    if prefs.listener_mode == "MANUAL":
        suffix = _tr(" (manual)")
    elif prefs.listener_mode == "MODAL":
        suffix = _tr(" (modal running)") if _runtime.modal_running else _tr(" (modal stopped)")
    elif not _runtime.listener_ok:
        suffix = _tr(" (keymap listener unavailable)")
    return mods + suffix


def _draw_modifier_controls(layout, prefs):
    box = layout.box()
    box.label(text=_tr("Modifiers"), icon=_icon("INFO"))
    box.label(text=_tr("State: ") + _modifier_status_text(prefs))
    box.prop(prefs, "dynamic_filter", text=_tr("Enable Modifier Filtering"))
    box.prop(prefs, "unmodified_only", text=_tr("Unmodified Only"))
    box.prop(prefs, "listener_mode", text=_tr("Listener Mode"))
    if prefs.listener_mode == "MODAL":
        box.label(
            text=_tr("Modal listener is the recommended default."),
            icon=_icon("CHECKMARK"),
        )
    else:
        box.label(text=_tr("Modal (Recommended)"), icon=_icon("INFO"))

    if prefs.listener_mode == "KEYMAP":
        status = _tr("not installed")
        if _runtime.listener_ok:
            status = _tr("installed")
            if _runtime.listener_seen:
                status += ", " + _tr("events received")
            else:
                status += ", " + _tr("waiting for modifier events")
        box.label(text=_tr("Keymap listener: ") + status, icon=_icon("INFO"))
        if _runtime.listener_warning:
            _draw_note(box, _tr(_runtime.listener_warning), "ERROR")
        _draw_note(
            box,
            _tr(
                "Experimental: addon items listen for pure LEFT/RIGHT_SHIFT, CTRL and ALT "
                "press/release and return PASS_THROUGH. Existing shortcuts are never removed. "
                "If the state does not update, switch to Modal or Manual mode."
            ),
        )
    elif prefs.listener_mode == "MODAL":
        box.prop(prefs, "auto_start_modal", text=_tr("Auto Start"))
        row = box.row(align=True)
        row.enabled = prefs.hud_enabled and prefs.dynamic_filter
        if not _runtime.modal_running:
            row.operator("keyhint.mod_listener", text=_tr("Start"), icon=_icon("PLAY"))
        row.operator(
            "keyhint.modal_stop",
            text=_tr("Stop"),
            icon=_icon("PAUSE"),
        )
        if _runtime.modal_running:
            box.label(
                text=_tr("Modal listener is running (PASS_THROUGH)."),
                icon=_icon("CHECKMARK"),
            )
        _draw_note(
            box,
            _tr(
                "Auto Start launches the PASS_THROUGH modal listener when the HUD is enabled. "
                "The listener can be stopped manually. Esc requests a stop and is also passed "
                "through. If it is unreliable in your Blender build, switch to Manual mode."
            ),
        )
    else:
        box.prop(prefs, "manual_combo", text=_tr("Manual Filter"), expand=True)
        _draw_note(
            box,
            _tr(
                "Manual mode is fully deterministic: choose the filter above. It does not detect "
                "real modifier keys and is the safe fallback when neither listener works."
            ),
        )


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------


class KEYHINT_OT_toggle_hud(Operator):
    bl_idname = "keyhint.toggle_hud"
    bl_label = "Toggle KeyHint HUD"
    bl_description = "Show or hide the KeyHintLite shortcut HUD"

    def execute(self, context):
        prefs = _prefs(context)
        if prefs is None:
            self.report({"ERROR"}, "KeyHintLite preferences are unavailable")
            return {"CANCELLED"}
        prefs.hud_enabled = not prefs.hud_enabled
        _tag_redraw()
        self.report(
            {"INFO"}, "KeyHint HUD " + ("shown" if prefs.hud_enabled else "hidden")
        )
        return {"FINISHED"}


class KEYHINT_OT_refresh(Operator):
    bl_idname = "keyhint.refresh"
    bl_label = "Refresh KeyHint Data"
    bl_description = "Re-read the user keymap and rebuild the shortcut cache"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        _invalidate_base()
        _tag_redraw()
        self.report({"INFO"}, "KeyHint shortcut cache refreshed")
        return {"FINISHED"}


class KEYHINT_OT_reinstall_hud(Operator):
    bl_idname = "keyhint.reinstall_hud"
    bl_label = "Reinstall KeyHint HUD Handler"
    bl_description = "Remove and re-add the SpaceView3D HUD draw handler"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        prefs = _prefs(context)
        if prefs is None or not _safe_bool(prefs, "hud_enabled"):
            self.report({"WARNING"}, "Enable the KeyHint HUD first")
            return {"CANCELLED"}
        _remove_draw_handler()
        _ensure_draw_handler()
        _ensure_refresh_timer()
        _sync_listener_mode()
        _tag_redraw()
        if _runtime.draw_handle is None:
            self.report({"ERROR"}, "Could not install the 3D View HUD draw handler; see console")
            return {"CANCELLED"}
        self.report({"INFO"}, "KeyHint HUD draw handler reinstalled")
        return {"FINISHED"}


class KEYHINT_OT_copy_hud_diagnostics(Operator):
    bl_idname = "keyhint.copy_hud_diagnostics"
    bl_label = "Copy KeyHint HUD Diagnostics"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        prefs = _prefs(context)
        lines = [
            "KeyHintLite HUD diagnostics",
            "Blender: " + _safe_str(bpy.app, "version_string", "unknown"),
            "HUD enabled: " + str(_safe_bool(prefs, "hud_enabled") if prefs else "no prefs"),
            "Draw handler: " + ("installed" if _runtime.draw_handle is not None else "MISSING"),
            "Draw calls: " + str(_runtime.hud_draw_calls),
            "Last area: " + _runtime.hud_last_area,
            "Last region: " + _runtime.hud_last_region,
            "Last skip: " + (_runtime.hud_last_skip or "<none>"),
            "Last error: " + (_runtime.hud_last_error or "<none>"),
            "Font id: " + str(_runtime.font_id),
            "Font path: " + (_runtime.font_path or "<default>"),
        ]
        if prefs is not None:
            lines.extend(
                [
                    "Listener mode: " + _safe_str(prefs, "listener_mode", ""),
                    "Dynamic filter: " + str(_safe_bool(prefs, "dynamic_filter")),
                    "Corner: " + _safe_str(prefs, "hud_corner", ""),
                    "Font size: " + str(_safe_str(prefs, "font_size", "")),
                    "BG alpha: " + str(_safe_str(prefs, "bg_alpha", "")),
                    "Margin X: " + str(_safe_str(prefs, "margin_x", "")),
                    "Margin Y: " + str(_safe_str(prefs, "margin_y", "")),
                ]
            )
        text = "\n".join(lines)
        try:
            context.window_manager.clipboard = text
            self.report({"INFO"}, "HUD diagnostics copied to clipboard")
        except Exception:
            self.report({"WARNING"}, "Could not access clipboard; diagnostics printed to console")
        _log(text)
        return {"FINISHED"}


class KEYHINT_OT_clear_search(Operator):
    bl_idname = "keyhint.clear_search"
    bl_label = "Clear KeyHint Search"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        prefs = _prefs(context)
        if prefs is not None:
            prefs.search = ""
        return {"FINISHED"}


class KEYHINT_OT_toggle_pin(Operator):
    bl_idname = "keyhint.toggle_pin"
    bl_label = "Pin/Unpin Shortcut"
    bl_options = {"INTERNAL"}

    uid: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        prefs = _prefs(context)
        if prefs is None or not self.uid:
            return {"CANCELLED"}
        pins = _pinned_uids(prefs)
        if self.uid in pins:
            pins = [p for p in pins if p != self.uid]
        else:
            pins.append(self.uid)
        prefs.pinned = "\n".join(pins)
        _runtime.pinned_version += 1
        _invalidate_view()
        _tag_redraw()
        return {"FINISHED"}


class KEYHINT_OT_clear_pins(Operator):
    bl_idname = "keyhint.clear_pins"
    bl_label = "Clear Pinned Shortcuts"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        prefs = _prefs(context)
        if prefs is not None:
            prefs.pinned = ""
            _runtime.pinned_version += 1
            _invalidate_view()
            _tag_redraw()
        return {"FINISHED"}


class KEYHINT_OT_toggle_visibility(Operator):
    bl_idname = "keyhint.toggle_visibility"
    bl_label = "Toggle Shortcut Visibility"
    bl_options = {"INTERNAL"}

    mode: StringProperty(options={"HIDDEN"})
    level: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        prefs = _prefs(context)
        if prefs is None or not self.mode or not self.level:
            return {"CANCELLED"}
        tokens = _visibility_tokens(prefs)
        token = "%s:%s" % (self.mode, self.level)
        _set_visibility_token(prefs, self.mode, self.level, token not in tokens)
        return {"FINISHED"}


class KEYHINT_OT_toggle_entry_visible(Operator):
    bl_idname = "keyhint.toggle_entry_visible"
    bl_label = "Toggle Shortcut Visibility"
    bl_options = {"INTERNAL"}

    mode: StringProperty(options={"HIDDEN"})
    uid: StringProperty(options={"HIDDEN"})
    level: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        prefs = _prefs(context)
        if prefs is None or not self.mode or not self.uid:
            return {"CANCELLED"}
        overrides = _parse_overrides(prefs)
        override = overrides.get((self.mode, self.uid))
        current_visible = True if override is None else override[1]
        level = override[0] if override is not None else self.level
        if level not in LEVEL_KEYS:
            return {"CANCELLED"}
        _set_entry_override(prefs, self.mode, self.uid, level, not current_visible)
        return {"FINISHED"}


class KEYHINT_OT_set_entry_level(Operator):
    bl_idname = "keyhint.set_entry_level"
    bl_label = "Set Shortcut Level"
    bl_options = {"INTERNAL"}

    mode: StringProperty(options={"HIDDEN"})
    uid: StringProperty(options={"HIDDEN"})
    level: EnumProperty(
        items=(
            ("ESSENTIAL", "Essential / 超级常用", ""),
            ("COMMON", "Common / 次常用", ""),
            ("RARE", "Rare / 基本不用", ""),
        ),
        default="ESSENTIAL",
    )

    def invoke(self, context, event):
        if not self.mode or not self.uid:
            return {"CANCELLED"}
        return context.window_manager.invoke_props_dialog(self, width=240)

    def draw(self, context):
        self.layout.prop(self, "level", expand=True)

    def execute(self, context):
        prefs = _prefs(context)
        if (
            prefs is None
            or not self.mode
            or not self.uid
            or self.level not in LEVEL_KEYS
        ):
            return {"CANCELLED"}
        overrides = _parse_overrides(prefs)
        override = overrides.get((self.mode, self.uid))
        visible = True if override is None else override[1]
        _set_entry_override(prefs, self.mode, self.uid, self.level, visible)
        return {"FINISHED"}


class KEYHINT_OT_reset_hud_defaults(Operator):
    bl_idname = "keyhint.reset_hud_defaults"
    bl_label = "Reset HUD Defaults"
    bl_description = "Restore the suggested HUD defaults (top-left, 15px, 75/124, no background)"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        prefs = _prefs(context)
        if prefs is None:
            return {"CANCELLED"}
        prefs.hud_enabled = True
        prefs.hud_corner = "TOP_LEFT"
        prefs.hud_area_mode = "LARGEST"
        prefs.font_size = 15
        prefs.hud_font = "AUTO"
        prefs.line_spacing = 1.30
        prefs.max_items = 12
        prefs.bg_alpha = 0.0
        prefs.margin_x = 75
        prefs.margin_y = 124
        _tag_redraw()
        self.report({"INFO"}, "KeyHint HUD defaults restored")
        return {"FINISHED"}


class KEYHINT_OT_set_visibility_all(Operator):
    bl_idname = "keyhint.set_visibility_all"
    bl_label = "Set All Shortcut Visibility"
    bl_options = {"INTERNAL"}

    state: BoolProperty(default=True, options={"HIDDEN"})

    def execute(self, context):
        prefs = _prefs(context)
        if prefs is None:
            return {"CANCELLED"}
        _set_visibility_all(prefs, bool(self.state))
        return {"FINISHED"}


class KEYHINT_OT_register_hotkey(Operator):
    bl_idname = "keyhint.register_hotkey"
    bl_label = "Register HUD Hotkey"
    bl_description = "Re-create the add-on keymap entry for Ctrl+Alt+K"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        _remove_toggle_item()
        ok = _add_toggle_keymap()
        if ok:
            self.report({"INFO"}, "KeyHint HUD hotkey registered: " + _toggle_item_text())
        else:
            self.report(
                {"WARNING"},
                _runtime.toggle_warning or "Could not register KeyHint HUD hotkey",
            )
        _tag_redraw()
        return {"FINISHED" if ok else "CANCELLED"}


class KEYHINT_OT_modal_stop(Operator):
    bl_idname = "keyhint.modal_stop"
    bl_label = "Stop KeyHint Modal Listener"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        _remove_auto_modal_timer()
        if not _runtime.modal_running:
            self.report({"INFO"}, "Modal listener is not running")
            return {"CANCELLED"}
        _runtime.modal_stop_requested = True
        self.report({"INFO"}, "Stopping modal listener...")
        return {"FINISHED"}


class KEYHINT_OT_mod_listener(Operator):
    """Experimental keymap listener used by KEYMAP listener mode.

    It is invoked by pure-modifier keymap items and deliberately returns
    PASS_THROUGH so the original event is not consumed.
    """

    bl_idname = MOD_LISTENER_OP_ID
    bl_label = "KeyHint Modifier Listener"
    bl_options = {"INTERNAL"}

    def invoke(self, context, event):
        if not _listener_should_be_active():
            return {"PASS_THROUGH"}
        _runtime.listener_seen = True
        _set_state_from_event(event)
        return {"PASS_THROUGH"}


class KEYHINT_OT_modal_listener(Operator):
    """Optional PASS_THROUGH modal modifier listener.

    Start is manual by design.  The operator adds an event timer so that a
    stop request from the panel (or from HUD teardown) is serviced even when
    the mouse is stationary.  Non-timer events are returned as PASS_THROUGH.
    """

    bl_idname = "keyhint.mod_listener"
    bl_label = "Start KeyHint Modal Listener"
    bl_options = {"INTERNAL"}

    _timer = None

    @classmethod
    def poll(cls, context):
        return context.window is not None

    def invoke(self, context, event):
        prefs = _prefs(context)
        if prefs is None:
            return {"CANCELLED"}
        if not prefs.hud_enabled or not prefs.dynamic_filter:
            self.report({"WARNING"}, "Enable HUD and modifier filtering first")
            return {"CANCELLED"}
        if prefs.listener_mode != "MODAL":
            self.report({"WARNING"}, "Set Listener Mode to Modal first")
            return {"CANCELLED"}
        if _runtime.modal_running:
            self.report({"INFO"}, "Modal listener is already running")
            return {"CANCELLED"}
        try:
            wm = context.window_manager
            _runtime.modal_stop_requested = False
            _runtime.modal_running = True
            _runtime.modal_instance = self
            self._timer = wm.event_timer_add(0.1, window=context.window)
            _runtime.modal_timer = self._timer
            wm.modal_handler_add(self)
            _set_state_from_event(event)
            _tag_redraw()
            return {"RUNNING_MODAL"}
        except Exception:
            _log("Could not start modal modifier listener:", exc=True)
            self._cleanup(context)
            return {"CANCELLED"}

    def modal(self, context, event):
        if _runtime.modal_stop_requested or _runtime.shutting_down:
            self._cleanup(context)
            return {"CANCELLED"}

        prefs = _prefs(context)
        if (
            prefs is None
            or not _safe_bool(prefs, "hud_enabled")
            or not _safe_bool(prefs, "dynamic_filter")
            or _safe_str(prefs, "listener_mode") != "MODAL"
        ):
            self._cleanup(context)
            return {"CANCELLED"}

        # Timer events do not reliably carry live keyboard modifier state.
        # Only use them for housekeeping; updating from them could clear a
        # genuinely held modifier every 0.1s.
        event_type = _safe_str(event, "type")
        if event_type == "TIMER":
            return {"RUNNING_MODAL"}

        # Esc is a convenient emergency stop, but it is still passed through so
        # the modal listener never becomes a keyboard trap.
        if event_type == "ESC" and _safe_str(event, "value") == "PRESS":
            _runtime.modal_stop_requested = True
            return {"PASS_THROUGH"}

        changed = _set_state_from_event(event)
        if changed:
            _tag_redraw()
        return {"PASS_THROUGH"}

    def _cleanup(self, context):
        if self._timer is not None:
            try:
                context.window_manager.event_timer_remove(self._timer)
            except Exception:
                pass
            self._timer = None
        _runtime.modal_timer = None
        if _runtime.modal_instance is self:
            _runtime.modal_instance = None
        _runtime.modal_running = False
        _runtime.modal_stop_requested = False
        _clear_mod_state()

    def cancel(self, context):
        self._cleanup(context)


# ---------------------------------------------------------------------------
# Panels
# ---------------------------------------------------------------------------


class KEYHINT_PT_main(Panel):
    bl_label = "KeyHint"
    bl_idname = "VIEW3D_PT_keyhint_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "KeyHint"

    def draw(self, context):
        layout = self.layout
        prefs = _prefs(context)
        if prefs is None:
            layout.label(text=_tr("KeyHintLite preferences unavailable"), icon=_icon("ERROR"))
            return
        try:
            _draw_panel_main(layout, context, prefs)
        except Exception:
            _log("Error drawing KeyHint panel:", exc=True)
            layout.label(text=_tr("KeyHintLite: see console for details"), icon=_icon("ERROR"))


class KEYHINT_PT_shortcuts(Panel):
    bl_label = "Shortcuts"
    bl_idname = "VIEW3D_PT_keyhint_shortcuts"
    bl_parent_id = "VIEW3D_PT_keyhint_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "KeyHint"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        _prefs(context)
        self.layout.label(text=_tr("Shortcuts"))

    def draw(self, context):
        layout = self.layout
        prefs = _prefs(context)
        if prefs is None:
            return
        try:
            _draw_shortcut_list(layout, context, prefs)
        except Exception:
            _log("Error drawing KeyHint shortcut list:", exc=True)
            layout.label(text=_tr("See console for details"), icon=_icon("ERROR"))


class KEYHINT_PT_settings(Panel):
    bl_label = "Settings"
    bl_idname = "VIEW3D_PT_keyhint_settings"
    bl_parent_id = "VIEW3D_PT_keyhint_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "KeyHint"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        _prefs(context)
        self.layout.label(text=_tr("Settings"))

    def draw(self, context):
        layout = self.layout
        prefs = _prefs(context)
        if prefs is None:
            return
        try:
            _draw_settings(layout, context, prefs)
        except Exception:
            _log("Error drawing KeyHint settings:", exc=True)
            layout.label(text=_tr("See console for details"), icon=_icon("ERROR"))


class KEYHINT_PT_visibility(Panel):
    bl_label = "Visibility"
    bl_idname = "VIEW3D_PT_keyhint_visibility"
    bl_parent_id = "VIEW3D_PT_keyhint_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "KeyHint"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        _prefs(context)
        self.layout.label(text=_tr("Visibility"))

    def draw(self, context):
        layout = self.layout
        prefs = _prefs(context)
        if prefs is None:
            return
        try:
            _draw_visibility(layout, prefs)
        except Exception:
            _log("Error drawing KeyHint visibility:", exc=True)
            layout.label(text=_tr("See console for details"), icon=_icon("ERROR"))


def _draw_level_checkbox(layout, mode, level, enabled):
    label = _tr(_level_label(level))
    icon = _icon("CHECKBOX_HLT" if enabled else "CHECKBOX_DEHLT")
    if icon == "NONE":
        label = ("[x] " if enabled else "[ ] ") + label
    op = layout.operator(
        "keyhint.toggle_visibility",
        text=label,
        icon=icon,
    )
    op.mode = mode
    op.level = level


def _draw_visibility_entry(layout, entry, overrides):
    effective_level = _effective_entry_level(entry, overrides)
    visible = _entry_individual_visible(entry, overrides)
    icon = _icon("CHECKBOX_HLT" if visible else "CHECKBOX_DEHLT")
    text = ""
    if icon == "NONE":
        text = "[x]" if visible else "[ ]"
    row = layout.row(align=True)
    op = row.operator("keyhint.toggle_entry_visible", text=text, icon=icon)
    op.mode = entry.mode
    op.uid = entry.uid
    op.level = effective_level
    row.label(text="    %s   %s" % (entry.key_display, entry.label))
    op = row.operator(
        "keyhint.set_entry_level",
        text=_tr(_level_label(effective_level)),
        icon=_icon("DOWNARROW_HLT"),
    )
    op.mode = entry.mode
    op.uid = entry.uid
    op.level = effective_level


def _draw_visibility(layout, prefs):
    layout.label(text=_tr("Show shortcuts by mode and level"), icon=_icon("INFO"))
    row = layout.row(align=True)
    op = row.operator("keyhint.set_visibility_all", text=_tr("All"))
    op.state = True
    op = row.operator("keyhint.set_visibility_all", text=_tr("None"))
    op.state = False
    layout.label(text=_tr("Default: Essential only"), icon=_icon("INFO"))
    layout.label(
        text=_tr("A shortcut shows only if its level and its own checkbox are both checked."),
        icon=_icon("INFO"),
    )
    layout.label(text=_tr("Individual list: current mode; switch mode/Context to edit another."), icon=_icon("INFO"))

    tokens = _visibility_tokens(prefs)
    overrides = _parse_overrides(prefs)
    current_mode = _runtime.base_spec.key if _runtime.base_spec is not None else ""
    terms = [term for term in prefs.search.strip().casefold().split() if term]
    current_entries = [
        entry
        for entry in _runtime.base_entries
        if entry.mode == current_mode
        and (not terms or all(term in entry.search_blob for term in terms))
    ]
    shown = 0
    for mode, mode_label in VISIBILITY_MODES:
        box = layout.box()
        label = _tr(mode_label)
        if mode == current_mode:
            label += "  ·  " + _tr("current")
        box.label(text=label, icon=_icon("DOT"))
        for level, _level_name in VISIBILITY_LEVELS:
            enabled = ("%s:%s" % (mode, level)) in tokens
            _draw_level_checkbox(box, mode, level, enabled)
            if mode != current_mode:
                continue
            level_entries = [
                entry
                for entry in current_entries
                if _effective_entry_level(entry, overrides) == level
            ]
            if not level_entries:
                continue
            sub = box.column(align=True)
            for entry in level_entries:
                if shown >= UI_ENTRY_LIMIT:
                    break
                _draw_visibility_entry(sub, entry, overrides)
                shown += 1
        if mode == current_mode and shown >= UI_ENTRY_LIMIT:
            box.label(
                text=_tr("Showing first %d shortcuts.") % shown,
                icon=_icon("INFO"),
            )
    if current_mode and not current_entries:
        layout.label(text=_tr("No shortcuts match the current filter."), icon=_icon("INFO"))


def _draw_hud_diagnostics(layout):
    box = layout.box()
    box.label(text=_tr("HUD Diagnostics"), icon=_icon("INFO"))
    installed = _runtime.draw_handle is not None
    box.label(
        text=_tr("Draw handler: ") + _tr("installed" if installed else "MISSING"),
        icon=_icon("CHECKMARK" if installed else "ERROR"),
    )

    if _runtime.hud_last_draw_time > 0.0:
        age = max(0.0, time.monotonic() - _runtime.hud_last_draw_time)
        box.label(
            text=_tr("Draw callback: %d calls, last %.1fs ago")
            % (_runtime.hud_draw_calls, age),
            icon=_icon("INFO"),
        )
    else:
        box.label(
            text=_tr("Draw callback: 0 calls (never reached)"),
            icon=_icon("ERROR"),
        )

    box.label(
        text=_tr("Last area/region: %s / %s")
        % (_runtime.hud_last_area, _runtime.hud_last_region)
    )
    if _runtime.hud_last_skip:
        box.label(
            text=_tr("Last skip: ") + _runtime.hud_last_skip,
            icon=_icon("INFO"),
        )
    if _runtime.hud_last_error:
        error_lines = _runtime.hud_last_error.strip().splitlines()
        if error_lines:
            box.label(
                text=_tr("Last error: ") + error_lines[-1][:160],
                icon=_icon("ERROR"),
            )

    font_name = os.path.basename(_runtime.font_path) if _runtime.font_path else _tr("default")
    box.label(text=_tr("Font: %d (%s)") % (_runtime.font_id, font_name))
    row = box.row(align=True)
    row.operator(
        "keyhint.reinstall_hud",
        text=_tr("Reinstall HUD"),
        icon=_icon("FILE_REFRESH"),
    )
    row.operator(
        "keyhint.copy_hud_diagnostics",
        text=_tr("Copy"),
        icon=_icon("COPYDOWN"),
    )


def _draw_panel_main(layout, context, prefs):
    # Safety net: if register() ran before AddonPreferences were available, or a
    # draw handler was lost, reinstall it as soon as the N panel is drawn.
    if (
        prefs.hud_enabled
        and _runtime.draw_handle is None
        and time.monotonic() - _runtime.draw_handler_fail_time > 5.0
    ):
        try:
            _sync_hud()
        except Exception:
            _log("Could not reinstall HUD from panel:", exc=True)

    row = layout.row(align=True)
    row.operator(
        "keyhint.toggle_hud",
        text=_tr("Hide HUD" if prefs.hud_enabled else "Show HUD"),
        icon=_icon("HIDE_OFF" if prefs.hud_enabled else "HIDE_ON"),
    )
    row.operator("keyhint.refresh", text="", icon=_icon("FILE_REFRESH"))

    lang_row = layout.row(align=True)
    lang_row.label(text=_tr("Interface Language"))
    lang_row.prop(prefs, "ui_language", text="")

    _ensure_base(context)
    _ensure_view(context)
    spec = _runtime.base_spec or _spec_for_context(context, prefs)
    pinned = _pinned_set(prefs)
    if not _runtime.view_valid:
        _ensure_view(context)
    entries = list(_runtime.view_entries)
    overrides = _parse_overrides(prefs)
    pin_entries = [entry for entry in entries if entry.uid in pinned]

    # Common/pinned functions are deliberately shown before the controls and
    # the long shortcut list.
    if pin_entries:
        box = layout.box()
        head = box.row(align=True)
        head.label(text=_tr("Common (%d)") % len(pin_entries), icon=_icon("PINNED"))
        head.operator("keyhint.clear_pins", text="", icon=_icon("X"))
        for entry in pin_entries:
            _draw_entry(box, entry, pinned, overrides)
    elif not _pinned_uids(prefs):
        layout.label(
            text=_tr("Pin shortcuts to place common functions first."),
            icon=_icon("INFO"),
        )

    hotkey_box = layout.box()
    hotkey_box.label(
        text=_tr("HUD hotkey: ") + _toggle_item_text(),
        icon=_icon("CHECKMARK" if _toggle_item_valid() else "ERROR"),
    )
    if not _toggle_item_valid():
        hotkey_box.label(
            text=_tr("Add-on keymap entry not active. Use the panel button or retry below."),
            icon=_icon("INFO"),
        )
        hotkey_box.operator(
            "keyhint.register_hotkey", text=_tr("Register HUD Hotkey"), icon=_icon("FILE_REFRESH")
        )
    if _runtime.toggle_warning:
        _draw_note(hotkey_box, _tr(_runtime.toggle_warning), "ERROR")

    _draw_hud_diagnostics(layout)

    info = layout.box()
    info.label(text=_tr("Context: ") + _tr(spec.label), icon=_icon("INFO"))
    actual_mode = _safe_str(context, "mode", "") or "n/a"
    info.label(text=_tr("Mode: ") + _tr(actual_mode))
    info.label(text=_tr("User keyconfig: ") + (_runtime.base_source or _tr("unavailable")))
    info.label(text=_tr("Filter: ") + _modifier_status_text(prefs))
    if _no_modifier_filter_active(prefs):
        info.label(
            text=_tr("Showing single-key shortcuts; hold Ctrl/Shift/Alt for combos."),
            icon=_icon("INFO"),
        )
    if _runtime.view_fallback:
        info.label(
            text=_tr("No matching combo; showing unfiltered list (fallback enabled)."),
            icon=_icon("INFO"),
        )

    _draw_modifier_controls(layout, prefs)

    search_box = layout.box()
    search_box.label(text=_tr("Find"), icon=_icon("VIEWZOOM"))
    search_row = search_box.row(align=True)
    search_row.prop(prefs, "search", text="", icon=_icon("VIEWZOOM"))
    search_row.operator("keyhint.clear_search", text="", icon=_icon("X"))
    search_box.prop(prefs, "group_mode", text=_tr("Group By"))

    layout.label(text=_count_label(len(entries)), icon=_icon("INFO"))

    if _runtime.view_empty_reason == "visibility":
        layout.label(
            text=_tr("No shortcuts in the checked visibility levels for this mode."),
            icon=_icon("ERROR"),
        )

    if not pin_entries and _pinned_uids(prefs):
        layout.label(
            text=_tr("Pinned shortcuts are not in the current context."),
            icon=_icon("INFO"),
        )


def _draw_shortcut_list(layout, context, prefs):
    _ensure_base(context)
    _ensure_view(context)
    entries = list(_runtime.view_entries)
    if not entries:
        if prefs.search.strip():
            layout.label(text=_tr("No shortcuts match the search."), icon=_icon("INFO"))
        else:
            spec = _runtime.base_spec or _spec_for_context(context, prefs)
            layout.label(
                text=_empty_text(
                    prefs,
                    _effective_combo(prefs),
                    spec,
                    prefs.search.strip(),
                    _runtime.view_empty_reason,
                ),
                icon=_icon("INFO"),
            )
        return

    pinned = _pinned_set(prefs)
    overrides = _parse_overrides(prefs)
    common = [entry for entry in entries if entry.uid in pinned]
    regular = [entry for entry in entries if entry.uid not in pinned]

    if common:
        common_box = layout.box()
        common_box.label(
            text=_tr("Common (%d)") % len(common),
            icon=_icon("PINNED"),
        )
        for entry in common:
            _draw_entry(common_box, entry, pinned, overrides)
        layout.separator()

    capped = regular[:UI_ENTRY_LIMIT]
    groups = _group_entries(capped, prefs.group_mode)
    for label, group_entries in groups:
        if label:
            layout.label(
                text="%s (%d)" % (_tr(label), len(group_entries)), icon=_icon("DOT")
            )
        for entry in group_entries:
            _draw_entry(layout, entry, pinned, overrides)

    if len(regular) > len(capped):
        layout.label(
            text=_tr("Showing first %d of %d entries. Use search to narrow the list.")
            % (len(capped), len(regular)),
            icon=_icon("INFO"),
        )
    if not regular and common:
        layout.label(text=_tr("All matching shortcuts are in Common."), icon=_icon("INFO"))


# ---------------------------------------------------------------------------
# HUD drawing
# ---------------------------------------------------------------------------


def _get_rect_shader():
    if _runtime.rect_shader is not None:
        return _runtime.rect_shader
    if gpu is None or batch_for_shader is None:
        return None
    for shader_name in ("2D_UNIFORM_COLOR", "UNIFORM_COLOR"):
        try:
            _runtime.rect_shader = gpu.shader.from_builtin(shader_name)
            return _runtime.rect_shader
        except Exception:
            continue
    return None


def _draw_rect(x, y, width, height, color):
    if width <= 0.0 or height <= 0.0:
        return
    shader = _get_rect_shader()
    if shader is None:
        return
    try:
        coords = (
            (x, y),
            (x + width, y),
            (x + width, y + height),
            (x, y),
            (x + width, y + height),
            (x, y + height),
        )
        batch = batch_for_shader(shader, "TRIS", {"pos": coords})
        gpu.state.blend_set("ALPHA")
        shader.bind()
        shader.uniform_float("color", color)
        batch.draw(shader)
        gpu.state.blend_set("NONE")
    except Exception:
        try:
            gpu.state.blend_set("NONE")
        except Exception:
            pass
        # Background is optional; text-only HUD remains usable.
        _runtime.rect_shader = None


def _measure(font_id, text):
    try:
        return float(blf.dimensions(font_id, text)[0])
    except Exception:
        return 0.0


def _fit_text(font_id, text, max_width):
    if not text or max_width <= 0.0:
        return ""
    try:
        if _measure(font_id, text) <= max_width:
            return text
        suffix = "..."
        low = 0
        high = len(text)
        while low < high:
            mid = (low + high + 1) // 2
            candidate = text[:mid] + suffix
            if _measure(font_id, candidate) <= max_width:
                low = mid
            else:
                high = mid - 1
        return text[:low] + suffix if low > 0 else ""
    except Exception:
        return text[: max(0, int(max_width / 7.0))]


def _find_window_region(area):
    if area is None:
        return None
    try:
        for candidate in area.regions:
            if getattr(candidate, "type", "") == "WINDOW":
                try:
                    if candidate.width > 0 and candidate.height > 0:
                        return candidate
                except Exception:
                    continue
    except Exception:
        pass
    return None


def _hud_target_area(context, prefs=None):
    """Return the single 3D area chosen for the HUD, or None for 'all views'."""
    prefs = prefs or _prefs(context)
    mode = _safe_str(prefs, "hud_area_mode", "LARGEST")
    if mode == "ALL":
        return None
    screen = getattr(context, "screen", None)
    if screen is None:
        try:
            screen = context.window.screen
        except Exception:
            screen = None
    if screen is None:
        return None
    try:
        areas = [area for area in screen.areas if getattr(area, "type", "") == "VIEW_3D"]
    except Exception:
        return None
    if not areas:
        return None
    try:
        return max(
            areas,
            key=lambda area: (
                max(0, area.width) * max(0, area.height),
                -area.x,
                -area.y,
            ),
        )
    except Exception:
        return areas[0]


def _region_matches_area(region, area):
    target_region = _find_window_region(area)
    if target_region is None:
        return True
    if region is None:
        return False
    try:
        if region.as_pointer() == target_region.as_pointer():
            return True
    except Exception:
        pass
    try:
        return (
            region.x,
            region.y,
            region.width,
            region.height,
        ) == (
            target_region.x,
            target_region.y,
            target_region.width,
            target_region.height,
        )
    except Exception:
        return False


def _find_any_view3d_region(context):
    """Last-resort context recovery for draw-handler quirks."""
    try:
        wm = context.window_manager
        for window in wm.windows:
            screen = window.screen
            if screen is None:
                continue
            for area in screen.areas:
                if getattr(area, "type", "") != "VIEW_3D":
                    continue
                region = _find_window_region(area)
                if region is not None:
                    return area, region
    except Exception:
        pass
    return None, None


def _blf_set_size(font_id, font_size):
    """Set BLF size across 4.x/5.x signatures.  False means BLF is unusable."""
    try:
        blf.size(font_id, font_size)
        return True
    except TypeError:
        try:
            blf.size(font_id, font_size, 72)
            return True
        except Exception:
            return False
    except Exception:
        return False


def _draw_hud():
    # These diagnostics are shown in the N panel.  They are deliberately
    # updated even when the callback returns early.
    _runtime.hud_draw_calls += 1
    _runtime.hud_last_draw_time = time.monotonic()
    _runtime.hud_last_skip = ""
    _runtime.hud_last_error = ""
    try:
        context = bpy.context
        area = getattr(context, "area", None)
        region = getattr(context, "region", None)
        _runtime.hud_last_area = getattr(area, "type", "<none>")
        _runtime.hud_last_region = getattr(region, "type", "<none>")
        if _runtime.hud_draw_calls == 1:
            _log(
                "First HUD draw callback: area=%s region=%s"
                % (_runtime.hud_last_area, _runtime.hud_last_region)
            )

        prefs = _prefs(context)
        if prefs is None or not _safe_bool(prefs, "hud_enabled"):
            _runtime.hud_last_skip = "preferences unavailable or HUD disabled"
            return

        # A draw handler registered on SpaceView3D is only called while a 3D
        # view draws.  Do NOT require context.area.type here: depending on the
        # Blender version/window layout the context can be weaker inside a draw
        # callback.  Region dimensions are the only thing the HUD truly needs.
        if region is None or getattr(region, "type", "") != "WINDOW":
            fallback_region = _find_window_region(area)
            if fallback_region is None:
                area, fallback_region = _find_any_view3d_region(context)
            if fallback_region is not None:
                region = fallback_region
                _runtime.hud_last_area = getattr(area, "type", "<none>")
                _runtime.hud_last_region = "WINDOW(fallback)"
            else:
                _runtime.hud_last_skip = "context region is not a WINDOW region"
                return
        try:
            width = float(region.width)
            height = float(region.height)
        except Exception:
            width = height = 0.0
        if width <= 0.0 or height <= 0.0:
            _runtime.hud_last_skip = "no usable WINDOW region"
            return

        # By default draw only in the largest 3D View, so split viewports do
        # not show multiple HUD copies at the same time.
        target_area = _hud_target_area(context, prefs)
        if target_area is not None and not _region_matches_area(region, target_area):
            _runtime.hud_last_skip = "not target 3D view"
            return

        _ensure_base(context)
        _ensure_view(context)
        _draw_hud_impl(context, prefs, region)
        _runtime.hud_last_font = _runtime.font_id
    except Exception:
        now = time.monotonic()
        _runtime.hud_last_skip = "draw exception (see console)"
        text = traceback.format_exc()
        _runtime.hud_last_error = text
        if now - _runtime.last_draw_error > 3.0:
            _runtime.last_draw_error = now
            _runtime.last_draw_error_text = text
            _log("HUD draw error (HUD remains installed):", exc=True)


def _draw_hud_impl(context, prefs, region):
    font_id = _runtime.font_id or 0
    font_size = max(8, int(prefs.font_size))

    if not _blf_set_size(font_id, font_size):
        # A loaded CJK font can be unusable on some builds (notably certain
        # .ttc collections).  Fall back to Blender's built-in font rather than
        # silently drawing nothing.
        if font_id != 0:
            font_id = 0
            _runtime.font_id = 0
            if not _blf_set_size(font_id, font_size):
                _runtime.hud_last_skip = "BLF size failed for default font"
                return
        else:
            _runtime.hud_last_skip = "BLF size failed for default font"
            return

    # Some .ttc system fonts load with a valid-looking id but measure/draw as
    # zero.  Detect that and fall back to Blender's built-in font.
    if font_id != 0 and _measure(font_id, "A") <= 0.0:
        font_id = 0
        _runtime.font_id = 0
        if not _blf_set_size(font_id, font_size):
            _runtime.hud_last_skip = "BLF fallback font failed"
            return
    _runtime.hud_last_font = font_id

    line_h = max(float(font_size) + 2.0, float(font_size) * float(prefs.line_spacing))
    pad = max(6.0, float(font_size) * 0.60)
    gap = max(6.0, float(font_size) * 0.65)
    try:
        margin_x = max(0.0, float(prefs.margin_x))
        margin_y = max(0.0, float(prefs.margin_y))
    except Exception:
        margin_x = margin_y = 18.0
    # Keep enough room for the HUD itself; large configured margins are clamped
    # to the viewport instead of letting the HUD disappear off-screen.
    margin_x = min(margin_x, max(0.0, (region.width - 260.0) * 0.5))
    margin_y = min(margin_y, max(0.0, (region.height - 120.0) * 0.5))

    combo = _runtime.view_combo
    fallback = _runtime.view_fallback
    search_text = prefs.search.strip()
    spec = _runtime.base_spec or _spec_for_context(context, prefs)
    entries = _runtime.view_entries
    max_items = max(1, int(prefs.max_items))
    # Do not let a large Max Entries value draw the HUD off the viewport.
    rows_by_height = int(
        max(1.0, (region.height - margin_y * 2.0 - pad * 2.0 - line_h * 2.0) / line_h)
    )
    max_items = max(1, min(max_items, rows_by_height))

    visible = entries[:max_items]
    remaining = max(0, len(entries) - len(visible))

    rows = []
    for entry in visible:
        if combo in FILTER_COMBOS and not fallback:
            key_text = entry.key
        else:
            key_text = entry.key_display
        rows.append((key_text, entry.label))
    if remaining:
        rows.append(("", _tr("+%d more") % remaining))

    title = "KeyHint"
    if combo in FILTER_COMBOS:
        prefix = _combo_prefix(prefs, combo)
        if prefix:
            title += "  |  " + prefix
    elif _no_modifier_filter_active(prefs):
        title += "  |  " + _tr("No modifier")
    if search_text:
        title += "  |  " + search_text

    meta_parts = [_tr(spec.label)]
    meta_parts.append(_count_label(len(entries)))
    if combo in FILTER_COMBOS and fallback:
        meta_parts.append(_tr("no match, fallback"))
    if combo in FILTER_COMBOS and not entries and not fallback:
        meta_parts.append(_tr("empty"))
    meta = "  |  ".join(meta_parts)

    if not rows:
        rows = [
            (
                "",
                _empty_text(
                    prefs,
                    combo,
                    spec,
                    search_text,
                    _runtime.view_empty_reason,
                ),
            )
        ]

    max_window_width = max(80.0, region.width - margin_x * 2.0)
    max_bg_width = min(HUD_MAX_WIDTH, max_window_width)
    if max_bg_width < 100.0:
        _runtime.hud_last_skip = "3D View region too narrow"
        return

    key_width = 0.0
    label_width = 0.0
    for key_text, label in rows:
        key_width = max(key_width, _measure(font_id, key_text))
        label_width = max(label_width, _measure(font_id, label))

    # Cap the key column to 40% of the available width, then fit labels.
    key_width = min(key_width, max_bg_width * 0.40)
    label_avail = max(30.0, max_bg_width - pad * 2.0 - key_width - gap)
    fitted_rows = []
    for key_text, label in rows:
        fitted_rows.append(
            (
                _fit_text(font_id, key_text, key_width),
                _fit_text(font_id, label, label_avail),
            )
        )
    rows = fitted_rows

    content_width = key_width + gap + label_avail
    title_width = _measure(font_id, title)
    meta_width = _measure(font_id, meta)
    natural_width = max(title_width, meta_width, content_width) + pad * 2.0
    bg_width = min(max_bg_width, max(190.0, natural_width))

    text_avail = max(20.0, bg_width - pad * 2.0)
    title = _fit_text(font_id, title, text_avail)
    meta = _fit_text(font_id, meta, text_avail)
    label_avail = max(20.0, bg_width - pad * 2.0 - key_width - gap)
    rows = [
        (_fit_text(font_id, key_text, key_width), _fit_text(font_id, label, label_avail))
        for key_text, label in rows
    ]

    total_lines = 2 + max(1, len(rows))
    bg_height = total_lines * line_h + pad * 2.0
    corner = prefs.hud_corner
    is_left = corner.endswith("LEFT")
    is_top = corner.startswith("TOP")
    x = margin_x if is_left else region.width - margin_x - bg_width
    y_top = region.height - margin_y if is_top else margin_y + bg_height
    y_bottom = y_top - bg_height

    try:
        alpha = max(0.0, min(1.0, float(prefs.bg_alpha)))
    except Exception:
        alpha = 0.68
    if alpha > 0.001:
        _draw_rect(
            x,
            y_bottom,
            bg_width,
            bg_height,
            (0.035, 0.045, 0.065, alpha),
        )

    text_x = x + pad
    baseline = y_top - pad - font_size
    title_color = (1.0, 1.0, 1.0, 0.96)
    meta_color = (0.68, 0.76, 0.90, 0.95)
    key_color = (1.0, 0.80, 0.36, 1.0)
    label_color = (0.92, 0.94, 1.0, 0.98)
    empty_color = (0.82, 0.82, 0.82, 0.95)

    try:
        blf.color(font_id, *title_color)
        blf.position(font_id, text_x, baseline, 0)
        blf.draw(font_id, title)
        baseline -= line_h

        blf.color(font_id, *meta_color)
        blf.position(font_id, text_x, baseline, 0)
        blf.draw(font_id, meta)
        baseline -= line_h

        for key_text, label in rows:
            if key_text:
                blf.color(font_id, *key_color)
                blf.position(font_id, text_x, baseline, 0)
                blf.draw(font_id, key_text)
                blf.color(font_id, *label_color)
                blf.position(font_id, text_x + key_width + gap, baseline, 0)
                blf.draw(font_id, label)
            else:
                blf.color(font_id, *empty_color)
                blf.position(font_id, text_x, baseline, 0)
                blf.draw(font_id, label)
            baseline -= line_h
    except Exception:
        # A BLF failure should never take Blender down with it.
        _runtime.hud_last_skip = "BLF text draw failed"
        _runtime.hud_last_error = traceback.format_exc()
        return


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


_CLASSES = (
    KeyHintPreferences,
    KEYHINT_OT_toggle_hud,
    KEYHINT_OT_refresh,
    KEYHINT_OT_reinstall_hud,
    KEYHINT_OT_copy_hud_diagnostics,
    KEYHINT_OT_clear_search,
    KEYHINT_OT_toggle_pin,
    KEYHINT_OT_clear_pins,
    KEYHINT_OT_toggle_visibility,
    KEYHINT_OT_set_visibility_all,
    KEYHINT_OT_toggle_entry_visible,
    KEYHINT_OT_set_entry_level,
    KEYHINT_OT_reset_hud_defaults,
    KEYHINT_OT_register_hotkey,
    KEYHINT_OT_modal_stop,
    KEYHINT_OT_mod_listener,
    KEYHINT_OT_modal_listener,
    KEYHINT_PT_main,
    KEYHINT_PT_shortcuts,
    KEYHINT_PT_visibility,
    KEYHINT_PT_settings,
)


def register():
    _runtime.shutting_down = False
    _runtime.icon_cache = {}
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    _runtime.registered = True
    try:
        handlers = bpy.app.handlers.load_post
        if _on_load_post not in handlers:
            handlers.append(_on_load_post)
    except Exception:
        pass

    # One-time migration: Modal auto-start is the new default and must also
    # apply to existing preference files (Keymap, Manual, or manual-start Modal).
    try:
        prefs = _prefs()
        if prefs is not None and int(prefs.manual_default_version) < 2:
            prefs.manual_default_version = 2
            prefs.listener_mode = "MODAL"
            prefs.auto_start_modal = True
    except Exception:
        _log("Could not apply Modal auto-start migration:", exc=True)

    # Remove stale add-on keymap entries left behind by a failed reload before
    # creating exactly one toggle entry and the optional listener entries.
    _remove_all_our_keymap_items()
    _add_toggle_keymap()
    try:
        _sync_hud()
    except Exception:
        _log("Initial HUD synchronization failed:", exc=True)


def unregister():
    _runtime.shutting_down = True
    _runtime.modal_stop_requested = True
    _remove_auto_modal_timer()

    try:
        handlers = bpy.app.handlers.load_post
        while _on_load_post in handlers:
            handlers.remove(_on_load_post)
    except Exception:
        pass

    # Ask a running modal operator to stop, then remove its timer if possible.
    instance = _runtime.modal_instance
    if instance is not None:
        try:
            instance._cleanup(bpy.context)
        except Exception:
            pass
    if _runtime.modal_timer is not None:
        try:
            bpy.context.window_manager.event_timer_remove(_runtime.modal_timer)
        except Exception:
            pass

    _remove_listener_keymap()
    _remove_draw_handler()
    _remove_refresh_timer()
    _remove_all_our_keymap_items()
    _clear_mod_state(tag=False)

    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass

    _runtime.registered = False
    _runtime.modal_running = False
    _runtime.modal_instance = None
    _runtime.modal_timer = None
    _runtime.modal_stop_requested = False
    _runtime.rect_shader = None
    _runtime.prefs = None
    _invalidate_base()


if __name__ == "__main__":
    register()
