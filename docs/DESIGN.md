# 设计规范 · 门诊药房用药交代要素核验

> 本文件由 `scripts/build_theme.py` 从设计令牌生成，与 `theme.qss`、`tokens.css`、图标同源。
> 令牌真源：`design-system/default/tokens.json`；硬约束：`uis/UI_BASELINE.md`。
> 改样式只改令牌，再跑 `python3 scripts/build_theme.py`；`--check` 校验生成物是否与令牌一致。

## 一、令牌真源与生成链路

| 环节 | 文件 | 作用 |
|------|------|------|
| 真源 | `design-system/default/tokens.json` | 全部色值、字号、间距、圆角、动效时长 |
| 生成 | `scripts/build_theme.py` | 展开令牌 → QSS / CSS / 图标 / 本文件 |
| 产物 | `theme.qss` | Qt 样式表，十二类以上控件 |
| 产物 | `design-system/default/tokens.css` | CSS 镜像（字号用 rem，供 Web 端与文档对照） |
| 产物 | `assets/icons/*.svg` | 24×24 线性图标，描边色取自令牌 |
| 产物 | `docs/DESIGN.md` | 本文件 |

业务代码里不出现裸色值与裸字号：`tests/test_theme.py` 会扫描全部 `.py` 源码，
发现裸色值或 emoji 图标即测试失败。

## 二、配色语义表

| 令牌 | 色值 | 用途 | 对白底对比度 |
|------|------|------|------|
| `color.primary` | `#0F6C63` | 主色 · 深青 | 6.3:1 |
| `color.primary-hover` | `#0B5951` | 主色悬停 | 8.2:1 |
| `color.primary-active` | `#094A43` | 主色按下 | 10.1:1 |
| `color.primary-subtle` | `#E6F2F0` | 主色浅底 | 1.1:1 |
| `color.on-primary` | `#FFFFFF` | 主色之上文字 | 1.0:1 |
| `color.bg-page` | `#F7F8F8` | 页面背景 | 1.1:1 |
| `color.bg-card` | `#FFFFFF` | 卡片背景 | 1.0:1 |
| `color.bg-muted` | `#EEF1F2` | 弱底 | 1.1:1 |
| `color.bg-subtle` | `#FAFBFB` | 更弱底 | 1.0:1 |
| `color.border` | `#E3E7EA` | 分隔线 | 1.2:1 |
| `color.border-strong` | `#CDD4D9` | 强边界 | 1.5:1 |
| `color.text-primary` | `#1A1F24` | 主文字 | 16.6:1 |
| `color.text-secondary` | `#5B6670` | 次要文字 | 5.9:1 |
| `color.text-placeholder` | `#98A2AC` | 占位文字 | 2.6:1 |
| `color.success` | `#067647` | 语义 · 通过 | 5.7:1 |
| `color.warning` | `#B54708` | 语义 · 待确认 | 5.4:1 |
| `color.danger` | `#B42318` | 语义 · 必须处理 | 6.6:1 |
| `color.info` | `#175CD3` | 语义 · 说明 | 6.0:1 |
| `color.ring` | `#0B5951` | 焦点环 | 8.2:1 |
| `color.ring-on-primary` | `#FFFFFF` | 主色上的焦点环 | 1.0:1 |

语义四色按基线口径固定：danger=违规失败必处理、warning=待确认临界、success=通过已闭环、info=提示说明。
判定四值与语义四色一一对应，颜色只是辅助，**必须同时给图标与文字**（WCAG 1.4.1）：

| 判定 | 令牌 | 语义 | 图标 |
|------|------|------|------|
| 命中 | `verdict.hit` | 通过 | `assets/icons/circle-check.svg` |
| 漏项 | `verdict.miss` | 必须处理 | `assets/icons/circle-alert.svg` |
| 冲突 | `verdict.conflict` | 待确认 | `assets/icons/alert-triangle.svg` |
| 未判定 | `verdict.unknown` | 说明 | `assets/icons/circle-help.svg` |

## 三、字体族

