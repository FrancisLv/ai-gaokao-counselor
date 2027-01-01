package obs

import (
	"context"
	"math"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/metric"
)

const (
	metricOther = "other"

	MetricRunSubmitted                   = "run_submitted_total"
	MetricRunTerminal                    = "run_terminal_total"
	MetricRunQueueWait                   = "run_queue_wait_seconds"
	MetricRunActiveExecution             = "run_active_execution_seconds"
	MetricAgentNodeDuration              = "agent_node_duration_seconds"
	MetricAgentToolCalls                 = "agent_tool_calls_total"
	MetricAgentModelCalls                = "agent_model_calls_total"
	MetricAgentRecovery                  = "agent_recovery_total"
	MetricAgentRecoverySeriesStart       = "agent_recovery_series_start_time_seconds"
	MetricAgentDegraded                  = "agent_degraded_total"
	MetricLLMProviderAttempts            = "llm_provider_attempts_total"
	MetricLLMProviderCostMicroCNY        = "llm_provider_cost_micro_cny_total"
	MetricLLMProviderTokens              = "llm_provider_tokens_total"
	MetricLLMBudgetRejections            = "llm_budget_rejections_total"
	MetricLLMBudgetRejectionsSeriesStart = "llm_budget_rejections_series_start_time_seconds"
	MetricLLMReconciliationPending       = "llm_reconciliation_pending"
	MetricEligibilityGateResults         = "eligibility_gate_results_total"
	MetricGatewayRateLimitRejections     = "gateway_rate_limit_rejections_total"
	MetricLLMRuntimeGateRejections       = "llm_runtime_gate_rejections_total"
	MetricLLMProviderInFlight            = "llm_provider_inflight_requests"
	MetricLLMProviderCircuitState        = "llm_provider_circuit_state"
)

var (
	runtimeMetrics   atomic.Pointer[RuntimeMetrics]
	histogramBuckets = []float64{
		0.1, 0.2, 0.25, 0.3, 0.4, 0.5, 0.75, 1, 1.5, 2, 2.5, 3,
		4, 5, 6, 7, 8, 10, 12, 15, 20, 25, 30, 60, 120, 300, 600,
	}
	reconciliationReasons = []string{
		"RECONCILIATION_REQUIRED",
		"PROVIDER_TIMEOUT",
		"STREAM_INTERRUPTED",
		metricOther,
	}
)

// RuntimeMetrics owns the stable metric instruments used by all services.
// Label values are normalized inside its recording methods so callers cannot
// accidentally add unbounded identity or free-text labels.
type RuntimeMetrics struct {
	runSubmitted                   metric.Int64Counter
	runTerminal                    metric.Int64Counter
	runQueueWait                   metric.Float64Histogram
	runActiveExecution             metric.Float64Histogram
	agentNodeDuration              metric.Float64Histogram
	agentToolCalls                 metric.Int64Counter
	agentModelCalls                metric.Int64Counter
	agentRecovery                  metric.Int64Counter
	agentRecoverySeriesStart       metric.Float64Gauge
	agentDegraded                  metric.Int64Counter
	llmProviderAttempts            metric.Int64Counter
	llmProviderCostMicroCNY        metric.Int64Counter
	llmProviderTokens              metric.Int64Counter
	llmBudgetRejections            metric.Int64Counter
	llmBudgetRejectionsSeriesStart metric.Float64Gauge
	llmReconciliationPending       metric.Int64Gauge
	eligibilityGateResults         metric.Int64Counter
	gatewayRateLimitRejections     metric.Int64Counter
	llmRuntimeGateRejections       metric.Int64Counter
	llmProviderInFlight            metric.Int64Gauge
	llmProviderCircuitState        metric.Int64Gauge

	reconciliationMu      sync.Mutex
	reconciliationCounts  map[string]int64
	inFlightMu            sync.Mutex
	inFlightCounts        map[string]int64
	seriesStartMu         sync.Mutex
	agentRecoveryStarts   map[string]float64
	budgetRejectionStarts map[string]float64
}

