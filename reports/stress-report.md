# 规模与性能验收报告

- 数据源：真实压力集 `/Users/kamini/Desktop/RUN/Agent-GIT-CLAUDE-gpt/projects/round_096_20261121_155942/pharmacy-counsel-check/tests/stress/synth_cases.jsonl`
- 生成时间：2026-12-11T19:23:53
- 复现命令：`python3 scripts/run_stress.py`
- 口径：压力集只做鲁棒性与耗时基线，**不参与通过判定**；truth 只在 `tests/gold/`。

## 规模与耗时

| 指标 | 数值 |
|---|---:|
| 压力集笔数 | 320 |
| 要素级判定条数 | 2240（门槛 ≥ 2100） |
| 总耗时（含状态库落草稿与写回） | 0.080 s |
| 单笔中位耗时 | 0.225 ms |
| 单笔平均耗时 | 0.246 ms |
| 发生写回的笔数 | 151 |

人工单笔复盘基准为 8–15 分钟；上表是本工具在同一批输入上的实测墙钟时间，样本为生成器合成数据，不能等同于院内真实录音的端到端延迟（ASR/模型均为外部依赖，本轮不实连）。

## 零静默改数据断言

注入 `ASR_UNREACHABLE` 失败笔后，状态库行数与写回请求计数必须完全不变：

- cases 行数：0 → 0
- 写回请求计数：0 → 0
- 失败笔生成的要素条数：0
- 注入错误码：ASR_UNREACHABLE
- 结论：通过

## 性能边界

| 边界 | 结果 | 明细 |
|---|---|---|
| 超长话轮 | 通过 | turns=500 chars=200000 判定=7 耗时=9.8ms |
| 极端音频时长 | 通过 | duration=86400s 判定=7 耗时=0.1ms |
| 并发投递 | 通过 | cases=64 workers=8 成功=64 异常=0 写回=64 耗时=23.8ms |

边界日志：

- `BOUNDARY overlong_turns OK: turns=500 chars=200000 判定=7 耗时=9.8ms`
- `BOUNDARY extreme_audio_duration OK: duration=86400s 判定=7 耗时=0.1ms`
- `BOUNDARY concurrent_delivery OK: cases=64 workers=8 成功=64 异常=0 写回=64 耗时=23.8ms`

## 结论

- 规模：达标（2240/2100 条）
- 边界：全部通过
- 耗时数字作为后续优化的基线；真实压力集到位后必须用同一命令重跑并覆盖本报告。
