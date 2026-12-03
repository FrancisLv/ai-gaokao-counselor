# 内部规则审核后台验收

> 本手册只覆盖已完成规则抽取后的审核计划、质量抽样、覆盖签字和发布。招生章程上传、
> 批量导入、修订和作废请使用 [招生章程导入验收](./charter-import-acceptance.md)。

本验收使用名称包含 `acceptance` 的隔离数据库，不接触正式业务库。合成材料包括：

- 一条色盲限报硬要求；
- 一条英语单科最低分硬要求；
- 一条“慎重报考”建议性提醒，不能被晋级为硬规则。
- 三条独立遗漏审计发现：一条确认无需规则，一条通过补充规则关闭，一条由数据治理角色
  确认受控画像字段已处理。

## 1. 准备数据库

```bash
export ADMIN_ACCEPTANCE_DSN=postgresql://francis@localhost:5432/ai_gaokao_admin_acceptance
createdb -h localhost -p 5432 ai_gaokao_admin_acceptance

PY=/Users/francis/miniconda3/envs/ai-gaokao-counselor/bin/python3
$PY scripts/prepare_admin_acceptance.py \
  --dsn "$ADMIN_ACCEPTANCE_DSN" \
  --reset-schema
```

命令会输出 `release_id`、`batch_id` 和普通用户邀请码。管理账号不再使用邀请码注册。

## 2. 启动 Gateway 与前端

```bash
export ADMIN_TOTP_ENCRYPTION_KEY="$(openssl rand -base64 32)"

GATEWAY_ADDR=127.0.0.1:18000 \
ORCHESTRATOR_ENDPOINT=127.0.0.1:1 \
GATEWAY_DSN="$ADMIN_ACCEPTANCE_DSN" \
GATEWAY_COOKIE_SECURE=false \
ADMIN_MFA_MODE=off \
go run ./cmd/gateway
```

同一验收库重启 Gateway 时必须继续使用同一个 `ADMIN_TOTP_ENCRYPTION_KEY`；重新生成会使既有
员工 TOTP 密钥无法解密。

另一个终端：

```bash
cd frontend
VITE_GATEWAY_TARGET=http://127.0.0.1:18000 \
npm run dev -- --host 127.0.0.1
```

## 3. 开通员工账号

为规则审核员开通两个角色：

```bash
make admin-provision DSN="$ADMIN_ACCEPTANCE_DSN" \
  EMPLOYEE_USERNAME=rule-reviewer \
  EMPLOYEE_DISPLAY_NAME=规则审核员 \
  ADMIN_ROLES=RULE_REVIEWER,RULE_PUBLISHER
```

为数据治理员单独开通账号：

```bash
make admin-provision DSN="$ADMIN_ACCEPTANCE_DSN" \
  EMPLOYEE_USERNAME=data-governance \
  EMPLOYEE_DISPLAY_NAME=数据治理员 \
  ADMIN_ROLES=DATA_GOVERNANCE
```

两条命令都会输出一次性 `setup_token`。分别打开：

```text
http://127.0.0.1:5173/admin/login.html?token=<setup_token>&return=/admin/rules.html
```

本机验收使用 `ADMIN_MFA_MODE=off`，员工设置密码后可直接登录，不显示动态口令和恢复码。
如果要验收正式 MFA 流程，将配置改为 `ADMIN_MFA_MODE=totp`；设置页会显示一次性动态口令
密钥和恢复码，保存后必须重新使用密码 + TOTP 登录。

分别使用审核员和数据治理员工登录：

```text
http://127.0.0.1:5173/admin/rules.html
```

## 4. 验收步骤

1. 批次列表出现 `rel_admin_acceptance_2025`，状态为“待审核”。
2. 打开批次并点击“生成审核计划”。
3. 审核计划出现 2 个规则异常任务、3 条遗漏审计证据和 1 个质量抽样任务；
   “慎重报考”只进入抽样，不成为硬规则任务。
4. 展开任一硬规则右侧的“四层范围核验”，确认学校/报考年、适用域、专业作用对象和招生计划
   绑定分别显示来源、摘要与状态。自动预审为绿色的范围显示“随规则批准确认”，无需单独点击；
   黄色映射异常必须由数据治理责任确认，红色阻断不能直接确认。
5. 检查“范围需独立核验”只统计黄色/红色范围；绿色范围不会阻止规则批准。批准规则后，
   页面和数据库均显示该范围已由同一具名审核员签署。
6. 在“遗漏审计发现”区域填写理由，将第一条标记为“无需规则”，点击“批量提交审计处置”；
   当前计划保持可用并进入“审核中”。
7. 确认审核员在“缺少受控镜片度数画像字段”一项看不到数据关闭动作；改用数据治理员工
   账号填写说明，标记为“数据问题已处理”并批量提交。
8. 重新登录审核员员工账号，对第二条选择“补充规则”，填写合法规则 JSON 和修订原因；
   保存后生成新的规则候选，
   当前计划变为过期。
9. 点击“重新生成审核计划”，确认未处置审计发现数为 0，范围核验重新生成且规则待审数量正确。
10. 勾选两个原始人工异常任务和补充生成的规则任务并批准。
11. 勾选质量抽样任务并批准，记录该非硬规则分类已通过抽检。
12. 填写适用域和覆盖说明，点击“签署覆盖证明”；确认弹窗会展示规则类型、适用域和
   审核说明。点击“确认签署”后必须出现成功结果弹窗，页面顶部同时显示成功提示。
13. 页面显示发布就绪后，点击“发布整个审核计划”。
14. 规则版本全部变为 `PUBLISHED`，审核计划状态变为 `PUBLISHED`。
15. 对已发布规则点击“撤销”并填写原因，状态变为 `REVOKED`。

## 5. 用户与员工身份域验收

使用 `USER-ACCEPTANCE-2026` 注册普通用户，打开 `/admin/rules.html`。

预期：

- 用户登录 Cookie 不能作为员工会话；
- 页面提示员工登录并提供 `/admin/login.html` 入口；
- 无法查看批次、候选或规则；
- 不能执行任何写操作。

同时打开用户端和管理后台时，两份 Cookie 可共存；退出其中一端不影响另一端会话。

## 6. API 级回归

```bash
make check test
make py-check py-test PY="$PY"
cd frontend && npm test -- --run && npm run build
```

真实数据库验收使用隔离库，不连接正式环境：

```bash
GATEWAY_TEST_DSN="<isolated dsn>" \
  go test -tags integration ./internal/gateway \
  -run TestPostgresRuleReviewEndToEnd -count=1 -v
```
