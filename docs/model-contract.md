# 模型网关契约（ModelGateway）

本文件是 `pharmcounsel/model/` 的对外契约：单一 `ModelGateway`、**一种** OpenAI-compatible
协议、只做三件不可替代的事。业务层不得直接耦合任何厂商 SDK；本轮不实连院内端点，
测试替身只在 `tests/` 数据层，不是最终集成面。

## 1. 协议、配置与硬边界

| 项 | 取值 |
|---|---|
| 协议 | `POST {MODEL_BASE_URL}/v1/chat/completions` |
| 鉴权 | `Authorization: Bearer $MODEL_API_KEY` |
| 请求体 | `model` / `messages[system,user]` / `temperature=0` / `response_format={"type":"json_object"}` |
| 配置来源 | `Settings.from_env()`：`MODEL_BASE_URL` / `MODEL_API_KEY` 必填，`MODEL_NAME` / `MODEL_TIMEOUT` 有默认值 |
| 缺配置行为 | `CONFIG_MISSING`，错误信息逐字列出缺失的环境变量名（`MODEL_BASE_URL` / `MODEL_API_KEY`），绝不静默用默认值连错地址 |
| 重试 | 上限 2 次（首次 + 2 次重试 = 3 次 HTTP 尝试），指数退避 `0.5s → 1.0s`，可注入 `sleep` / `session` / `audit_store` |
| 响应校验 | pydantic v2 严格模型（`extra="forbid"`）；不合 schema、语义不合法、JSON 不可解析一律 `MODEL_UNPARSABLE`，**不静默修补** |

模型输出的数值一律不进业务判定：结构化响应里**没有**剂量值、先行自付比例等数值槽；
`confidence` 只表示「这条候选可信吗」，不是任何医保/剂量数值。先行自付比例只认医保支付
参数表（见 `spec.md` R7），模型给的数值一律丢弃。

## 2. 三件事的请求与响应 schema

以下字段定义与 `pharmcounsel/model/schemas.py` 逐字对应；`source` 由网关写入，模型自报一律归一。

### 2.1 匿名 spk → 药师侧 / 患者侧 / 无法判定

方法：`ModelGateway.classify_roles(turns)`

请求 `RoleClassifyRequest`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `turns` | `SpeechTurn[]` | 每项 `turn_id` / `spk`（匿名标签）/ `text` |

响应 `RoleClassifyResponse`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `assignments` | `RoleAssignment[]` | 每个 spk 一条 |
| `reason` | `str` | 说明 |
| `source` | `str` | 固定 `ai` |

`RoleAssignment`：`spk: str`、`role: pharmacist\|patient\|unknown`（三值，越界即不可解析）、
`confidence: float ∈ [0,1]`、`evidence: str`、`source: str`、`note: str`。

语义校验：返回的 spk 必须来自输入，且同一 spk 不重复；只判「哪一侧是药师」，不判执业资质。

### 2.2 口语改述 → 要素 id

方法：`ModelGateway.extract_elements(turns, element_ids, drug_name="")`

请求 `ElementExtractRequest`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `turns` | `SpeechTurn[]` | 同上 |
| `element_ids` | `str[]` | 本次候选要素清单（7 项的子集） |
| `drug_name` | `str` | 药名（可选，仅作上下文） |

响应 `ElementExtractResponse`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `items` | `ElementHit[]` | 每条一个要素 |
| `source` | `str` | 固定 `ai` |

`ElementHit`：`element_id: str`、`evidence_text: str`（原话证据，空串即不可解析）、
`confidence: float ∈ [0,1]`、`turn_id: str`、`source: str`、`note: str`。
**刻意不设 `value` / `ratio` / `number` / `prepay_ratio` 字段**：模型多塞任何数值字段都会因
`extra="forbid"` 整条判 `MODEL_UNPARSABLE`，不会被静默忽略或采信。

语义校验：`element_id` 必须属于请求的 `element_ids`，且不重复。

### 2.3 药名别名 → 目录候选 drug_code

方法：`ModelGateway.resolve_drug_candidates(names, catalog)`

请求 `DrugCandidateRequest`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `names` | `str[]` | 口语药名 / 别名 |
| `catalog` | `CatalogHint[]` | 每项 `drug_code` + `names[]`（通用名/商品名/别名） |

响应 `DrugCandidateResponse`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `candidates` | `DrugCandidate[]` | 候选编码列表 |
| `source` | `str` | 固定 `ai` |

`DrugCandidate`：`drug_code: str`、`confidence: float ∈ [0,1]`、`matched_name: str`、
`source: str`、`note: str`。

