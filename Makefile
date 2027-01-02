# ai-gaokao-counselor —— 顶层构建入口
#
# 用法:
#   make api     由 api/*.proto 生成 Go + Python 代码（单一事实来源）
#   make tidy    拉取 Go 依赖
#   make build   编译三个 Go 服务
#   make test    跑 Go 单测
#   make up/down 起停全栈（docker compose）
#   make run-*   本地直跑某个服务（L0 开发）

MODULE   := github.com/choucisan/ai-gaokao-counselor
PY       ?= python3
PROTO_INCLUDE ?= $(shell go list -m -f '{{.Dir}}' github.com/go-kratos/kratos/v2)/third_party
export PATH := $(shell go env GOPATH)/bin:$(PATH)
export PYTHONPATH := $(CURDIR)/services/orchestrator:$(CURDIR)/services/orchestrator/pb
PY_SVC   := services/orchestrator
COMPOSE  := docker compose -f deploy/docker-compose.yml
OBS_COMPOSE := docker compose -f deploy/docker-compose.yml -f deploy/docker-compose.observability.yml
# 镜像前缀仅用于本次构建；例如 IMAGE_MIRROR=m.daocloud.io/，不修改全局配置。
IMAGE_MIRROR ?=
GO_IMAGE ?= $(IMAGE_MIRROR)docker.io/library/golang:1.25
GO_RUNTIME_IMAGE ?= $(IMAGE_MIRROR)gcr.io/distroless/static-debian12
PYTHON_IMAGE ?= $(IMAGE_MIRROR)docker.io/library/python:3.11-slim
RUNTIME_LOAD_DIR ?= var/runtime-resilience-load
RUNTIME_LOAD_ABS := $(abspath $(RUNTIME_LOAD_DIR))
DOCKER_SERVICES ?= algo gateway llm-gateway orchestrator
BUILD_GOPROXY ?= https://proxy.golang.org,direct
TORCH_INDEX_URL ?= https://download.pytorch.org/whl/cpu
# sqlc 只在修改 SQL/schema 后使用；固定版本工具装在项目 bin 下，不进入服务依赖。
SQLC_VERSION := v1.30.0
SQLC := $(CURDIR)/bin/tools/sqlc-$(SQLC_VERSION)/sqlc

.PHONY: help api api-go api-py conf tidy build build-gateway build-llm-gateway build-llm-reconcile build-algo build-charter-import build-major-category-discovery charter-urls charter-manifest charter-import charter-extract charter-extract-worker major-category-discovery major-category-discovery-worker \
        test py-check account-invites m4a-acceptance-seed acceptance-eligibility-seed admission-group-lineage m4a-real-policy-import real-policy-snapshot-import rule-extract rule-import rule-admin admin-provision admin-grant admin-revoke admin-disable admin-enable admin-reissue up down logs run-gateway run-llm-gateway run-algo run-orchestrator
.PHONY: report-explain-eval report-explain-v2-eval report-explain-v3-eval report-explain-v025-eval report-explain-eval-real readonly-inquiry-datasets readonly-inquiry-v020-datasets readonly-inquiry-v020-eval readonly-inquiry-v030-datasets readonly-inquiry-v030-eval readonly-inquiry-v031-datasets readonly-inquiry-v031-eval readonly-inquiry-v032-datasets readonly-inquiry-v032-eval readonly-inquiry-eval readonly-inquiry-phase1-eval readonly-inquiry-phase2-eval readonly-inquiry-phase3-eval readonly-inquiry-eval-real readonly-inquiry-response-replay readonly-inquiry-response-export agent-trajectory-datasets agent-trajectory-eval agent-fault-injected-eval history-probability-eval \
        report-explain-v026-eval report-explain-v027-eval \
        versioned-release-prepare versioned-release-activate versioned-release-activate-readonly versioned-release-activate-agent-trajectory versioned-release-rollback versioned-release-status

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

## ---- 契约生成 ----
api: api-go api-py conf ## 由 api/*.proto + conf/conf.proto 生成 Go + Python 代码

conf: ## 生成 conf/conf.pb.go（Kratos 配置 proto，无 service）
	protoc -I. --go_out=. --go_opt=module=$(MODULE) conf/conf.proto

api-go: ## 生成 Go（Kratos：gRPC + HTTP + 结构体）
	@set -e; for f in $$(find api -name '*.proto' | sort); do kratos proto client $$f; done

api-py: ## 生成 Python stub（grpcio-tools）
	$(PY) -m grpc_tools.protoc -I. -I$(PROTO_INCLUDE) \
		--python_out=$(PY_SVC)/pb --grpc_python_out=$(PY_SVC)/pb \
		$$(find api -name '*.proto' | sort)
	@touch $(PY_SVC)/pb/__init__.py

## ---- SQL 查询生成 ----
.PHONY: sqlc-install sqlc-generate sqlc-check

sqlc-install: $(SQLC) ## 安装固定版本 sqlc（可通过环境变量 GOPROXY 指定下载源）

$(SQLC):
	GOBIN="$(dir $(SQLC))" go install github.com/sqlc-dev/sqlc/cmd/sqlc@$(SQLC_VERSION)

sqlc-generate: $(SQLC) ## 由 queries/*.sql 与现有 schema 生成 dbgen；不连接数据库
	$(SQLC) generate -f sqlc.yaml

sqlc-check: $(SQLC) ## 校验 SQL 与已保存的生成代码一致，不改生成文件
	$(SQLC) diff -f sqlc.yaml

## ---- Go ----
tidy: ## 拉取/整理 Go 依赖
	go mod tidy

