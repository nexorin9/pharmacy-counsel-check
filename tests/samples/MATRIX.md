# 真实形态样例矩阵（`tests/samples/`）

> 每个样例写明：文件名 → 形态 → 要触发的失败路径 → 期望错误码。
> 后续 adapter / 匹配 / 音频任务直接引用本矩阵，不重复造数据。
> 本文件只**补充**失败形态样例；task 1 依赖的 4 份原样例未改动。
> 重新生成：`python3 scripts/make_matrix_samples.py`（幂等）。

## 1. 对照表

| 样例文件 | 形态 | 失败路径 | 期望错误码 / 结果 | 断言点 |
|----------|------|----------|-------------------|--------|
| `matrix_multi_header.xlsx` | xlsx 合并大标题 + 合并分组表头 + 第 3 行真列名 | 多表头识别；两行脏数据跳过 | 4 条有效 + 2 行跳过（`MISSING_DISPENSE_NO` / `BAD_DISPENSE_TIME`） | 表头行被自动识别，不写死行号 |
| `matrix_dirty_rows.xlsx` | xlsx 单行表头 + 连续脏行 | 空值与脏行不静默丢弃 | `records=2`，跳过 5 行：3×`MISSING_DISPENSE_NO` + 2×`BAD_DISPENSE_TIME` | 逐行跳过原因可回查 |
| `matrix_gb18030_rare_chars.csv` | GB18030 CSV | 生僻字 `B₂` / `Ⅱ` / `Ⅲ` / `䶮` 在 UTF-8 下整表炸掉 | 编码回退命中 `gb18030`，药名原样保留 | 不丢字、不替换成问号 |
| `matrix_missing_columns.csv` | UTF-8 CSV（缺 `pre_pay_ratio` 列） | 缺必需列不得填空 | `IngestSchemaError` / `INGEST_SCHEMA_ERROR`，信息含 `pre_pay_ratio` 与实际列名 | 报错而非静默填 0 |
| `matrix_catalog_ambiguous.csv` | CSV 目录，同通用名两种规格 | 目录歧义：多候选拒绑定 | `align_catalog` → `CATALOG_AMBIGUOUS`，候选 2 条 | 不猜规格 |
| `matrix_window_overlap.xlsx` | xlsx，同窗口同一时刻三笔 | 时间窗重叠 >2 笔拒绝自动匹配 | `attribute_turns` → `DISPENSE_AMBIGUOUS`（对应异常类 `DispenseAmbiguous`） | 转人工选择，不归给任一笔 |
| `matrix_fake.wav` | 扩展名 `.wav`，内容是明文文本 | 扩展名与内容不符 | `AsrAudioInvalid` / `ASR_AUDIO_INVALID` | 按魔数识别，不看扩展名 |
| `matrix_corrupt.mp3` | 扩展名 `.mp3`，只有 `ID3` 头、帧体截断 | 损坏音频 | `AsrAudioInvalid` / `ASR_AUDIO_INVALID` | 探测失败显式报错，不静默继续 |

## 2. 错误码口径

| 错误码 | 异常类（定义于 `pharmcounsel/errors.py`） | 本矩阵触发样例 |
|--------|------------------------------------------|----------------|
| `INGEST_SCHEMA_ERROR` | `IngestSchemaError` | `matrix_missing_columns.csv` |
| `CATALOG_AMBIGUOUS` | （`align_catalog` 的 `AlignmentResult.reason`，对应 `CatalogUnavailable` 语义） | `matrix_catalog_ambiguous.csv` |
| `DISPENSE_AMBIGUOUS` | `DispenseAmbiguous` | `matrix_window_overlap.xlsx` |
| `ASR_AUDIO_INVALID` | `AsrAudioInvalid` | `matrix_fake.wav` / `matrix_corrupt.mp3` |

`MISSING_DISPENSE_NO` / `BAD_DISPENSE_TIME` 是 `SkippedRow.reason` 的跳过原因，
不是产品错误码；二者必须逐行记录，不得静默丢行。

## 3. 音频样例的测试边界

音频规范化模块（task 10）尚未落地，`tests/test_sample_matrix.py` 中对两份坏音频
用**数据形态守门**：按魔数（`RIFF....WAVE` / `ID3` 或 MPEG 帧同步）判断，
不符即抛 `AsrAudioInvalid`。这样既守住样例本身的真实性，也把期望错误码钉住；
待 task 10 的 `asr/audio.py` 落地后，测试改调真实模块即可，样例文件不用换。

## 4. 与原样例的边界

task 1 依赖的 4 份样例（`pharmacy_dispense_sample.xlsx`、`drug_catalog_sample.csv`、
`insurance_params_sample.csv`、`turns_sample.json`）**未改动**。
本矩阵新增 8 份 `matrix_*` 文件，彼此独立，可单独删除重建。