| 令牌 | 字体栈 | 用在哪 |
|------|------|------|
| `font.sans` | `-apple-system, BlinkMacSystemFont, "PingFang SC", "HarmonyOS Sans SC", "Source Han Sans SC", "Microsoft YaHei", system-ui, sans-serif` | Web 端正文 |
| `font.sansQt` | `"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Heiti SC", Arial` | Qt 界面正文（只列系统真实字体族） |
| `font.mono` | `ui-monospace, "SF Mono", Menlo, Consolas, "Courier New", monospace` | Web 端数值列 |
| `font.monoQt` | `Menlo, Consolas, "Courier New", monospace` | Qt 端秒数 / 金额 / 编码列 |

中文字体不联网加载（院内网出不去）。Qt 端不写 `-apple-system` / `system-ui`：
Qt 不认这两个名字，会落到不存在的别名上并刷字体族告警。

## 四、字号阶梯

| 令牌 | pt | 约合 px | 用途 |
|------|----|---------|------|
| `fontSize.2xs` | 8pt | 10.7px | 辅助标记、单位 |
| `fontSize.xs` | 9pt | 12px | 表头、辅助说明、标签 |
| `fontSize.sm` | 10pt | 13.3px | 表格正文、紧凑列表 |
| `fontSize.base` | 10.5pt | 14px | 正文、表单、按钮 |
| `fontSize.lg` | 12pt | 16px | 区块标题 |
| `fontSize.xl` | 15pt | 20px | 页面内小节标题 |
| `fontSize.2xl` | 19.5pt | 26px | 页面主标题 |
| `fontSize.3xl` | 24pt | 32px | 概览数字 |

字重只用 400 / 500 / 600；中文到 700 会糊。行高：标题 1.25、正文 1.5、表格 1.35、数字卡片 1.1。

Web 端无 `tabular-nums` 之外的等宽保证；**Qt 端数值列（秒数、金额、编码）改用 `font.monoQt` 等宽字体**，
由界面层的 `numeric_font()` 应用，避免跳字。

## 五、间距栅格

| 令牌 | 值 | 用途 |
|------|----|------|
| `space.1` | 4px | 图标与文字间距 |
| `space.2` | 8px | 相邻控件、紧凑单元格 |
| `space.3` | 12px | 表单行内间距 |
| `space.4` | 16px | 卡片内边距、常规区块间距 |
| `space.5` | 20px | 卡片内边距（宽松） |
| `space.6` | 24px | 区块之间 |
| `space.8` | 32px | 大区块之间 |
| `space.10` | 40px | 页面顶部留白 |

尺寸档位：`size.control` 36px（按钮/输入）、`size.control-sm` 32px、`size.control-lg` 44px（主操作）、
`size.row` 36px（表格行）、`size.header` 40px（表头）、`size.sidebar` 240px、`size.content-max` 1280px。

## 六、圆角与阴影层级

| 令牌 | 值 | 用在哪 |
|------|----|--------|
| `radius.xs` | 2px | 标签、色块 |
| `radius.sm` | 4px | 小控件、勾选框 |
| `radius.md` | 6px | 按钮、输入框 |
| `radius.lg` | 8px | 卡片、面板 |
| `radius.xl` | 12px | 浮层、对话框 |
| `radius.pill` | 16px | 胶囊标签、进度条 |

阴影只两级：`color.shadow-card` = `0 1px 2px rgba(16,24,40,0.06)`（卡片）、`color.shadow-popover` = `0 8px 24px rgba(16,24,40,0.12)`（浮层）。
Qt 样式表不依赖 `box-shadow`（跨版本支持不稳定），层次用 1px 分隔线 + 背景层级实现。

## 七、动效

| 令牌 | 值 | 用在哪 |
|------|----|--------|
| `duration.1` | 120ms | 按钮按下、勾选 |
| `duration.2` | 180ms | 悬停、展开、tooltip |
| `duration.3` | 240ms | 面板、抽屉、弹窗 |
| `duration.4` | 320ms | 路由切换、视图过渡 |

缓动：入场 `cubic-bezier(.2,.8,.2,1)`、出场 `cubic-bezier(.4,0,1,1)`、位移 `ease-in-out`；位移幅度不超过 24px。

**只允许三处动效**：按钮按下（1px 位移 + 收紧）、面板进出（240ms）、路由切换（320ms）。其余保持静态。

### 减少动态效果（prefers-reduced-motion）降级

Web 端：`tokens.css` 内 `@media (prefers-reduced-motion: reduce)` 块把所有 `duration.*` 归零，只保留透明度变化。
Qt 端等价做法：系统开启「减少动态效果」时，界面层把 `QPropertyAnimation` 的时长换成 `motion.reduced` = 0ms，
即所有过渡瞬时完成；进度条仍保留（进度是信息，不是装饰）。