build: build-gateway build-llm-gateway build-llm-reconcile build-algo build-charter-import build-major-category-discovery ## 编译服务与内部工具

build-gateway: ## 编译 svc-gateway
	go build -o bin/gateway ./cmd/gateway
build-llm-gateway: ## 编译 svc-llm-gateway
	go build -o bin/llm-gateway ./cmd/llm-gateway
build-llm-reconcile: ## 编译模型调用对账工具
	go build -o bin/llm-reconcile ./cmd/llm-reconcile
build-algo: ## 编译 svc-algo
	go build -o bin/algo ./cmd/algo

build-charter-import: ## 编译招生章程批量导入工具
	go build -o bin/charter-import ./cmd/charter-import

build-major-category-discovery: ## 编译官方招生目录自动发现 worker
	go build -o bin/major-category-discovery ./cmd/major-category-discovery

charter-urls: ## 补全招生章程官方 URL
	$(PY) scripts/enrich_charter_urls.py

charter-import: ## 通过 gateway 批量导入招生章程目录
	go run ./cmd/charter-import

charter-manifest: ## 将旧版 TXT/JSON 章程原料转换为导入包
	$(PY) scripts/build_charter_import_manifest.py

charter-extract: ## 处理已解析、待抽取的招生章程
	$(PY) scripts/process_charter_extractions.py

charter-extract-worker: ## 常驻轮询并处理已启动的章程抽取任务；需 DSN/CONFIG_RELEASE_ID
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(CONFIG_RELEASE_ID)" || (echo '需设置 CONFIG_RELEASE_ID'; exit 1)
	$(PY) scripts/process_charter_extractions.py \
		--dsn "$(DSN)" \
		--gateway "$(if $(LLM_GATEWAY_ADDR),$(LLM_GATEWAY_ADDR),127.0.0.1:9001)" \
		--config-release-id "$(CONFIG_RELEASE_ID)" \
		--created-by "$(if $(ACTOR),$(ACTOR),charter-extraction-worker)" \
		--extraction-version "$(if $(EXTRACTION_VERSION),$(EXTRACTION_VERSION),legacy-v1)" \
		--watch \
		--poll-interval "$(if $(POLL_INTERVAL),$(POLL_INTERVAL),5)"

major-category-discovery: ## 处理一次待执行的官方招生目录发现任务
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	go run ./cmd/major-category-discovery --dsn "$(DSN)"

major-category-discovery-worker: ## 常驻轮询学校官方招生目录发现任务
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	go run ./cmd/major-category-discovery \
		--dsn "$(DSN)" \
		--watch \
		--poll-interval-seconds "$(if $(POLL_INTERVAL),$(POLL_INTERVAL),5)"

.PHONY: test-integration test-integration-llmgw load-runtime-resilience test-race coverage bench test-fuzz py-test m5b-release-gate tcp-smoke perf check compose-check docker-build

test: ## Go 默认单测（不依赖数据库）
	go test ./... -count=1

test-integration: ## 真实库测试；必须显式设置只读 ALGO_TEST_DSN
	@test -n "$$ALGO_TEST_DSN" || (echo '需设置 ALGO_TEST_DSN'; exit 1)
	go test -tags integration ./internal/algo/... ./cmd/algo -count=1

test-integration-llmgw: ## LLM 治理真实库测试；必须显式设置隔离可写 LLMGW_TEST_DSN
	@test -n "$$LLMGW_TEST_DSN" || (echo '需设置 LLMGW_TEST_DSN'; exit 1)
	go test -tags integration ./internal/llmgw/... ./cmd/llm-gateway -count=1

load-runtime-resilience: ## 隔离环境运行时韧性完整压测；需 LLMGW_TEST_DSN 与 ORCHESTRATOR_TEST_DSN
	@test -n "$$LLMGW_TEST_DSN" || (echo '需设置 LLMGW_TEST_DSN'; exit 1)
	@test -n "$$ORCHESTRATOR_TEST_DSN" || (echo '需设置 ORCHESTRATOR_TEST_DSN'; exit 1)
	@mkdir -p "$(RUNTIME_LOAD_ABS)"
	RUNTIME_LOAD_LLMGW_REPORT="$(RUNTIME_LOAD_ABS)/llmgw.json" \
		go test -tags integration ./internal/llmgw -run '^TestRuntimeResilienceAcceptanceLoad$$' -count=1 -v
	RUNTIME_LOAD_GATEWAY_REPORT="$(RUNTIME_LOAD_ABS)/gateway.json" \
		go test ./internal/gateway -run '^TestRuntimeResilienceGatewayRateLimitLoad$$' -count=1 -v
	ORCHESTRATOR_TEST_DSN="$$ORCHESTRATOR_TEST_DSN" \
	RUNTIME_LOAD_ORCHESTRATOR_REPORT="$(RUNTIME_LOAD_ABS)/orchestrator.json" \
	PYTHONPATH="$(PYTHONPATH):$(CURDIR)/services/orchestrator/tests" \
		$(PY) -m unittest discover -s services/orchestrator/tests -p 'test_run_lifecycle_capacity_load.py' -v
	$(PY) scripts/build_runtime_resilience_load_report.py \
		--llmgw "$(RUNTIME_LOAD_ABS)/llmgw.json" \
		--gateway "$(RUNTIME_LOAD_ABS)/gateway.json" \
		--orchestrator "$(RUNTIME_LOAD_ABS)/orchestrator.json" \
		--output-json "$(RUNTIME_LOAD_ABS)/result.json" \
		--output-md "$(RUNTIME_LOAD_ABS)/report-zh.md"

