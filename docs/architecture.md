# 架构与状态迁移表

本文件记录本产品的状态机单点守卫与端到端回放设计。守卫实现在
`pharmcounsel/state_machine.py`，迁移数据来自冻结的 `pharmcounsel/models.py`
中的 `ALLOWED_TRANSITIONS`；底层落库与审计由 `pharmcounsel/state.py` 承担。

## 分层

```
投递目录（录音 + 发药明细 + 目录 + 参数）
  → ingest（三形态取数统一内部结构）
  → align / role / verdict（要素三态 + 秒级锚点 + 条款依据）
  → StateMachine（单点迁移守卫）
  → writeback/gating（未判定门控 + 审计链 + 脱敏）
  → writeback/client（真实出站 HTTP + 幂等双保险）
  → writeback/retry（退避重投 + 部分成功 + 人工复核队列）
  → 回执（已生效事实）
```

## 状态迁移表

合法迁移（from → 允许 to）：

| 当前状态 | 允许迁移到 | 触发 |
|---|---|---|
| `pending_transcribe`（待转写） | `transcribing`, `transcribe_failed` | 投递目录取件 / 转写失败 |
| `transcribing`（转写中） | `pending_review`, `transcribe_failed` | 转写完成 / 转写失败 |
| `transcribe_failed`（转写失败） | `pending_transcribe` | 退避重投 |
| `pending_review`（待核对） | `confirmed`, `pending_supplement`, `indeterminate` | 药师逐条确认 / 待补 / 不可判定 |
| `pending_supplement`（待补） | `pending_review` | 药师补齐 |
| `indeterminate`（不可判定） | `pending_review`, `pending_supplement` | 补证后再核对 |
| `confirmed`（已确认） | `written_back`, `writeback_retry` | 写回成功 / 写回失败 |
| `writeback_retry`（写回失败待重投） | `written_back`, `writeback_retry` | 重投成功 / 继续重投 |
| `written_back`（已写回） | `void_redo` | 作废重填 |
| `void_redo`（作废待重填） | `pending_transcribe` | 生成新版本 |

任何表外迁移抛 `IllegalTransition`，错误上下文含 `case_id` / `from_state` / `to_state` /
`allowed`，消息给出「当前态只允许迁往哪些态」的可读原因，状态库内容不变。

## 写回相关的两条典型路径

- 全部失败：`confirmed → writeback_retry`（错误码 `WRITEBACK_RETRYABLE`），
  5 次退避重投后仍失败则进人工复核队列，状态停在 `writeback_retry`。
- 部分成功：`confirmed → writeback_retry`（错误码 `WRITEBACK_PARTIAL`），
  只重投未成功条目；成功后 `writeback_retry → written_back`。

## 回放（replay）

`replay(sample_dir, expectations_path, ...)` 按笔从投递目录跑到写回回执：

1. `load_sample_bundle` 读录音元数据（只取路径与 sha256，**不读音频本体**）+ 发药明细 + 目录 + 参数；
2. `run_check` 产出逐笔要素判定；
3. 每笔 `create_case`（幂等键去重）后按迁移表逐步落状态，记录 `ReplayStep`（动作 / 状态 / 耗时毫秒 / 错误码）；
4. 门控未通过则停在 `pending_review` 并记 `WRITEBACK_GATED`，不推进业务状态；
5. 写回成功落回执号与条目数，状态到 `written_back`；
6. `write_replay` 落 JSON 记录，`assert_replay_clean` 断言不含音频本体、音频路径与患者可识别字段。

`clock` 可注入，使同一输入的重放步骤与耗时完全可复现。
