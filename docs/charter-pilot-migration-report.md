# 2025 招生章程首批 staging 迁移验收

## 环境

- 源库：`ai_gaokao_counselor`
- 隔离迁移库：`ai_gaokao_migration_2025`
- 迁移：在完整源库副本上应用 56～60
- Staging gateway：`127.0.0.1:18001`
- 导入批次：`charter_import_d6c694a05d6e795e`
- 抽样：100 份章程，100 所不同学校

## 结果

| 项 | 结果 |
| --- | ---: |
| 导入章程 | 100 |
| `PARSED` | 96 |
| `UNVERIFIED_SOURCE` | 4 |
| `OCR_PENDING` | 0 |
| `FAILED` | 0 |
| 解析文本数 | 96 |
| 最短解析文本 | 1377 字符 |
| 平均解析文本 | 3439 字符 |
| 最长解析文本 | 7824 字符 |

官方 URL 分类：

| 类型 | 数量 |
| --- | ---: |
| `ADMISSIONS_SITE` | 71 |
| `SCHOOL_SITE` | 25 |
| 无官方 URL | 4 |

批次最终状态应为 `PARTIAL`：96 份可解析，4 份因无官方 URL 不可进入后续抽取。

## 结论

- 可在完整院校数据上稳定映射 100 个不同学校身份。
- 文本解析没有空文本、短文本或异常失败。
- `official_source_uri`、`acquired_from_uri` 和 `source_uri_type` 已真实落库。
- 无 URL 章程保持在 `UNVERIFIED_SOURCE`，没有被误放行。
- 本阶段没有调用 LLM，也没有生成或发布规则。

## 后续全量验收

全量迁移已完成，结果见
[2025 招生章程全量 staging 迁移报告](./charter-full-migration-report.md)。全量批次
`charter_import_2a1c900e9d28c519` 为 2811 个唯一身份，其中 2806 份解析成功、5 份来源未核验。

## 下一步门禁

1. 准备 `rule_extract` 配置 release 和真实 llm-gateway；
2. 从计划内高质量章程选取 20～50 份做试点抽取；
3. 对无 2025 章程的 32 所计划学校保持 fail closed。
