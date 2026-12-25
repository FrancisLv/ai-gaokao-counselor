# Historical Probability Evaluation Contract

| 项 | 内容 |
| --- | --- |
| 版本 | v1.0 |
| 状态 | 已实现；数据集 `v0.1.1` 已由 Francis 签核；`v0.1.0-draft` 与 `v0.1.1-draft` 保持不可变 |
| 上游 | [spec #135](https://github.com/FrancisLv/ai-gaokao-counselor/issues/135)、[ticket #139](https://github.com/FrancisLv/ai-gaokao-counselor/issues/139) |
| 关联 | [ADR-0028](../adr/0028-probability-tier-is-separate-from-history-depth.md)、[算法口径](../algorithms.md) |

## 1. 目标与边界

本契约定义 `weighted-hit-v2` 历史估计概率、估计可信度、策略分档门禁和旧算法兼容的
版本化 golden set。评测只验证确定性算法与发布前检查，不调用真实模型，也不代表概率
已被统计校准为真实录取概率。

当前版本固定：

- 输入：湖南 2025 物理类本科批、三年窗口、`0.7` 时效衰减；
- 命中强度：`0.002` 临界半径、`0.02` 带宽、临界半命中 `0.5`；
- 阈值：`20% / 50% / 80%`；
- 证据门禁：最低 2 年、最低映射置信度 `0.6`、3 年高可信度；
- 主算法：`weighted-hit-v2`；旧算法对照：`weighted-hit-v1`；
- 参数身份：`weighted-hit-v2-defaults`。

参数身份必须绑定实际阈值。默认参数身份不得配合非默认阈值；非默认参数配置必须使用
显式新参数版本。运行时请求的参数版本必须与服务端配置一致，Orchestrator 还会逐项
核对 `EstimateProb` 返回的窗口、衰减、阈值和门禁参数与 release manifest 一致。

任一输入、参数或预期变化都必须创建新 dataset 版本，不得原地改写。

## 2. 不可变产物

当前签核目录：

```text
data/golden/history-probability-hunan-2025-v0.1.1/
  manifest.json
  cases.jsonl
  cohort.json
  review-cases-zh.md
  signoff-record.md
```

`manifest.json` 固定 `owner_status=SIGNED_OFF`、`immutable=true`、算法/参数身份、
阈值和文件哈希。`dataset_sha256` 按 `cases.jsonl`、NUL 字节、`cohort.json`、NUL
字节的顺序计算。已签核 golden 通过硬门禁和分布门禁后输出 `release_gate=PASS`、
`authoritative_quality=true`，可作为发布启用证据之一；生产切换仍需算法分布门禁、
真实模型解释评测、真实模型基线与人工发布签核全部匹配。

原 `data/golden/history-probability-hunan-2025-v0.1.1-draft/` 保持
`owner_status=PENDING_SIGNOFF`，继续输出 `BLOCKED_PENDING_SIGNOFF` 与
`authoritative_quality=false`。

## 3. Golden Case 覆盖

`cases.jsonl` 共 10 条，固定输入与独立预期值，覆盖：

| 覆盖项 | 关键断言 |
| --- | --- |
| `single_year_far_above` | 概率不再被 75% 封顶；估计可信度低；不得进入保档或稳拿保底 |
| `single_year_just_above` | 连续命中强度按距离映射；单年仍受保档证据门禁 |
| `critical` | 历史线上下 0.2 个百分点按半命中 `0.5` |
| `two_year` | 两年不再被 95% 封顶；可信度为中；证据门禁通过 |
| `three_year` | 三年命中强度与 `0.7` 时效权重可复算；可信度为高 |
| `missing_year` | 缺年不插值；缺失年份列为数据质量风险 |
| `low_mapping_quality` | 映射置信度低于 `0.6` 独立阻断保档/稳拿保底 |
| `probability_lower_bound` | 原始概率 0 最终只允许到 1% |
| `zero_year_confidence` | 0 年不可估计、不伪造历史；旧算法保持跳过 |
| `plan_note_anomaly` | 专业备注结构异常独立记为 `PLAN_NOTE_ANOMALY`，不改变可信度或分档门禁 |

默认 20% 冲档下限会过滤 1% 与 0 年候选；`manifest.boundary_probe` 显式记录用 1%
冲档下限观察边界的探针，并绑定独立参数版本
`weighted-hit-v2-boundary-probe-rush-1pct`，不冒充生产默认参数身份。

## 4. 自动门禁

评测通过 `svc-algo.EstimateProb` 公共入口运行，自动检查：

1. 命中强度与历史估计概率随领先幅度单调不下降；
2. 所有返回概率位于 `[1%, 99%]`，并实际命中 1% 与 99% 两端边界；
3. 0/1/2/3 年有效历史分别映射为不可估计/低/中/高；
4. 单年或低映射质量候选不能进入保档或计入稳拿保底；
5. `weighted-hit-v1` 仍保持旧二元命中、单年 75%/两年 95% 封顶及空算法版本身份；
6. 旧算法请求拒绝非空参数版本，v2 参数版本与阈值身份不一致时失败关闭。

`cases.jsonl` 同时保存 `expected_v1`，保证旧算法兼容不是另造实现。

## 5. 分布与档位变化报告

`cohort.json` 固定 24 个候选（10 个单年、7 个两年、7 个三年），同一输入分别运行
v1 与 v2，输出：

- 两版冲/稳/保与过滤数量、概率分桶；
- 每个候选的 v1→v2 档位变化；
- 单年候选进入保档的数量与概率区分度；
- 各档内不同概率值的比例；
- v2 门禁失败代码与 v1 基线已知集中问题。

以下情况判失败：

- `SINGLE_YEAR_SAFE_CONCENTRATION`：任何单年候选进入保档；
- `SINGLE_YEAR_PROBABILITY_COLLAPSE`：至少 4 个单年候选但概率区分度低于 50%；
- `INTRA_TIER_PROBABILITY_COLLAPSE`：某档至少 4 个候选但概率区分度低于 50%。

当前固定 cohort 的 v1 对照会暴露单年概率集中在 `0.75`；v2 不触发系统性偏移门禁。

## 6. 运行方式

```bash
make history-probability-eval \
  OUTPUT=/tmp/history-probability-v011-report.json
```

或直接运行：

```bash
go run ./cmd/history-probability-eval \
  --dataset data/golden/history-probability-hunan-2025-v0.1.1 \
  --output /tmp/history-probability-v011-report.json
```

输出文件独占创建；相同内容重放幂等，不同内容拒绝覆盖。常规测试不调用真实模型；
数据集已签核，但生产切换仍需完整五类发布证据和人工发布签核。

## 7. 与 release 切换的关系

`weighted-hit-v2` 不会因部署代码或评测草稿通过而自动成为默认算法。服务端仍以
`configs/algo.yaml` 的 `weighted-hit-v1` 为默认；只有在新 release manifest 的
`runtime_config` 中显式写入 `weighted-hit-v2`、参数版本和
`report-explain-v2`，并且算法 golden、分布门禁、真实模型解释评测、真实模型基线与
人工签核全部通过后，`manage_versioned_release.py activate` 才发布并切换该 release。

`EstimateProbRequest` 以兼容新增字段显式携带算法与参数版本；Orchestrator 从 run
绑定的 release manifest 传入，并校验响应算法版本、参数版本和完整阈值。旧 release 无 `runtime_config` 时仍
请求 `weighted-hit-v1`，不会读取当前默认配置补写旧报告。发布、切换和回滚的不可变
操作账本与证据格式见
[release 切换 runbook](../versioned-probability-report-release-runbook.md)。
