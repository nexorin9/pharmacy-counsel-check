# 门诊药房用药交代要素核验

> 门诊药房窗口药师把当班发药窗口录音放进桌面小工具，当场拿到「这一笔该交代的要素说到了哪几项、漏了哪几项、漏在哪一秒、患者到底问了什么」，逐条确认后一次写回药房交代记录台账。

本工具只核对**药师说了没说**：一句交代里有没有把用法、用量、疗程、储存注意事项、同类药信息、医保支付类别、乙类先行自付比例这几项说到。**不判断用药是否适宜，不输出诊断与治疗建议，不判说话人执业资质。**

## 适用场景 / 目标岗位

| 岗位 | 什么时候用 | 得到什么 |
|------|------------|----------|
| 门诊药房窗口药师（主办） | 发药高峰间隙，把当班窗口录音放进投递目录 | 本笔 7 项要素的「命中 / 漏项 / 未判定 / 冲突」核对表，每条带原话秒数可回听、可点回条款依据 |
| 临床药师 / 药事质量岗（复核） | 每周抽检若干笔 | 被复核笔的要素齐备性结论 + 逐条原话证据 + 确认人与确认时刻 |
| 药事会（消费） | 窗口质量复盘、处方点评材料准备 | 周度《交代要素缺项汇总》：漏项集中在哪些要素、哪些品种 |
| 信息科（运维） | 院内转写服务能力变更、接口排障 | 每个错误码对应的降级动作与一键复制诊断，明确「没有判定」而不是猜一个结果 |

## 能力要点

- **一笔发药七项要素当场核对完**：剂量/用量、用法与频次、疗程、储存条件与注意事项、同类药品信息告知、医保支付类别、乙类先行自付比例，逐条给出结论，30 秒内出结果，不用回听 6 分钟录音再凭印象补写。
- **每条漏项都带原话秒数**：漏在哪一秒、原文是哪一句，点一下就跳回那一秒，不用再从头听。
- **每条结论都带条款依据**：依据来自《处方管理办法》（卫生部令第53号）第三十三条、第四十一条与《基本医疗保险用药管理暂行办法》（国家医疗保障局令第1号）第二十四条、第二十五条，判定与依据一一对应，不是黑箱。
- **判不了就说判不了**：依据不足、数据缺失、角色判不准时判「未判定」，不硬判成漏项。误报漏项会让药师不信任工具，比漏报代价大得多。
- **医保口径只认参数表**：乙类先行自付比例一律取院内医保支付参数表，发药明细里那一列导出值不作为判定依据；参数取不到即判未判定并阻断写回。
- **写回有闸门**：本笔存在「适用的未判定项」时写回动作被禁用；不适用项（如甲类药没有先行自付比例）不误伤。重复投递同一笔只写一次。

## 快速开始

### 依赖

- Python ≥ 3.10
- 依赖：`openpyxl`（发药明细 xlsx）、`pydantic`（内部结构校验）、`requests`（出站 HTTP）
- 院内正式对接（转写服务 / HIS / 药房台账）需要院内端点可达；本轮命令行演示不需要任何院内服务

### 安装

```bash
cd pharmacy-counsel-check
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 配置

跑样例核对只需一份院内品种交代要点配置（默认读 `config/drug_expectations.csv`）；正式对接时端点与凭据全部从环境变量读：

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `PHARMACY_EXPECTATIONS` | `config/drug_expectations.csv` | 院内品种交代要点：每日次数、每次用量、疗程、储存要点；缺这一项的品种对应要素判未判定 |
| `ASR_BASE_URL` | 无 | 院内转写服务地址（OpenAI 兼容），正式对接时必填 |
| `ASR_API_KEY` | 无 | 转写服务凭据，只从环境变量读，不落配置文件 |
| `HIS_BASE_URL` / `HIS_API_TOKEN` | 无 | HIS 门诊药房发药查询端点与凭据 |
| `PHARMACY_BASE_URL` / `PHARMACY_TOKEN` | 无 | 药房交代记录台账写回端点与凭据 |
| `MODEL_BASE_URL` / `MODEL_API_KEY` / `MODEL_NAME` / `MODEL_TIMEOUT` | 无 / 无 / 内置默认 / 30 秒 | 模型网关配置；不可达时退回确定性兜底，未命中一律未判定 |
| `INBOX_DIR` | `inbox` | 投递目录；录音到达即处理，文件级去重 + 断点续跑 |
| `DB_PATH` | `~/.pharmcounsel/state.db` | 本机状态库；按笔分层、幂等唯一索引、审计只增不改 |

### 构建与验证

```bash
# 1) 生成形态样例（发药明细 xlsx / 目录 CSV / 参数 CSV / 转写结果 JSON）
python3 scripts/make_samples.py

