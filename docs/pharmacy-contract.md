# 药房交代记录写回协议契约

本文件是药房交代记录台账写回的**出站契约**。真实出站代码在
`pharmcounsel/writeback/client.py`，失败恢复在 `pharmcounsel/writeback/retry.py`。
本轮不实连院内端点；HTTP 替身只在 `tests/` 数据层出现，不是最终集成面。

## 端点与凭据

| 项 | 值 |
|---|---|
| 方法 / 路径 | `POST {pharmacy_base_url}/api/v1/counsel-records` |
| 地址来源 | 环境变量 `PHARMACY_BASE_URL`（`Settings.pharmacy_endpoint` 拼路径） |
| 凭据来源 | 环境变量 `PHARMACY_TOKEN`，请求头 `Authorization: Bearer $PHARMACY_TOKEN` |
| 内容类型 | `Content-Type: application/json` |
| 幂等头 | `Idempotency-Key: sha256(dispense_no|audio_sha256)` |

缺 `PHARMACY_BASE_URL` 或 `PHARMACY_TOKEN` 时报 `CONFIG_MISSING`，明确列出缺失变量名；
禁止静默用默认值连错地址。凭据不写进请求体、不进日志、不进回放记录。

## 幂等键规则

```
idempotency_key = sha256( utf8(dispense_no + "|" + audio_sha256) )
```

- 与时间戳、重试次数、确认人、目录版本**无关**；同一笔每次重投都带同一个键。
- 计算复用 `pharmcounsel.state.idempotency_key(dispense_no, audio_sha256)`。
- **双保险**：
  1. 写回前先查 `StateStore.receipt_for(case_id)`，已有回执直接返回，不再发 HTTP；
  2. 回执表 `receipt_no` 唯一索引兜底，同键不会落第二条回执；`cases` 表
     `UNIQUE(dispense_no, audio_sha256)` 保证同键只一笔。
- 部分成功补投沿用**同一幂等键**；已成功条目不重复出现在补投请求体里。

## 请求体字段规范

顶层对象：

| 字段 | 类型 | 说明 |
|---|---|---|
| `case_id` | string | 本机状态库主键，等于幂等键 |
| `dispense_no` | string | 发药单号 |
| `idempotency_key` | string | 与请求头一致，便于服务端核对 |
| `items` | array | 逐条要素记录，见下表 |

`items[]` 每条：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `element_id` | string | 是 | 要素 id（dose / frequency / course / storage / same_class / insurance_class / prepay_ratio） |
| `element_name` | string | 否 | 要素中文名，便于回执核对 |
| `verdict` | string | 是 | 四值之一：`hit` / `miss` / `unknown` / `conflict`；门控后不含适用的 `unknown` |
| `evidence_start_s` | number / null | 否 | 原话起点秒数，由 `evidence_start_ms / 1000` 换算 |
| `basis_ref` | string | 否 | 条款依据（文件 + 文号 + 条款号） |
| `confirmed_by` | string | 是 | 逐条确认人（药师） |
| `param_version` | string | 否 | 医保支付参数版本快照 |
| `catalog_version` | string | 否 | 院内药品目录版本快照 |
| `applicable` | boolean | 否 | 该要素对本笔是否适用 |
| `note` | string | 否 | 备注 |

请求体**不得**出现姓名、证件号、住院号、音频本体或音频文件路径。要素表与导出物走字段白名单，
由 `assert_no_pii_fields` 断言。

## 响应字段与逐条回执

| 字段 | 类型 | 说明 |
|---|---|---|
| `receipt_no` | string | 回执号（必填，缺失按 `WRITEBACK_BAD_RESPONSE` 处理） |
| `item_count` | number | 条目数 |
| `written_at` | string | 写回时刻，ISO 8601 |
| `items[]` | array | 逐条回执：`element_id`、`ok`（或 `success`）、`message`（或 `error`） |

解析后得到 `WritebackReceipt`：`status` 取值 `ok`（全部成功）/ `partial`（部分成功）/
`retry`（全条目失败）。写回成功后才成为已生效事实；回执号 + 条目数 + 写回时刻落库并在 UI 底部展示。

## 错误码表

| 错误码 | 触发 | 状态迁移 | 处理 |
|---|---|---|---|
| `WRITEBACK_GATED` | 存在适用的未判定项 | 不迁移（停在待核对 / 已确认前） | 拒绝写回，列出具体未定要素；不生成回执、不发 HTTP |
| `WRITEBACK_RETRYABLE` | 5xx / 连接失败 / 读超时 / 全条目失败 | `confirmed → writeback_retry` | 指数退避重投上限 5 次；用尽进人工复核队列，保留全部请求与错误信息 |
| `WRITEBACK_PARTIAL` | 部分条目成功 | `confirmed → writeback_retry → written_back` | 只重投未成功条目；已成功条目不重复写；补投成功回已写回 |
| `WRITEBACK_AUTH_FAILED` | 401 / 403 | 不迁移 | 提示信息科核对 `PHARMACY_TOKEN` |
| `WRITEBACK_BAD_RESPONSE` | 非 2xx、缺字段、非 JSON、坏时间 | 不迁移 | 记为协议异常，进人工复核队列排查 |

## 可观测性

每次写回落审计事件 `WRITEBACK`，`call_metadata` 含端点、HTTP 状态、耗时毫秒、幂等键；
全部失败/部分失败进人工队列时另落 `WRITEBACK_MANUAL_QUEUE`，`detail` 含全部请求体与错误信息。
审计链只增不改（SQLite 触发器拒绝 UPDATE / DELETE）。
