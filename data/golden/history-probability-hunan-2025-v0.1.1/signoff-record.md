# 历史概率与策略分档评测集 v0.1.1 签核记录

| 项目 | 记录 |
| --- | --- |
| 正式版本 | `history-probability-hunan-2025-v0.1.1` |
| 原草稿版本 | `history-probability-hunan-2025-v0.1.1-draft` |
| 签核人 | Francis |
| 签核时间 | `2026-12-25T23:56:25+08:00` |
| 审阅文件 | `review-cases-zh.md` |
| 审阅文件 SHA-256 | `2028aa47545fd9953e6b27346385e4e9b9b6ec8effa2f49e383e1bf7abb0b2a5` |
| 确认结果 | 已审阅 10 条固定场景、24 个 cohort 候选、v1 对照与分布/档位变化，确认通过，同意签署 |

## 签核范围

- 10 条固定算法场景：单年远高于线、单年刚过线、临界、两年、三年、缺年、
  低跨年映射质量、1% 下界、0 年不可估计、计划备注异常；
- 24 个固定 cohort 的 v1/v2 分布与档位变化检查；
- 算法版本 `weighted-hit-v2`、旧算法对照 `weighted-hit-v1`、参数版本
  `weighted-hit-v2-defaults` 与 manifest 固定参数；
- 不代替生产 release 五类发布证据，也不代替真实模型解释评测和人工发布签核。

## 内容哈希

- `dataset_sha256`：
  `bcf6c7d391b35308a7bca22bd8aa4dc787d4233261016d8306b91d6fb539adda`
- `cases_sha256`：
  `5edf017e2bc9d681250c80408ade083b2ed49587625dd5a6a02e093cecb143d3`
- `cohort_sha256`：
  `2d1f0187f3955734a4d2d6e1bddf6e3043030c10bd5cf16eca9c72296dc91170`

## 状态说明

本次签核把历史概率 golden 数据集状态更新为 `SIGNED_OFF`。算法 golden 签核完成后，
发布切换仍需算法分布门禁、真实模型解释评测、真实模型基线和人工发布签核全部存在且
身份匹配；当前默认算法仍保持 `weighted-hit-v1`。
