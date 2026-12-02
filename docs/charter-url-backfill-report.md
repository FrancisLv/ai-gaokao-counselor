# 2025 招生章程官网 URL 补全报告

本报告由 `scripts/enrich_charter_urls.py` 生成，原始 TXT/JSON 未被修改。

## 统计

| 项 | 数量 |
| --- | ---: |
| 有效招生章程 | 2877 |
| 官方 URL 已确认 | 2869 |
| 其中：正文招生/学校网址 | 1618 |
| 其中：院校主表 `website` | 1241 |
| 其中：搜索补全并经人工复核 | 10 |
| 官方 URL 仍缺失 | 8 |
| 搜索歧义并拒绝误匹配 | 1 |
| 学校身份未映射 | 10 |

生成导入包时按“内部学校 ID + 报考年”去除重复逻辑章程 56 份，跳过 9 份不在湖南
2025 招生计划中的学校，并把华北电力大学共享章程展开到北京、保定两个校区，最终得到
2811 个唯一章程：

- 2806 个具备官方 URL；
- 5 个缺少官方 URL，导入后只能为 `UNVERIFIED_SOURCE`；
- 额外 3 个无 URL 文件属于计划外学校，已在导入前跳过。

## 产物

本地产物位于：

```text
var/charter-migration/2025/url-enrichment.json
var/charter-migration/2025/package/manifest.json
var/charter-migration/2025/package/migration-report.json
var/charter-migration/2025/package/*.txt
```

`var/` 已加入 `.gitignore`，不会误提交 30MB 以上迁移原料。

## URL 字段

- `official_source_uri`：官方来源，招生网址优先，其次学校官网；
- `source_uri_type`：`DOCUMENT_PAGE | ADMISSIONS_SITE | SCHOOL_SITE`；
- `acquired_from_uri`：原下载页，例如 `gaokao.cn`；
- `source_resolution`：`FROM_CHARTER | FROM_CHARTER_UNLABELED | FROM_UNIVERSITY | FROM_SEARCH`；
- `source_confidence`：自动补全置信度。

## 剩余人工项

`url-enrichment.json` 中：

- `source_resolution=MISSING`：没有可用官方 URL；
- `source_resolution=AMBIGUOUS`：搜索结果存在多个可能官方域名；
- `university_id=null`：未能稳定映射到 `university` 主表。

这些记录不得猜测填充，也不得据此签署 `FULL` 覆盖。

仍无官方 URL 的 8 所：

- 云南交通运输职业学院
- 哈密职业技术学院
- 太原旅游职业学院
- 新疆体育职业技术学院
- 新疆司法警官职业学院
- 荆门通用航空职业技术学院
- 陆军兵种大学
- 双河职业技术学院（搜索命中的页面实为“兵团高校思想政治工作网”，人工复核拒绝）

未稳定映射到 `university` 主表的 10 所：

- 云南交通运输职业学院
- 华北电力大学
- 同济大学浙江学院
- 哈密职业技术学院
- 太原旅游职业学院
- 安徽商贸职业技术学院
- 安徽机电职业技术学院
- 山西旅游职业学院
- 山西青年职业学院
- 甘肃机电职业技术学院

其中：

- 华北电力大学的单份共享章程已按北京、保定两个校区展开，不丢失覆盖；
- 新疆轻工职业技术学院、防灾科技学院已在隔离库补录并进入 manifest；
- 其余 9 所均不在湖南 2025 招生计划中，不阻塞本次本科批资格规则迁移。

### 搜索补全人工复核

11 条搜索命中逐页核对后保留 10 条，并纠正 2 条来源粒度：

| 学校 | 处理 |
| --- | --- |
| 新疆工业职业技术大学 | 将 2026 单篇章程页改为同域名招生信息网首页 |
| 随州职业技术学院 | 由学校主站改为独立招生信息网 |
| 双河职业技术学院 | 拒绝“兵团高校思想政治工作网”，保持无官方 URL |

人工复核通过 `scripts/data/charter_url_review_overrides_2025.json` 固化，并在每次补全时用
`--overrides` 重新应用，不会在再次执行搜索时丢失。

## 重新执行

```bash
PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3

$PY scripts/enrich_charter_urls.py \
  --input-dir docs/charters/2025 \
  --output var/charter-migration/2025/url-enrichment.json \
  --db-dsn postgresql://francis@localhost:5432/ai_gaokao_migration_2025 \
  --overrides scripts/data/charter_url_review_overrides_2025.json \
  --search

$PY scripts/build_charter_import_manifest.py \
  --input-dir docs/charters/2025 \
  --output-dir var/charter-migration/2025/package \
  --url-enrichment var/charter-migration/2025/url-enrichment.json \
  --shared-source '华北电力大学普通.json=2833,2612'
```

脚本是幂等的：已有合法官方 URL 默认跳过，只重试缺失或无效记录。