// NewRuntimeMetrics creates instruments on an already configured meter.
func NewRuntimeMetrics(meter metric.Meter) *RuntimeMetrics {
	histogramOptions := []metric.Float64HistogramOption{
		metric.WithUnit("s"),
		metric.WithExplicitBucketBoundaries(
			histogramBuckets...,
		),
	}
	runtime := &RuntimeMetrics{
		runSubmitted: int64Counter(
			meter,
			MetricRunSubmitted,
			metric.WithDescription("accepted runs"),
		),
		runTerminal: int64Counter(
			meter,
			MetricRunTerminal,
			metric.WithDescription("terminal run transitions"),
		),
		runQueueWait: float64Histogram(
			meter,
			MetricRunQueueWait,
			histogramOptions...,
		),
		runActiveExecution: float64Histogram(
			meter,
			MetricRunActiveExecution,
			histogramOptions...,
		),
		agentNodeDuration: float64Histogram(
			meter,
			MetricAgentNodeDuration,
			histogramOptions...,
		),
		agentToolCalls: int64Counter(
			meter,
			MetricAgentToolCalls,
			metric.WithDescription("durable agent tool terminal results"),
		),
		agentModelCalls: int64Counter(
			meter,
			MetricAgentModelCalls,
			metric.WithDescription("logical agent model calls"),
		),
		agentRecovery: int64Counter(
			meter,
			MetricAgentRecovery,
			metric.WithDescription("real worker recoveries"),
		),
		agentRecoverySeriesStart: float64Gauge(
			meter,
			MetricAgentRecoverySeriesStart,
			metric.WithUnit("s"),
			metric.WithDescription(
				"first recovery observation time for a series",
			),
		),
		agentDegraded: int64Counter(
			meter,
			MetricAgentDegraded,
			metric.WithDescription("degraded agent outcomes"),
		),
		llmProviderAttempts: int64Counter(
			meter,
			MetricLLMProviderAttempts,
			metric.WithDescription("provider attempts"),
		),
		llmProviderCostMicroCNY: int64Counter(
			meter,
			MetricLLMProviderCostMicroCNY,
			metric.WithDescription(
				"settled provider cost in micro CNY",
			),
			metric.WithUnit("1"),
		),
		llmProviderTokens: int64Counter(
			meter,
			MetricLLMProviderTokens,
			metric.WithDescription("settled provider tokens"),
		),
		llmBudgetRejections: int64Counter(
			meter,
			MetricLLMBudgetRejections,
			metric.WithDescription("budget gate rejections"),
		),
		llmBudgetRejectionsSeriesStart: float64Gauge(
			meter,
			MetricLLMBudgetRejectionsSeriesStart,
			metric.WithUnit("s"),
			metric.WithDescription(
				"first budget rejection observation time for a series",
			),
		),
		llmReconciliationPending: int64Gauge(
			meter,
			MetricLLMReconciliationPending,
			metric.WithDescription(
				"provider attempts pending reconciliation",
			),
		),
		eligibilityGateResults: int64Counter(
			meter,
			MetricEligibilityGateResults,
			metric.WithDescription("eligibility gate results"),
		),
		gatewayRateLimitRejections: int64Counter(
			meter,
			MetricGatewayRateLimitRejections,
			metric.WithDescription("gateway rate and capacity rejections"),
		),
		llmRuntimeGateRejections: int64Counter(
			meter,
			MetricLLMRuntimeGateRejections,
			metric.WithDescription("model runtime gate rejections"),
		),
		llmProviderInFlight: int64Gauge(
			meter,
			MetricLLMProviderInFlight,
			metric.WithDescription("provider requests currently in flight"),
		),
		llmProviderCircuitState: int64Gauge(
			meter,
			MetricLLMProviderCircuitState,
			metric.WithDescription(
				"provider circuit state: 0 closed, 1 half-open, 2 open",
			),
		),
		reconciliationCounts:  map[string]int64{},
		inFlightCounts:        map[string]int64{},
		agentRecoveryStarts:   map[string]float64{},
		budgetRejectionStarts: map[string]float64{},
	}
	return runtime
}

