# ASR 出站协议契约

本文是门诊药房用药交代要素核验工具的**真实外发字段规范**。厂商改字段时可据此
逐项核对，避免静默解析错位。默认启动路径的代码就在
`pharmcounsel/asr/client.py`（真实 `requests` HTTP 调用），不是任何本地替身。

## 0. 端点、凭据位与真实出站位置

| 项 | 值 |
| --- | --- |
| 真实出站代码 | `pharmcounsel/asr/client.py:transcribe()` / `AsrClient.transcribe()`，`requests.Session.post` 真实发起 |
| 请求拼装 | `pharmcounsel/asr/client.py:build_request()`（可注入字段断言，与发送共用同一份字段） |
| 端点 | `POST {ASR_BASE_URL}/v1/audio/transcriptions`（由 `Settings.asr_endpoint` 拼接） |
| 能力声明 | `GET {ASR_BASE_URL}/v1/models`（探测说话人能力） |
| 凭据位 | `Authorization: Bearer $ASR_API_KEY` |
| 环境变量 | `ASR_BASE_URL`、`ASR_API_KEY`、`ASR_MODEL`、`ASR_TIMEOUT` |
| 守门 | `Settings.from_env().require("asr_base_url", "asr_api_key")`，缺项报 `CONFIG_MISSING` 并指名变量 |
| 默认值 | 模型 `sensevoice`，超时 `30.0` 秒；端点与密钥无默认值，必须注入 |

凭据只从环境变量读，代码内无硬编码。本轮**不实连**院内端点，但协议代码、
字段规范与凭据位均已落盘；测试替身（本地 HTTP stub / fake session）只在
`tests/` 数据层，不是默认集成面。

## 1. 请求字段表

`multipart/form-data`，字段名逐项如下：

| 字段 | 位置 | 类型 | 值 | 说明 |
| --- | --- | --- | --- | --- |
| `file` | multipart part | file | 规范化后的 16k 单声道 s16le wav（`normalized.wav`） | 原文件不动；产物在临时目录转写后清理 |
| `model` | form data | string | `$ASR_MODEL`（默认 `sensevoice`） | 允许覆盖，但不写入凭据 |
| `response_format` | form data | string | 固定 `verbose_json` | 必须带句级 `segments` |
| `spk` | form data | string | 固定 `true` | 请求说话人分离标签 |
| `Authorization` | HTTP header | string | `Bearer $ASR_API_KEY` | 缺密钥即 `CONFIG_MISSING` |
| 超时 | `Session.post(timeout=)` | float | `$ASR_TIMEOUT`（默认 30s） | 读超时归 `ASR_TIMEOUT` |

**热词约束**：OpenAI 兼容端点请求体**不得**出现 `hotwords` / `hotword`。
`build_request()` 通过 `assert_openai_request_has_no_hotwords()` 强制此约束；
热词只用于原生 `/asr` 端点（见 §6）。

## 2. 响应字段表（`verbose_json`）

| 字段 | 层级 | 类型 | 用途 |
| --- | --- | --- | --- |
| `task` | 顶层 | string | 仅记录，不参与判定 |
| `language` | 顶层 | string | 记录语种 |
| `duration` | 顶层 | number（秒） | 录音时长；用于判定句级时间戳单位与越界 |
| `text` | 顶层 | string | 整段文本，仅诊断用，**不**直接归给药师 |
| `segments[]` | 顶层 | array | 句级话轮，交给 `parse_turns` 解析 |
| `segments[].start` | segment | number | 句首时间戳（秒或毫秒，见 §5） |
| `segments[].end` | segment | number | 句尾时间戳（秒或毫秒，见 §5） |
| `segments[].text` | segment | string | 该句文本 |
| `segments[].speaker` | segment | string | 匿名标签（形如 `SPK0`），原样保留为 `Turn.spk` |

**缺字段降级**：缺 `start`/`end`、负值、结束早于开始、晚于录音时长、句级乱序
一律拒收该话轮并留审计原因，**不静默排序、不猜值**；任一有效话轮无
`speaker` 即探测失败，触发 `ASR_NO_SPEAKER`。

## 3. 错误码表（客户端出站映射）

