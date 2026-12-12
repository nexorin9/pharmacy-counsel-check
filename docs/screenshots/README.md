# 真实运行截图

本目录存放**真实运行**截下来的界面 / 终端画面，由交付面收口任务采集：

- 满数据主屏、空态、错态、加载态
- 1440×900 / 1280×800 / 1024×768 / 768×1024 四档视口

**禁止**用设计稿、示意图或概念图冒充实测截图；README「概念 / 实测对照」
一节只引用本目录里的真实截图，并写清与视觉目标的差距。

## 目录清单

| 文件 | 是什么 | 采集命令 |
|---|---|---|
| `main-skeleton-ready.png` | 主屏骨架 · 满数据（左栏话轮时间轴 + 右栏 7 行要素清单 + 汇总数字条 + 写回条） | `python3 scripts/capture_main_skeleton.py` |
| `main-skeleton-loading.png` | 主屏骨架 · 加载态（转写中，进度 + 取消） | 同上 |
| `main-skeleton-empty.png` | 主屏骨架 · 空态（没有待核对的笔，给投递目录入口） | 同上 |
| `main-skeleton-error.png` | 主屏骨架 · 错态（`ASR_UNREACHABLE`，给错误码 + 重试） | 同上 |
| `theme-specimen-controls.png` | 设计系统样张 · 控件态（默认 / 悬停 / 焦点 / 禁用 / 选中） | `python3 scripts/capture_theme_specimen.py` |
| `theme-specimen-foundations.png` | 设计系统样张 · 字号阶梯、间距栅格、语义四色、圆角层级 | 同上 |

前四张是**产品主屏**的真实渲染（判定值取自 `tests/samples/` 的真实样例）；
后两张是**设计系统样张**，不是产品主屏。