test-race: ## 真实库并发/竞态三轮 shuffle 回归
	@test -n "$$ALGO_TEST_DSN" || (echo '需设置 ALGO_TEST_DSN'; exit 1)
	go test -race -tags integration ./internal/algo/... -count=3 -shuffle=on -timeout=180s

coverage: ## biz/service 默认覆盖率＋data 真实库覆盖率
	go test ./internal/algo/biz ./internal/algo/service -cover -count=1
	@test -n "$$ALGO_TEST_DSN" || (echo 'data 覆盖率需 ALGO_TEST_DSN'; exit 1)
	go test -tags integration ./internal/algo/data -cover -count=1

bench: ## 固定夹具＋真实库性能（不启用 race）
	@test -n "$$ALGO_TEST_DSN" || (echo '需设置 ALGO_TEST_DSN'; exit 1)
	go test -tags integration ./internal/algo/... -run '^$$' -bench . -benchmem -count=3

test-fuzz: ## 两个解析器各 fuzz 10 秒
	go test ./internal/algo/biz -run '^$$' -fuzz FuzzSubjectReq -fuzztime=10s
	go test ./internal/algo/data -run '^$$' -fuzz FuzzParseRange -fuzztime=10s

tcp-smoke: api-py ## 新建独立 algo 进程，Go/Python 四 RPC；需 PY 与只读 ALGO_TEST_DSN
	@test -n "$$ALGO_TEST_DSN" || (echo '需设置 ALGO_TEST_DSN'; exit 1)
	ALGO_PYTHON=$(PY) go test -tags integration ./cmd/algo -run TestIntegration_TCP -v -count=1 -timeout=240s

perf: ## TCP 单并发/8并发各100请求，输出 p50/p95/max/错误率/响应大小
	ALGO_LOAD=1 $(MAKE) tcp-smoke PY=$(PY)

check: sqlc-check ## SQL 生成一致性、全仓构建、vet 及构建标签边界
	go build ./...
	go vet ./...
	go vet -tags integration ./...
	go vet -tags wireinject ./cmd/algo
	go test -tags wireinject ./cmd/algo -count=1

## ---- Python ----
py-check: api-py ## 语法与模块导入检查
	$(PY) -m compileall -q $(PY_SVC) scripts
	$(PY) -c 'import app.main, app.server, graph.build, rag.etl, rag.embedder; from api.algo.v1 import algo_pb2_grpc'

py-test: api-py ## Python 离线逻辑与导入测试，不下载模型、不入库
	HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 $(PY) -m unittest discover -s $(PY_SVC)/tests -p 'test_*.py' -v
	HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 $(PY) -m unittest discover -s scripts/tests -p 'test_*.py' -v

charter-rule-eval: api-py ## 规则抽取 golden set 的离线 fixture 评测
	$(PY) scripts/run_charter_rule_extraction_eval.py --fixture --output /tmp/charter-rule-extraction-eval.json

report-explain-eval: api-py ## 报告解释 50 例离线契约评测；不代表真实模型质量
	$(PY) scripts/run_report_explain_eval.py \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/report-explain-contract-baseline.json)"

report-explain-v2-eval: api-py ## 报告解释 v0.2.3 已签核版本的契约评测；不代表真实模型质量
	$(PY) scripts/run_report_explain_eval.py \
		--dataset data/golden/report-explain-hunan-2025-v0.2.3 \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/report-explain-v023-contract-baseline.json)"

report-explain-v3-eval: api-py ## 报告解释 v0.2.4 已签核版本的 v3 契约评测；不代表真实模型质量
	$(PY) scripts/run_report_explain_eval.py \
		--dataset data/golden/report-explain-hunan-2025-v0.2.4 \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/report-explain-v024-contract-baseline.json)"

report-explain-v025-eval: api-py ## 报告解释 v0.2.5 政策问答草稿的契约评测；不代表真实模型质量
	$(PY) scripts/run_report_explain_eval.py \
		--dataset data/golden/report-explain-hunan-2025-v0.2.5-draft \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/report-explain-v025-contract-baseline.json)"

report-explain-v026-eval: api-py ## 报告解释 v0.2.6 政策问答草稿的契约评测；不代表真实模型质量
	$(PY) scripts/run_report_explain_eval.py \
		--dataset data/golden/report-explain-hunan-2025-v0.2.6-draft \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/report-explain-v026-contract-baseline.json)"

report-explain-v027-eval: api-py ## 报告解释 v0.2.7-draft 直接专业列表契约评测；不代表真实模型质量
	$(PY) scripts/run_report_explain_eval.py \
		--dataset data/golden/report-explain-hunan-2025-v0.2.7-draft \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/report-explain-v027-contract-baseline.json)"

report-explain-eval-real: api-py ## 评测已授权真实模型 outcomes；需 OUTCOMES
	@test -n "$(OUTCOMES)" || (echo '需设置 OUTCOMES'; exit 1)
	$(PY) scripts/run_report_explain_eval.py \
		$(if $(DATASET),--dataset "$(DATASET)",) \
		--outcomes "$(OUTCOMES)" \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/report-explain-real-baseline.json)" \
		$(if $(DSN),--dsn "$(DSN)",)

readonly-inquiry-datasets: ## 校验三阶段受控只读查询不可变数据集
	$(PY) scripts/build_readonly_inquiry_eval_datasets.py --check
	$(PY) scripts/build_readonly_inquiry_eval_datasets.py \
		--profile v0.1.1-draft --check
	$(PY) scripts/build_readonly_inquiry_eval_datasets.py \
		--profile v0.1.1 --check

