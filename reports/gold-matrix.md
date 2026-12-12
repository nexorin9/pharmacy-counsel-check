# 判定质量对拍报告（混淆矩阵）

- 数据源：真实金标准 `/Users/kamini/Desktop/RUN/Agent-GIT-CLAUDE-gpt/projects/round_096_20261121_155942/pharmacy-counsel-check/tests/gold/cases.jsonl`
- 生成时间：2026-12-11T19:23:52
- 复现命令：`python3 scripts/run_gold_matrix.py`
- 比较行数：518（每个 gold case 的期望要素逐条比较）
- 统计口径：`hit` 为正类；`miss`/`conflict` 为可判定负类；`unknown`（或无结论）为拒判，单列且不计作 FP/FN；期望本身为 `unknown` 的样本不进 precision/recall 分母，给出确定结论记为误判。

## 门槛结论

| 判定器 | precision | recall | 拒判率 | TP | FP | FN | TN | 拒判 | 应拒判却判定 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 本产品判定内核 | 1.000 | 1.000 | 0.251 | 344 | 0 | 0 | 44 | 130 | 0 |
| 纯关键词表基线 | 0.964 | 1.000 | 0.000 | 344 | 13 | 0 | 31 | 0 | 130 |

门槛：precision ≥ 0.90、recall ≥ 0.85（拒判率单列不计错误）。

**门槛达标**：precision 与 recall 均越过下限，应拒判样本未被误判为确定结论。

## 逐条误判清单

只列非 TP/TN 行；`判定来源` 标明是产品内核还是关键词基线，`夹具行号` 可直接回查 `tests/gold/cases.jsonl`。

