# KeyHintLite 参考文档

> 本文档是完整参考：功能细节、实现边界、安装排错、已知限制、测试清单和版本历史。
> 面向用户的简洁说明、特点与快速使用请看 [README.md](README.md)。

KeyHintLite 是一个单文件 Blender 插件：在 3D View 的 HUD 和 N 面板中显示**当前上下文可用的真实快捷键**，并支持按住 Ctrl/Shift/Alt 动态筛选 HUD。

- 目标版本：Blender **4.2 LTS** 为主，代码对 4.5/5.x 采用保守写法。
- 读取来源：`bpy.context.window_manager.keyconfigs.user.keymaps`，不是硬编码默认键位。
- 许可证：GPL-3.0-or-later。
- 不含 `.dll`/`.so`，不联网，不依赖 pip，不执行任意 Python 字符串。

> 本插件**未在 Blender 中实际运行验证过**。仓库中完成的是 Python 语法编译检查，以及对快捷键读取、筛选、事件状态和 HUD 文本布局的纯 Python mock 测试。Blender API 与交互点仍需按本文末尾的清单在 Blender 内验证。

## 1.7.0 序列移除 + Modal 自动监听默认

- 已**完全移除**序列提示（Sequence Hints / Sequence Listener / modal map 推断相关代码和 UI），对应 HUD、主面板和快捷键都没有了。
- `Listener Mode` 默认改为 **Modal (Auto Start) / Modal（自动）**，并排在选项第一位。
- HUD 开启时自动启动一个 PASS_THROUGH Modal 监听器；不需要再点 Start。
- 旧配置会执行一次迁移：把 Listener Mode 设为 Modal，并开启 Auto Start（隐藏迁移标记，避免每次重启覆盖用户后续选择）。
- 主面板和 Settings 的 Modifiers 区域会突出显示 **Modal listener is the recommended default. / Modal 监听是推荐默认模式。**
- 保留 `Auto Start` 复选框；关闭后可手动 Start/Stop。
- `Keymap (Experimental)` 和 `Manual` 仍保留作为降级方案。
- 如果 Blender 窗口/上下文导致自动启动失败，仍可点 Start 手动启动。

## 1.5.0 单条快捷键控制

### 单条快捷键显示/隐藏与改级

`Visibility` 面板在等级勾选下方增加**当前模式**的单条快捷键列表：

- 每条快捷键前有独立复选框，可单独隐藏/显示。
- 每行右侧有当前等级按钮，点击后弹出 `Essential / Common / Rare` 选择，可把该快捷键调整到其他等级。
- 显示条件是：**所属等级复选框开启 + 该快捷键自身复选框开启**。
- 单条设置按稳定快捷键 ID 保存；移动等级后它会出现在新等级分组下。
- 单条列表只显示当前模式。需要编辑其他模式时，切换 Object/Edit 等实际模式，或使用 `Context` 覆盖预览该模式。

## 1.4.0 HUD 单视图与默认值

- **默认只在一个 3D View 绘制 HUD**：新增 `HUD View` 设置，默认 `Largest View / 最大视图`；分割出多个 3D 视图时，只在面积最大的那个绘制，避免同时出现多个 HUD。
- `HUD View = All 3D Views / 所有 3D 视图` 可恢复旧行为（每个 3D 视图各一个 HUD）。
- 新增 **Reset HUD Defaults / 恢复 HUD 默认值** 按钮，恢复为截图建议值：
  - 位置：Top Left / 左上
  - 字号：15
  - HUD 字体：Auto
  - 行距：1.30
  - 最大条目：12
  - 背景透明度：0.00
  - 左右边距：75
  - 上下边距：124
  - HUD View：Largest View
- 以上同时作为新安装的默认值。已有配置文件不会被自动覆盖；如旧值不同，点击 Reset HUD Defaults 即可应用。

## 1.3.0 快捷键等级与显示筛选

新增 `Visibility / 显示筛选` 子面板（默认收起）：

- **先按模式分组**：Object Mode、Edit Mesh、Sculpt、Vertex Paint、Weight Paint、Texture Paint、Pose、Edit Armature、Edit Curve、UV Editor、Generic。
- **每个模式下面分三级**：
  - **Essential / 超级常用**
  - **Common / 次常用**
  - **Rare / 基本不用**
- 每个等级前是复选框（勾选/取消），控制当前模式中该等级的快捷键是否显示。
- **默认只勾选每个模式的 Essential**；Common 和 Rare 默认不显示。
- 顶部有 `All / 全部` 和 `None / 无`，可一次勾选/取消所有模式与等级。
- 当前模式会在模式标题旁标出 `current / 当前`。
- 快捷键列表每一项的第二行会显示 `Level / 等级`，便于确认分类。

### 默认等级如何判定

这是**启发式分类**，不是自动学习：

- Essential 主要按真实操作和常用键位识别：`A`（全选）、`G/R/S`（移动/旋转/缩放）、`X`（删除）、`Tab`（切换模式），以及 undo/redo/save/copy/paste/cut 等少数全局操作。因此即使你改键，这些操作仍可能保持 Essential。
- Common 包括 `B/C/D/E/F/H/I/K/L/M/N/O/P/Q/T/U/V/W/Y/Z` 等键，以及 duplicate/extrude/loopcut/bevel/inset 等次常用操作。
- Rare 是剩余项。
- 分类逻辑在源码的 `ESSENTIAL_KEYS`、`ESSENTIAL_IDS`、`COMMON_KEYS`、`COMMON_IDS` 中，可按需要调整。