readonly-inquiry-v020-datasets: ## 校验 v0.2.0 回答模式评测草稿
	$(PY) scripts/build_readonly_inquiry_v020_dataset.py --check

readonly-inquiry-v020-eval: api-py ## v0.2.0 回答模式离线契约基线
	$(PY) scripts/run_readonly_inquiry_eval.py \
		--dataset data/golden/readonly-inquiry-hunan-2025-v0.2.0-draft \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/readonly-inquiry-v020-contract.json)"

readonly-inquiry-v030-datasets: ## 校验 v0.3.0 模型增强覆盖评测草稿
	$(PY) scripts/build_readonly_inquiry_v030_dataset.py --check

readonly-inquiry-v030-eval: api-py ## v0.3.0 模型增强覆盖离线契约基线
	$(PY) scripts/run_readonly_inquiry_eval.py \
		--dataset data/golden/readonly-inquiry-hunan-2025-v0.3.0-draft \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/readonly-inquiry-v030-contract.json)"

readonly-inquiry-v031-datasets: ## 校验 v0.3.1 自然化措辞评测草稿
	$(PY) scripts/build_readonly_inquiry_v031_dataset.py --check

readonly-inquiry-v031-eval: api-py ## v0.3.1 自然化措辞离线契约基线
	$(PY) scripts/run_readonly_inquiry_eval.py \
		--dataset data/golden/readonly-inquiry-hunan-2025-v0.3.1-draft \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/readonly-inquiry-v031-contract.json)"

readonly-inquiry-v032-datasets: ## 校验 v0.3.2 契约修订评测草稿
	$(PY) scripts/build_readonly_inquiry_v032_dataset.py --check

readonly-inquiry-v032-eval: api-py ## v0.3.2 契约修订离线契约基线
	$(PY) scripts/run_readonly_inquiry_eval.py \
		--dataset data/golden/readonly-inquiry-hunan-2025-v0.3.2-draft \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/readonly-inquiry-v032-contract.json)"

readonly-inquiry-eval: api-py ## 受控只读查询 45 条候选集离线契约评测
	$(PY) scripts/run_readonly_inquiry_eval.py \
		--dataset data/golden/readonly-inquiry-hunan-2025-v0.1.0 \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/readonly-inquiry-contract-baseline.json)"

readonly-inquiry-phase1-eval: api-py ## 受控只读查询 Phase 1 10 条离线契约评测
	$(PY) scripts/run_readonly_inquiry_eval.py \
		--dataset data/golden/readonly-inquiry-policy-hunan-2025-v0.1.0-draft \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/readonly-inquiry-phase1-contract.json)"

readonly-inquiry-phase2-eval: api-py ## 受控只读查询 Phase 2 35 条离线契约评测
	$(PY) scripts/run_readonly_inquiry_eval.py \
		--dataset data/golden/readonly-inquiry-hunan-2025-v0.1.0-draft \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/readonly-inquiry-phase2-contract.json)"

readonly-inquiry-phase3-eval: api-py ## 受控只读查询 Phase 3 45 条离线契约评测
	$(PY) scripts/run_readonly_inquiry_eval.py \
		--dataset data/golden/readonly-inquiry-hunan-2025-v0.1.0 \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/readonly-inquiry-phase3-contract.json)"

readonly-inquiry-eval-real: api-py ## 评测只读查询真实 outcomes；需 OUTCOMES
	@test -n "$(OUTCOMES)" || (echo '需设置 OUTCOMES'; exit 1)
	$(PY) scripts/run_readonly_inquiry_eval.py \
		--dataset $(if $(DATASET),$(DATASET),data/golden/readonly-inquiry-hunan-2025-v0.1.0) \
		--outcomes "$(OUTCOMES)" \
		--cost-limit-micro-cny "$(if $(COST_LIMIT_MICRO_CNY),$(COST_LIMIT_MICRO_CNY),0)" \
		--cost-confirmed-by "$(COST_CONFIRMED_BY)" \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/readonly-inquiry-real-baseline.json)" \
		$(if $(REVIEW_OUTPUT),--review-output "$(REVIEW_OUTPUT)",) \
		$(if $(DSN),--dsn "$(DSN)",)

agent-trajectory-datasets: ## 校验 Agent 轨迹与工作流边界不可变数据集
	$(PY) scripts/build_agent_trajectory_eval_datasets.py --check

agent-trajectory-eval: api-py ## Agent 轨迹 39 条离线契约评测；不代表真实模型质量
	$(PY) scripts/run_readonly_inquiry_eval.py \
		--dataset data/golden/agent-trajectory-hunan-2025-v0.1.1 \
		--fixture \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/agent-trajectory-contract-baseline.json)" \
		$(if $(REVIEW_OUTPUT),--review-output "$(REVIEW_OUTPUT)",)

agent-fault-injected-eval: api-py ## Agent 轨迹 TEST-only 故障注入与恢复评测
	$(PY) scripts/run_readonly_inquiry_eval.py \
		--dataset data/golden/agent-fault-injected-hunan-2025-v0.1.0-draft \
		--fault-injected \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/agent-fault-injected-eval.json)"

history-probability-eval: ## 运行历史估计概率 golden set、单调性/边界门禁与 v1→v2 分布报告
	go run ./cmd/history-probability-eval \
		--dataset data/golden/history-probability-hunan-2025-v0.1.1 \
		--output "$(if $(OUTPUT),$(OUTPUT),/tmp/history-probability-v011-report.json)"

