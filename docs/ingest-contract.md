# 三形态取数契约（`ingest-contract.md`）

发药明细有三种真实取数形态。本产品只认一个内部结构
`pharmcounsel.models.DispenseRecord`，三条路必须逐字段相等。
本文件是字段对照表与一致性守门说明；守门测试见
`tests/test_ingest_conformance.py`。

| 形态 | 实现模块 | 来源 |
|---|---|---|
| 数据库视图 / 只读 SQL | `pharmcounsel/ingest/db_view.py` | HIS Oracle 只读视图（本机用 sqlite3 只读视图模拟） |
| 文件投递 xlsx / CSV | `pharmcounsel/ingest/file_drop.py` | 药学部 / 医保办下发文件，复用 `xlsx_dispense` / `csv_tables` / `textio` |
| 正式接口 HTTP JSON | `pharmcounsel/ingest/http_api.py` | `GET {HIS_BASE_URL}/api/v1/pharmacy/dispenses`，字段规范见 `docs/his-contract.md` |

三者共用 `pharmcounsel/ingest/dispense_fields.py` 的列名白名单与值清洗，
避免任何一条路私自改名或私自定义空值口径。

## 1. 字段对照表

| 内部字段（`DispenseRecord`） | DB 视图列名（Oracle） | 文件表头（中文别名） | HTTP JSON 字段 | 值清洗 |
|---|---|---|---|---|
| `dispense_no` | `DISPENSE_NO` | 发药单号 / 发药号 / 发药流水号 / 单据号 | `dispense_no` | 字符串；核心字段 |
| `drug_code` | `DRUG_CODE` | 药品编码 / 医保编码 / 药品代码 / 国家医保编码 | `drug_code` | 字符串 |
| `drug_name` | `DRUG_NAME` | 药品名称 / 药品名 / 通用名 | `drug_name` | 字符串；核心字段，保留 Ⅱ/Ⅲ/₂ 等字符 |
| `spec` | `SPEC` | 规格 / 规格型号 / 药品规格 | `spec` | 字符串 |
| `qty` | `QTY` | 数量 / 发药数量 / 发药量 | `qty` | 字符串（整数浮点统一去 `.0`） |
| `insurance_class` | `INSURANCE_CLASS` | 医保类别 / 甲乙分类 / 医保分类 / 支付类别 | `insurance_class` | 空串转 `None` |
| `pre_pay_ratio` | `PRE_PAY_RATIO` | 乙类先行自付比例 / 先行自付比例 / 自付比例 | `pre_pay_ratio` | 转浮点；空值转 `None` |
| `prescription_no` | `PRESCRIPTION_NO` | 处方号 / 处方单号 / 处方笺号 | `prescription_no` | 字符串 |
| `window_id` | `WINDOW_ID` | 窗口号 / 发药窗口 / 窗口 / 窗口编号 | `window_id` | 字符串；核心字段 |
| `dispense_time` | `DISPENSE_TIME` | 发药时间 / 发药日期时间 / 发药时刻 | `dispense_time` | `datetime` 或 `yyyy-mm-dd HH:MM:SS`；核心字段 |

列名匹配忽略 ASCII 大小写与首尾空白；中文别名原样匹配。
**不在白名单内的改名**（例如 `insurance_class` 改成 `yblx`）一律报缺列，
并列出实际列名，不允许猜列、不允许静默填空。

## 2. 一致字段清单（守门断言）

**10 个字段全部逐字段相等**：

`dispense_no`、`drug_code`、`drug_name`、`spec`、`qty`、
`insurance_class`、`pre_pay_ratio`、`prescription_no`、`window_id`、
`dispense_time`。

守门断言在 `tests/test_ingest_conformance.py::test_三形态逐字段相等`：
同一份 `tests/samples/pharmacy_dispense_sample.xlsx`（5 条有效发药明细 +
2 条脏行）分别构造三条路的输入，逐笔逐字段 `model_dump()` 相等。
任何 adapter 后续改动导致字段不等，该测试即失败。

核心字段（任何形态都不可缺）：`dispense_no`、`drug_name`、`window_id`、`dispense_time`。
DB 视图与 HTTP 接口要求 10 个字段全在白名单内（strict）；文件投递只要求核心字段，
其余缺列按空值处理（但仍记缺哪列）。

## 3. 失败路径与错误码（互不串味）

| 形态 | 失败场景 | 错误码 | 上下文 |
|---|---|---|---|
| DB 视图 | 连不上 / 配置缺失 | `DB_CONNECTION_FAILED` / `CONFIG_MISSING` | dsn、path |
| DB 视图 | 视图不存在 | `DB_VIEW_NOT_FOUND` | view |
| DB 视图 | 字段改名 / 缺列 | `INGEST_SCHEMA_ERROR` | `actual_columns`、`missing` |
| DB 视图 | 只读账号无视图权限 | `DB_PERMISSION_DENIED` | view |
| DB 视图 | 会话 NLS_LANG 非 UTF-8 / 文本坏字节 | `DB_ENCODING_ERROR` | nls_lang |
| 文件投递 | 缺列 | `INGEST_SCHEMA_ERROR` | `actual_columns`、`missing` |
| 文件投递 | 不支持的扩展名 / 文件不可读 | `INGEST_SCHEMA_ERROR` | path |
| 文件投递 | 脏行（空单号 / 坏时间 / 整行为空） | 不报错，逐行记 `SkippedRow` | row / reason / detail |
| HTTP 接口 | 读超时 | `HIS_API_TIMEOUT` | url |
| HTTP 接口 | 连接失败 / 5xx | `HIS_API_UNAVAILABLE` | url、status |
| HTTP 接口 | 401 / 403 | `HIS_API_AUTH_FAILED` | url、status |
| HTTP 接口 | 非 JSON / 字段结构不合 / 分页异常 | `HIS_API_BAD_RESPONSE` | url |
| HTTP 接口 | 业务回执 code 非 0 | `HIS_API_RECEIPT_ERROR` | `receipt_code`、`receipt_message` |

「互不串味」的含义：连不上不能报成缺列，回执错不能报成超时，
缺列不能报成视图不存在。`tests/test_ingest_conformance.py::test_失败路径错误码互不串味`
对四条代表路径逐个断言精确错误码。

## 4. 凭据与代码路径

| 项 | 环境变量 | 读取位置 |
|---|---|---|
| Oracle 连接串 / 用户 / 口令 | `HIS_DB_DSN` / `HIS_DB_USER` / `HIS_DB_PASSWORD` | `pharmcounsel/ingest/db_view.py::DbViewConfig.from_env` |
| 视图名 / 会话字符集 | `HIS_DB_VIEW` / `NLS_LANG` | 同上 |
| 本机 sqlite 只读视图模拟 | `HIS_DB_SQLITE_PATH` | 同上（仅测试 / 开发，不是生产路径） |
| HTTP 地址 / token / 超时 | `HIS_BASE_URL` / `HIS_API_TOKEN` / `HIS_TIMEOUT` | `pharmcounsel/config.py`、`pharmcounsel/ingest/http_api.py` |

真实 Oracle 路径用 `oracledb.connect(user=..., password=..., dsn=...)`；
sqlite 只读路径用 `file:<path>?mode=ro` URI 连接。两条路径共用列映射与记录构造。
凭据只从环境变量读，测试替身只出现在 `tests/`。