// DefaultMetrics returns the process-wide runtime metrics installed by Init.
func DefaultMetrics() *RuntimeMetrics {
	return runtimeMetrics.Load()
}

func installMetrics(meter metric.Meter) {
	runtimeMetrics.Store(NewRuntimeMetrics(meter))
}

func (m *RuntimeMetrics) RunSubmitted(
	ctx context.Context,
	taskKind string,
) {
	if m == nil || m.runSubmitted == nil {
		return
	}
	m.runSubmitted.Add(
		ctx,
		1,
		metric.WithAttributes(
			attribute.String(
				"task_kind",
				normalizeTaskKind(taskKind),
			),
		),
	)
}

func (m *RuntimeMetrics) RunTerminal(
	ctx context.Context,
	taskKind string,
	state string,
	terminalReason string,
) {
	if m == nil || m.runTerminal == nil {
		return
	}
	m.runTerminal.Add(
		ctx,
		1,
		metric.WithAttributes(
			attribute.String(
				"task_kind",
				normalizeTaskKind(taskKind),
			),
			attribute.String("state", normalizeRunState(state)),
			attribute.String(
				"terminal_reason",
				normalizeReason(terminalReason),
			),
		),
	)
}

func (m *RuntimeMetrics) RunQueueWait(
	ctx context.Context,
	taskKind string,
	seconds float64,
) {
	if m == nil || m.runQueueWait == nil {
		return
	}
	m.runQueueWait.Record(
		ctx,
		nonNegative(seconds),
		metric.WithAttributes(
			attribute.String(
				"task_kind",
				normalizeTaskKind(taskKind),
			),
		),
	)
}

func (m *RuntimeMetrics) RunActiveExecution(
	ctx context.Context,
	taskKind string,
	state string,
	seconds float64,
) {
	if m == nil || m.runActiveExecution == nil {
		return
	}
	m.runActiveExecution.Record(
		ctx,
		nonNegative(seconds),
		metric.WithAttributes(
			attribute.String(
				"task_kind",
				normalizeTaskKind(taskKind),
			),
			attribute.String("state", normalizeRunState(state)),
		),
	)
}

func (m *RuntimeMetrics) AgentNodeDuration(
	ctx context.Context,
	graphName string,
	nodeName string,
	status string,
	seconds float64,
) {
	if m == nil || m.agentNodeDuration == nil {
		return
	}
	m.agentNodeDuration.Record(
		ctx,
		nonNegative(seconds),
		metric.WithAttributes(
			attribute.String(
				"graph_name",
				normalizeGraphName(graphName),
			),
			attribute.String("node_name", normalizeNodeName(nodeName)),
			attribute.String("status", normalizeOperationStatus(status)),
		),
	)
}

func (m *RuntimeMetrics) AgentToolCall(
	ctx context.Context,
	toolName string,
	effectClass string,
	status string,
) {
	if m == nil || m.agentToolCalls == nil {
		return
	}
	m.agentToolCalls.Add(
		ctx,
		1,
		metric.WithAttributes(
			attribute.String("tool_name", normalizeToolName(toolName)),
			attribute.String(
				"effect_class",
				normalizeEffectClass(effectClass),
			),
			attribute.String("status", normalizeToolStatus(status)),
		),
	)
}

func (m *RuntimeMetrics) AgentModelCall(
	ctx context.Context,
	role string,
	modelID string,
	status string,
) {
	if m == nil || m.agentModelCalls == nil {
		return
	}
	m.agentModelCalls.Add(
		ctx,
		1,
		metric.WithAttributes(
			attribute.String("model_role", normalizeModelRole(role)),
			attribute.String("model_id", normalizeModelID(modelID)),
			attribute.String(
				"status",
				normalizeModelCallStatus(status),
			),
		),
	)
}