versioned-release-prepare: api-py ## 创建版本化概率/解释 STAGING release；需 DSN/BASE_RELEASE_ID/ACTOR/ALGORITHM_GOLDEN
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(BASE_RELEASE_ID)" || (echo '需设置 BASE_RELEASE_ID'; exit 1)
	@test -n "$(ACTOR)" || (echo '需设置 ACTOR'; exit 1)
	@test -n "$(ALGORITHM_GOLDEN)" || (echo '需设置 ALGORITHM_GOLDEN'; exit 1)
	$(PY) scripts/manage_versioned_release.py prepare \
		--dsn "$(DSN)" \
		--base-release-id "$(BASE_RELEASE_ID)" \
		--actor "$(ACTOR)" \
		--algorithm-golden "$(ALGORITHM_GOLDEN)" \
		$(if $(PARAMETER_VERSION),--parameter-version "$(PARAMETER_VERSION)",) \
		$(if $(REPORT_EXPLAIN_CONTRACT),--report-explain-contract "$(REPORT_EXPLAIN_CONTRACT)",) \
		$(if $(POLICY_SOURCE_RELEASE_ID),--policy-source-release-id "$(POLICY_SOURCE_RELEASE_ID)",) \
		$(if $(POLICY_AS_OF),--policy-as-of "$(POLICY_AS_OF)",) \
		$(if $(POLICY_TOP_K),--policy-top-k "$(POLICY_TOP_K)",) \
		$(if $(POLICY_POOL_K),--policy-pool-k "$(POLICY_POOL_K)",)

versioned-release-activate: api-py ## 校验五类证据后发布并切换 release；需 DSN/RELEASE_ID/ACTOR 及全部证据路径
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(RELEASE_ID)" || (echo '需设置 RELEASE_ID'; exit 1)
	@test -n "$(ACTOR)" || (echo '需设置 ACTOR'; exit 1)
	@test -n "$(ALGORITHM_GOLDEN)" || (echo '需设置 ALGORITHM_GOLDEN'; exit 1)
	@test -n "$(DISTRIBUTION_GATE)" || (echo '需设置 DISTRIBUTION_GATE'; exit 1)
	@test -n "$(REPORT_EXPLAIN_EVAL)" || (echo '需设置 REPORT_EXPLAIN_EVAL'; exit 1)
	@test -n "$(REAL_MODEL_BASELINE)" || (echo '需设置 REAL_MODEL_BASELINE'; exit 1)
	@test -n "$(HUMAN_SIGNOFF)" || (echo '需设置 HUMAN_SIGNOFF'; exit 1)
	$(PY) scripts/manage_versioned_release.py activate \
		--dsn "$(DSN)" \
		--release-id "$(RELEASE_ID)" \
		--actor "$(ACTOR)" \
		--algorithm-golden "$(ALGORITHM_GOLDEN)" \
		--distribution-gate "$(DISTRIBUTION_GATE)" \
		--report-explain-eval "$(REPORT_EXPLAIN_EVAL)" \
		--real-model-baseline "$(REAL_MODEL_BASELINE)" \
		--human-signoff "$(HUMAN_SIGNOFF)" \
		$(if $(DRY_RUN),--dry-run,)

versioned-release-activate-readonly: api-py ## 校验只读查询真实评测证据后发布并切换 release
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(RELEASE_ID)" || (echo '需设置 RELEASE_ID'; exit 1)
	@test -n "$(ACTOR)" || (echo '需设置 ACTOR'; exit 1)
	@test -n "$(ALGORITHM_GOLDEN)" || (echo '需设置 ALGORITHM_GOLDEN'; exit 1)
	@test -n "$(DISTRIBUTION_GATE)" || (echo '需设置 DISTRIBUTION_GATE'; exit 1)
	@test -n "$(READONLY_INQUIRY_EVAL)" || (echo '需设置 READONLY_INQUIRY_EVAL'; exit 1)
	@test -n "$(HUMAN_SIGNOFF)" || (echo '需设置 HUMAN_SIGNOFF'; exit 1)
	$(PY) scripts/manage_versioned_release.py activate-readonly-inquiry \
		--dsn "$(DSN)" \
		--release-id "$(RELEASE_ID)" \
		--actor "$(ACTOR)" \
		--algorithm-golden "$(ALGORITHM_GOLDEN)" \
		--distribution-gate "$(DISTRIBUTION_GATE)" \
		--readonly-inquiry-eval "$(READONLY_INQUIRY_EVAL)" \
		--human-signoff "$(HUMAN_SIGNOFF)" \
		$(if $(DRY_RUN),--dry-run,)

