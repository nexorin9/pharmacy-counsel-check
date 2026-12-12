# Design System Master File

> **本文件已按 `uis/UI_BASELINE.md` 改写。** 通用生成器给出的默认调色板（饱和绿 +
> 衬线正文 + 联网 Google Fonts）不符合医院场景基线，已整体替换为：机构识别深青、
> 中文系统字体栈、语义四色齐全、字号阶梯以 14px 为基数、动效四档时长。

**Project:** 门诊药房用药交代要素核验
**Stack:** PySide6（Qt 6）桌面常驻小工具
**Baseline:** `uis/UI_BASELINE.md`（硬约束，冲突时以基线为准）

---

## Global Rules

### 令牌真源

一切色值、字号、间距、圆角、阴影、动效时长只在 **`design-system/default/tokens.json`** 里定义。

生成链路：

```
tokens.json ──scripts/build_theme.py──► theme.qss
                                  ├──► design-system/default/tokens.css
                                  ├──► assets/icons/*.svg
                                  └──► docs/DESIGN.md
```

`python3 scripts/build_theme.py --check` 校验生成物是否与令牌一致；改了令牌必须重跑生成脚本。

### 配色

| 角色 | 值 | 说明 |
|------|-----|------|
| 主色（深青） | `#0F6C63` | 主按钮、选中态、关键数字；对白底 6.3:1 |
| 主色悬停 / 按下 | `#0B5951` / `#094A43` | 按钮三态 |
| 主色浅底 | `#E6F2F0` | 选中行、浅底强调 |
| 页面背景 / 卡片背景 | `#F7F8F8` / `#FFFFFF` | 靠 hairline 与轻微阴影分层，不靠大色块 |
| 分隔线 / 强边界 | `#E3E7EA` / `#CDD4D9` | 1px hairline |
| 主文字 / 次要文字 / 占位文字 | `#1A1F24` / `#5B6670` / `#98A2AC` | 正文不用纯黑 |
| 语义四色 | danger `#B42318` / warning `#B54708` / success `#067647` / info `#175CD3` | 状态专用，不作装饰 |
| 焦点环 | `#0B5951`（浅底）/ `#FFFFFF`（主色按钮上） | 2px 焦点圈，几何不跳动 |

判定四值映射：命中 = success，漏项 = danger，冲突 = warning，未判定 = info。
**颜色不单独承载含义**：每个判定同时给图标与文字。

### 字体

- 界面：`"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Heiti SC", Arial`（不联网加载）
- 数值列（秒数 / 金额 / 编码）：等宽字体族，代替 Web 端 `tabular-nums`
- 字号阶梯：11 / 12 / 13 / 14 / 16 / 20 / 26 / 32 px（正文字号用 10.5pt，Qt 端 1px ≈ 0.75pt）
- 字重只用 400 / 500 / 600；中文到 700 会糊

### 间距与圆角

- 栅格 4 基数、8 为主格：4 / 8 / 12 / 16 / 20 / 24 / 32 / 40 px
- 圆角：标签 2px、输入 6px、卡片 8px、浮层 12px
- 阴影两级：卡片 `0 1px 2px rgba(16,24,40,0.06)`、浮层 `0 8px 24px rgba(16,24,40,0.12)`；
  Qt 样式表不依赖 `box-shadow`，层次用 1px 分隔线实现

### 动效

- 四档时长：120 / 180 / 240 / 320 ms；只允许三处动效（按钮按下、面板进出、路由切换）
- 降级：系统开启「减少动态效果」时，所有 `QPropertyAnimation` 时长归零（`motion.reduced`）

### 界面纪律

- **令牌先行**：代码里除 `0`、`1px`、`100%` 外不出现裸色值与裸字号
- **一屏一个主角**：主屏主角是「这一笔缺了什么」
- **七态齐备**：默认 / 悬停 / 按下 / 焦点可见 / 禁用 / 加载 / 空态 / 错态
- **图标用 SVG 库**，不用 emoji；图标描边色取自令牌
- 表格：粘性表头、行悬停、数值列右对齐 + 等宽字体、超长文本截断加提示

### 状态词表（界面代码用动态属性，不另起类名）

| 属性 | 取值 |
|------|------|
| `role` | `pageTitle` / `sectionTitle` / `blockTitle` / `body` / `caption` / `metric` / `mono` / `seconds` / `2xs`…`2xl` |
| `verdict` | `hit` / `miss` / `conflict` / `unknown` |
| `state` | `error` / `hint` |
| `variant`（按钮） | `primary` / `danger` / `ghost` |

### 视觉证据

- `docs/screenshots/theme-specimen-controls.png`、`theme-specimen-foundations.png` —— 真 Qt 离屏渲染的设计系统样张
- 完整设计规范见 `docs/DESIGN.md`（由令牌生成）
