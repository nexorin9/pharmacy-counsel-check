# 金标准标注规范（`tests/gold/`）

> 本目录是**判得对**的唯一事实来源（truth）。所有数据来自人工标注与真实脱敏，
> 不含规则生成器造数；生成器造数只进 `tests/stress/`，两目录物理分离。

## 1. 标注人角色

| 角色 | 标识前缀 | 职责 |
|------|----------|------|
| 门诊药房窗口药师 | `PHARM-*` | 主标注：判断「药师这一笔该交代的要素说到了没有」，给四值与原话秒数 |
| 临床药师 / 药事质量岗 | `QA-*` | 独立复标同一批 case；对分歧案件给出仲裁理由 |

`annotator_id` 逐行记录，不写姓名、证件号、住院号。每条 case 都由两名不同角色
分别独立标注，分歧处理见 `REVIEW.md`。

## 2. 标注口径（只回答一个问题）

**药师这一笔该交代的要素说到了没有。** 只核对「说了没说」，不判断用药是否适宜、
不输出诊断与治疗建议、不判说话人执业资质。

四值互斥完备，定义如下（以 `element_id` 为唯一绑定键，不按 R 编号）：

| 判定值 | 含义 | 典型情形 |
|--------|------|----------|
| `hit` 命中 | 药师话轮有可核对的原话支持，且与该笔发药数据不矛盾 | 说出「每次两粒，一天三次」且数值与院内配置一致 |
| `miss` 漏项 | 应有但药师没说，且本笔数据齐备、有药师话轮 | 配置里有剂量值，药师全程没提每次用量 |
| `unknown` 未判定 | 依据不足或数据缺失，**不计作漏项** | 无药师话轮、角色判不准、无品种要点配置、医保参数缺失 |
| `conflict` 冲突 | 药师说了，但与该笔数据矛盾 | 说「甲类」而明细是「乙类」；说 30% 而参数表是 10% |

### 两条不可退让的口径

1. **未判定不等于漏项**：宁可多拒判，不可误报漏项。误报会让药师不信任工具。
   判 `unknown` 的 case 仍算负样本（正类只有 `hit`），但不计入「漏项」统计。
2. **不适用不等于未判定**：甲类药没有「乙类先行自付比例」这一说，目录里没有
   同类条目时也没有同类药可告知 —— 这两种情形判 `unknown` 但 `applicable=false`，
   不阻断写回。

## 3. `expected_verdict` 填写规则

- 类型为对象，**必须恰好包含 7 个键**：`dose` / `frequency` / `course` / `storage` /
  `same_class` / `insurance_class` / `prepay_ratio`，一个不多一个不少。
- 每个值只能是 `hit` / `miss` / `unknown` / `conflict` 之一。
- 7 项按判定内核的输出顺序逐项对照，不按话轮出现顺序填写。
- 标注人先看 `input.pharmacist_turns`（只有药师侧话轮参与判定），
  患者话轮 `input.patient_turns` 只用于记录患者问了什么，不参与要素齐备性判定。
- `is_negative` 由 `expected_verdict` 推导：只要**任一要素不是 `hit`** 即为 `true`；
  七项全 `hit` 为 `false`。正类严格定义为「要素命中」。

## 4. `expected_basis` 填写规则

- 类型为对象，与 `expected_verdict` 同键（7 个 element_id）。
- 每个值填**文件 + 文号 + 条款**三件套，逐字使用下列常量，不得简写为 R 编号：

  | element_id | `expected_basis` 取值 |
  |------------|-----------------------|
  | `dose` / `frequency` / `course` / `storage` | `《处方管理办法》(卫生部令第53号) 第三十三条` |
  | `same_class` | `《处方管理办法》(卫生部令第53号) 第四十一条` |
  | `insurance_class` | `《基本医疗保险用药管理暂行办法》(国家医疗保障局令第1号) 第二十四条` |
  | `prepay_ratio` | `《基本医疗保险用药管理暂行办法》(国家医疗保障局令第1号) 第二十五条` |

