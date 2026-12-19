# 招生章程导入验收

本验收覆盖 ADR-0034 的 V1 招生章程导入链路，使用名称包含 `acceptance` 或 `test` 的隔离
数据库，不连接正式业务库。

## 1. 准备隔离数据

```bash
export ADMIN_ACCEPTANCE_DSN=postgresql://francis@localhost:5432/ai_gaokao_admin_acceptance
PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3

$PY scripts/prepare_admin_acceptance.py \
  --dsn "$ADMIN_ACCEPTANCE_DSN" \
  --reset-schema
```

脚本已包含迁移 60，并创建 `university_id=1001` 的验收学校。

## 2. 启动服务

Gateway 需要显式设置原件存储目录：

```bash
export ADMIN_TOTP_ENCRYPTION_KEY="$(openssl rand -base64 32)"

GATEWAY_ADDR=127.0.0.1:18000 \
ORCHESTRATOR_ENDPOINT=127.0.0.1:1 \
GATEWAY_DSN="$ADMIN_ACCEPTANCE_DSN" \
GATEWAY_COOKIE_SECURE=false \
ADMIN_MFA_MODE=off \
CHARTER_STORAGE_DIR=/private/tmp/ai-gaokao-charter-store \
go run ./cmd/gateway
```

同一验收库重启 Gateway 时必须复用同一个 `ADMIN_TOTP_ENCRYPTION_KEY`。

前端：

```bash
cd frontend
VITE_GATEWAY_TARGET=http://127.0.0.1:18000 \
npm run dev -- --host 127.0.0.1 --port 5174
```

## 3. 开通员工账号

按 [规则审核后台验收](./rule-admin-acceptance.md) 的方法使用 `make admin-provision` 开通
`RULE_REVIEWER` / `RULE_PUBLISHER` 员工账号，并通过 `/admin/login.html` 完成一次性设置。

打开：

```text
http://127.0.0.1:5174/admin/materials.html
```

## 4. CLI 批量导入

仓库提供一个明确标记为验收样例的目录：

```bash
CHARTER_IMPORT_PASSWORD='<管理员密码>' \
CHARTER_IMPORT_TOTP_CODE='<当前动态口令>' \
go run ./cmd/charter-import \
  --gateway http://127.0.0.1:18000 \
  --username <员工用户名> \
  --input-dir scripts/tests/fixtures/charter_import_sample
```

动态口令可由每次运行时通过 `--totp-code` 提供；恢复码只能使用一次，可用
`CHARTER_IMPORT_RECOVERY_CODE` 代替当前动态口令。`ADMIN_MFA_MODE=off` 的本机演示模式可省略
动态口令参数。CLI 不读取或保存员工 TOTP 密钥。

预期：

- 返回一个 `charter_import_*` 批次；
- 文件状态为 `PARSED`；
- 材料页能看到同一批次、来源 URL 和文件状态；
- 重复执行相同输入返回同一个批次，不新增修订版。

## 5. 页面验收

1. 打开材料管理页，批次列表出现 CLI 导入的批次。
2. 点击批次，确认逐文件状态为“已解析”。
3. 点击“开始规则抽取”，页面确认后状态变为“抽取中”。
4. 点击“作废错误章程”，填写原因，确认后状态变为“已作废”。
5. 对当前修订版点击“上传更正版本”，选择新文件并上传，确认创建新修订版。
6. 文件来自第三方转载页、状态为 `UNVERIFIED_SOURCE` 时，先确认学校官网上的章程原文地址，
   再点击“上传更正版本”，在“官方来源 URL”中填写该地址后重新上传。页面会保留原取得页作为
   `acquired_from_uri`，并自动解析新修订版；不得把转载页伪装成学校官方来源。

### 体检限制确定性抽取

色弱、色盲和颜色识别障碍等体检条款先由确定性解析器识别条件，再从当年招生计划匹配专业名称、
同名试验班方向和“包含专业”备注。多个受限专业写入 `scope.major_codes`；混合大类只有在全部
子专业均受限时才整类纳入。无法唯一映射的专业保留为 AUDIT 发现，不得通过整组扩宽规则。
“不能准确识别颜色”使用 `physical_exam.color_discrimination=NORMAL|IMPAIRED`，不得映射为
色盲或色弱。

## 6. 规则抽取 Worker

点击“开始规则抽取”只建立待处理状态。实际模型调用由独立 worker 执行，需要可用的
llm-gateway 和已发布 `rule_extract` 配置 release：

```bash
$PY scripts/process_charter_extractions.py \
  --dsn "$ADMIN_ACCEPTANCE_DSN" \
  --gateway 127.0.0.1:9001 \
  --config-release-id rel_charter_extract_2025_v9 \
  --created-by charter-import-acceptance \
  --extraction-version legacy-v1
```