versioned-release-activate-agent-trajectory: api-py ## 校验 Agent 轨迹、故障恢复与基线 diff 后发布切换；可加 DRY_RUN=1
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(RELEASE_ID)" || (echo '需设置 RELEASE_ID'; exit 1)
	@test -n "$(ACTOR)" || (echo '需设置 ACTOR'; exit 1)
	@test -n "$(ALGORITHM_GOLDEN)" || (echo '需设置 ALGORITHM_GOLDEN'; exit 1)
	@test -n "$(DISTRIBUTION_GATE)" || (echo '需设置 DISTRIBUTION_GATE'; exit 1)
	@test -n "$(AGENT_TRAJECTORY_EVAL)" || (echo '需设置 AGENT_TRAJECTORY_EVAL'; exit 1)
	@test -n "$(AGENT_TRAJECTORY_SIGNOFF)" || (echo '需设置 AGENT_TRAJECTORY_SIGNOFF'; exit 1)
	@test -n "$(FAULT_INJECTED_EVAL)" || (echo '需设置 FAULT_INJECTED_EVAL'; exit 1)
	@test -n "$(BASELINE_EVAL)" || (echo '需设置 BASELINE_EVAL'; exit 1)
	@test -n "$(BASELINE_SIGNOFF)" || (echo '需设置 BASELINE_SIGNOFF'; exit 1)
	@test -n "$(BASELINE_DIFF)" || (echo '需设置 BASELINE_DIFF'; exit 1)
	@test -n "$(HUMAN_SIGNOFF)" || (echo '需设置 HUMAN_SIGNOFF'; exit 1)
	$(PY) scripts/manage_versioned_release.py activate-agent-trajectory-eval \
		--dsn "$(DSN)" \
		--release-id "$(RELEASE_ID)" \
		--actor "$(ACTOR)" \
		--algorithm-golden "$(ALGORITHM_GOLDEN)" \
		--distribution-gate "$(DISTRIBUTION_GATE)" \
		--agent-trajectory-eval "$(AGENT_TRAJECTORY_EVAL)" \
		--agent-trajectory-signoff "$(AGENT_TRAJECTORY_SIGNOFF)" \
		--fault-injected-eval "$(FAULT_INJECTED_EVAL)" \
		--baseline-eval "$(BASELINE_EVAL)" \
		--baseline-signoff "$(BASELINE_SIGNOFF)" \
		--baseline-diff "$(BASELINE_DIFF)" \
		--human-signoff "$(HUMAN_SIGNOFF)" \
		$(if $(DRY_RUN),--dry-run,)

versioned-release-rollback: api-py ## 追加回退记录到指定/上一个 release；需 DSN/ACTOR/REASON
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(ACTOR)" || (echo '需设置 ACTOR'; exit 1)
	@test -n "$(REASON)" || (echo '需设置 REASON'; exit 1)
	$(PY) scripts/manage_versioned_release.py rollback \
		--dsn "$(DSN)" \
		--actor "$(ACTOR)" \
		--reason "$(REASON)" \
		$(if $(TO_RELEASE_ID),--to-release-id "$(TO_RELEASE_ID)",) \
		$(if $(EVIDENCE),--evidence "$(EVIDENCE)",)

versioned-release-status: api-py ## 读取当前 active release；需 DSN
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	$(PY) scripts/manage_versioned_release.py status --dsn "$(DSN)"

readonly-inquiry-response-replay: api-py ## 离线回放 r1～r12 原始模型回答、专业目录与确定性变体
	$(PY) scripts/replay_readonly_inquiry_model_responses.py replay --include-synthetic

readonly-inquiry-response-export: api-py ## 从验收库导出 r1～r12 原始回答回放矩阵；需 DSN
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	$(PY) scripts/replay_readonly_inquiry_model_responses.py export --dsn "$(DSN)"

rule-set-mapping-eval: api-py ## 规则集省份映射 golden set 的离线评测
	$(PY) scripts/run_charter_rule_set_mapping_eval.py --output /tmp/charter-rule-set-mapping-eval.json

charter-rule-shadow: api-py ## 真实章程快照上的隔离旧版/新版影子对比
	$(PY) scripts/run_charter_rule_extraction_shadow.py --fixture --output /tmp/charter-rule-extraction-shadow.json

m5b-release-gate: ## 执行安全测试、不可变 EvalRun 与 M5b 聚合发布门禁；需 DSN / SECURITY_TEST_DSN / EVAL_RUN_ID
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(SECURITY_TEST_DSN)" || (echo '需设置 SECURITY_TEST_DSN'; exit 1)
	@test -n "$(EVAL_RUN_ID)" || (echo '需设置 EVAL_RUN_ID'; exit 1)
	$(PY) scripts/run_m5b_release_gate.py \
		--dsn "$(DSN)" \
		--security-test-dsn "$(SECURITY_TEST_DSN)" \
		--dataset-dir "$(if $(DATASET_DIR),$(DATASET_DIR),data/golden/evaluation-hunan-2025-v0.2.0-draft)" \
		--eval-run-id "$(EVAL_RUN_ID)"

m4a-acceptance-seed: ## 为 M4a 前端验收 seed policy release；需 DSN
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	$(PY) scripts/seed_m4a_frontend_acceptance.py --dsn "$(DSN)" $(if $(RESET_SCHEMA),--reset-schema,)

account-invites: ## 生成一次性账号邀请码；需 DSN，明文仅输出一次
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	$(PY) scripts/create_account_invites.py \
		--dsn "$(DSN)" \
		--count "$(if $(COUNT),$(COUNT),10)" \
		--expires-days "$(if $(EXPIRES_DAYS),$(EXPIRES_DAYS),30)"

acceptance-eligibility-seed: ## 为单所学校发布明确标注的合成 FULL 资格夹具；需 DSN/UNIVERSITY_ID
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(UNIVERSITY_ID)" || (echo '需设置 UNIVERSITY_ID'; exit 1)
	$(PY) scripts/seed_acceptance_eligibility.py --dsn "$(DSN)" --release-id "$(if $(RELEASE_ID),$(RELEASE_ID),rel_legacy_v1)" --university-id "$(UNIVERSITY_ID)"

rule-import: ## 导入 rule_extract 输出为待审核候选；需 DSN/RELEASE_ID/RULE_INPUT
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(RELEASE_ID)" || (echo '需设置 RELEASE_ID'; exit 1)
	@test -n "$(RULE_INPUT)" || (echo '需设置 RULE_INPUT'; exit 1)
	$(PY) scripts/import_rule_extraction_candidates.py \
		--dsn "$(DSN)" \
		--release-id "$(RELEASE_ID)" \
		--input "$(RULE_INPUT)" \
		--created-by "$(if $(ACTOR),$(ACTOR),rule-editor)"