## 八、样式表覆盖与状态词表

`theme.qss` 覆盖：`QLineEdit`、`QPushButton`、`QTableView`、`QHeaderView`、`QListWidget`、`QTabWidget`、`QTabBar`、`QComboBox`、`QCheckBox`、`QRadioButton`、`QLabel`、`QGroupBox`、`QStatusBar`、`QToolTip`、`QMenu`、`QToolBar`、`QScrollBar`、`QProgressBar`、`QSplitter`、`QScrollArea`、`QDialogButtonBox`。

界面代码用动态属性复用样式，不另起一套类名：

| 属性 | 取值 | 效果 |
|------|------|------|
| `role` | `pageTitle` / `sectionTitle` / `blockTitle` / `body` / `caption` / `metric` / `mono` / `seconds` | 字号与字重层级 |
| `role` | `2xs` / `xs` / `sm` / `base` / `lg` / `xl` / `2xl` | 字号阶梯 |
| `verdict` | `hit` / `miss` / `conflict` / `unknown` | 判定四值的语义色 |
| `state` | `error` / `hint` | 错误与辅助提示 |
| `variant`（按钮） | `primary` / `danger` / `ghost` | 按钮层级 |

每个可交互控件都有 `:focus` 规则：2px 焦点环，浅底用 `color.ring`，主色按钮用 `color.ring-on-primary`；
焦点态同时收 1px 内边距，保证几何不跳动。

## 九、视觉证据

下列图是 **设计系统样张**：真令牌 + 真样式表 + 真 PySide6 渲染，不是产品主屏截图。

- `docs/screenshots/theme-specimen-controls.png` —— 控件态（默认 / 悬停 / 焦点 / 禁用 / 选中）
- `docs/screenshots/theme-specimen-foundations.png` —— 字号阶梯、间距栅格、语义四色、圆角层级

重新生成：`python3 scripts/capture_theme_specimen.py`（离屏渲染，同时校验 Qt 没有解析告警）。
产品主屏的实测截图随界面骨架落地后采集，README「概念 / 实测对照」里逐张标注哪张是样张、哪张是主屏。

## 十、主屏骨架与状态词表

主屏版面：一屏一个主角 —— **这一笔缺了什么**。

```
┌──────────────────────────────────────────────────────────────┐
│ 标题栏：窗口 · 发药单号 · 药品名                                │
├──────────────────────────────────────────────────────────────┤
│ 汇总数字条：命中 │ 漏项 │ 未判定 │ 冲突                        │
├───────────────────────────┬──────────────────────────────────┤
│ 话轮时间轴（秒 / 药师 / 患者）│ 交代要素核对表（7 行）           │
├───────────────────────────┴──────────────────────────────────┤
│ 写回条：写回按钮 + 回执摘要 + 可展开的逐条回执                    │
└──────────────────────────────────────────────────────────────┘
```

状态词表（`pharmcounsel/ui/states.py` 是唯一来源）：

| 类别 | 状态 | 承载者 |
|---|---|---|
| 交互 | 默认 / 悬停 / 按下 / 焦点可见 / 禁用 | `theme.qss` 的 `:hover` `:pressed` `:focus` `:disabled` |
| 屏幕 | 加载 / 空 / 错 | `StatePanel`（图标 + 说明 + 下一步动作） |
| 判定 | 命中 / 漏项 / 冲突 / 未判定 | 语义胶囊（图标 + 文字 + 语义色） |

判定四值的图标与语义色一一对应，颜色只是辅助，**必须同时给图标与文字**（WCAG 1.4.1）；
不适用的要素画成灰胶囊，不占用判定计数。

| 判定 | 令牌 | 图标 |
|---|---|---|
| 命中 | `verdict.hit` | `assets/icons/circle-check.svg` |
| 漏项 | `verdict.miss` | `assets/icons/circle-alert.svg` |
| 冲突 | `verdict.conflict` | `assets/icons/alert-triangle.svg` |
| 未判定 | `verdict.unknown` | `assets/icons/circle-help.svg` |

主屏骨架截图：`docs/screenshots/main-skeleton-*.png`（采集命令 `python3 scripts/capture_main_skeleton.py`）。
