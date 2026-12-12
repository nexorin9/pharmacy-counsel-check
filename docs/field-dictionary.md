# 三端点接口字段字典

> 对外接口与内部核心结构的字段规范真源。三形态取数 adapter 与出站客户端都按本字典拼装/解析字段，字段改名即在此登记。凭据只从环境变量读，代码内无硬编码。

## 1. ASR 出站 · `POST {ASR_BASE_URL}/v1/audio/transcriptions`

OpenAI 兼容转写端点；凭据 `Authorization: Bearer $ASR_API_KEY`。

| 字段 | 位置 | 类型 | 必填 | 说明 |
|---|---|---|---|---|
| `file` | multipart | binary | 是 | 规范化后的 16k 单声道 s16le 音频 |
| `model` | form | string | 是 | `$ASR_MODEL`，默认 `sensevoice` |
| `response_format` | form | string | 是 | 固定 `verbose_json` |
| `spk` | form | string | 是 | 固定 `true`，请求说话人分离 |

响应 `verbose_json` 字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `segments[]` | array | 句级转写，每项 `{start, end, text, speaker}` |
| `text` | string | 整段文本 |
| `language` | string | 语种 |
| `duration` | number | 录音时长（用于判定句级时间戳单位：秒/毫秒） |

## 2. HIS 读 · `GET {HIS_BASE_URL}/api/v1/pharmacy/dispenses?date=&window=`

凭据 `Authorization: Bearer $HIS_API_TOKEN`。分页拉取。响应逐条落到 `DispenseRecord`：

| 内部字段 | 类型 | 说明 |
|---|---|---|
| `dispense_no` | string | 发药单号，药房侧权威主键 |
| `drug_code` | string | 医保 23 位编码 |
| `drug_name` | string | 药品名（可能为商品名） |
| `spec` | string | 规格 |
| `qty` | string | 数量 |
| `insurance_class` | string | 医保类别（甲类/乙类/自费） |
| `pre_pay_ratio` | number | 导出列，仅作导出内容，不参与判定 |
| `prescription_no` | string | 处方号 |
| `window_id` | string | 发药窗口号 |
| `dispense_time` | datetime | 发药时刻，用于时间窗弱匹配 |

## 3. 药房写回 · `POST {PHARMACY_BASE_URL}/api/v1/counsel-records`

凭据 `Authorization: Bearer $PHARMACY_TOKEN` + `Idempotency-Key: sha256(dispense_no|audio_sha256)`。

| 字段 | 类型 | 说明 |
|---|---|---|
| `dispense_no` | string | 幂等绑定主键 |
| `element_id` | string | 七要素之一 |
| `verdict` | string | hit / miss / unknown / conflict |
| `evidence_start_s` | number | 原话秒级锚点 |
| `basis_ref` | string | 条款依据（文件+文号+条款） |
| `confirmer` | string | 确认药师 |
| `param_version` | string | 医保参数版本快照 |
| `catalog_version` | string | 药品目录版本快照 |

回执逐条返回：回执号 / 条目数 / 写回时刻 / 逐条成功失败。

## 4. 院内药品目录

| 字段 | 类型 | 说明 |
|---|---|---|
| `drug_code` | string | 医保 23 位编码 |
| `generic_name` | string | 通用名 |
| `brand_names[]` | array | 商品名数组 |
| `alias[]` | array | 别名数组 |
| `spec` | string | 规格 |
| `hospital_code` | string | 院内码 |
| `catalog_version` | string | 目录版本（多版本按生效时间取最新并快照） |

## 5. 医保支付参数

| 字段 | 类型 | 说明 |
|---|---|---|
| `drug_code` | string | 按此键取比例 |
| `pre_pay_ratio` | number | 乙类先行自付比例（唯一权威来源） |
| `param_version` | string | 参数版本 |
| `effective_date` | date | 生效日；晚于发药时间则判参数不可用 |

## 6. 核对表导出列（`out/verdicts.csv`，UTF-8 BOM）

`dispense_no` / `drug_name` / `drug_code` / `window_id` / `element_id` / `element_name` / `verdict` / `evidence_text` / `evidence_start_s` / `evidence_end_s` / `basis_ref` / `confidence` / `source` / `note` / `applicable` / `writeback_ready`

导出物不落姓名 / 证件号 / 住院号。