# 2) 跑一次核对，落一份逐条要素核对表
python3 -m pharmcounsel.cli check --sample tests/samples --out out/verdicts.csv

# 3) 校验界面令牌与样式表是否一致（改过令牌才需要重新生成）
python3 scripts/build_theme.py --check

# 4) 跑测试
python3 -m pytest tests/ -q
```

### 主命令速查

```bash
# 跑一次要素核对，产出逐条核对表（CSV，UTF-8 BOM，Excel 可直接打开）
python3 -m pharmcounsel.cli check --sample tests/samples --out out/verdicts.csv

# 换一份院内目录与交代要点配置
python3 -m pharmcounsel.cli check --sample tests/samples --out out/verdicts.csv \
    --expectations config/drug_expectations.csv

# 只落盘不打印摘要（跑批用）
python3 -m pharmcounsel.cli check --sample tests/samples --out out/verdicts.csv --quiet

# 运维通道另外三个子命令（各自可独立跑通）
python3 -m pharmcounsel.cli retry --db ~/.pharmcounsel/state.db          # 失败笔退回待转写
python3 -m pharmcounsel.cli export --sample tests/samples --out out/weekly-summary.csv
python3 -m pharmcounsel.cli replay --sample tests/samples --out out/replay.json
```

## 命令 / API / 配置说明

### 关键配置项

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `--sample` | 必填 | 样例 / 文件投递输入目录 |
| `--out` | `out/verdicts.csv` | 核对表输出路径 |
| `--expectations` | `config/drug_expectations.csv` | 院内品种交代要点配置 |
| `--quiet` | 关闭 | 只落盘不打印摘要 |
| `PHARMACY_EXPECTATIONS` | — | 供界面与调度器读取同一份院内配置 |

### CLI 子命令 / 接口端点

| 命令或路径 | 用途 | 关键参数 |
|------------|------|----------|
| `python -m pharmcounsel.cli check` | 跑一次核对并落核对表 | `--sample` `--out` `--expectations` `--quiet` |
| `python -m pharmcounsel.cli retry` | 失败笔退回待转写，写回失败笔按幂等键重投 | `--db` `--case-id` `--quiet` |
| `python -m pharmcounsel.cli export` | 周度缺项汇总（按要素 / 品种，UTF-8 BOM） | `--sample` `--out` `--since` `--until` `--quiet` |
| `python -m pharmcounsel.cli replay` | 端到端回放记录（逐步状态 / 耗时 / 错误码，脱敏） | `--sample` `--out` `--dispense` `--quiet` |
| `python -m pharmcounsel.app` | 启动桌面常驻小工具（主窗 + 托盘 + 投递监听） | `--sample` `--inbox` `--no-tray` |
| `POST {asr_base_url}/v1/audio/transcriptions` | 出站转写（OpenAI 兼容） | `multipart: file/model/response_format=verbose_json/spk`；`authorization: bearer $ASR_API_KEY` |
| `GET {his_base_url}/api/v1/pharmacy/dispenses` | 读发药明细 | `date` `window`；`authorization: bearer $HIS_API_TOKEN` |
| `POST {pharmacy_base_url}/api/v1/counsel-records` | 写回药房交代记录台账 | 逐条要素 id / 判定值 / 原话秒数 / 依据条款 / 确认人；带 `Idempotency-Key` 头 |

> 三个出站端点与凭据位在本轮落盘为正式对接规范，**本轮未实连院内端点**；命令行演示走文件投递形态。替身只出现在测试数据层，不是最终集成面。

### 错误与降级

| 场景 | 表现 | 处理方式 |
|------|------|----------|
| 发药明细缺必需列 | `INGEST_SCHEMA_ERROR` | 明确列出缺哪列与实际列名，不填空值 |
| 目录文件编码不是 UTF-8 | 自动按 GB18030 回退 | 目录读取带编码回退，生僻字（Ⅱ、B₂）原样读出 |
| 脏行（缺发药单号 / 时间无法解析） | `MISSING_DISPENSE_NO` / `BAD_DISPENSE_TIME` | 逐行跳过并计数、记原因，不静默丢行 |
| 句级时间戳乱序 | `TURN_OUT_OF_ORDER` | 拒绝该话轮并留原因，不静默排序 |
| 转写响应不带说话人 | `ASR_NO_SPEAKER` | 本笔全部要素判未判定、阻断写回；不退化为「整段当药师说话」 |
| 转写服务不可达 / 超时 | `ASR_UNREACHABLE` / `ASR_TIMEOUT` | 退回待转写，不生成任何要素、不发写回 |
| 药品目录取不到 | `CATALOG_UNAVAILABLE` | 同类药品要素判未判定，不猜同类 |
| 同一通用名多规格 | `CATALOG_AMBIGUOUS` | 拒绝自动绑定，转人工选规格 |
| 医保参数表缺该药 | `COVERAGE_PARAM_MISSING` | 该要素恒未判定、阻断写回；模型给的数值一律丢弃 |
| 医保参数尚未生效 | `COVERAGE_PARAM_NOT_EFFECTIVE` | 判未判定，不取未生效的值 |
| 时间窗重叠命中多笔 | `DISPENSE_AMBIGUOUS` | 拒绝自动匹配，转人工选择 |
| 院内缺该品种交代要点配置 | `NO_EXPECTATION_CONFIG` | 对应要素判未判定（依据不足），不计漏项 |
| 目录里没有同类条目 | `NO_SAME_CLASS_CANDIDATE` | 该要素判未判定且**不适用**，不阻断写回 |
| 甲类 / 自费药的先行自付比例 | `NOT_APPLICABLE_甲类` | 该要素不适用，不阻断写回 |

### 对接现有系统

- **转写服务**：请求 `multipart` 带 `file`、`model`、`response_format=verbose_json`、`spk=true`；响应按 `segments[]{start,end,text,speaker}` + `text`/`language`/`duration` 解析。句级时间戳在 OpenAI 兼容端点是**秒**、在原生识别端点是**毫秒**，解析时按录音时长判定单位，单位错位会被当成越界而不落库。
- **HIS 发药查询**：按 `date` + `window` 取发药明细，字段落到统一内部结构（`dispense_no` / `drug_code` / `drug_name` / `spec` / `qty` / `insurance_class` / `pre_pay_ratio` / `prescription_no` / `window_id` / `dispense_time`）。
- **药房台账写回**：逐条带要素 id、判定值、原话秒数、依据条款、确认人、参数版本与目录版本快照；带 `Idempotency-Key: sha256(dispense_no|audio_sha256)`，重复投递只写一次。
- **凭据**：三个端点的凭据一律从环境变量读，不写进代码、不落配置文件。
- **音频不出院**：录音本体不进要素台账、不进导出包，只留路径与 sha256。

## 典型场景

### 场景 1：窗口药师发药间隙核一笔

1. 窗口录音到达投递目录，工具自动开始转写与核对。
2. 药师在核对表上看到这一笔缺了哪几项、每项漏在哪一秒、依据是哪条。
3. 药师逐条确认或改判；确认无「适用的未判定项」后，一次写回台账并留下回执。

```bash
# 投递目录跑到核对表（运维通道，跑批同样适用）
python3 -m pharmcounsel.cli check --sample inbox/2026-11-20 --out out/verdicts.csv
# 打开 out/verdicts.csv，每行一条要素结论：判定值 + 原话秒数 + 依据条款
```

### 场景 2：药事质量岗周度抽检

1. 抽检窗口选一周的若干笔，导出核对表。
2. 按要素与品种两个维度汇总，看漏项集中在哪几项、哪几个品种。
3. 缺的要素回到窗口交代清单与院内品种要点配置里补。

```bash
# 汇总（按要素 / 品种两个维度，CSV UTF-8 BOM 便于 Excel 打开）
python3 -m pharmcounsel.cli export --since 2026-11-10 --out out/weekly-summary.csv
```

### 场景 3：信息科排障转写能力

1. 转写服务返回里没有说话人字段时，工具报 `ASR_NO_SPEAKER` 并把本笔全部判为未判定。
2. 界面给出「一键复制诊断」，含端点、HTTP 状态、耗时与已重试次数。
3. 确认院内 ASR 是否启用说话人分离后，恢复该笔处理。

```bash
# 复盘一次失败的转写，输出逐步状态与耗时
python3 -m pharmcounsel.cli replay --sample tests/samples --dispense FY20261120001 --out out/replay.json
```

### 场景 4：常驻值守（窗口工位机）

1. 启动常驻小工具：主窗显示当前笔，关掉主窗后退到托盘，投递监听继续跑。
2. 药师把录音丢进 `inbox/<窗口>/`，工具按内容 sha256 去重、落 case、等待核对；同一段录音换名字也不会重复处理。
3. 进程重启后读投递台账续跑，未处理的录音继续排队；失败笔用 `retry` 退回待转写。

```bash
# 启动常驻小工具（托盘 + 投递目录轮询）
python -m pharmcounsel.app --inbox inbox
# 重启或排障后：把失败笔退回待转写
python -m pharmcounsel.cli retry --db ~/.pharmcounsel/state.db
```

## 输出样例

### 终端摘要

```
■ FY…002 头孢呋辛酯片（W03）  命中 3 · 漏项 3 · 未判定 0 · 冲突 1  → 可写回
   [命中] 用法与频次 @126.0s  「一天两次」 （每日 2 次）
            依据：《处方管理办法》(卫生部令第53号) 第三十三条
   [冲突] 疗程 @140.0s  「吃五天」 （疗程与院内配置不符：交代 5 天，配置 7 天）
            依据：《处方管理办法》(卫生部令第53号) 第三十三条
   [漏项] 同类药品信息告知 @112.0s （未告知同类药品信息（目录同类条目：头孢克肟分散片））
            依据：《处方管理办法》(卫生部令第53号) 第四十一条
   [漏项] 乙类先行自付比例 @112.0s （未告知乙类先行自付比例）
            依据：《基本医疗保险用药管理暂行办法》(国家医疗保障局令第1号) 第二十五条
   患者问：医保报吗？自己要掏钱不？；要吃几天？
