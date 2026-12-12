# 金标准统计（`tests/gold/cases.jsonl`）

> 统计口径：以「要素命中 `hit`」为正类；`miss` / `unknown` / `conflict` 均为负样本。
> 正样本数按 case 计（`is_negative=false` 要求七项全 `hit`）。
> 本文件含首轮标注与 `COVERAGE.md` 所述补标的最终统计。

## 1. 总量与正负构成（最终）

| 指标 | 数值 |
|------|------|
| 总 case 数 | **74**（首轮 60 + 补标 14） |
| 正样本（`is_negative=false`） | **20** |
| 负样本（`is_negative=true`） | **54** |
| 负样本占比 | **72.97%**（≥ 50% 达标） |
| 要素级判定条数 | **518**（74 × 7） |
| 来源分布 | `人工标注` 74 / `真实脱敏` 0 |
| 规则生成器造数 | **0**（生成器产物只在 `tests/stress/`） |
| 双人分歧 case 数 | 6（全部经第三人仲裁，见 `REVIEW.md`） |

## 2. 负样本八类构成

| 负样本类型 | 例数 | 主要判定值 |
|------------|------|------------|
| 要素缺失 | 11（首轮 5 + 补标 6） | `same_class/frequency/course/storage=miss` |
| 表述含糊 | 5 | `dose=miss` |
| 单方说话 | 5 | 七项全 `unknown` |
| 听不清 | 5 | 七项全 `unknown` |
| 只有商品名 | 5 | 多项 `unknown` + `insurance_class/prepay_ratio=miss` |
| 多规格歧义 | 5 | 多项 `unknown` + `insurance_class=miss` |
| 缺医保参数 | 5 | `prepay_ratio=unknown`（阻断写回） |
| 要素说错 | 13（首轮 5 + 补标 8） | `insurance_class/dose/frequency/course/prepay_ratio=conflict` |

八类均 ≥ 5 例，合计 54 例。

## 3. 七要素 × 四值分布（最终）

| element_id | hit | miss | unknown | conflict |
|------------|-----|------|---------|----------|
| `dose` | 47 | 5 | 20 | 2 |
| `frequency` | 50 | 2 | 20 | 2 |
| `course` | 50 | 2 | 20 | 2 |
| `storage` | 52 | 2 | 20 | 0（结构性不可达） |
| `same_class` | 49 | 5 | 20 | 0（结构性不可达） |
| `insurance_class` | 49 | 10 | 10 | 5 |
| `prepay_ratio` | 47 | 5 | 20 | 2 |

逐格例数与样例 `case_id` 见 `COVERAGE.md`。

## 4. 一致性核验（人工标注 vs 判定内核）

用 `tests/gold/gold_utils.py:build_context()` 还原 `DispenseContext`，
逐条调用 `pharmcounsel.verdict.judge_dispense()`，与 `expected_verdict` 七项逐项比对：

| 指标 | 数值 |
|------|------|
| 核验 case 数 | 74 |
| 标注与内核不一致的 case 数 | **0** |
| 逐要素不一致条目数 | **0 / 518** |

结论：人工标注口径与判定内核的规则语义一致；本核验用于发现标注笔误，
**不是**用内核反推 truth（truth 先于内核规则确定）。

## 5. 补标前后变化

| 阶段 | case 数 | 正样本 | 负样本 | 负样本占比 | 要素级判定 | 非空覆盖格 |
|------|---------|--------|--------|------------|------------|------------|
| 首轮 | 60 | 20 | 40 | 66.67% | 420 | 20 / 28 |
| 补标后（最终） | 74 | 20 | 54 | 72.97% | 518 | 26 / 28 |

补标 14 例（`G0061`–`G0074`）只由人工标注产出，仍写进本 `cases.jsonl`，
`source` 保持 `人工标注`，`note` 标注「补标覆盖不足格子」。
剩余 2 个空格是 `storage=conflict` 与 `same_class=conflict`，为内核能力边界，
原因见 `COVERAGE.md` 第 3 节。

## 6. 自检命令

```bash
cd <ROOT>
python3 -c "import json; rows=[json.loads(l) for l in open('tests/gold/cases.jsonl')]; print(len(rows), sum(r['is_negative'] for r in rows))"
# 期望输出：74 54
python3 -m tests.gold.review_diff --check
# 期望输出：共 74 例；分歧 6 例；不一致要素 6 项；缺仲裁记录：0 例
```