rule-extract: ## 通过 llm-gateway 从目标 release 官方材料抽取资格规则候选
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(RELEASE_ID)" || (echo '需设置 RELEASE_ID'; exit 1)
	@test -n "$(CONFIG_RELEASE_ID)" || (echo '需设置 CONFIG_RELEASE_ID'; exit 1)
	$(PY) scripts/extract_rule_candidates.py \
		--dsn "$(DSN)" \
		--gateway "$(if $(LLM_GATEWAY_ADDR),$(LLM_GATEWAY_ADDR),127.0.0.1:9001)" \
		--config-release-id "$(CONFIG_RELEASE_ID)" \
		--target-release-id "$(RELEASE_ID)" \
		--created-by "$(if $(ACTOR),$(ACTOR),rule-editor)" \
		--limit "$(if $(LIMIT),$(LIMIT),0)"

rule-admin: ## 内部规则审核/发布/覆盖证明 CLI；参数经 ARGS 传入
	@test -n "$(ARGS)" || (echo '需设置 ARGS，例如 ARGS="review --dsn ..."'; exit 1)
	go run ./cmd/rule-admin $(ARGS)

admin-provision: ## 开通独立员工账号并输出一次性设置凭据；需 DSN/EMPLOYEE_USERNAME/ADMIN_ROLES
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(EMPLOYEE_USERNAME)" || (echo '需设置 EMPLOYEE_USERNAME'; exit 1)
	@test -n "$(ADMIN_ROLES)" || (echo '需设置 ADMIN_ROLES'; exit 1)
	ALGO_DATA_DSN="$(DSN)" go run ./cmd/rule-admin provision-employee \
		--username "$(EMPLOYEE_USERNAME)" \
		--display-name "$(if $(EMPLOYEE_DISPLAY_NAME),$(EMPLOYEE_DISPLAY_NAME),内部员工)" \
		--roles "$(ADMIN_ROLES)" \
		--actor "$(if $(ACTOR),$(ACTOR),ops-admin)"

admin-grant: ## 给员工授予角色；需 DSN/EMPLOYEE_ID/ADMIN_ROLE
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(EMPLOYEE_ID)" || (echo '需设置 EMPLOYEE_ID'; exit 1)
	@test -n "$(ADMIN_ROLE)" || (echo '需设置 ADMIN_ROLE'; exit 1)
	ALGO_DATA_DSN="$(DSN)" go run ./cmd/rule-admin grant-employee-role \
		--employee-id "$(EMPLOYEE_ID)" \
		--role "$(ADMIN_ROLE)" \
		--actor "$(if $(ACTOR),$(ACTOR),ops-admin)"

admin-revoke: ## 撤销员工角色；需 DSN/EMPLOYEE_ID/ADMIN_ROLE
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(EMPLOYEE_ID)" || (echo '需设置 EMPLOYEE_ID'; exit 1)
	@test -n "$(ADMIN_ROLE)" || (echo '需设置 ADMIN_ROLE'; exit 1)
	ALGO_DATA_DSN="$(DSN)" go run ./cmd/rule-admin revoke-employee-role \
		--employee-id "$(EMPLOYEE_ID)" \
		--role "$(ADMIN_ROLE)" \
		--actor "$(if $(ACTOR),$(ACTOR),ops-admin)"

admin-disable: ## 停用员工并撤销全部会话；需 DSN/EMPLOYEE_ID/REASON
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(EMPLOYEE_ID)" || (echo '需设置 EMPLOYEE_ID'; exit 1)
	@test -n "$(REASON)" || (echo '需设置 REASON'; exit 1)
	ALGO_DATA_DSN="$(DSN)" go run ./cmd/rule-admin disable-employee \
		--employee-id "$(EMPLOYEE_ID)" \
		--reason "$(REASON)" \
		--actor "$(if $(ACTOR),$(ACTOR),ops-admin)"

admin-enable: ## 重新启用员工并显式确认角色；需 DSN/EMPLOYEE_ID/ADMIN_ROLES
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(EMPLOYEE_ID)" || (echo '需设置 EMPLOYEE_ID'; exit 1)
	@test -n "$(ADMIN_ROLES)" || (echo '需设置 ADMIN_ROLES'; exit 1)
	ALGO_DATA_DSN="$(DSN)" go run ./cmd/rule-admin enable-employee \
		--employee-id "$(EMPLOYEE_ID)" \
		--roles "$(ADMIN_ROLES)" \
		--actor "$(if $(ACTOR),$(ACTOR),ops-admin)"

admin-reissue: ## 重签员工设置凭据并撤销会话；需 DSN/EMPLOYEE_ID/REASON
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@test -n "$(EMPLOYEE_ID)" || (echo '需设置 EMPLOYEE_ID'; exit 1)
	@test -n "$(REASON)" || (echo '需设置 REASON'; exit 1)
	ALGO_DATA_DSN="$(DSN)" go run ./cmd/rule-admin reissue-employee-setup \
		--employee-id "$(EMPLOYEE_ID)" \
		--reason "$(REASON)" \
		--actor "$(if $(ACTOR),$(ACTOR),ops-admin)"

