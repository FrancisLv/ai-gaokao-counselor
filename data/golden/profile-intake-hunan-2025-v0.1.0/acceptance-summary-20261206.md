# 自然语言画像真实验收记录

- 签字集：`profile-intake-hunan-2025-v0.1.0`
- 结论：`CONDITIONAL_PASS_NOT_FULL_RERUN`
- 累计 provider attempts：30 / 30
- 累计费用：76,609 `USD_MICRO`（$0.076609；按 7.7 CNY/USD 约 0.59 元）
- 未知费用：0
- 最终 v4 全量 20 条复跑：未执行（第一次全量 + 三轮定向复测已用满授权预算）

## 轮次

| 运行 | Release / Prompt | 范围 | 结果 | Provider attempts |
| --- | --- | --- | --- | ---: |
| `acceptance-run-20261206.json` | v2 | 20 条全量 | 14 通过 / 6 失败 | 19 |
| `acceptance-run-20261206-v3-targeted-run2.json` | v3 | 6 个失败案例定向复测 | 4 通过 / 2 失败 | 7 |
| `acceptance-run-20261206-v4-targeted.json` | v4 | PI-05、PI-11 | 2 通过 | 4 |

## 修复结果

第一次全量失败原因：

1. 模型漏抽文本中明确出现的 `category`、`score` 或 `province`；
2. v2/v3 的对象数组 `resolved_issues` 在 DeepSeek 结构化输出环节被 Schema 拒绝。

修复后：

- 服务端从原文确定性补齐明确写出的省份、科类和分数，不覆盖模型提出的冲突值；
- v4 将问题解决提议改为 `resolved_issue_ids` 与同位置 `resolution_evidence` 两个简单数组，
  服务端仍校验 ID 必须属于当前问题且依据必须逐字存在；
- PI-05 已验证第一轮产生问题、第二轮漏答仍保留、第三轮明确解决后才进入确认；
- PI-11 已验证湖北输入保留原值并产生 `PROFILE_UNSUPPORTED_SCOPE`，不进入确认；
- 敏感输入、预算耗尽和非法输出故障均保持 provider attempt=0 或明确表单降级。

## 证据边界

- 20 个用例均已至少在一次使用相应修复版本的运行中通过；
- 但首次通过的 18 个用例没有全部在最终 v4 上重跑，因此不能宣称“v4 单次全量 20/20 PASS”；
- 再次全量运行至少需要 20 次 provider attempt；为覆盖少量重试，建议新授权 22 次、预算 1 元；
- 新授权前不得继续发起真实模型调用。