```

### 逐条要素核对表（`out/verdicts.csv`）

| 列 | 含义 |
|----|------|
| `dispense_no` / `drug_name` / `drug_code` / `window_id` | 这一条属于哪一笔发药 |
| `element_id` / `element_name` | 要素 id 与中文名（`dose` / `frequency` / `course` / `storage` / `same_class` / `insurance_class` / `prepay_ratio`） |
| `verdict` | `hit` 命中 / `miss` 漏项 / `unknown` 未判定 / `conflict` 冲突 |
| `evidence_text` / `evidence_start_s` / `evidence_end_s` | 命中原话与秒级锚点（可回听） |
| `basis_ref` | 判定依据（文件 + 文号 + 条款） |
| `confidence` / `source` | 置信度与判定来源（规则 / 模型 / 人工） |
| `note` | 未判定原因、冲突双方的值等 |
| `applicable` | 该要素对本笔是否适用（不适用不阻断写回） |
| `writeback_ready` | 本笔是否允许写回 |

### 样例输入目录（`tests/samples/`）

| 文件 | 形态 | 演示的失败路径 |
|------|------|----------------|
| `pharmacy_dispense_sample.xlsx` | 合并表头 xlsx | 缺发药单号、时间无法解析两行脏数据被跳过并记原因 |
| `drug_catalog_sample.csv` | GB18030 编码 CSV | 编码回退；含下标「B₂」等生僻字；通用名 / 商品名 / 别名数组 |
| `insurance_params_sample.csv` | 参数 CSV | 缺该药时判 `COVERAGE_PARAM_MISSING` 并阻断写回 |
| `turns_sample.json` | OpenAI 兼容 `segments[]` | 秒级时间戳 + 匿名说话人标签 |

## 概念 / 实测对照

### 视觉目标

结构化视觉目标卡见 `docs/concepts/visual-target.md`：左栏话轮时间轴（药师侧 / 患者侧分栏 + 秒级刻度），右栏 7 行要素清单（命中 / 漏项 / 未判定 / 冲突 / 不适用），顶部一行汇总数字，底部写回按钮与回执条。本轮环境不具备图像生成能力，只提供结构化视觉目标卡，**不伪造概念图**。

### 实测证据

本轮已落地的真实产物有三类：

1. **命令行核对结果**（见上方「输出样例」，由 `python3 -m pharmcounsel.cli check` 实际跑出）与 `out/verdicts.csv`（35 条要素判定）。
2. **发布态主屏的真实渲染**（真令牌 + 真样式表 + 真 PySide6 离屏渲染，判定结果来自 `tests/samples/` 的真实样例，`QT_QPA_PLATFORM=offscreen python3 scripts/capture_release_screens.py` 可复现；截图前判定回归全绿）：

![主屏 · 满数据 1440×900：左栏话轮时间轴（秒级刻度、右对齐等宽秒数），右栏 7 行要素清单（命中/漏项/未判定三态，逐条带条款依据），顶部汇总数字，底部写回条](docs/screenshots/main-full-1440x900.png)

![主屏 · 空态 1440×900：没有待核对笔，给出「打开投递目录」下一步动作](docs/screenshots/main-empty-1440x900.png)

![主屏 · 错态 1440×900：转写服务不可达，按错误码给文案，带「复制诊断」与重试动作](docs/screenshots/main-error-1440x900.png)

![主屏 · 加载态 1440×900：转写进行中，进度条推进且可取消，界面不阻塞](docs/screenshots/main-loading-1440x900.png)

3. **四档视口验证**（同一笔满数据主屏 + 回执条展开，确认各视口不塌）：

![视口 1440×900](docs/screenshots/viewport-1440x900.png)

![视口 1280×800](docs/screenshots/viewport-1280x800.png)

![视口 1024×768](docs/screenshots/viewport-1024x768.png)

![视口 768×1024](docs/screenshots/viewport-768x1024.png)

4. **设计系统样张**（真令牌 + 真样式表 + 真 PySide6 离屏渲染，`python3 scripts/capture_theme_specimen.py` 可复现）：

![设计令牌样张 · 控件态：主按钮、幽灵按钮、危险按钮、禁用态、聚焦态、错误态、勾选、下拉、进度、表格、标签页、状态栏](docs/screenshots/theme-specimen-controls.png)

![设计令牌样张 · 基础层：字号阶梯、语义四色、间距栅格、圆角与动效档位](docs/screenshots/theme-specimen-foundations.png)

> **诚实标注**：上方「视觉目标」是设计意图（结构化描述），本轮环境不具备图像生成能力，不伪造概念图；「实测证据」里的主屏与视口截图都是**真实渲染**，判定值取自 `tests/samples/` 的真实样例（35 条要素判定）。两侧仍有差距：视觉目标卡写的是两栏话轮，实测是三栏 —— 说话人分离不可用时的话轮单独进「角色待定」栏，宁可明说「还不知道」也不猜是哪一侧；目标卡是静态示意，实测截图里有逐条勾选、秒数锚点、可展开回执与错误码诊断。ASR、HIS、台账写回在本轮**未实连院内端点**，界面展示的是本地真实样例跑出来的结果，不是院内生产数据；写回按钮在截图里可点是因为该笔已逐条确认，真实写回仍需院内端点与回执。视觉差距不用事后效果图抹平。

## 架构与数据流

```
┌────────────────┐  ┌────────────────┐  ┌────────────────┐
│  发药明细        │  │  转写结果        │  │ 药品目录/医保参数 │
│ xlsx/视图/接口   │  │ segments[]      │  │ csv/xlsx/接口    │
└───────┬────────┘  └───────┬────────┘  └───────┬────────┘
        │                   │                   │
        └─────────┬─────────┴───────────────────┘
                  ▼
      ┌───────────────────────────────┐
      │ 统一内部结构                    │
      │ DispenseRecord / Turn /        │
      │ CatalogEntry / CoverageParam   │
      └───────────────┬───────────────┘
                      ▼
      ┌───────────────────────────────┐
      │ 对齐 → 归属 → 说话人角色 → 判定  │
      │ 命中 / 漏项 / 未判定 / 冲突      │
      └───────────────┬───────────────┘
                      ▼
      ┌───────────────────────────────┐
      │ 核对表（草稿）→ 药师逐条确认      │
      │ → 幂等写回 → 回执（已生效事实）   │
      └───────────────────────────────┘