func (m *RuntimeMetrics) AgentRecovery(
	ctx context.Context,
	graphName string,
	reason string,
) {
	if m == nil || m.agentRecovery == nil {
		return
	}
	normalizedGraph := normalizeGraphName(graphName)
	normalizedReason := normalizeReason(reason)
	attributes := attribute.NewSet(
		attribute.String(
			"graph_name",
			normalizedGraph,
		),
		attribute.String("reason", normalizedReason),
	)
	recordSeriesStart(
		ctx,
		&m.seriesStartMu,
		m.agentRecoveryStarts,
		normalizedGraph+"\x00"+normalizedReason,
		m.agentRecoverySeriesStart,
		attributes,
	)
	m.agentRecovery.Add(
		ctx,
		1,
		metric.WithAttributeSet(attributes),
	)
}

func (m *RuntimeMetrics) AgentDegraded(
	ctx context.Context,
	taskKind string,
	reason string,
) {
	if m == nil || m.agentDegraded == nil {
		return
	}
	m.agentDegraded.Add(
		ctx,
		1,
		metric.WithAttributes(
			attribute.String(
				"task_kind",
				normalizeTaskKind(taskKind),
			),
			attribute.String(
				"reason",
				normalizeReason(reason),
			),
		),
	)
}

func (m *RuntimeMetrics) LLMProviderAttempt(
	ctx context.Context,
	role string,
	modelID string,
	provider string,
	status string,
) {
	if m == nil || m.llmProviderAttempts == nil {
		return
	}
	m.llmProviderAttempts.Add(
		ctx,
		1,
		metric.WithAttributes(
			attribute.String("model_role", normalizeModelRole(role)),
			attribute.String("model_id", normalizeModelID(modelID)),
			attribute.String("provider", normalizeProvider(provider)),
			attribute.String(
				"status",
				normalizeProviderStatus(status),
			),
		),
	)
}

func (m *RuntimeMetrics) LLMProviderCost(
	ctx context.Context,
	role string,
	modelID string,
	provider string,
	costMicroCNY int64,
) {
	if m == nil || m.llmProviderCostMicroCNY == nil ||
		costMicroCNY <= 0 {
		return
	}
	m.llmProviderCostMicroCNY.Add(
		ctx,
		costMicroCNY,
		metric.WithAttributes(
			attribute.String("model_role", normalizeModelRole(role)),
			attribute.String("model_id", normalizeModelID(modelID)),
			attribute.String("provider", normalizeProvider(provider)),
		),
	)
}

func (m *RuntimeMetrics) LLMProviderTokenUsage(
	ctx context.Context,
	role string,
	modelID string,
	provider string,
	inputTokens int64,
	outputTokens int64,
) {
	if m == nil || m.llmProviderTokens == nil {
		return
	}
	base := []attribute.KeyValue{
		attribute.String("model_role", normalizeModelRole(role)),
		attribute.String("model_id", normalizeModelID(modelID)),
		attribute.String("provider", normalizeProvider(provider)),
	}
	if inputTokens > 0 {
		attributes := append(
			append([]attribute.KeyValue(nil), base...),
			attribute.String("direction", "input"),
		)
		m.llmProviderTokens.Add(
			ctx,
			inputTokens,
			metric.WithAttributes(attributes...),
		)
	}
	if outputTokens > 0 {
		attributes := append(
			append([]attribute.KeyValue(nil), base...),
			attribute.String("direction", "output"),
		)
		m.llmProviderTokens.Add(
			ctx,
			outputTokens,
			metric.WithAttributes(attributes...),
		)
	}
}

func (m *RuntimeMetrics) LLMBudgetRejection(
	ctx context.Context,
	reason string,
) {
	if m == nil || m.llmBudgetRejections == nil {
		return
	}
	normalizedReason := normalizeBudgetReason(reason)
	attributes := attribute.NewSet(
		attribute.String(
			"reason",
			normalizedReason,
		),
	)
	recordSeriesStart(
		ctx,
		&m.seriesStartMu,
		m.budgetRejectionStarts,
		normalizedReason,
		m.llmBudgetRejectionsSeriesStart,
		attributes,
	)
	m.llmBudgetRejections.Add(
		ctx,
		1,
		metric.WithAttributeSet(attributes),
	)
}