| 服务端返回 / 事件 | 本产品错误码 | 是否重试 | 降级动作 |
| --- | --- | --- | --- |
| HTTP 400 | `ASR_BAD_RESPONSE` | 否 | 退回待转写、不生成要素、不写回、转人工 |
| HTTP 422 | `ASR_BAD_RESPONSE` | 否 | 同上 |
| HTTP 401 | `ASR_AUTH_FAILED` | 否 | 检查 `$ASR_API_KEY`，转人工 |
| HTTP 5xx | `ASR_UNREACHABLE` | 是（2 次） | 退回待转写、退避重试、转人工 |
| 连接失败 | `ASR_UNREACHABLE` | 是（2 次） | 同上 |
| 读超时 | `ASR_TIMEOUT` | 是（2 次） | 同上 |
| 200 但非 JSON | `ASR_BAD_RESPONSE` | 否 | 字段规范核对，转人工 |
| 200 但 `segments` 非数组 | `ASR_BAD_RESPONSE` | 否 | 同上 |
| 无 `speaker` | `ASR_NO_SPEAKER` | 否 | 全要素未判定、阻断写回 |
| 音频损坏/格式不符 | `ASR_AUDIO_INVALID` | 否 | 重新投递录音 |

## 4. 错误语义映射表（服务端返回什么 → 本产品怎么降级）

| 错误码 | 重试 | 终态 | 生成要素 | 写回 | 人工队列 | 审计元数据 |
| --- | --- | --- | --- | --- | --- | --- |
| `ASR_UNREACHABLE` | 2 次指数退避 | 待转写 | 无 | 不写回 | 进 | 端点/状态/耗时/重试数/最终码 |
| `ASR_TIMEOUT` | 2 次指数退避 | 待转写 | 无 | 不写回 | 进 | 同上 |
| `ASR_BAD_RESPONSE` | 否 | 待转写 | 无 | 不写回 | 进 | 同上 |
| `ASR_AUTH_FAILED` | 否 | 待转写 | 无 | 不写回 | 进 | 同上 |
| `ASR_NO_SPEAKER` | 否 | 不可判定 | 全 `unknown` | 阻断 | 进 | 原因指向说话人分离 |
| `ASR_AUDIO_INVALID` | 否 | 转写失败 | 无 | 不写回 | 进 | 探测原因 |

映射表在代码中固化为 `pharmcounsel.asr.retry.ERROR_SEMANTICS`，契约测试
`tests/test_asr_contract.py` 同时断言「错误码 → 状态迁移 → 是否生成要素」三者。

失败零副作用：`assert_zero_side_effects()` 断言要素表无新行、无回执、无写回请求。
不可达/超时/鉴权/坏响应路径不生成任何要素；只有 `ASR_NO_SPEAKER` 会写
`unknown` 要素草稿（永不为 `hit`/`miss`），用于显式告知「未判定」。

## 5. 源端点差异（对照结论）

| 维度 | 源原生端点 `/recognition` | OpenAI 兼容 `/v1/audio/transcriptions`（本产品默认） |
| --- | --- | --- |
| 响应结构 | `{"text", "sentences":[{text,start,end}], "code"}` | `verbose_json`：`segments[]{start,end,text,speaker}` + `text` + `language` + `duration` |
| 说话人 | **不返回 spk**（源服务未加载 `spk_model`） | 返回 `speaker` 匿名标签（`SPK0`） |
| 句级时间戳单位 | **毫秒** | **秒** |
| 热词 | 支持 `hotword` / `hotwords` | **不接受热词字段** |

源 CLI（`funasr/cli.py`）把 `seg["spk"]` 写成 `s["speaker"]`，句级时间戳是
毫秒；源 HTTP 服务（`runtime/python/http/server.py`）的 `/recognition`
不返回 spk，热词只进 `param_dict["hotword"]`。源对乱序时间戳是拒绝
（`_timestamps_are_ordered()`），不是猜序。本产品的 `Turn{turn_id, spk,
start_ms, end_ms, text}` 保留相同字段形状与拒乱序纪律；毫秒↔秒由
`parse_turns` 自动识别，单位错位会被判未判定而不是错位落库。

## 6. 热词可选档

- 默认关闭（`HotwordConfig.enabled=False`）；
- 开启时从院内药品目录抽通用名 / 商品名 / 别名 / 院内码；
- 仅 `native_hotword_params()` 生成热词参数，供原生 `/asr` 端点使用；
- 热词不进入要素判定与医保参数取值路径，只做识别偏置；
- 目录缺失或打不开时返回空词表，默认路径行为不变。

## 7. 测试替身声明

`tests/` 下的本地 HTTP stub 与 fake session **仅作测试数据层**，用于逐字段
断言请求与错误映射；它们不是最终集成面。真实院内端点本轮未实连，接入时
只需注入 `ASR_BASE_URL` / `ASR_API_KEY` 等环境变量，无需改客户端代码。
