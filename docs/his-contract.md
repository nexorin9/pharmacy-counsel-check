# HIS 正式接口读契约（`his-contract.md`）

本文件约定门诊药房发药明细的正式接口读侧（第三种取数形态）。
实现见 `pharmcounsel/ingest/http_api.py`。本轮不实连院内端点；
测试替身只在 `tests/test_http_api.py` 数据层，**不是最终集成面**；
生产路径使用 `requests` 真实发出 GET。

## 1. 端点与凭据

| 项 | 取值 |
|---|---|
| 请求 | `GET {HIS_BASE_URL}/api/v1/pharmacy/dispenses` |
| 凭据变量 | `HIS_BASE_URL`（地址）、`HIS_API_TOKEN`（bearer token） |
| 可选超时变量 | `HIS_TIMEOUT`（秒，缺省 30.0） |
| 请求头 | `Authorization: Bearer $HIS_API_TOKEN`、`Accept: application/json` |
| 凭据纪律 | 地址与凭据只从环境变量读，代码内无硬编码；缺任一项报 `CONFIG_MISSING` 并列出变量名 |

`HIS_BASE_URL` 拼接规则：`rstrip("/") + "/api/v1/pharmacy/dispenses"`，
不允许把端点地址写在调用点。

## 2. 请求参数（query）

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `date` | `yyyy-mm-dd` | 是 | 发药日期，例如 `2026-11-20` |
| `window` | 字符串 | 否 | 窗口号（如 `W03`）；不传表示全窗口 |
| `page` | 整数 | 是 | 页码，从 1 开始，由 adapter 自动管理 |
| `page_size` | 整数 | 是 | 每页条数，当前固定 100，由 adapter 自动管理 |

参数以 `params=` 传入，不拼进 URL 字符串；`window` 为空时不发该参数。

## 3. 响应体规范

顶层字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `code` | 整数或字符串 | `0` / `"0"` / `"OK"` / `"SUCCESS"` / 缺失视为成功，其余视为业务回执失败 |
| `message` | 字符串 | 回执说明，失败时记入错误上下文 |
| `data` | 对象 | 业务数据；不存在报 `HIS_API_BAD_RESPONSE` |
| `data.items` | 数组 | 发药明细行；不存在报 `HIS_API_BAD_RESPONSE` |
| `data.has_more` | 布尔 | 是否还有下一页 |
| `data.next_page` | 整数 | 下一页页码；缺省时按 `page + 1` 递增 |
| `data.page` / `data.page_size` / `data.total` | 整数 | 分页元信息，仅作核对，不参与取值 |

单条 `data.items[]` 字段（与数据库视图、文件投递共用同一白名单，
见 `docs/ingest-contract.md`）：

| 字段 | 类型 | 落到 `DispenseRecord` | 说明 |
|---|---|---|---|
| `dispense_no` | 字符串 | `dispense_no` | 发药单号，核心字段，缺列即失败 |
| `drug_code` | 字符串 | `drug_code` | 药品编码 / 医保编码 |
| `drug_name` | 字符串 | `drug_name` | 药品名称，核心字段 |
| `spec` | 字符串 | `spec` | 规格 |
| `qty` | 数值或字符串 | `qty` | 数量，统一清洗为字符串 |
| `insurance_class` | 字符串 | `insurance_class` | 医保类别（甲类 / 乙类 / 自费） |
| `pre_pay_ratio` | 数值或字符串 | `pre_pay_ratio` | 先行自付比例，转浮点；注意只用于展示，判定只认医保参数表 |
| `prescription_no` | 字符串 | `prescription_no` | 处方号 |
| `window_id` | 字符串 | `window_id` | 窗口号，核心字段 |
| `dispense_time` | 字符串 | `dispense_time` | `yyyy-mm-dd hh:mm:ss`；解析失败按坏行处理 |

字段名大小写不敏感（同时接受 Oracle 大写下划线形式）。字段改名（如
`insurance_class` 改成 `yblx`）属于硬失败，报 `HIS_API_BAD_RESPONSE`
并列出实际列名，**不静默填空**。

分页保护：`next_page <= 当前页` 直接拒绝，避免服务端异常导致死循环；
页数超过 `MAX_PAGES`（100）同样拒绝。

## 4. 错误码表

| 错误码 | 触发条件 | 处理动作 |
|---|---|---|
| `CONFIG_MISSING` | `HIS_BASE_URL` / `HIS_API_TOKEN` 缺失 | 不发出请求，报出缺失变量名 |
| `HIS_API_TIMEOUT` | 读超时（`requests.Timeout` / `TimeoutError`） | 本笔不生成要素、不写回，交上层降级 |
| `HIS_API_UNAVAILABLE` | 连接失败（`requests.ConnectionError` 等）或 HTTP 5xx | 同上，可按运维策略重试 |
| `HIS_API_AUTH_FAILED` | HTTP 401 / 403 | 提示信息科检查 `HIS_API_TOKEN`，不重试 |
| `HIS_API_BAD_RESPONSE` | 非 JSON / 顶层非对象 / 缺 `data.items` / 字段改名 / 分页不前进 / 其它 4xx | 不取值，零副作用 |
| `HIS_API_RECEIPT_ERROR` | 业务回执 `code` 非 0 | 记录 `receipt_code` 与 `message`，不取数据 |

错误路径均为「零副作用」：不产生 `DispenseRecord` 半成品、不推进状态、不写回。

## 4.1 状态码映射补充

| HTTP 状态 | 错误码 |
|---|---|
| 401 / 403 | `HIS_API_AUTH_FAILED` |
| 5xx | `HIS_API_UNAVAILABLE` |
| 其他 4xx | `HIS_API_BAD_RESPONSE` |
| 读超时 | `HIS_API_TIMEOUT` |
| 连接失败 | `HIS_API_UNAVAILABLE` |

## 5. 调用示例（伪代码，仅示意参数来源）

```python
from pharmcounsel.ingest.http_api import read_dispenses_http

records = read_dispenses_http("2026-11-20", window="W03")
# 地址与凭据由 Settings.from_env() 从 HIS_BASE_URL / HIS_API_TOKEN 读取
# 测试可注入 session，生产路径默认 requests
```