func (m *RuntimeMetrics) GatewayRateLimitRejection(
	ctx context.Context,
	endpointClass string,
	reason string,
) {
	if m == nil || m.gatewayRateLimitRejections == nil {
		return
	}
	m.gatewayRateLimitRejections.Add(
		ctx,
		1,
		metric.WithAttributes(
			attribute.String(
				"endpoint_class",
				normalizeEndpointClass(endpointClass),
			),
			attribute.String("reason", normalizeReason(reason)),
		),
	)
}

func (m *RuntimeMetrics) LLMRuntimeGateRejection(
	ctx context.Context,
	gate string,
	reason string,
) {
	if m == nil || m.llmRuntimeGateRejections == nil {
		return
	}
	m.llmRuntimeGateRejections.Add(
		ctx,
		1,
		metric.WithAttributes(
			attribute.String("gate", normalizeReason(gate)),
			attribute.String("reason", normalizeReason(reason)),
		),
	)
}

func (m *RuntimeMetrics) LLMProviderInFlight(
	ctx context.Context,
	role string,
	provider string,
	modelID string,
	delta int64,
) {
	if m == nil || m.llmProviderInFlight == nil || delta == 0 {
		return
	}
	normalizedRole := normalizeModelRole(role)
	normalizedProvider := normalizeProvider(provider)
	normalizedModel := normalizeModelID(modelID)
	key := normalizedRole + "\x00" + normalizedProvider + "\x00" + normalizedModel
	m.inFlightMu.Lock()
	current := m.inFlightCounts[key] + delta
	if current < 0 {
		current = 0
	}
	m.inFlightCounts[key] = current
	m.inFlightMu.Unlock()
	m.llmProviderInFlight.Record(
		ctx,
		current,
		metric.WithAttributes(
			attribute.String("model_role", normalizedRole),
			attribute.String("provider", normalizedProvider),
			attribute.String("model_id", normalizedModel),
		),
	)
}

func (m *RuntimeMetrics) LLMProviderCircuitState(
	ctx context.Context,
	provider string,
	modelID string,
	state int64,
) {
	if m == nil || m.llmProviderCircuitState == nil {
		return
	}
	m.llmProviderCircuitState.Record(
		ctx,
		state,
		metric.WithAttributes(
			attribute.String("provider", normalizeProvider(provider)),
			attribute.String("model_id", normalizeModelID(modelID)),
		),
	)
}

func (m *RuntimeMetrics) AdjustLLMReconciliationPending(
	ctx context.Context,
	reason string,
	delta int64,
) {
	if m == nil || m.llmReconciliationPending == nil ||
		delta == 0 {
		return
	}
	normalized := normalizeReconciliationReason(reason)
	m.reconciliationMu.Lock()
	current := m.reconciliationCounts[normalized] + delta
	if current < 0 {
		current = 0
	}
	m.reconciliationCounts[normalized] = current
	m.reconciliationMu.Unlock()
	m.llmReconciliationPending.Record(
		ctx,
		current,
		metric.WithAttributes(
			attribute.String("reason", normalized),
		),
	)
}

// ReplaceLLMReconciliationPending reconciles in-process deltas with the
// authoritative database snapshot for every supported reason label.
func (m *RuntimeMetrics) ReplaceLLMReconciliationPending(
	ctx context.Context,
	counts map[string]int64,
) {
	if m == nil || m.llmReconciliationPending == nil {
		return
	}
	normalizedCounts := make(map[string]int64, len(counts))
	for reason, count := range counts {
		if count <= 0 {
			continue
		}
		normalized := normalizeReconciliationReason(reason)
		normalizedCounts[normalized] += count
	}
	m.reconciliationMu.Lock()
	m.reconciliationCounts = normalizedCounts
	m.reconciliationMu.Unlock()
	for _, reason := range reconciliationReasons {
		m.llmReconciliationPending.Record(
			ctx,
			normalizedCounts[reason],
			metric.WithAttributes(
				attribute.String("reason", reason),
			),
		)
	}
}

func (m *RuntimeMetrics) EligibilityGateResult(
	ctx context.Context,
	taskKind string,
	status string,
) {
	if m == nil || m.eligibilityGateResults == nil {
		return
	}
	m.eligibilityGateResults.Add(
		ctx,
		1,
		metric.WithAttributes(
			attribute.String(
				"task_kind",
				normalizeTaskKind(taskKind),
			),
			attribute.String(
				"status",
				normalizeEligibilityStatus(status),
			),
		),
	)
}

