# 自然语言画像真实验收记录

- 签字集：`profile-intake-hunan-2025-v0.1.0`
- 结论：`PASS`
- 最终 v4 全量：20 / 20 通过
- 累计 provider attempts：50 / 100
- 累计费用：128,844 `USD_MICRO`（$0.128844；按 7.7 CNY/USD 约 0.99 元）
- 未知费用：0
- 验收库：`ai_gaokao_profile_intake_acceptance_20261206`
- 最终 release：`rel_profile_intake_acceptance_v4_20261206`
- 最终运行记录 SHA256：`845b48bdbc7194195d4a2ff63ebd39e23bcf0c55f43ee71453815ab2d0ce78c3`

## 轮次

| 运行 | Release / Prompt | 范围 | 结果 | Provider attempts |
| --- | --- | --- | --- | ---: |
| `acceptance-run-20261206.json` | v2 | 20 条全量 | 14 通过 / 6 失败 | 19 |
| `acceptance-run-20261206-v3-targeted-run2.json` | v3 | 6 个失败案例定向复测 | 4 通过 / 2 失败 | 7 |
| `acceptance-run-20261206-v4-targeted.json` | v4 | PI-05、PI-11 | 2 通过 | 4 |
| `acceptance-run-20261206-v4-full.json` | v4 | 20 条全量 | 20 通过 | 20 |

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

## 结论

- 最终 v4 Prompt/Schema 与签字语义集在同一隔离 release 上完成了一次 20/20 全量通过；
- PI-05 三轮问题保留与明确解决链路通过；
- PI-11 范围外省份失败关闭通过；
- 敏感输入与预算耗尽 provider attempt 为 0；
- 费用和 attempt 均在第二次授权范围内；
- 该结论只覆盖自然语言画像采集与确认，不代表六校完整资格报告、真实材料审核或公网发布验收。