admission-group-lineage: ## 构建 release 绑定的跨年院校专业组身份映射；默认物理类+历史类，需 DSN
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	@$(foreach category,$(if $(CATEGORY),$(CATEGORY),物理类 历史类), \
		$(PY) scripts/build_group_lineage.py \
			--dsn "$(DSN)" \
			--release-id "$(if $(RELEASE_ID),$(RELEASE_ID),rel_legacy_v1)" \
			--target-year "$(if $(TARGET_YEAR),$(TARGET_YEAR),2025)" \
			--category "$(category)" \
			$(if $(REPLACE),--replace,);)

llm-release-seed: ## 为验收 release 注册 DeepSeek route、Prompt、Schema 与价格；需 DSN
	@test -n "$(DSN)" || (echo '需设置 DSN'; exit 1)
	$(PY) scripts/seed_llm_release.py \
		--dsn "$(DSN)" \
		--release-id "$(if $(RELEASE_ID),$(RELEASE_ID),rel_legacy_v1)"

m4a-real-policy-import: ## 将主库真实 2025 章程复制到隔离测试库并发布 release
	@test -n "$(SOURCE_DSN)" || (echo '需设置 SOURCE_DSN'; exit 1)
	@test -n "$(TARGET_DSN)" || (echo '需设置 TARGET_DSN'; exit 1)
	$(PY) scripts/load_real_policy_release.py \
		--source-dsn "$(SOURCE_DSN)" \
		--target-dsn "$(TARGET_DSN)"

real-policy-snapshot-import: ## 非破坏性装载真实 2025 章程政策快照 STAGING release
	@test -n "$(SOURCE_DSN)" || (echo '需设置 SOURCE_DSN'; exit 1)
	@test -n "$(TARGET_DSN)" || (echo '需设置 TARGET_DSN'; exit 1)
	$(PY) scripts/load_real_policy_snapshot.py \
		--source-dsn "$(SOURCE_DSN)" \
		--target-dsn "$(TARGET_DSN)" \
		--policy-as-of "$(if $(POLICY_AS_OF),$(POLICY_AS_OF),2025-11-19)"

## ---- 运行 ----
run-gateway: ## 本地直跑 svc-gateway
	go run ./cmd/gateway
run-llm-gateway: ## 本地直跑 svc-llm-gateway
	go run ./cmd/llm-gateway
run-algo: ## 本地直跑 svc-algo
	go run ./cmd/algo
run-orchestrator: ## 本地直跑 svc-orchestrator
	$(PY) -m app.main

## ---- compose ----
compose-check: ## 仅校验 Compose 配置，不构建、不启动
	ADMIN_TOTP_ENCRYPTION_KEY="$${ADMIN_TOTP_ENCRYPTION_KEY:-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=}" $(COMPOSE) config --quiet
	ADMIN_TOTP_ENCRYPTION_KEY="$${ADMIN_TOTP_ENCRYPTION_KEY:-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=}" $(OBS_COMPOSE) config --quiet

docker-build: compose-check ## 仅构建业务镜像；可选 IMAGE_MIRROR=m.daocloud.io/，不启动服务
	GO_IMAGE="$(GO_IMAGE)" GO_RUNTIME_IMAGE="$(GO_RUNTIME_IMAGE)" PYTHON_IMAGE="$(PYTHON_IMAGE)" \
	BUILD_GOPROXY="$(BUILD_GOPROXY)" TORCH_INDEX_URL="$(TORCH_INDEX_URL)" \
	$(COMPOSE) --progress plain build $(DOCKER_SERVICES)

up: ## 起全栈
	$(COMPOSE) up -d --build
down: ## 停全栈
	$(COMPOSE) down
logs: ## 跟踪日志
	$(COMPOSE) logs -f

.PHONY: obs-check obs-up obs-down obs-logs obs-smoke obs-stop-collector obs-start-collector
obs-check: ## 校验观测 overlay、Collector、Prometheus 与 Grafana 配置
	ADMIN_TOTP_ENCRYPTION_KEY="$${ADMIN_TOTP_ENCRYPTION_KEY:-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=}" $(OBS_COMPOSE) config --quiet
	$(PY) -c 'import json, pathlib; json.loads(pathlib.Path("deploy/observability/grafana/dashboards/ai-reliability.json").read_text())'

obs-up: ## 启动业务全栈与 Collector/Jaeger/Prometheus/Grafana
	ADMIN_TOTP_ENCRYPTION_KEY="$${ADMIN_TOTP_ENCRYPTION_KEY:-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=}" $(OBS_COMPOSE) up -d --build

obs-down: ## 停止观测 overlay 启动的全栈
	ADMIN_TOTP_ENCRYPTION_KEY="$${ADMIN_TOTP_ENCRYPTION_KEY:-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=}" $(OBS_COMPOSE) down --remove-orphans

obs-logs: ## 跟踪观测组件日志
	ADMIN_TOTP_ENCRYPTION_KEY="$${ADMIN_TOTP_ENCRYPTION_KEY:-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=}" $(OBS_COMPOSE) logs -f otel-collector jaeger prometheus grafana

obs-smoke: ## 发送一次无业务数据的 OTel Trace/Metric 探针
	$(PY) scripts/runtime_observability_smoke.py $(SMOKE_ARGS)

obs-stop-collector: ## 观测故障演练：仅停止 Collector
	ADMIN_TOTP_ENCRYPTION_KEY="$${ADMIN_TOTP_ENCRYPTION_KEY:-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=}" $(OBS_COMPOSE) stop otel-collector

obs-start-collector: ## 观测故障演练：恢复 Collector
	ADMIN_TOTP_ENCRYPTION_KEY="$${ADMIN_TOTP_ENCRYPTION_KEY:-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=}" $(OBS_COMPOSE) start otel-collector