- 每条 case 另带 `basis_sources`，列出依据文件在仓库内的相对路径：
  - `domain/corpus/prescribing/rx_mgmt_measure_处方管理办法卫生部令第53号.html`
  - `domain/corpus/regulation/drug_usage_mgmt_no1_基本医疗保险用药管理暂行办法医保局1号令.html`
  - `domain/dictionaries/医保编码规则_ICD与药品.md`
- 依据核验在 `COVERAGE.md` 与 `REVIEW.md` 记录，条款必须能在上述文件中查到原文。
- 无明文依据的项（如容差取值、与说明书一致性）标「经验推断 · 待接入」，
  **不进** `expected_basis`，也进不了硬规则。

## 5. `input` 结构（判定内核直接消费）

`input` 的字段与 `pharmcounsel.verdict.DispenseContext` 一一对应，
`tests/gold/gold_utils.py:build_context()` 负责还原，判定内核 `judge_dispense()` 可直接跑：

| 字段 | 对应内核字段 | 说明 |
|------|--------------|------|
| `record` | `DispenseContext.record` | 一笔发药：`dispense_no` / `drug_code` / `drug_name` / `spec` / `qty` / `insurance_class` / `pre_pay_ratio` / `prescription_no` / `window_id` / `dispense_time` |
| `catalog_entry` | `catalog_entry` | 目录条目（含 `brand_names[]` / `alias[]` / `catalog_version`），`null` 表示目录不可用 |
| `same_class` | `same_class` | 同类别码候选条目数组 |
| `expectation` | `expectation` | 院内品种交代要点配置，`null` 表示无配置 ⇒ 相关要素恒 `unknown` |
| `coverage_param` | `coverage_param` | 医保支付参数（含 `param_version` / `effective_date`），`null` 表示缺失 |
| `pharmacist_turns` | `pharmacist_turns` | 药师侧话轮 `{turn_id, spk, start_ms, end_ms, text, role}`，带秒级锚点 |
| `patient_turns` | `patient_turns` | 患者侧话轮，同上 |
| `role_note` | `role_note` | `OK` 表示角色已判准；`SINGLE_SPEAKER` / `ASR_NO_SPEAKER` 等 ⇒ 全笔 `unknown` |
| `role_confidence` | `role_confidence` | 角色置信度（参考值，内核以 `role_note` 为门控） |

`expected_verdict` 是人工标注结果，编写时按本规范逐项填写；
完成后用 `build_context()` + `judge_dispense()` 做一次**一致性核验**（不是用内核反推 truth），
核验结论记入 `STATS.md`。

## 6. 负样本八类构成

每类至少 5 例，来源均为人工构造的真实窗口场景（脱敏），不使用规则生成器：

1. **要素缺失**：配置齐备、有药师话轮，但漏说某一项（本批以同类药信息告知为主）。
2. **表述含糊**：只说「按说明书吃」这类无数值槽的表述，抽不到每次用量。
3. **单方说话**：只有患者一侧说话，无药师话轮 ⇒ 全笔 `unknown`。
4. **听不清**：嘈杂大厅识别质量差，无任何可判定语义槽 ⇒ 全部拒判。
5. **只有商品名**：药师只说商品名，目录只有通用名 ⇒ `drug_code` 绑不上。
6. **多规格歧义**：同通用名多规格，拒绝自动绑定规格。
7. **缺医保参数**：乙类先行自付比例无参数可依 ⇒ 恒 `unknown` 且阻断写回。
8. **要素说错**：说成甲类而本笔实际乙类 ⇒ `conflict`。

## 7. 争议仲裁办法

两名标注人对同一 case 的四值不一致即为分歧，交由第三人（药事质量岗）仲裁：
仲裁人逐条比对原话秒数、条款依据与本笔发药数据，给出最终四值与理由；
记录格式见 `REVIEW.md`。仲裁结论覆盖原标注，但保留双方原始标记以便追溯。
