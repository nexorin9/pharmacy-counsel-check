# 降级路径与异常矩阵

> 本表是 `pharmcounsel/verdict/degrade.py` 中 `DEGRADE_RULES` 的人类可读版，
> 两者逐条对应。失败路径一律「零静默改数据」：**不新增要素行、不写回、
> 只按冻结状态机做合法迁移或追加只增不改的审计事件**。

## 六条降级路径

| 路径 | 错误码 | 状态迁移 | 是否出要素 | 是否可写回 | 依据（文件 + 文号 + 条款） |
|---|---|---|---|---|---|
| ASR 不可达 / 超时 | `ASR_UNREACHABLE` / `ASR_TIMEOUT` | `pending_transcribe → transcribe_failed`（待转写 → 转写失败） | 否：不生成任何要素，也不落草稿行 | 否 | `domain/corpus/prescribing/rx_mgmt_measure_处方管理办法卫生部令第53号.html` · 卫生部令第53号 · 第三十三条（交付药品时应作用药交待；转写拿不到话轮就无法核对「说了没说」） |
| 服务端不返回 speaker | `ASR_NO_SPEAKER` | `pending_review`（待核对，全笔 unknown，状态不变） | 否：不新增要素行；界面展示 unknown 但不落库 | 否（门控） | 同上 · 卫生部令第53号 · 第三十一条（药师负责发药与安全用药指导；只判哪一侧是药师，不判执业资质） |
| 药品目录不可得 / 多候选未绑定 | `CATALOG_UNAVAILABLE` | `pending_review`（待核对，本笔不判定，状态不变） | 否 | 否 | `domain/dictionaries/医保编码规则_ICD与药品.md` · 医保发〔2019〕55号 · 第 4 节 西药编码（23 位 6 部分）；目录别名/通用名/商品名比对，多候选拒歧义转人工选规格 |
| 医保参数缺该 drug_code | `COVERAGE_PARAM_MISSING` | `pending_review`（待核对，状态不变） | 否：`prepay_ratio` 恒 unknown，不新增行 | 否（阻断写回） | `domain/corpus/regulation/drug_usage_mgmt_no1_基本医疗保险用药管理暂行办法医保局1号令.html` · 国家医疗保障局令第1号 · 第二十五条（乙类先行自付比例由省级或统筹地区医保部门确定；模型给的数值一律丢弃） |
| 时间窗重叠超过两笔 | `DISPENSE_AMBIGUOUS` | `pending_review → indeterminate`（待核对 → 不可判定） | 否 | 否 | 时间窗弱匹配为产品自有规则（`spec.md` §2、`plan.md` §5）；法律锚点同上 · 卫生部令第53号 · 第三十三条（标签注明药品名称、用法、用量，一笔一药）。冻结状态机无「待匹配」态，故映射到 `indeterminate`，拒绝自动匹配转人工选择 |
| 写回部分成功 | `WRITEBACK_PARTIAL` | `confirmed → writeback_retry`（已确认 → 写回失败待重投） | 否：重投不新增要素行 | 是，但仅重投未成功条目 | 写回闭环为产品自有（`spec.md` §4、`plan.md` §5）；法律锚点同上 · 卫生部令第53号 · 第三十三条（逐条确认后一次写回台账并留审计）；已成功条目绝不重复写 |

## 三条不可退让的口径

1. **未判定不计作漏项**：`unknown` 在统计里单独成列；类别词缺失、院内无配置、
   角色判不准、参数缺失都归 `unknown`，不归 `miss`。
2. **不适用不等于未判定**：甲类药的 `prepay_ratio`、目录无同类条目的
   `same_class` 标 `applicable=False`，不阻断写回。
3. **医保口径只认参数表**：发药明细里的 `pre_pay_ratio` 列与模型给的任何数值
   一律丢弃，只认医保支付参数表的该 `drug_code` 比例与版本。

## 失败时的可观测证据

- 状态库 `verdicts` 表行数不增加；
- `audit` 表按规则追加 `STATE_TRANSITION` 或 `DEGRADE` 事件（只增不改）；
- `count_writeback_requests()` 保持 0（写回部分成功路径只记已发出的批次，
  重投仅含未成功条目）。

## 对应测试

`tests/test_degrade_matrix.py` 对六条路径各有一条断言：失败不新增要素行、
状态迁移正确、不发写回；半失败只重投未成功条目。