### 与“无修饰键单键模式”的组合

- 无修饰键时先只保留单键，再应用等级筛选。默认只会看到 Essential 的单键（如 A、G、R、S、X、Tab）。
- 按住 Shift 后显示 Shift 组合键，再应用等级筛选；例如 Shift+A 的键位是 A，因此属于 Essential，会在按住 Shift 时出现。
- 如果某个等级没有勾选，即使按住对应修饰键也不会显示该等级的组合键。
- 没有任何可显示的等级时，HUD/列表显示“当前模式在勾选的显示等级中没有快捷键”。

## 1.2.0 行为更新

- **无修饰键时只显示单键**：默认开启 `Unmodified Only`。没有按住 Ctrl/Shift/Alt 时，HUD 和快捷键列表只显示无修饰键的条目（如 `A`、`X`）；`Shift+A` 等组合键要按住 Shift 后才出现。
- HUD 标题显示 `No modifier / 无修饰键`；面板 Filter 状态和提示同步说明。
- 可以在 `Settings > Modifier Filtering` 或主面板的 Modifiers 区域关闭 `Unmodified Only`，关闭后无修饰键状态恢复完整列表。
- 无修饰键且没有任何单键条目时，显示专门的空状态：“当前上下文没有无修饰键快捷键。”
- 左右边距、上下边距的数值范围从 `0–200` 扩大到 `0–2000`（仍会按当前 3D View 尺寸自动限制，避免 HUD 画出屏幕）。

## 1.1.1 热修复

Blender 5.2.5 在注册 `KeyHintPreferences` 时报告：

```text
'hud_corner' EnumProperty could not register
```

1.1.1 将 `hud_corner`、`hud_font`、`group_mode`、`context_override`、`listener_mode`、`manual_combo`、`combo_title_format` 的**动态 EnumProperty items 回调改回静态中英双语 items**，避免 AddonPreferences 注册失败。语言切换仍会更新面板文本、按钮、提示、HUD 元信息；下拉选项本身保持中英双语。

## 1.1.0 新功能

- **常用项置顶**：Pin 的快捷键会按 Pin 顺序显示在 HUD、主面板和 Shortcuts 列表最前面，并从普通分组中移除，避免重复。
- **左右/上下边距独立**：原来的单一 `Margin` 拆分为 `Horizontal Margin` 和 `Vertical Margin`。
- **中英文界面切换**：主面板顶部、Settings 和 Add-on Preferences 的 `Interface Language` 可在中文和 English 之间切换；面板文本、提示、按钮、空状态和 HUD 元信息随之更新。
- **次级目录默认收起**：`Shortcuts` 与 `Settings` 两个子面板默认折叠，主 `KeyHint` 面板保持展开。
- **HUD 语言**：HUD 的数量、上下文、空状态和“更多”提示跟随语言；`{mods}` 仍为 Ctrl/Shift/Alt 通用键名。
- **本地化空状态默认值**：`Empty State Text` 留空时自动使用当前语言的默认空状态文本。

## 1.0.1 HUD 修复

针对“侧边栏会随按键筛选，但 3D View 中看不到 HUD”的问题，1.0.1 增加了：

- 放宽 draw callback 的上下文依赖：不再强制要求 `context.area.type == VIEW_3D`；当 `context.region` 不是 WINDOW 时，会从 3D 区域查找 WINDOW region。
- 先注册 draw handler，再加载字体；字体加载失败不再阻止 HUD 注册。
- CJK 字体不可用时自动回退到 Blender 默认字体；新增 **HUD Font = Auto / Default (BLF)** 设置。
- N 面板加入 **HUD Diagnostics**：显示 draw handler 是否安装、回调次数、最后一次 area/region、skip/error、字体 ID。
- 增加 **Reinstall HUD** 和 **Copy** 诊断按钮。
- `load_post` 时强制重建 draw handler，避免打开文件后句柄失效。
- 面板绘制时若发现 handler 缺失会自动重装（5 秒节流）。

升级后请**重启 Blender**，不要只 Reload Scripts。

---

## 1. 文件结构

```text
KeyHintLite/
├── __init__.py     # 完整插件（单文件，包含全部实现）
├── README.md       # 简洁特点与快速使用
├── REFERENCE.md    # 本文档（完整参考）
├── LICENSE         # GPL-3.0-or-later 许可说明
└── .gitignore      # GitHub 源码仓库忽略项
```

安装包请使用同时包含 `KeyHintLite/__init__.py` 的 ZIP。`README.md`、`REFERENCE.md`、`LICENSE` 可一并放入 ZIP，也可不放入，不影响注册。

`__init__.py` 的主要结构：

1. `bl_info` 与常量、按键显示名表。
2. `_Runtime` 运行期状态（缓存、监听器、draw handler、timer、modal）。
3. `wm.keyconfigs.user` 读取、上下文映射、Keymap 过滤、操作名解析。
4. 修饰键状态机与三种监听模式。
5. HUD 绘制（`SpaceView3D` + `blf`，可选 `gpu` 背景）。
6. N 面板、首选项、操作符。
7. `register()` / `unregister()` 的安装与清理。