语义校验：`drug_code` 必须来自请求携带的目录，模型不得发明目录外编码；多候选只做候选，
不自动绑定规格。

## 3. 错误码表与降级动作

| 错误码 | 异常类 | 触发条件 | 重试 | 降级动作 |
|---|---|---|---|---|
| `MODEL_TIMEOUT` | `ModelTimeout` | 读超时 / `requests.exceptions.Timeout` | 是（2 次） | 转确定性兜底 |
| `MODEL_PROTOCOL_ERROR` | `ModelProtocolError` | 5xx、4xx（含 401）、连接失败、其他请求异常 | 是（2 次） | 转确定性兜底 |
| `MODEL_UNPARSABLE` | `ModelUnparsable` | JSON 不可解析、字段缺失/类型错/越界、语义校验失败 | 是（2 次） | 转确定性兜底 |
| `CONFIG_MISSING` | `ConfigMissing` | `MODEL_BASE_URL` / `MODEL_API_KEY` 缺失 | 否 | 直接报错，指出变量名；不转兜底（配置错不是可降级故障） |

三类模型错误重试用尽后抛给调用方，由调用方转 `fallback.py` 的确定性兜底；失败路径**零副作用**：

- 不生成/不改写任何要素结论；
- 不触发任何写回；
- 不把「未判定」改写成「漏项」；
- 只落一条带错误码、重试次数、HTTP 状态的审计。

`ModelGateway` 本身不持有状态库、要素表与写回客户端的引用，业务状态迁移仍由状态机单点守卫。

## 4. 确定性兜底与降级语义

| 能力 | 复用逻辑 | 命中 | 未命中 |
|---|---|---|---|
| 角色 | `pharmcounsel.role.attribute_roles` | 低置信候选，标「低置信·待人工复核」 | 全部 `unknown` |
| 要素 | `pharmcounsel.elements.EXTRACTORS` | 候选证据 + 低置信 + 待人工复核，`verdict=unknown` | `verdict=unknown`，note 注明「非漏项」 |
| 药名 | `pharmcounsel.align.align_catalog` | 精确命中给低置信候选；多候选列全候选拒歧义 | 空候选，交上层按未绑定处理 |

兜底结果里 `verdict` 恒为 `unknown`，**永远不出现 `miss`**，也不坐实 `hit`——两者都必须经药师
逐条确认。兜底只取原话证据与秒数，丢弃规则抽出的数值槽（例如「先行自付五成」不会产出 50 这个数）。

## 5. 调用审计字段表

一次逻辑调用落一条 `CallAudit`，以下六项必备：

| 字段 | 类型 | 说明 |
|---|---|---|
| `call_id` | `str` | 本次调用关联 id（UUID4 hex），人工改判按它回写 |
| `model_name` | `str` | 实际模型名；兜底调用记为 `deterministic-fallback` |
| `input_hash` | `str` | 请求体规范化 JSON 的 sha256（键排序、中文不转义） |
| `elapsed_ms` | `int` | 逻辑调用耗时（毫秒） |
| `http_status` | `int \| null` | 最后一次 HTTP 状态；连接失败/超时为 null |
| `human_overridden` | `bool` | 是否被人工否决改判 |

补充排障字段：`operation`（三件事之一）、`source`（`ai` / `rule`）、`endpoint`、`attempts`、
`retry_count`、`error_code`、`fallback_reason`、`created_at`、`override`。

调用方在人工改判时执行 `apply_human_override(call_id, reviewer, store=..., original=..., revised=..., note=...)`（`store` 省略时用进程级默认审计仓；也可直接调用 `AuditStore.apply_human_override(call_id, reviewer, ...)`）：

- 把 `human_overridden` 置真，并追加 `HumanOverride`（改判人、模型/兜底原判、人改判、理由、时刻）；
- 不改动原始调用事实（模型名 / 输入哈希 / 耗时 / HTTP 状态），形成可核对的「模型说 → 人改」链；
- 未知 `call_id` 报 `KeyError`，不新建幽灵记录；改判人为空报 `ValueError`。

## 6. AI 边界声明

`ai_role=core`，但模型只做三件不可替代的事：匿名 spk → 药师/患者语义角色、口语改述 → 要素 id、
药名别名 → 目录候选。要素齐备性、医保口径、幂等与状态机全部走确定性逻辑。

**模型输出（含兜底输出）不得未经药师逐条确认推进任何业务状态。** 核对表在药师逐条勾选前一律是
草稿/待确认；本笔存在未判定项时写回被门控禁用；只有写回接口返回回执后才成为已生效事实。
模型不可达时退回确定性兜底，命中项标低置信待人工复核，未命中一律 `unknown`，绝不当漏项。
