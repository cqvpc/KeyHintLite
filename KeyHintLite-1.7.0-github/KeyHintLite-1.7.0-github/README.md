# KeyHintLite

> 单文件 Blender 快捷键提示插件：在 3D View HUD 和 N 面板中显示当前上下文的真实快捷键，按住 Ctrl/Shift/Alt 动态筛选。
>
> A single-file Blender add-on that shows the active keymap in a 3D View HUD and an N-panel, with live Ctrl/Shift/Alt filtering.

- 目标版本：**Blender 4.2 LTS**；对 4.5/5.x 采用保守写法（5.2.5 注册问题已修复）。
- 许可证：**GPL-3.0-or-later**。
- 无 pip、无网络、无二进制依赖。

## 特点

- **读取真实键位**：来自 `wm.keyconfigs.user.keymaps`，不硬编码默认快捷键，用户改键后自动跟随。
- **HUD + N 面板**：3D View 角落 HUD 与侧边栏列表使用同一份上下文数据。
- **动态修饰键筛选**：默认 **Modal 自动启动**，按住 Ctrl/Shift/Alt 实时切换组合键；无修饰键时只显示单键。
- **上下文与等级**：按 Object/Edit/Sculpt/Pose/UV 等模式分组，再分 Essential / Common / Rare 三级。
- **逐条控制**：在 `Visibility` 中可单独显示/隐藏快捷键，并把任意快捷键改到其他等级。
- **常用置顶**：Pin 后按顺序显示在 HUD、主面板和 Shortcuts 列表最前面。
- **易用配置**：搜索、中英文界面、左右/上下独立边距、单视图 HUD、重置 HUD 默认值。
- **安全清理**：启用/禁用插件时清理 draw handler、timer、监听器；HUD 绘制异常不会让 Blender 崩溃。

## 运行要求

- Blender **4.2 LTS** 或更高版本；4.5/5.x 使用保守兼容写法。
- HUD 只绘制在 **3D View** 内；N 面板也在 3D View 的侧边栏。
- 需要开启 HUD 和 **Modifier Filtering** 才能使用实时修饰键筛选。
- 不需要 pip、联网或安装额外 Python 包。

## 安装

1. 从 Releases 下载 **`KeyHintLite-1.7.0.zip`**。
2. 打开 Blender：`Edit > Preferences > Add-ons`。
3. 点击右上角 **Install from Disk...**，选择该 ZIP。
4. 勾选 **KeyHintLite** 启用。
5. 在 3D View 按 `N`，打开 **KeyHint** 标签页。

> 不要直接安装 GitHub 的 “Download ZIP” 源码包；源码根目录不是 Blender 插件目录结构。请使用 Release 中的安装包。

## 快速使用

1. 打开 `N > KeyHint`；HUD 默认在左上角显示。
2. 默认 `Listener Mode = Modal (Auto Start)`，监听器会自动启动。
3. 按住 **Shift**、**Ctrl** 或 **Alt** 查看对应组合键；松开恢复单键。
4. 若状态没有变化，在 `Modifiers` 区域点一次 **Start**，或切换到 `Keymap` / `Manual`。
5. 用 `Ctrl+Alt+K` 显示/隐藏 HUD。
6. 展开 `Visibility`，按模式和等级勾选，或逐条显示/隐藏、改级。
7. 在 `Shortcuts` 中搜索、分组和 Pin 常用项。

## 默认行为

- HUD：左上角，字号 15，行距 1.30，最大 12 条，背景透明，边距 75 / 124。
- HUD 只画在面积最大的 3D View；可在 Settings 改为所有 3D View。
- 默认只显示每个模式的 **Essential**；Common / Rare 默认隐藏。
- 无修饰键时默认只显示单键（`Unmodified Only`）。
- 监听方式：**Modal (Auto Start)**；`Auto Start` 默认开启。

## 注意事项

- Modal 自动启动依赖 Blender 窗口上下文；极少数情况下可能失败，此时点 **Start** 即可，HUD 不受影响。
- HUD 不会画在 UV Editor 内；可把 `Context` 设为 `UV Editor` 预览其 Keymap。
- 操作名来自 Blender 键位/菜单数据，可能跟随 Blender 本身显示英文。
- 本项目未在 Blender 内做完整人工验收；发布前请按参考文档的测试清单验证。

## 文档

- 完整功能、实现边界、排错、测试清单和版本历史：[REFERENCE.md](REFERENCE.md)
- 当前版本：**1.7.0**

## 许可证

GPL-3.0-or-later。许可声明见 [LICENSE](LICENSE)；完整 GPL-3.0 文本见 <https://www.gnu.org/licenses/gpl-3.0.html>。