| 夹具行号 | case_id | element_id | 期望 | 实际 | 判定来源 | 结论 | 说明 |
|---:|---|---|---|---|---|---|---|
| 31 | G0031 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 31 | G0031 | course | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 31 | G0031 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 31 | G0031 | dose | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 31 | G0031 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 31 | G0031 | frequency | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 31 | G0031 | insurance_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 31 | G0031 | insurance_class | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 31 | G0031 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 31 | G0031 | prepay_ratio | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 31 | G0031 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 31 | G0031 | same_class | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 31 | G0031 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 31 | G0031 | storage | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 32 | G0032 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 32 | G0032 | course | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 32 | G0032 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 32 | G0032 | dose | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 32 | G0032 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 32 | G0032 | frequency | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 32 | G0032 | insurance_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 32 | G0032 | insurance_class | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 32 | G0032 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 32 | G0032 | prepay_ratio | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 32 | G0032 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 32 | G0032 | same_class | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 32 | G0032 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 32 | G0032 | storage | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 33 | G0033 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 33 | G0033 | course | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 33 | G0033 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 33 | G0033 | dose | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 33 | G0033 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 33 | G0033 | frequency | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 33 | G0033 | insurance_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 33 | G0033 | insurance_class | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 33 | G0033 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 33 | G0033 | prepay_ratio | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 33 | G0033 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 33 | G0033 | same_class | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 33 | G0033 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 33 | G0033 | storage | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 34 | G0034 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 34 | G0034 | course | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 34 | G0034 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 34 | G0034 | dose | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 34 | G0034 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 34 | G0034 | frequency | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 34 | G0034 | insurance_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 34 | G0034 | insurance_class | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 34 | G0034 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 34 | G0034 | prepay_ratio | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 34 | G0034 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 34 | G0034 | same_class | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 34 | G0034 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 34 | G0034 | storage | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 35 | G0035 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 35 | G0035 | course | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 35 | G0035 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 35 | G0035 | dose | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 35 | G0035 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 35 | G0035 | frequency | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 35 | G0035 | insurance_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 35 | G0035 | insurance_class | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 35 | G0035 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 35 | G0035 | prepay_ratio | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 35 | G0035 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 35 | G0035 | same_class | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 35 | G0035 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 35 | G0035 | storage | unknown | unknown | product | REJECT | ROLE_UNKNOWN:SINGLE_SPEAKER |
| 36 | G0036 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 36 | G0036 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 36 | G0036 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 36 | G0036 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 36 | G0036 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 36 | G0036 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 36 | G0036 | insurance_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 36 | G0036 | insurance_class | unknown | unknown | product | REJECT | DATA_MISSING_INSURANCE_CLASS |
| 36 | G0036 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 36 | G0036 | prepay_ratio | unknown | unknown | product | REJECT | DATA_MISSING_INSURANCE_CLASS |
| 36 | G0036 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 36 | G0036 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 36 | G0036 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 36 | G0036 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 37 | G0037 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 37 | G0037 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 37 | G0037 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 37 | G0037 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 37 | G0037 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 37 | G0037 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 37 | G0037 | insurance_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 37 | G0037 | insurance_class | unknown | unknown | product | REJECT | DATA_MISSING_INSURANCE_CLASS |
| 37 | G0037 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 37 | G0037 | prepay_ratio | unknown | unknown | product | REJECT | DATA_MISSING_INSURANCE_CLASS |
| 37 | G0037 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 37 | G0037 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 37 | G0037 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 37 | G0037 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 38 | G0038 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 38 | G0038 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 38 | G0038 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 38 | G0038 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 38 | G0038 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 38 | G0038 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 38 | G0038 | insurance_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 38 | G0038 | insurance_class | unknown | unknown | product | REJECT | DATA_MISSING_INSURANCE_CLASS |
| 38 | G0038 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 38 | G0038 | prepay_ratio | unknown | unknown | product | REJECT | DATA_MISSING_INSURANCE_CLASS |
| 38 | G0038 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 38 | G0038 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 38 | G0038 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 38 | G0038 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 39 | G0039 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 39 | G0039 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 39 | G0039 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 39 | G0039 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 39 | G0039 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 39 | G0039 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 39 | G0039 | insurance_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 39 | G0039 | insurance_class | unknown | unknown | product | REJECT | DATA_MISSING_INSURANCE_CLASS |
| 39 | G0039 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 39 | G0039 | prepay_ratio | unknown | unknown | product | REJECT | DATA_MISSING_INSURANCE_CLASS |
| 39 | G0039 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 39 | G0039 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 39 | G0039 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 39 | G0039 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 40 | G0040 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 40 | G0040 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 40 | G0040 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 40 | G0040 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 40 | G0040 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 40 | G0040 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 40 | G0040 | insurance_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 40 | G0040 | insurance_class | unknown | unknown | product | REJECT | DATA_MISSING_INSURANCE_CLASS |
| 40 | G0040 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 40 | G0040 | prepay_ratio | unknown | unknown | product | REJECT | DATA_MISSING_INSURANCE_CLASS |
| 40 | G0040 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 40 | G0040 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 40 | G0040 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 40 | G0040 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 41 | G0041 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 41 | G0041 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 41 | G0041 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 41 | G0041 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 41 | G0041 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 41 | G0041 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 41 | G0041 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 41 | G0041 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 41 | G0041 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 41 | G0041 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 42 | G0042 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 42 | G0042 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 42 | G0042 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 42 | G0042 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 42 | G0042 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 42 | G0042 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 42 | G0042 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 42 | G0042 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 42 | G0042 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 42 | G0042 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 43 | G0043 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 43 | G0043 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 43 | G0043 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 43 | G0043 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 43 | G0043 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 43 | G0043 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 43 | G0043 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 43 | G0043 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 43 | G0043 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 43 | G0043 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 44 | G0044 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 44 | G0044 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 44 | G0044 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 44 | G0044 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 44 | G0044 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 44 | G0044 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 44 | G0044 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 44 | G0044 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 44 | G0044 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 44 | G0044 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 45 | G0045 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 45 | G0045 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 45 | G0045 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 45 | G0045 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 45 | G0045 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 45 | G0045 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 45 | G0045 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 45 | G0045 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 45 | G0045 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 45 | G0045 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 46 | G0046 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 46 | G0046 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 46 | G0046 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 46 | G0046 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 46 | G0046 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 46 | G0046 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 46 | G0046 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 46 | G0046 | prepay_ratio | unknown | unknown | product | REJECT | COVERAGE_PARAM_MISSING |
| 46 | G0046 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 46 | G0046 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 46 | G0046 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 46 | G0046 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 47 | G0047 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 47 | G0047 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 47 | G0047 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 47 | G0047 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 47 | G0047 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 47 | G0047 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 47 | G0047 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 47 | G0047 | prepay_ratio | unknown | unknown | product | REJECT | COVERAGE_PARAM_MISSING |
| 47 | G0047 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 47 | G0047 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 47 | G0047 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 47 | G0047 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 48 | G0048 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 48 | G0048 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 48 | G0048 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 48 | G0048 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 48 | G0048 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 48 | G0048 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 48 | G0048 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 48 | G0048 | prepay_ratio | unknown | unknown | product | REJECT | COVERAGE_PARAM_MISSING |
| 48 | G0048 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 48 | G0048 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 48 | G0048 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 48 | G0048 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 49 | G0049 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 49 | G0049 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 49 | G0049 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 49 | G0049 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 49 | G0049 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 49 | G0049 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 49 | G0049 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 49 | G0049 | prepay_ratio | unknown | unknown | product | REJECT | COVERAGE_PARAM_MISSING |
| 49 | G0049 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 49 | G0049 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 49 | G0049 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 49 | G0049 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 50 | G0050 | course | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 50 | G0050 | course | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 50 | G0050 | dose | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 50 | G0050 | dose | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 50 | G0050 | frequency | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 50 | G0050 | frequency | unknown | unknown | product | REJECT | NO_FREQUENCY_CONFIG |
| 50 | G0050 | prepay_ratio | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 50 | G0050 | prepay_ratio | unknown | unknown | product | REJECT | COVERAGE_PARAM_MISSING |
| 50 | G0050 | same_class | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 50 | G0050 | same_class | unknown | unknown | product | REJECT | CATALOG_UNAVAILABLE |
| 50 | G0050 | storage | unknown | miss | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD_MISS |
| 50 | G0050 | storage | unknown | unknown | product | REJECT | NO_EXPECTATION_CONFIG |
| 51 | G0051 | prepay_ratio | unknown | hit | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD:自己先付一成 |
| 51 | G0051 | prepay_ratio | unknown | unknown | product | REJECT | COVERAGE_PARAM_MISSING |
| 52 | G0052 | prepay_ratio | unknown | hit | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD:先自付15% |
| 52 | G0052 | prepay_ratio | unknown | unknown | product | REJECT | COVERAGE_PARAM_MISSING |
| 53 | G0053 | prepay_ratio | unknown | hit | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD:个人先掏10% |
| 53 | G0053 | prepay_ratio | unknown | unknown | product | REJECT | COVERAGE_PARAM_MISSING |
| 54 | G0054 | prepay_ratio | unknown | hit | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD:百分之十五 |
| 54 | G0054 | prepay_ratio | unknown | unknown | product | REJECT | COVERAGE_PARAM_MISSING |
| 55 | G0055 | prepay_ratio | unknown | hit | baseline | EXPECTED_REJECT_BUT_VERDICT | BASELINE_KEYWORD:自己先付一成 |
| 55 | G0055 | prepay_ratio | unknown | unknown | product | REJECT | COVERAGE_PARAM_MISSING |
| 56 | G0056 | insurance_class | conflict | hit | baseline | FP | BASELINE_KEYWORD:甲类 |
| 57 | G0057 | insurance_class | conflict | hit | baseline | FP | BASELINE_KEYWORD:甲类 |
| 58 | G0058 | insurance_class | conflict | hit | baseline | FP | BASELINE_KEYWORD:甲类 |
| 59 | G0059 | insurance_class | conflict | hit | baseline | FP | BASELINE_KEYWORD:甲类 |
| 60 | G0060 | insurance_class | conflict | hit | baseline | FP | BASELINE_KEYWORD:甲类 |
| 61 | G0061 | dose | conflict | hit | baseline | FP | BASELINE_KEYWORD:每次三粒 |
| 62 | G0062 | dose | conflict | hit | baseline | FP | BASELINE_KEYWORD:每次三粒 |
| 65 | G0065 | frequency | conflict | hit | baseline | FP | BASELINE_KEYWORD:一天三次 |
| 66 | G0066 | frequency | conflict | hit | baseline | FP | BASELINE_KEYWORD:一天三次 |
| 69 | G0069 | course | conflict | hit | baseline | FP | BASELINE_KEYWORD:连吃五天 |
| 70 | G0070 | course | conflict | hit | baseline | FP | BASELINE_KEYWORD:连吃五天 |
| 73 | G0073 | prepay_ratio | conflict | hit | baseline | FP | BASELINE_KEYWORD:自己先付三成 |
| 74 | G0074 | prepay_ratio | conflict | hit | baseline | FP | BASELINE_KEYWORD:自己先付三成 |