学校官方招生专业目录的按需抓取由独立 worker 处理。规则投影发现 `UNRESOLVED` 类别时
只创建发现任务；worker 负责租约、抓取、解析、快照保存和投影重排队：

```bash
go run ./cmd/major-category-discovery \
  --dsn "$ADMIN_ACCEPTANCE_DSN" \
  --watch
```

也可以使用 `make major-category-discovery-worker DSN=...`。worker 只访问教育部、省级
考试机构和学校官网域名；失败按任务重试策略退避，持续失败后在“范围解析 / 官方招生
目录”页提示上传官方页面或 PDF。上传会沿用同一快照与解析契约，并完成对应发现任务。

国家目录、官方目录快照、招生计划修订、完整成员备注和人工类别处置发生变化时，会写入
学校年度类别重算任务并重新排队受影响规则集投影。该重算由现有的规则投影 worker
（`scripts/process_charter_extractions.py` / `make charter-extract-worker`）在每轮
轮询开始时自动处理，不需要另起进程。后台“范围解析 / 变更与版本”页可查看依赖变化
事件、受影响省份、重排队规则集数量、重算任务状态和不可变版本链。

旧数据库升级类别定义模型时，按编号依次执行 `136`–`140` 迁移；`136` 自带事务，
会临时关闭旧解析记录的不可变触发器完成回填后再恢复。`140` 会修正已升级库中的历史
来源、作用域和结构化成员，写入迁移审计，并创建 `LEGACY_MIGRATION` 重算任务；该迁移
支持重复执行。升级后可重复运行以下校验，结果必须为空：

```sql
SELECT *
FROM major_class_resolution_migration_verification_v1();
```

若旧记录包含无法识别的 `resolution_scope_key`，迁移会直接失败并回滚，不会静默删除
或跳过旧记录。启动规则投影 worker 后，`LEGACY_MIGRATION` 任务会自动用最新国家目录、
官方目录快照和完整计划备注生成新版本。

worker 为一次章程导入批次创建一个共享 staging release 和一个
`rule_extraction_batch`，把所有文档候选放入同一审核计划来源池；不会为每份章程各建一个
审核计划。Prompt 会注入 release 绑定画像字段和湖南 2025 招生计划专业映射。
`legacy-v1` 是当前默认实现；未知版本会失败关闭。`make charter-extract-worker` 可通过
`EXTRACTION_VERSION` 显式选择版本。

worker 还会从完整 `PARSED_TEXT` 确定性枚举 `rule_source_unit`，保存章节路径、字符区间、
正文哈希、单元类型、规则组和版本化硬提示清单。审核读取接口返回 `source_units` 和
`coverage`；审核页可按未处置、硬提示和零候选未处置筛选，不能把“没有候选”当成“无需规则”。
当前账本只把与规则来源单元正文完全对应的现有 chunk 级候选映射为处置，其余单元保持未处置；
逐单元模型抽取和覆盖批准门禁尚未在本能力中启用。

成功后：

- 材料批次变为 `REVIEW_READY`；
- 创建对应的 `rule_extraction_batch`；
- 保存来源单元、硬提示清单及 `rule_extraction_coverage` 汇总；
- `/admin/rules.html` 可以继续执行审核计划、质量抽样、覆盖签字和发布。

本仓库离线测试不调用真实模型，因此没有模型配置时只验收至 `EXTRACTING`，不得声称规则抽取完成。

若材料页显示 `PARTIAL` 且某文件错误码为 `EXTRACTION_FAILED`，点击“重试失败抽取”只会重跑
失败文件，已完成文件保持 `REVIEW_READY`。模型输出不合规的单个 chunk 会降级为
`UNSUPPORTED/NEEDS_REVIEW` 并保留原文，不会丢弃整份章程。

## 7. 无 URL 与部分失败

- 将 manifest 中 `source_uri` 留空，预期状态为 `UNVERIFIED_SOURCE`，不能解析和抽取。
- 一批文件中包含一个不存在的文件，预期其他合法文件进入 `PARSED`，失败项显示
  `FILE_MISSING`，批次状态为 `PARTIAL`。

## 8. 自动测试

```bash
go test ./internal/gateway ./cmd/charter-import -count=1
PYTHONPATH=services/orchestrator:services/orchestrator/pb \
  $PY -m unittest discover -s scripts/tests -p 'test_*.py' -v
cd frontend && npm test -- --run && npm run build
```

真实 PostgreSQL：

```bash
GATEWAY_CHARTER_TEST_DSN="<isolated dsn>" \
  go test -tags integration ./internal/gateway \
  -run TestPostgresCharterImportRevisionAndParsing -count=1 -v
```