func int64Counter(
	meter metric.Meter,
	name string,
	options ...metric.Int64CounterOption,
) metric.Int64Counter {
	instrument, err := meter.Int64Counter(name, options...)
	if err != nil {
		otel.Handle(err)
		return nil
	}
	return instrument
}

func recordSeriesStart(
	ctx context.Context,
	mu *sync.Mutex,
	store map[string]float64,
	key string,
	gauge metric.Float64Gauge,
	attributes attribute.Set,
) {
	if gauge == nil || store == nil {
		return
	}
	mu.Lock()
	startedAt, exists := store[key]
	if !exists {
		startedAt = float64(time.Now().UnixNano()) / 1e9
		store[key] = startedAt
	}
	mu.Unlock()
	gauge.Record(
		ctx,
		startedAt,
		metric.WithAttributeSet(attributes),
	)
}

func float64Histogram(
	meter metric.Meter,
	name string,
	options ...metric.Float64HistogramOption,
) metric.Float64Histogram {
	instrument, err := meter.Float64Histogram(name, options...)
	if err != nil {
		otel.Handle(err)
		return nil
	}
	return instrument
}

func float64Gauge(
	meter metric.Meter,
	name string,
	options ...metric.Float64GaugeOption,
) metric.Float64Gauge {
	instrument, err := meter.Float64Gauge(name, options...)
	if err != nil {
		otel.Handle(err)
		return nil
	}
	return instrument
}

func int64Gauge(
	meter metric.Meter,
	name string,
	options ...metric.Int64GaugeOption,
) metric.Int64Gauge {
	instrument, err := meter.Int64Gauge(name, options...)
	if err != nil {
		otel.Handle(err)
		return nil
	}
	return instrument
}

func normalizeTaskKind(value string) string {
	return normalizeKnown(strings.ToUpper(strings.TrimSpace(value)), map[string]struct{}{
		"GENERATE_PLAN":  {},
		"REVISE_PLAN":    {},
		"EXPLAIN_RESULT": {},
		"POLICY_QA":      {},
	})
}

func normalizeRunState(value string) string {
	return normalizeKnown(strings.ToUpper(strings.TrimSpace(value)), map[string]struct{}{
		"SUCCEEDED": {},
		"FAILED":    {},
		"CANCELLED": {},
		"EXPIRED":   {},
		"STALE":     {},
		"BLOCKED":   {},
	})
}

func normalizeGraphName(value string) string {
	return normalizeKnown(strings.TrimSpace(value), map[string]struct{}{
		"report_explanation_agent": {},
		"policy_answer_agent":      {},
		"run_lifecycle":            {},
	})
}

func normalizeNodeName(value string) string {
	return normalizeKnown(strings.ToLower(strings.TrimSpace(value)), map[string]struct{}{
		"prepare":        {},
		"plan":           {},
		"execute_tools":  {},
		"compose_answer": {},
		"finalize":       {},
	})
}

func normalizeOperationStatus(value string) string {
	return normalizeKnown(strings.ToUpper(strings.TrimSpace(value)), map[string]struct{}{
		"SUCCEEDED": {},
		"FAILED":    {},
		"REJECTED":  {},
		"UNKNOWN":   {},
	})
}

func normalizeToolName(value string) string {
	return normalizeKnown(strings.TrimSpace(value), map[string]struct{}{
		"get_report_overview":              {},
		"get_candidate_explanation_bundle": {},
		"search_bound_policy":              {},
		"get_evidence_detail":              {},
	})
}

func normalizeEffectClass(value string) string {
	return normalizeKnown(strings.ToUpper(strings.TrimSpace(value)), map[string]struct{}{
		"READ_ONLY":            {},
		"IDEMPOTENT_WRITE":     {},
		"NON_IDEMPOTENT_WRITE": {},
	})
}