---

## 2. HUD 快捷键与 N 面板

### HUD

- 默认显示，位置左上角；默认字号 15、左右边距 75、上下边距 124、背景透明度 0。
- 默认只在一个 3D View 绘制：`HUD View = Largest View / 最大视图`；多视图分屏不会再同时显示多个 HUD。可切换为 `All 3D Views`。
- 默认快捷键：**Ctrl + Alt + K**，通过 **Addon Keymap** 注册，不覆盖已有快捷键；若在 3D View/全局中检测到冲突，则不注册，并在面板中显示警告和“重新注册”按钮。
- 也可以通过 N 面板的 “Show HUD / Hide HUD” 按钮切换，或者直接在 Preferences > Keymap 中编辑该 Addon Keymap 项。
- HUD 使用 `bpy.types.SpaceView3D.draw_handler_add(..., "WINDOW", "POST_PIXEL")` 与 `blf` 绘制。
- 可配置：位置（四角）、字体大小、行距、最大条目、背景透明度、**左右边距（0–2000）**、**上下边距（0–2000）**、是否显示。
- HUD 字体可选 **Auto (CJK if available)** 或 **Default (BLF)**；后者用于排除 `.ttc`/CJK 字体导致的绘制问题。
- 界面语言可选 **中文 / English**；设置保存在 AddonPreferences 中。
- HUD 中标题会显示当前筛选前缀，例如 `Shift +`；在组合键模式下键位列只显示主键（如 `A`），操作名列显示从键位配置读取到的真实操作名。

### N 面板

位置：**3D Viewport > Sidebar（N）> KeyHint**。

包含：

- `KeyHint`：HUD 开关、常用项、HUD 诊断、快捷键状态、当前上下文、搜索、分组等。主面板默认展开。
- `Shortcuts`：完整快捷键列表。**默认收起**。每项显示键位、操作名、操作 idname、所属 Keymap 和等级。
- `Visibility`：按模式/等级勾选，并列出当前模式的单条快捷键，可逐条显示/隐藏和改级。**默认收起**。
- `Settings`：HUD、语言、修饰键监听、上下文覆盖等设置。**默认收起**。

快捷键列表支持：

- 等级筛选：在 `Visibility` 中按模式勾选 Essential / Common / Rare；默认只显示 Essential。
- 常用项：每个条目右侧的 Pin 按钮。常用项会按 **Pin 顺序**显示在 HUD、主面板和 Shortcuts 列表最前面，并从普通分组中移除，避免重复。常用项保存稳定 ID，若 Keymap/操作改变，旧常用项可能失效。
- 搜索：按主键、完整键位、操作名、idname、Keymap、类别过滤；搜索也作用于 HUD。
- 分组：按 Keymap、按类别（Mode / Viewport / Global / Other / UV）、或不分组。
- 语言：`Interface Language` 可切换 中文 / English；面板、设置、提示和 HUD 元信息会更新。
- 上下文覆盖：默认 `Auto`；可手工切到 Object、Edit Mesh、Sculpt、Pose、UV Editor 等，用于预览/验证。

---

## 3. 动态修饰键筛选（核心）

### 3.1 行为

- 按住 **Ctrl + Shift**：优先筛选 `ctrl=True, shift=True, alt=False` 的快捷键；标题为 `Ctrl + Shift +`。
- 仅按住 **Shift**：筛选 `shift=True, ctrl=False, alt=False`；标题为 `Shift +`，键位列只显示主键（`A`），操作名列显示真实操作名。
- 仅按住 **Ctrl**：筛选 `ctrl=True, shift=False, alt=False`。
- 仅按住 **Alt**：筛选 `alt=True, shift=False, ctrl=False`。
- 全部松开：默认进入**无修饰键单键模式**，只显示无修饰键条目；关闭 `Unmodified Only` 后恢复完整列表。
- 快捷键中带 `oskey=True`（macOS 的 Cmd / Windows 的 OS 键）的条目**不进入动态 Ctrl/Shift/Alt 筛选**，避免把隐藏的 Cmd 修饰键从键位列中隐去；它们仍出现在完整列表中。动态筛选的优先级按需求只覆盖 Ctrl/Shift/Alt。
- 左右 Shift/Ctrl/Alt 在筛选上视为同类；`Merge Left/Right Modifiers` 控制标题显示 `Shift +` 还是 `Left Shift +`。
- 当前模式没有对应组合键时显示空状态，空状态文本可配置，支持 `{mods}`、`{mode}`、`{context}` 占位符。
- 切换 Object / Edit Mesh / Sculpt / Pose 等模式时，会按新上下文重新读取并筛选。
- `Hide Unmodified In Combo Mode` 默认开启：没有匹配组合键时显示空状态；关闭后允许回退显示完整列表（HUD 会明确标注 fallback）。

### 3.2 修饰键状态如何获得（重要限制）

Blender Python **没有公开的全局实时修饰键状态 API**。因此插件提供三种模式，默认是 **Modal 自动启动**：

