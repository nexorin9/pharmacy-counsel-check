# 双人标注复核、分歧仲裁（`tests/gold/`）

> 本文件把「标注了多少条」升级为「每条要素每种判定值都有据可查」。
> 标注口径见 `ANNOTATION.md`，统计见 `STATS.md`，覆盖矩阵见 `COVERAGE.md`。

## 1. 双人独立标注流程

1. **盲标**： pharmacist 药师（`PHARM-*`）与临床药师/药事质量岗（`QA-*`）各自独立
   读取同一条 case 的 `input`（发药明细、目录、要点配置、医保参数、药师话轮），
   **互不看对方结论**，按 `ANNOTATION.md` 逐项给出 7 要素的四值。
2. **落字段**：第一标注人结论写 `expected_verdict`，第二标注人结论写 `second_verdict`；
   两人标识分别写 `annotator_id` 与 `second_annotator_id`。
3. **差异比对**：运行脚本
   `python3 -m tests.gold.review_diff`（加 `--check` 同时校验仲裁完整性）。
   脚本逐要素比对 7 个 `element_id`，输出分歧清单。
4. **分歧判定规则**：以下任一情形即为分歧，必须仲裁：
   - 同一 `element_id` 的四值不同（含 `unknown` 与 `miss` 的区分）；
   - `applicable` 认定不同（该要素对本笔适用还是不适用）；
   - 引用的条款号不同。
5. **一致即固化**：无分歧的 case 直接以 `expected_verdict` 为 truth。

## 2. 第三人仲裁规则

- 仲裁人由未参与该 case 初标的药事质量岗担任（标识 `QA-ARBITER`）。
- 仲裁依据优先级：**原话秒数证据 > 本笔发药数据 > 院内配置 > 条款依据 > 标注人印象**。
- 三条硬规则仲裁人不得推翻：
  1. **未判定不计作漏项** —— 依据不足一律 `unknown`，不得改 `miss`；
  2. **不适用不阻断写回** —— 甲类药的 `prepay_ratio` 是 `unknown(applicable=false)`；
  3. **冲突不是漏项** —— 说了但说错判 `conflict`，不降格为 `miss`。
- 仲裁结论写回 `arbitration` 字段；`expected_verdict` 保存最终值，
  `second_verdict` 保留第二标注人原值以便追溯。

### 仲裁记录格式

```json
"arbitration": {
  "arbitrator": "QA-ARBITER",
  "element_id": "insurance_class",
  "second_value": "miss",
  "final_value": "conflict",
  "reason": "药师说甲类而明细为乙类，属冲突不是漏项"
}
```

## 3. 分歧 case 清单（脚本实测输出）

命令：`python3 -m tests.gold.review_diff --check`

实测：`共 74 例；分歧 6 例；不一致要素 6 项；缺仲裁记录：0 例`

| case_id | PHARM-* | QA-B | element_id | 仲裁终值 | 仲裁理由 |
|---------|---------|------|------------|----------|----------|
| `G0001` | hit | unknown | `same_class` | hit | 药师原话「还有同类的药可以选」清晰，目录有同类条目，判 hit |
| `G0021` | miss | unknown | `same_class` | miss | 目录同类条目存在，药师未告知，判 miss 而非不适用 |
| `G0031` | unknown | miss | `prepay_ratio` | unknown | 该笔无药师话轮，未判定不得计作漏项，维持 unknown |
| `G0041` | miss | unknown | `insurance_class` | miss | 药师话轮存在且明细有医保类别，未告知应判 miss |
| `G0056` | conflict | miss | `insurance_class` | conflict | 药师说甲类而明细为乙类，属冲突不是漏项 |
| `G0061` | conflict | miss | `dose` | conflict | 药师说每次三粒、院内配置每次一粒，数值矛盾应判 conflict |

分歧率 6/74 = 8.11%，全部由第三人仲裁，无未决分歧。

## 4. 依据条款核验

核验对象：每条 case 的 `expected_basis` 七项 + `basis_sources` 三个路径。
核验方式：检查文件存在性，并在对应 `.txt` / `.md` 正文中检索条款号与关键文字。

| `expected_basis` 取值 | 依据文件（仓库相对路径） | 条款号 | 关键文字核验 | 结论 |
|----------------------|--------------------------|--------|--------------|------|
| `《处方管理办法》(卫生部令第53号) 第三十三条` | `domain/corpus/prescribing/rx_mgmt_measure_处方管理办法卫生部令第53号.html` | 第三十三条 | 「进行用药交待与指导，包括每种药品的用法、用量、注意事项等」 | 通过 |
| `《处方管理办法》(卫生部令第53号) 第四十一条` | 同上 | 第四十一条 | 「医疗机构应当将本机构基本用药供应目录内同类药品相关信息告知患者」 | 通过 |
| `《基本医疗保险用药管理暂行办法》(国家医疗保障局令第1号) 第二十四条` | `domain/corpus/regulation/drug_usage_mgmt_no1_基本医疗保险用药管理暂行办法医保局1号令.html` | 第二十四条 | 「分为『甲类药品』和『乙类药品』」 | 通过 |
| `《基本医疗保险用药管理暂行办法》(国家医疗保障局令第1号) 第二十五条` | 同上 | 第二十五条 | 「先由参保人自付一定比例后，再按基本医疗保险规定的分担办法支付」 | 通过 |

辅助依据核验：

| 文件 | 核验点 | 结论 |
|------|--------|------|
| `domain/dictionaries/医保编码规则_ICD与药品.md` | 「医保发〔2019〕55号」与「23 位，6 部分」 | 通过 |

**核对结论**：74 条 case × 7 项 `expected_basis` 全部落在上述 4 条已核验条款之一，
无引用不存在的文件、文号或条款；`basis_sources` 三个路径均存在。
无明文依据的项（容差取值、与说明书一致性校验）标「经验推断 · 待接入」，
未写入 `expected_basis`。