func normalizeToolStatus(value string) string {
	return normalizeKnown(strings.ToUpper(strings.TrimSpace(value)), map[string]struct{}{
		"SUCCEEDED":   {},
		"FAILED":      {},
		"REJECTED":    {},
		"IN_PROGRESS": {},
	})
}

func normalizeModelRole(value string) string {
	return normalizeKnown(strings.ToLower(strings.TrimSpace(value)), map[string]struct{}{
		"profile":              {},
		"report":               {},
		"report_explain":       {},
		"verify":               {},
		"policy_qa":            {},
		"rule_extract":         {},
		"rule_prefilter":       {},
		"rule_audit":           {},
		"rule_binding_suggest": {},
	})
}

func normalizeModelID(value string) string {
	return normalizeKnown(strings.TrimSpace(value), map[string]struct{}{
		"deepseek-v4-pro": {},
		"deepseek-flash":  {},
	})
}

func normalizeProvider(value string) string {
	return normalizeKnown(strings.ToLower(strings.TrimSpace(value)), map[string]struct{}{
		"deepseek": {},
		"fixture":  {},
	})
}

func normalizeModelCallStatus(value string) string {
	return normalizeKnown(strings.ToUpper(strings.TrimSpace(value)), map[string]struct{}{
		"SUCCEEDED": {},
		"FAILED":    {},
		"CACHE_HIT": {},
		"REPLAYED":  {},
	})
}

func normalizeProviderStatus(value string) string {
	return normalizeKnown(strings.ToUpper(strings.TrimSpace(value)), map[string]struct{}{
		"SUCCEEDED":              {},
		"RETRYABLE_FAILURE":      {},
		"FAILED":                 {},
		"NO_CHARGE":              {},
		"PENDING_RECONCILIATION": {},
		"REJECTED":               {},
		"BUDGET_OVERRUN":         {},
	})
}

func normalizeBudgetReason(value string) string {
	return normalizeKnown(strings.ToUpper(strings.TrimSpace(value)), map[string]struct{}{
		"BUDGET_EXCEEDED":  {},
		"BUDGET_OVERRUN":   {},
		"BUDGET_EXHAUSTED": {},
	})
}

func normalizeReconciliationReason(value string) string {
	return normalizeKnown(strings.ToUpper(strings.TrimSpace(value)), map[string]struct{}{
		"RECONCILIATION_REQUIRED": {},
		"PROVIDER_TIMEOUT":        {},
		"STREAM_INTERRUPTED":      {},
	})
}

func normalizeEligibilityStatus(value string) string {
	return normalizeKnown(strings.ToUpper(strings.TrimSpace(value)), map[string]struct{}{
		"COMPLETE": {},
		"PARTIAL":  {},
		"BLOCKED":  {},
		"ERROR":    {},
		"UNKNOWN":  {},
	})
}

func normalizeReason(value string) string {
	return normalizeToken(value, 64)
}

func normalizeEndpointClass(value string) string {
	normalized := strings.ToUpper(strings.TrimSpace(value))
	switch normalized {
	case "AUTH", "GENERATION", "STREAM", "READ", "WRITE",
		"ADMIN_UPLOAD", "ADMIN_CONTROL":
		return normalized
	default:
		return metricOther
	}
}

func normalizeToken(value string, maximum int) string {
	normalized := strings.ToUpper(strings.TrimSpace(value))
	return normalizeIdentifier(normalized, maximum)
}

func normalizeIdentifier(value string, maximum int) string {
	normalized := strings.TrimSpace(value)
	if normalized == "" || len(normalized) > maximum {
		return metricOther
	}
	for _, character := range normalized {
		if character >= 'A' && character <= 'Z' {
			continue
		}
		if character >= 'a' && character <= 'z' {
			continue
		}
		if character >= '0' && character <= '9' ||
			character == '_' || character == '-' || character == '.' {
			continue
		}
		return metricOther
	}
	return normalized
}

func normalizeKnown(
	value string,
	allowed map[string]struct{},
) string {
	if _, ok := allowed[value]; ok {
		return value
	}
	return metricOther
}

func nonNegative(value float64) float64 {
	if value < 0 || math.IsNaN(value) || math.IsInf(value, 0) {
		return 0
	}
	return value
}