1. **Modal（默认，自动启动，PASS_THROUGH）**
   - HUD 开启时，插件自动启动一个 Modal Operator；它通过事件中的 `event.shift/ctrl/alt` 维护状态。
   - 非计时器事件返回 `PASS_THROUGH`，设计上不吞普通快捷键；按 **Esc** 会请求停止，但 Esc 事件本身也会继续传递。
   - 自动启动由 app timer 完成；如果窗口/上下文让自动启动失败，N 面板的 **Start** 按钮仍可手动启动。
   - 可以关闭 `Auto Start` 或手动 Stop；Blender 没有公开 API 让另一个操作符同步强制结束 Modal，因此切换窗口/停止插件时的清理是“请求停止 + 事件计时器清理”的尽力而为。
   - 若 Modal 在你的版本中仍影响交互，请用 Manual。

2. **Keymap（实验性，非默认）**
   - 在 Addon Keymap 的 “3D View” 中添加纯 `LEFT_SHIFT` / `RIGHT_SHIFT` / `LEFT_CTRL` / `RIGHT_CTRL` / `LEFT_ALT` / `RIGHT_ALT` 的 PRESS/RELEASE 监听项，回调操作符返回 `PASS_THROUGH`。
   - 不会删除、替换已有快捷键；安装前会检查纯修饰键绑定，发现冲突则跳过该键并提示。
   - 风险：部分 Blender 版本/键盘/输入法下，纯修饰键的 Keymap 事件可能不触发，或者仍可能影响原有交互。若状态不更新，请切换到 Modal 或 Manual。
   - 只在 HUD 开启且动态筛选开启时注册；关闭 HUD 时会删除这些监听项。

3. **Manual（完全确定的降级方案）**
   - 在面板中选择 None / Shift / Ctrl / Alt / Ctrl+Shift 作为筛选条件。
   - 不做任何实时修饰键检测，因此不会吞键、不会误判；代价是需要手工切换。

所有模式都遵守“没有可靠状态就不伪造实时状态”的原则：面板会明确显示当前模式、Listener 是否安装、是否收到过事件。

### 3.3 优先级与边界情况

- 优先级：`Ctrl+Shift > Shift > Ctrl > Alt > 无修饰键`。
- 同时按住 Ctrl+Shift+Alt 时按 Ctrl+Shift 处理，Alt 不参与该组合的匹配（`alt=False`）。
- 同时按住 Ctrl+Alt 时按 Ctrl 处理，Alt 不参与该组合的匹配。
- 以上边界行为是为了严格按需求的优先级执行，不额外扩展组合；如需要 Ctrl+Alt 专用筛选，建议用 Manual 模式，或修改 `FILTER_COMBOS`。

### 3.4 性能

- 快捷键基础列表缓存；只有上下文模式、HUD 设置、Keyconfig 指纹变化时才重建。
- 修饰键状态变化只重建“筛选后的视图”，不遍历 Keymap。
- 在 HUD 开启时，一个 2 秒的 `bpy.app.timers` 定时器会计算用户 Keymap 指纹；只有指纹变化才失效缓存（不是每帧遍历）。
- HUD 关闭时：移除 draw handler、刷新 timer、修饰键 keymap 监听，并请求停止 Modal。
- HUD 绘制和面板绘制都有 try/except；HUD 异常只会记录一次错误，不会向外抛异常。
- 列表过长时 N 面板最多显示 400 条；HUD 受最大条目数和视口高度双重限制。

---

## 4. 真实键位读取与上下文映射

- 数据来源：`bpy.context.window_manager.keyconfigs.user.keymaps`。
- 读取字段：`item.type`、`item.shift`、`item.ctrl`、`item.alt`、`item.oskey`、`item.active`、`item.idname`、`item.name`、`item.properties`。
- 操作名不硬编码：
  - 普通操作优先使用键位项自身的 `item.name`；
  - `wm.call_menu` / `wm.call_menu_pie` 会动态查询菜单类的 `bl_idname`/`bl_label`，查不到再回退到键位项名称或 idname。
- 键位上下文按以下信息过滤：
  - 当前模式（`context.mode`）；
  - 编辑器 `space_type`；
  - `region_type`（只取 WINDOW/EMPTY）；
  - 排除 modal keymap 和插件自己的 keymap 项。
- 支持的模式/Keymap 组：
  - Object（Object Mode、Object Non-modal、3D View、3D View Generic、Window）
  - Edit Mesh（Mesh）
  - Sculpt（Sculpt）
  - Vertex Paint / Weight Paint / Texture Paint
  - Pose（Pose）
  - Edit Armature（Armature）
  - Edit Curve（Curve，含 Edit Surface 映射）
  - UV Editor（UV Editor、Image、View2D、Window；通过手工 Context 覆盖预览）
- 没有匹配到具体模式时，使用 Generic 组（3D View、3D View Generic、Window），不会显示空表。
- 不评估操作符的 `poll()`：例如某个快捷键在当前选择/对象下实际不可执行，插件仍可能把它列为“当前 Keymap 中的条目”。这是为了避免调用未知操作符 poll 导致上下文错误或副作用。

---

## 5. 安装步骤

### 5.1 从 ZIP 安装（推荐）

1. 解压/确认 ZIP 结构为：

   ```text
   KeyHintLite.zip
   └── KeyHintLite/
       ├── __init__.py
       ├── README.md
       ├── REFERENCE.md
       └── LICENSE
   ```