```

### 关键不变量

- **未判定不等于漏项**：依据不足、数据缺失、角色判不准一律判未判定；统计口径里未判定单独成列，不计作错误。
- **医保口径只认参数表**：发药明细里的 `pre_pay_ratio` 只是导出内容，不作判定依据；模型给出的任何比例一律丢弃。
- **写回前必须逐条确认**：核对表在药师逐条勾选前一律是草稿；本笔存在适用的未判定项时写回动作被禁用；写回接口返回回执后才成为已生效事实。
- **幂等**：同一笔重复投递（同一 `dispense_no` + 同一录音 sha256）只写一次，与时间戳、重试次数无关。
- **失败不静默改数据**：转写失败、参数缺失、目录不可得都不写入要素结论、不发写回请求，只改状态并留审计。
- **音频不落台账**：录音只留路径与 sha256，不进要素表、不进导出包；要素表不落姓名 / 证件号 / 住院号。

## 安全与合规边界

- 只核对「药师是否交代」，**不判断用药适宜性**，不输出诊断与治疗建议，不判说话人执业资质。
- 核对表在药师逐条确认前是草稿；已生效事实以药房台账回执为准，最终责任在药师与药事会。
- 模型输出不得未经药师逐条确认推进任何业务状态；模型不可达时退回确定性兜底，未命中一律未判定。

## 验收与自检

| 验收项 | 命令 | 期望结果 |
|--------|------|----------|
| 跑通一次核对 | `python3 -m pharmcounsel.cli check --sample tests/samples --out out/verdicts.csv` | 打印逐笔摘要并写出核对表 |
| 产物落盘 | `head -2 out/verdicts.csv` | 表头含 `verdict` / `evidence_start_s` / `basis_ref` / `writeback_ready` |
| 判定条数 | `python3 -c "import csv;print(len(list(csv.DictReader(open('out/verdicts.csv',encoding='utf-8-sig')))))"` | `35`（5 笔 × 7 要素） |
| 脏行被跳过 | 同上命令的输出尾部 | 出现 `MISSING_DISPENSE_NO` 与 `BAD_DISPENSE_TIME` 两行原因 |
| 测试全绿 | `QT_QPA_PLATFORM=offscreen python3 -m pytest tests/ -q` | 全部 passed（含接线 / 打磨 / 托盘监听 / 四子命令） |
| 令牌与样式表一致 | `python3 scripts/build_theme.py --check` | 打印「生成物与令牌一致。」 |
| 界面体检无错 | `cd <round 根目录> && python3 cf_ui_ref.py --audit pharmacy-counsel-check` | `0 error / 0 warn` |
| 发布态截图可复现 | `QT_QPA_PLATFORM=offscreen python3 scripts/capture_release_screens.py` | 重出四态 + 四档视口共 8 张，真渲染、Qt 样式解析零告警 |
| 样张可复现 | `python3 scripts/capture_theme_specimen.py` | 重出两张样张，Qt 样式解析零告警 |
| 样例可重跑 | `python3 scripts/make_samples.py` | 四份样例重新生成，内容一致 |
| 产物可复现 | 连续跑两次 `check` | 两份 `verdicts.csv` 字节一致 |

## 项目结构

```
pharmacy-counsel-check/
├── pharmcounsel/                    # 产品代码（包）
│   ├── cli.py                       # 运维通道：check / retry / export / replay 四子命令
│   ├── app.py                       # 桌面常驻入口：主窗 + 托盘 + 投递监听
│   ├── pipeline.py                  # 主路径编排：取数→对齐→归属→判定→产物
│   ├── models.py                    # 内部核心结构：Turn / DispenseRecord / ElementVerdict / 审计 / 回执
│   ├── elements.py                  # 7 项要素清单、条款依据表与语义槽抽取
│   ├── verdict.py                   # 判定内核：命中/漏项/未判定/冲突四值互斥完备
│   ├── align.py                     # 药名→目录对齐、话轮→发药笔归属
│   ├── role.py                      # 匿名 spk → 药师侧/患者侧语义角色
│   ├── report.py                    # 核对表落盘与终端摘要
│   ├── errors.py                    # 产品级错误码与降级路径
│   ├── config.py                    # 外发端点与凭据的环境变量配置面
│   ├── state.py                     # 本机 SQLite：按笔分层、幂等唯一索引、只增不改审计
│   ├── tokens.py                    # 设计令牌真源解析（构建期与运行期共用）
│   ├── tray.py                      # 系统托盘常驻与右键菜单（无托盘环境降级）
│   ├── watcher.py                   # 投递目录监听：文件级去重、幂等键、断点续跑
│   ├── weekly.py                    # 周度缺项汇总 CSV（按要素 / 品种，UTF-8 BOM）
│   ├── ui/                          # 桌面主屏（PySide6，令牌先行）
│   │   ├── theme.py                 # 样式表加载、令牌取值、等宽数字字体、图标渲染
│   │   ├── states.py                # 交互五态 + 屏幕三态 + 判定四值文案与图标
│   │   ├── models.py                # QTableView 的表模型：要素清单 / 话轮时间轴
│   │   ├── widgets.py               # 汇总条、状态面板、判定胶囊、可展开回执条
│   │   ├── main_window.py           # 主屏四区骨架与状态切换（不判定）
│   │   ├── wiring.py                # 交互接线：双向定位、汇总、改判审计、回执
│   │   ├── polish.py                # 三态打磨：加载/空/错、焦点、三处动效降级
│   │   ├── errors_ui.py             # 错误码文案表与一键复制诊断
│   │   ├── motion.py                # 三处动效落点与 reduced-motion 降级
│   │   └── workers.py               # 线程池异步任务：进度 + 协作式取消
│   └── ingest/                      # 取数适配层
│       ├── xlsx_dispense.py         # 形态一：发药明细 xlsx（合并表头、脏行）
│       ├── csv_tables.py            # 形态二：目录 / 医保参数 / 院内配置 CSV
│       ├── turns_json.py            # 转写结果 → 话轮（秒毫秒判定、乱序拒绝）
│       └── textio.py                # 编码回退（UTF-8 / GB18030）与多值字段拆分
├── config/
│   └── drug_expectations.csv        # 院内品种交代要点配置（药事部门维护）
├── scripts/
│   ├── make_samples.py              # 形态样例生成脚本（可重跑）
│   ├── build_theme.py               # 令牌真源 → theme.qss / tokens.css / 图标 / DESIGN.md
│   ├── capture_theme_specimen.py    # 离屏渲染设计系统样张（真 Qt 渲染，可复现）
│   ├── capture_main_skeleton.py     # 主屏骨架四态截图（阶段证据）
│   └── capture_release_screens.py   # 发布态四态 + 四档视口截图（真 PySide6 渲染）
├── design-system/
│   └── default/tokens.json          # 设计令牌真源（色值/字号/间距/圆角/动效时长）
├── assets/
│   └── icons/                       # 24×24 线性图标（描边色取自令牌）
├── theme.qss                        # Qt 样式表（由令牌生成，覆盖二十类以上控件）
├── tests/
│   ├── test_vertical_slice.py       # 竖切验证：取数→判定→产物
│   ├── test_theme.py                # 令牌守门：生成物一致、对比度、焦点态、无裸色值
│   ├── test_ui_skeleton.py          # 主屏骨架：四区 + 七态 + 判定四值 + 令牌纪律
│   ├── test_ui_wiring.py            # 接线守门：界面状态与业务状态一致
│   ├── test_ui_polish.py            # 三态打磨：进度/取消/诊断/焦点/三处动效降级
│   ├── test_tray_watcher.py         # 托盘降级 + 投递去重 + 断点续跑
│   ├── test_cli_commands.py         # 四运维子命令各自跑通
│   └── samples/                     # 形态样例（合成脱敏，不参与准确率声称）
├── docs/
│   ├── DESIGN.md                    # 设计规范（配色/字号/间距/动效，由令牌生成）
│   ├── concepts/visual-target.md    # 结构化视觉目标卡
│   └── screenshots/                 # 真实运行截图（设计系统样张 + 后续主屏截图）
├── out/                             # 运行产物（核对表），不入库
├── requirements.txt                 # 依赖清单
├── pyproject.toml                   # 打包与 pytest 配置
├── qrcode.jpg                       # 关注二维码
└── README.md                        # 本文件
```

## License

MIT

---

## 关注我们

欢迎扫码关注公众号，获取项目更新与交流加群：

![关注我们](qrcode.jpg)