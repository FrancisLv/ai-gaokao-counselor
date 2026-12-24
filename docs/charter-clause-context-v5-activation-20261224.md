# 完整条款上下文 v5 正式启用记录

日期：2026-12-24

## 结论

`source-unit-v5` 已完成全部启用门禁并正式激活。当前唯一 ACTIVE 策略为
`rule_extract_2025_c4_clause_context_v5_enabled_20261224`，原 v4 策略已标记为
`SUPERSEDED`。规则抽取 worker 已通过 launchd 重启为 `source-unit-v5`，当前以空队列
正常运行。

本轮没有修改历史策略行、历史批次或已签核证明，也没有执行新的数据库迁移。

## 启用版本

| 项 | 值 |
| --- | --- |
| 配置 release | `rel_charter_extract_2025_v31` |
| 抽取版本 | `source-unit-v5` |
| 主模型 | `deepseek-flash` |
| Prompt / Schema | `m8_rule_extract_units@v14 / m8_rule_extract_units_v9@v1` |
| 来源单元 / 硬提示盘点 | `source-units-v5 / hard-cues-v5` |
| 完整条款上下文上限 | `12000` |
| 并发度 | `4` |
| 预筛 | `ENABLED / v5 / Schema v2 / rule-prefilter-deepseek-flash-v1` |
| 预筛批量 / 重打包 | `32 / true` |

## 不可变证据链

| 证据 | 标识 / 哈希 |
| --- | --- |
| 完整条款影子证明 | `chre_shadow_da9476a94ce67d6334e51363` |
| 影子签核报告哈希 | `da9476a94ce67d6334e513639babaae478eafc19e16977fac2ac823a6c32c09e` |
| v0.9.0 正式数据集 SHA-256 | `b90f75e5520688e11ee939ae3a7e2c5af8b9624a3ea372f1fe5f5b7e628e4779` |
| v0.9 真实评测证明 | `chre_eval_2b4ba7a951c4b0244627ebb2` |
| 最终评测报告哈希 | `2b4ba7a951c4b0244627ebb2dafb5db44d5237d06ba2d9cd04beaada52efc65a` |
| 上下文预筛质量证明 | `chre_prefilter_5489bcb69209a2cf0546cd31` |
| 评测原始文件 SHA-256 | `426de6f5b1f91271a527948d3bc3f6d8704ba04a95748b3ab0f4f88088dd4b23` |
| 最终评测文件 SHA-256 | `61116184d2f6af5b95d8d9d176dd0820c41bbec0c23160f8d10e2fcfeb4be9bf` |

## 真实模型评测

- 数据集：`charter-rule-extraction-hunan-2025-v0.9.0`
- 结果：43/43 通过，`gate_status=PASS`、`quality_mode=REAL_MODEL`、
  `authoritative_quality=true`
- DEBUG / HOLDOUT：`28 / 15`
- 硬规则召回、硬精确率、高风险召回、范围准确率、证据准确率、单元闭合准确率均为
  `1.0`
- 越界扩围、不可定位证据、未闭合单元、关键失败用例均为 `0`
- 预筛 `SAFE_SKIP=45`、`EXTRACT=42`；假安全跳过、漏规则、漏证据均为 `0`
- 调用：90 次 provider attempt；实际费用 136,684 microUSD（按 7.7 汇率为 1.0525 元）；
  未知费用 0
- 报告与证明中的真实模型均观测为 `deepseek-flash`

## 回退演练

在一次性隔离数据库 `ai_gaokao_v5_rollback_acceptance_20261224` 中完成：

1. 创建 `source-unit-v4` 基线 policy；
2. 切换到 `source-unit-v5` policy；
3. 创建新的 `source-unit-v4` 回退 policy。

回退后仅新增的 v4 policy 为 ACTIVE，模拟 v5 策略为 `SUPERSEDED`，原始 v4 历史行
未变化，批次数量未变化。演练结果已写入最终评测报告并纳入评测证明。临时数据库已删除。

## 数据库保护

启用前完整备份：

```text
/private/tmp/ai_gaokao_migration_2025-pre-v5-20261224.dump
SHA-256: 306d704d5f610c1d7ce38a9d2b861590bc9438232a994427965e6d87386e6ce8
```

备份已通过 `pg_restore --list` 可读性校验，大小约 38 MB。

## 启用后状态

- 唯一 ACTIVE policy：`rule_extract_2025_c4_clause_context_v5_enabled_20261224`
- 原 v4 policy：`SUPERSEDED`
- launchd 服务：`com.francis.ai-gaokao-counselor.charter-extract-worker`
- worker 进程：以 `source-unit-v5` 参数运行，日志持续返回空队列且无异常
- 当前批次状态仍只有历史 `FAILED=1` 与 `REVIEW_READY=44`，没有在途抽取批次
- 尚未额外触发新的付费抽取批次；下一次从页面或导入流程创建的批次将使用 v5