2. 打开 Blender 4.2。
3. `Edit > Preferences > Add-ons`。
4. 右上角下拉菜单选择 **Install from Disk...**（不同 4.x 小版本也可能显示为 **Install...**）。
5. 选择 `KeyHintLite.zip`。
6. 勾选 **KeyHintLite** 启用。
7. 在 3D View 按 `N`，找到 **KeyHint** 标签页。

### 5.2 直接复制文件夹

将 `KeyHintLite/` 整个文件夹复制到 Blender 的用户插件目录：

- Windows：`%APPDATA%\Blender Foundation\Blender\4.2\scripts\addons\`
- macOS：`~/Library/Application Support/Blender/4.2/scripts/addons/`
- Linux：`~/.config/blender/4.2/scripts/addons/`

重启 Blender，然后在 Preferences > Add-ons 中启用。

### 5.3 快捷键注册失败时

- 若默认 `Ctrl+Alt+K` 已被占用，插件不会覆盖它；面板会显示警告。
- 释放该组合后，在 N 面板或 Preferences 中点击 **Register HUD Hotkey** 重试；也可以直接在 Preferences > Keymap 中编辑 Addon Keymap 的 “KeyHint” 项。
- 即使 HUD 快捷键注册失败，面板按钮仍然可以开关 HUD。

---

## 6. 使用说明

1. 按 `N` 打开侧边栏，选择 **KeyHint**。
2. 在 `Shortcuts` 中浏览当前上下文的快捷键；用搜索框过滤，用 `Group By` 切换分组。
3. 点击条目右侧的 Pin 图标固定常用项；常用项会按 Pin 顺序出现在最前面。
4. 默认按 `Ctrl+Alt+K` 显示/隐藏 HUD。
5. 默认 `Listener Mode = Modal (Auto Start)`；HUD 开启后监听器会自动启动，不必点 Start。
6. 按住 Shift/Ctrl/Alt 应实时切换筛选；松开恢复。若状态不更新，点 Start 手动启动，或切换到 **Keymap (Experimental)** / **Manual**。
7. 关闭 `Auto Start` 后，Modal 监听只在手动点击 Start 后运行；Manual 模式则用 `Manual Filter` 选择筛选。
8. 在 `Settings` 中调整 HUD 位置/字体/行距/最大条目/透明度/**左右边距**/**上下边距**、监听模式、标题格式、空状态文本、左右合并等。
9. 在主面板顶部或 `Settings > Interface Language` 中切换 **中文 / English**；次级目录 `Shortcuts`、`Visibility`、`Settings` 默认折叠。
10. 要逐条调整快捷键：展开 `Visibility`，在当前模式的等级列表下勾选/取消单条快捷键，或用每行右侧的等级按钮改级。
11. 要查看 UV Editor 的 Keymap：把 `Context` 设为 `UV Editor`（HUD 仍绘制在 3D View 上，这是预览，不是 UV 编辑器内的叠加层）。

所有设置、搜索词、常用项和语言都保存在 AddonPreferences 中，重启 Blender 后保留。

---

## 6.5 HUD 不显示时的排查（1.0.1）

如果 N 面板中的快捷键会随按键变化，但 3D View 中看不到 HUD，先看 **KeyHint > HUD Diagnostics**：

1. **Draw handler: MISSING**
   - 说明 `SpaceView3D.draw_handler_add` 从未成功，或句柄丢失。
   - 点击 **Reinstall HUD**；如果仍失败，看系统控制台中的 `[KeyHintLite] Could not add SpaceView3D draw handler` 错误。

2. **Draw callback: 0 calls (never reached)**
   - 句柄存在但 Blender 没有调用回调。点击 **Reinstall HUD**，并尝试移动鼠标/切换工作区强制重绘。
   - 如果重启 Blender 后仍为 0，请复制诊断信息（Copy 按钮）并附带 Blender 版本反馈。

3. **Draw callback 有调用，但 Last skip 有内容**
   - `context region is not a WINDOW region`：绘制上下文异常；1.0.1 会尝试从 3D 区域查找 WINDOW region。
   - `BLF size failed...` / `BLF text draw failed`：BLF 字体问题；把 **HUD Font** 切到 **Default (BLF)** 再试。
   - `preferences unavailable or HUD disabled`：首选项未加载或 HUD 被关闭。
   - `no usable WINDOW region`：3D 区域尺寸无效，通常发生在极端布局/初始化阶段。

4. **Draw callback 有调用，且 Last skip 为空**
   - 说明回调已经执行到绘制函数。检查 HUD 位置、边距、字体大小、背景透明度、最大条目；确认没有把 HUD 画到屏幕外。
   - 若仍不可见，记录 Last area/region、Font id 和 `Copy` 输出。

5. **HUD Font**
   - 默认 **Auto (CJK if available)** 会尝试加载系统/Blender 的 CJK 字体。
   - 某些 `.ttc` 字体在个别 Blender 构建上可能加载后无法绘制；切换到 **Default (BLF)** 可排除字体问题（中文可能显示方框，但 HUD 应可见）。

6. **升级后务必重启 Blender**
   - 直接覆盖旧文件后仅执行 Reload Scripts 可能残留旧 draw handler 或旧模块状态。建议禁用旧版、重启 Blender，再安装/启用新版 1.0.1。

---

## 7. 已知限制

1. **没有 Blender 内实测**：本文档和代码没有在真实 Blender 4.2/4.5/5.x 中运行验证过；需要在目标环境按测试清单验证。
2. **Keymap 纯修饰键监听不可靠**：这是 Blender 的公开 API 限制。Keymap 模式可能完全不触发，或对某些输入法/键盘/版本有副作用；1.7.0 起它只是非默认的降级选项。
3. **Modal 自动启动依赖窗口上下文**：自动启动通过 app timer 调用操作符；在极少数无窗口/上下文不完整的情况下可能失败，此时请点 Start 手动启动。自动启动失败不会影响 HUD 本身。
4. **Modal 的 PASS_THROUGH 与清理**：Blender 没有公开 API 同步移除另一个 Modal handler；HUD 关闭/插件卸载时采用请求停止 + event timer 清理。若 Modal 在运行中禁用插件，建议先手动 Stop。手动 Start 时那一次点击由 Modal 操作符消费；自动启动没有点击事件，后续事件均为 PASS_THROUGH。
5. **UV Editor**：HUD 只注册在 `SpaceView3D`，因此 UV 编辑器内不会出现 HUD；通过 `Context = UV Editor` 可读取并预览 UV Keymap。N 面板本身也只存在于 3D View。
6. **操作名语言**：名称来自 Blender 键位项/菜单元数据，通常跟随 Blender 字符串但不保证被当前 UI 翻译；中文界面下可能显示英文操作名。代码没有硬编码“添加菜单”等操作名。
7. **不评估 poll()**：列表表示“当前 Keymap 中存在的条目”，不保证操作在当前选择/对象上一定可执行。
8. **部分条目有意跳过**：仅 `RELEASE` 的绑定、带 `key_modifier` 的链式绑定、`item.any`、inactive 条目不会进入列表；`oskey` 条目显示在完整列表，但不参与 Ctrl/Shift/Alt 动态筛选。
9. **搜索作用于 HUD**：如果 HUD 意外为空，先检查搜索框。
10. **常用项需要手动 Pin**：插件不统计“使用频率”，不会自动学习常用操作；常用顺序就是 Pin 的顺序。取消 Pin 后条目回到普通分组。
11. **界面语言的范围**：面板、设置、提示、HUD 元信息会切换；下拉枚举项为静态中英双语（这是为了避免 Blender 5.2.5 的 EnumProperty 注册问题）。Blender 的 Keymap 名称、操作名、技术诊断中的 error/skip 原文不会自动翻译。
12. **边距设置变更**：1.1.0 将旧的单一 `Margin` 替换为左右/上下两个属性；1.4.0 默认值为 75/124，范围 0–2000，但 HUD 仍会按 3D View 尺寸自动限制，避免定位到屏幕外。
13. **Unmodified Only 影响 HUD 和 Shortcuts 列表**：无修饰键状态默认只显示单键；如果希望 N 面板始终显示全部组合键，可关闭该选项。常用项中的组合键也会在此模式下暂时隐藏，直到按下对应修饰键。
14. **HUD View 默认只画最大视图**：面积相同时按屏幕顺序选第一个；它不会自动跟随鼠标切换视图。希望每个视图都显示时，把 `HUD View` 改为 `All 3D Views`。
15. **等级是启发式分类**：Essential/Common/Rare 由键位和操作 idname 的固定规则判定，不统计个人使用频率，也不能在 UI 中逐项改级；可在源码的 `ESSENTIAL_KEYS` / `ESSENTIAL_IDS` / `COMMON_KEYS` / `COMMON_IDS` 中调整。勾选等级只控制显示，不改变真实快捷键。
16. **常用项按稳定 ID 保存**：修改 Keymap 名称/操作后，旧常用项可能不再匹配。
17. **CJK 字体**：HUD 会尝试从 Blender datafiles 或系统字体中加载 CJK 字体；找不到时中文可能显示为方框。插件不打包字体。
18. **HUD 关闭后不自动探测 Keyconfig 变化**：刷新 timer 会随 HUD 关闭而移除；此时可用面板的 Refresh 按钮重新读取。
19. **左右合并只影响标题/显示**：筛选本身始终把左右修饰键视为同类。
20. **Ctrl+Alt / Ctrl+Shift+Alt**：按优先级选择 Ctrl 或 Ctrl+Shift，额外 Alt 不参与匹配；可能得到空状态，这是按需求优先级的严格实现。
21. **单条快捷键列表只显示当前模式**：`Visibility` 的单条列表用于当前模式；编辑 Object/Edit 等其他模式时需切换实际模式或使用 Context 覆盖。显示条件是「等级开关 + 单条复选框」同时开启，单条复选框不能突破关闭的等级。

---

## 8. 必须覆盖的测试清单

> 请在 Blender 4.2 LTS 与至少一个 4.5/5.x 版本中分别验证。以下每项都对应代码中的明确交互点。

### 8.1 修饰键状态

> 1.7.0 起 Listener Mode 默认是 **Modal (Auto Start)**，HUD 开启时应自动运行。以下实时测试默认适用；若自动启动失败，先点 Start。Manual 下请用 Manual Filter 测试。

- [ ] 焦点在 3D View 时，按住/松开**左 Shift**，HUD 是否切换到 Shift 组合键模式并恢复；标题是否为 `Shift +`。
- [ ] 按住/松开**右 Shift**，行为是否与左 Shift 一致（默认左右合并；关闭合并后标题是否显示 Right/Left）。
- [ ] 按住 **Ctrl+Shift**，是否优先显示 Ctrl+Shift，而不是只显示 Shift。
- [ ] 按住 **Ctrl**，是否只筛选 Ctrl 组合键。
- [ ] 按住 **Alt**，是否只筛选 Alt 组合键。
- [ ] 左右 Shift/Ctrl/Alt 是否在筛选上视为同类。
- [ ] 仅 Keymap 模式：第一次按住修饰键时，N 面板是否从 “waiting for modifier events” 变为 “events received”。
- [ ] Keymap 模式无反应时，切换到 Modal 模式，Start 后是否正常；Esc 是否请求停止且不成为键盘陷阱。
- [ ] Manual 模式选择 Shift/Ctrl/Alt/Ctrl+Shift 时，筛选是否完全按选择执行。

### 8.2 是否吞键/冲突

- [ ] Keymap 模式下，单独按 Shift/Ctrl/Alt 后，Blender 原有的 Shift+点击、Ctrl+点击、Alt+点击等操作是否仍正常。
- [ ] Keymap 模式下，是否与已有快捷键或输入法冲突；是否出现修饰键状态卡住。
- [ ] Modal 模式下，普通选择、变换、播放、输入框、菜单等是否仍可用；Esc 是否仍能关闭其他操作。
- [ ] 默认 `Ctrl+Alt+K` 冲突时，插件是否拒绝注册而不是覆盖；释放冲突后 Register 是否成功。
- [ ] 关闭 Modifier Filtering 后，监听 keymap 项/Modal 是否被清理。

### 8.3 上下文切换

- [ ] Object → Edit Mesh → Sculpt → Pose → Edit Armature → Edit Curve 切换时，快捷键列表是否按新上下文变化。
- [ ] 在按住 Shift 的情况下切换模式，HUD 是否按新上下文重新筛选（不是显示旧模式列表）。
- [ ] 当前模式没有对应组合键时，是否显示空状态文本，而不是错误列表。
- [ ] `Hide Unmodified In Combo Mode` 关闭时，无匹配组合键是否回退到完整列表，并且 HUD 标注 fallback。
- [ ] 把 Context 设为 UV Editor 时，是否读取 UV Keymap；UV 编辑器内是否清楚知道 HUD 不会绘制（限制）。

### 8.4 清理

- [ ] 关闭 HUD 后，`SpaceView3D` draw handler 是否移除（HUD 不再绘制）。
- [ ] 关闭 HUD 后，2 秒刷新 timer 是否停止。
- [ ] 关闭 HUD 后，Addon Keymap 中的 `keyhint.mod_listener` PRESS/RELEASE 项是否全部删除。
- [ ] Modal 运行时关闭 HUD，是否在短暂延迟内停止；event timer 是否移除。
- [ ] 禁用插件后，draw handler、timer、Addon Keymap 中的 `keyhint.*` 项是否清理；重启 Blender 后是否无重复监听。
- [ ] 禁用插件时 Modal 正在运行，是否有明确提示/是否残留；这是已知的 Blender 无公开同步移除 API 的边界。

### 8.5 持久化

- [ ] HUD 开关、位置、字体大小、行距、最大条目、背景透明度、左右边距、上下边距重启后是否保留。
- [ ] 搜索词是否保留。
- [ ] 常用项（Pin）是否保留，顺序是否保留；改变 Keymap 后旧常用项是否按预期失效。
- [ ] 界面语言（中文/English）是否保留。
- [ ] 修饰键动态筛选开关、`Unmodified Only`、各模式/等级的 Visibility 勾选、单条快捷键显示/等级覆盖、监听模式、Auto Start、Manual 选择、左右合并、标题格式、空状态文本是否保留。
- [ ] Context 覆盖是否保留（如果这是期望行为）。

### 8.6 真实键位

- [ ] 切换到 “Industry Compatible” 或其他用户 Keyconfig 后，列表是否读取 `wm.keyconfigs.user.keymaps` 的新键位，而不是默认键位。
- [ ] 在 Preferences > Keymap 中修改某个快捷键后，HUD 是否在约 2 秒内或点击 Refresh 后更新。
- [ ] Shift+A 的操作名是否来自键位配置（例如 “Add”/“添加”/菜单名），而不是硬编码。
- [ ] 列表是否显示正确的操作 idname 与所属 Keymap。
- [ ] 搜索能否按 idname、Keymap、操作名过滤。

### 8.7 等级筛选、单键模式、常用项、边距、语言与折叠

- [ ] 默认 `Visibility` 每个模式只勾选 Essential；HUD 是否只显示 A、G、R、S、X、Tab 等 Essential 单键。
- [ ] 在 Object Mode 下勾选 Common，B/C/D/E 等次常用项是否出现；取消后是否消失。
- [ ] 在 Edit Mesh 下独立勾选 Common/Rare，是否不影响 Object Mode 的勾选状态。
- [ ] 当前模式标题是否有 `current / 当前` 标记。
- [ ] 点击 All 是否勾选所有模式/等级；点击 None 是否全部取消，并显示可见等级空状态。
- [ ] 快捷键列表第二行是否显示 Level（超级常用/次常用/基本不用）。
- [ ] 搜索一个未勾选等级的快捷键，是否被等级筛选隐藏并显示相应空状态。
- [ ] 在 `Visibility` 中取消某条 Essential 快捷键的自身复选框，HUD/列表是否隐藏它；重新勾选是否恢复。
- [ ] 用某条快捷键右侧的等级按钮把它移到 Common/Rare，是否出现在新等级分组并受新等级开关控制；重启后是否保留。
- [ ] 不按修饰键时，HUD 和 Shortcuts 是否只显示无修饰键条目（如 A、X），不显示 Shift+A。
- [ ] 默认 Listener Mode 是否为 Modal (Auto Start)，Modifiers 区域是否突出显示 Modal 推荐状态。
- [ ] 重启后 Modal listener 是否自动运行（状态显示 running），无需点 Start。
- [ ] 关闭 Auto Start 后重启，Modal 是否保持未启动，Start 能否手动启动。
- [ ] 在 Manual 模式选择 Shift/Ctrl/Alt/Ctrl+Shift，筛选是否正确。
- [ ] 按住 Shift 是否出现 Shift 组合键；松开后是否回到单键模式。
- [ ] HUD 标题是否显示 `No modifier / 无修饰键`。
- [ ] 关闭 `Unmodified Only` 后，无修饰键状态是否恢复完整列表。
- [ ] 当前模式没有无修饰键条目时，空状态是否为“当前上下文没有无修饰键快捷键”。
- [ ] 把左右/上下边距调到 500 左右，是否仍在 HUD 定位中生效；最大 2000 是否可输入。
- [ ] Pin 2–3 个快捷键后，HUD、主面板 `Common` 和 `Shortcuts > Common` 是否按 **Pin 顺序**置顶。
- [ ] 常用项是否从 Shortcuts 的普通 Keymap/类别分组中移除（不重复显示）。
- [ ] 取消 Pin 后，条目是否回到普通分组。
- [ ] 设置 `Horizontal Margin` 与 `Vertical Margin` 为明显不同的值，HUD 在四个角是否分别按左右/上下距离定位。
- [ ] 切换到 English 后，主面板、Shortcuts、Settings、HUD 计数/上下文/空状态是否变为英文；切回中文是否恢复。
- [ ] 语言切换后，面板正文/按钮/提示是否更新；下拉项保持中英双语（1.1.1 兼容策略）。
- [ ] 语言和独立边距重启后是否保留。
- [ ] 首次打开或重启后，`Shortcuts` 与 `Settings` 是否默认收起，主 `KeyHint` 是否展开。
- [ ] 修改空状态文本为自定义值后，切换语言是否保留自定义值（不覆盖用户文本）。

### 8.8 HUD 绘制与视觉

- [ ] 分屏成两个 3D View 时，默认是否只在面积最大的视图中出现一个 HUD。
- [ ] 把 HUD View 切换为 All 3D Views，是否恢复每个视图一个 HUD。
- [ ] 点击 Reset HUD Defaults，是否恢复左上、字号 15、边距 75/124、背景透明度 0。
- [ ] 四个角的位置、左右/上下边距、字体大小、行距、透明度是否生效。
- [ ] 最大条目数是否生效；超长操作名是否被截断而不是溢出屏幕。
- [ ] 背景透明度设为 0 时是否无背景且文字仍可见。
- [ ] 在 4K/高 DPI/小窗口/多 3D View 下是否没有崩溃或严重错位。
- [ ] 中文操作名/空状态是否正常显示（CJK 字体加载失败时是否仅是方框，而不是崩溃）。
- [ ] HUD 绘制异常时控制台是否有清晰错误，Blender 是否继续运行。

---

## 9. 版本兼容性说明

- 主要目标：Blender 4.2 LTS。
- 已避免 `bgl` 等移除的 API；背景矩形使用 `gpu` 并依次尝试 `2D_UNIFORM_COLOR` / `UNIFORM_COLOR`，失败时退化为纯文字 HUD。
- `blf` 字号/绘制、`SpaceView3D.draw_handler_add`、`AddonPreferences`、`bpy.app.timers` 均使用长期存在的公开 API。
- Keymap `is_modal`、`KeyMapItem.key_modifier`、`item.properties` 等字段在 4.2/4.5/5.x 可能有细节差异，均已加 try/except 或安全访问。
- 若 5.x 修改了 `context.mode` 的枚举（例如 Sculpt/Paint 模式拆分），未识别模式会自动回退到 Generic，不会崩溃；但会出现“支持不完整”的提示/通用列表。
- 若 `AddonPreferences` 的 `bl_idname` 安装后不是 `KeyHintLite`（例如被重命名文件夹），请保持文件夹名与 `bl_info["name"]`/模块名一致；`__package__` 会被用作 AddonPreferences 的 id。

---

## 10. 许可证

GPL-3.0-or-later。可自由修改、再分发，但需遵守 GPL 条款。许可声明见仓库根目录的 [LICENSE](LICENSE)；完整 GPL-3.0 文本见 <https://www.gnu.org/licenses/gpl-3.0.html>。代码中不包含任何付费服务、遥测、网络请求或二进制依赖。