## 基线对比段：本产品相对基线多做了什么

基线的全部判定能力就是下面的关键词表，命中即 hit、未命中即 miss，不比对院内配置、不校验医保参数、不会拒判：

| element_id | 基线关键词口径 |
|---|---|
| dose | 每次/一次 + 数值 + 片/粒/袋/支/毫升/mg 等剂量单位 |
| frequency | 一天/每日/每天/一日 + 数值 + 次 |
| course | 吃/服 + 数值 + 天；长期/一直吃/按医嘱/复诊时调整 |
| storage | 阴凉干燥/避光/密封/冷藏/干燥处等储存词 |
| same_class | 同类/同一类/类似/替代/其他牌子/相同成分 |
| insurance_class | 甲类/A类/乙类/B类/自费/医保不报/不报销 |
| prepay_ratio | 先行自付/自付/自己掏 + 数值 + 成/%/百分之 |

- 多认出的命中/漏项纠正（基线 miss、期望 hit、产品 hit）：无
- 多拒判的误判（基线给了确定结论、产品拒判）：course 20 条、dose 20 条、frequency 20 条、insurance_class 10 条、prepay_ratio 20 条、same_class 20 条、storage 20 条
- 多识别的口径冲突（基线 hit、产品 conflict）：course 2 条、dose 2 条、frequency 2 条、insurance_class 5 条、prepay_ratio 2 条
- 回归项（基线 hit、产品 miss、期望 hit）：无

说明：产品多做配置比对、医保参数口径校验、目录同类条目对齐与拒判；基线只认关键词。拒判不计作错误，但它意味着这一条要进人工确认清单，所以「多拒判」与「多认出」必须分开读。
