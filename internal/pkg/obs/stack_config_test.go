package obs

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"gopkg.in/yaml.v3"
)

type composePresenceDocument struct {
	Services map[string]any `yaml:"services"`
}

type composeOverlayDocument struct {
	Services map[string]struct {
		Image       string            `yaml:"image"`
		Environment map[string]string `yaml:"environment"`
		Ports       []string          `yaml:"ports"`
		Volumes     []string          `yaml:"volumes"`
		DependsOn   map[string]struct {
			Condition string `yaml:"condition"`
		} `yaml:"depends_on"`
	} `yaml:"services"`
	Volumes map[string]any `yaml:"volumes"`
}

type collectorDocument struct {
	Receivers  map[string]any `yaml:"receivers"`
	Processors map[string]any `yaml:"processors"`
	Exporters  map[string]any `yaml:"exporters"`
	Extensions map[string]any `yaml:"extensions"`
	Service    struct {
		Pipelines map[string]struct {
			Receivers  []string `yaml:"receivers"`
			Processors []string `yaml:"processors"`
			Exporters  []string `yaml:"exporters"`
		} `yaml:"pipelines"`
	} `yaml:"service"`
}

type prometheusDocument struct {
	ScrapeConfigs []struct {
		JobName       string `yaml:"job_name"`
		StaticConfigs []struct {
			Targets []string `yaml:"targets"`
		} `yaml:"static_configs"`
	} `yaml:"scrape_configs"`
}

type datasourceDocument struct {
	Datasources []struct {
		Name           string            `yaml:"name"`
		UID            string            `yaml:"uid"`
		Type           string            `yaml:"type"`
		URL            string            `yaml:"url"`
		Database       string            `yaml:"database"`
		User           string            `yaml:"user"`
		JSONData       map[string]any    `yaml:"jsonData"`
		SecureJSONData map[string]string `yaml:"secureJsonData"`
	} `yaml:"datasources"`
}

type dashboardProvisioningDocument struct {
	Providers []struct {
		Name    string `yaml:"name"`
		Options struct {
			Path string `yaml:"path"`
		} `yaml:"options"`
	} `yaml:"providers"`
}

type dashboardTarget struct {
	Datasource struct {
		Type string `json:"type"`
		UID  string `json:"uid"`
	} `json:"datasource"`
	Format       string `json:"format"`
	RawQuery     bool   `json:"rawQuery"`
	RawSQL       string `json:"rawSql"`
	Expression   string `json:"expr"`
	LegendFormat string `json:"legendFormat"`
}

type dashboardPanel struct {
	ID          int    `json:"id"`
	Title       string `json:"title"`
	Description string `json:"description"`
	Datasource  struct {
		Type string `json:"type"`
		UID  string `json:"uid"`
	} `json:"datasource"`
	Options     map[string]any `json:"options"`
	FieldConfig struct {
		Defaults map[string]any `json:"defaults"`
	} `json:"fieldConfig"`
	Targets []dashboardTarget `json:"targets"`
}

type dashboardDocument struct {
	Title string `json:"title"`
	Links []struct {
		URL string `json:"url"`
	} `json:"links"`
	Panels []dashboardPanel `json:"panels"`
}

func TestObservabilityStackConfiguration(t *testing.T) {
	root := filepath.Join("..", "..", "..")
	baseCompose := readYAMLFile[composePresenceDocument](
		t,
		filepath.Join(root, "deploy", "docker-compose.yml"),
	)
	if _, exists := baseCompose.Services["otel-collector"]; exists {
		t.Fatal(
			"default Compose must not start otel-collector",
		)
	}

	overlay := readYAMLFile[composeOverlayDocument](
		t,
		filepath.Join(
			root,
			"deploy",
			"docker-compose.observability.yml",
		),
	)
	for _, serviceName := range []string{
		"gateway",
		"llm-gateway",
		"algo",
		"orchestrator",
	} {
		service, exists := overlay.Services[serviceName]
		if !exists {
			t.Fatalf("overlay missing service %q", serviceName)
		}
		if service.Environment["OTEL_EXPORTER_OTLP_ENDPOINT"] !=
			"http://otel-collector:4317" {
			t.Fatalf(
				"%s does not target collector: %#v",
				serviceName,
				service.Environment,
			)
		}
		if strings.TrimSpace(
			service.Environment["OTEL_SERVICE_NAME"],
		) == "" {
			t.Fatalf("%s lacks OTEL_SERVICE_NAME", serviceName)
		}
	}
	for _, serviceName := range []string{
		"otel-collector",
		"jaeger",
		"prometheus",
		"grafana",
	} {
		service, exists := overlay.Services[serviceName]
		if !exists {
			t.Fatalf("overlay missing observability service %q", serviceName)
		}
		if !strings.Contains(service.Image, ":") ||
			strings.HasSuffix(service.Image, ":latest") {
			t.Fatalf(
				"%s image must be pinned: %q",
				serviceName,
				service.Image,
			)
		}
	}
	if len(overlay.Volumes) < 2 {
		t.Fatalf("observability volumes not declared: %#v", overlay.Volumes)
	}
	collectorService := overlay.Services["otel-collector"]
	var defaultCollectorConfig bool
	for _, volume := range collectorService.Volumes {
		if strings.Contains(
			volume,
			"${OTEL_COLLECTOR_CONFIG:-otel-collector.yaml}",
		) {
			defaultCollectorConfig = true
		}
	}
	if !defaultCollectorConfig {
		t.Fatalf(
			"collector must default to base config: %#v",
			collectorService.Volumes,
		)
	}
	if collectorService.Environment["LANGFUSE_OTLP_ENDPOINT"] !=
		"${LANGFUSE_OTLP_ENDPOINT:-}" {
		t.Fatalf(
			"Langfuse should be disabled by default: %#v",
			collectorService.Environment,
		)
	}

	baseCollector := readYAMLFile[collectorDocument](
		t,
		filepath.Join(
			root,
			"deploy",
			"observability",
			"otel-collector.yaml",
		),
	)
	assertCollectorContract(t, baseCollector, false)
	langfuseCollector := readYAMLFile[collectorDocument](
		t,
		filepath.Join(
			root,
			"deploy",
			"observability",
			"otel-collector-langfuse.yaml",
		),
	)
	assertCollectorContract(t, langfuseCollector, true)

	prometheus := readYAMLFile[prometheusDocument](
		t,
		filepath.Join(
			root,
			"deploy",
			"observability",
			"prometheus",
			"prometheus.yml",
		),
	)
	var collectorTarget bool
	for _, scrapeConfig := range prometheus.ScrapeConfigs {
		for _, staticConfig := range scrapeConfig.StaticConfigs {
			for _, target := range staticConfig.Targets {
				if target == "otel-collector:8889" {
					collectorTarget = true
				}
			}
		}
	}
	if !collectorTarget {
		t.Fatal("Prometheus does not scrape otel-collector:8889")
	}

	datasources := readYAMLFile[datasourceDocument](
		t,
		filepath.Join(
			root,
			"deploy",
			"observability",
			"grafana",
			"provisioning",
			"datasources",
			"datasources.yml",
		),
	)
	provisioned := map[string]bool{}
	for _, datasource := range datasources.Datasources {
		provisioned[datasource.UID] = true
		if datasource.UID != "application-postgres" &&
			!strings.HasPrefix(datasource.URL, "http://") {
			t.Fatalf(
				"datasource %s has invalid URL %q",
				datasource.Name,
				datasource.URL,
			)
		}
	}
	if !provisioned["prometheus"] || !provisioned["jaeger"] {
		t.Fatalf("provisioned datasources = %#v", provisioned)
	}
	var applicationPostgres bool
	for _, datasource := range datasources.Datasources {
		if datasource.UID != "application-postgres" {
			continue
		}
		applicationPostgres = true
		if datasource.Type != "grafana-postgresql-datasource" ||
			datasource.URL !=
				"$GRAFANA_POSTGRES_HOST:$GRAFANA_POSTGRES_PORT" ||
			datasource.Database != "$GRAFANA_POSTGRES_DB" ||
			datasource.User != "$GRAFANA_POSTGRES_USER" ||
			datasource.SecureJSONData["password"] !=
				"$GRAFANA_POSTGRES_PASSWORD" ||
			datasource.JSONData["sslmode"] !=
				"$GRAFANA_POSTGRES_SSLMODE" {
			t.Fatalf(
				"application PostgreSQL datasource is invalid: %#v",
				datasource,
			)
		}
	}
	if !applicationPostgres {
		t.Fatal("Grafana lacks application-postgres datasource")
	}
	grafanaService, exists := overlay.Services["grafana"]
	if !exists {
		t.Fatal("observability overlay lacks grafana")
	}
	for key, expected := range map[string]string{
		"GRAFANA_POSTGRES_HOST":     "${GRAFANA_POSTGRES_HOST:-postgres}",
		"GRAFANA_POSTGRES_PORT":     "${GRAFANA_POSTGRES_PORT:-5432}",
		"GRAFANA_POSTGRES_DB":       "${GRAFANA_POSTGRES_DB:-gaokao}",
		"GRAFANA_POSTGRES_USER":     "${GRAFANA_POSTGRES_USER:-app}",
		"GRAFANA_POSTGRES_PASSWORD": "${GRAFANA_POSTGRES_PASSWORD:-app}",
		"GRAFANA_POSTGRES_SSLMODE":  "${GRAFANA_POSTGRES_SSLMODE:-disable}",
	} {
		if grafanaService.Environment[key] != expected {
			t.Errorf(
				"Grafana environment %s = %q, want %q",
				key,
				grafanaService.Environment[key],
				expected,
			)
		}
	}
	postgresDependency, exists :=
		grafanaService.DependsOn["postgres"]
	if !exists || postgresDependency.Condition != "service_healthy" {
		t.Errorf(
			"Grafana must wait for healthy postgres: %#v",
			grafanaService.DependsOn,
		)
	}
	dashboardProvisioning :=
		readYAMLFile[dashboardProvisioningDocument](
			t,
			filepath.Join(
				root,
				"deploy",
				"observability",
				"grafana",
				"provisioning",
				"dashboards",
				"dashboards.yml",
			),
		)
	if len(dashboardProvisioning.Providers) != 1 ||
		dashboardProvisioning.Providers[0].Options.Path !=
			"/var/lib/grafana/dashboards" {
		t.Fatalf(
			"dashboard provider is invalid: %#v",
			dashboardProvisioning.Providers,
		)
	}

	dashboard := readJSONFile[dashboardDocument](
		t,
		filepath.Join(
			root,
			"deploy",
			"observability",
			"grafana",
			"dashboards",
			"ai-reliability.json",
		),
	)
	if dashboard.Title == "" || len(dashboard.Panels) < 15 {
		t.Fatalf(
			"dashboard too small: title=%q panels=%d",
			dashboard.Title,
			len(dashboard.Panels),
		)
	}
	var expressions strings.Builder
	for _, panel := range dashboard.Panels {
		for _, target := range panel.Targets {
			expressions.WriteString(target.Expression)
			expressions.WriteByte('\n')
			if strings.Contains(target.Expression, "rate(") {
				t.Errorf(
					"dashboard panel %q uses unsupported rate()",
					panel.Title,
				)
			}
			if strings.Contains(target.Expression, " offset ") {
				t.Errorf(
					"dashboard panel %q uses a lookback-dependent offset",
					panel.Title,
				)
			}
		}
	}
	queryText := expressions.String()
	for _, metricName := range []string{
		MetricAgentRecovery,
		MetricLLMBudgetRejections,
		MetricGatewayRateLimitRejections,
		MetricLLMRuntimeGateRejections,
		MetricLLMProviderCircuitState,
	} {
		if !strings.Contains(queryText, metricName) {
			t.Errorf(
				"dashboard does not query metric %q",
				metricName,
			)
		}
	}
	for _, expected := range []struct {
		id       int
		label    string
		sqlTable string
		format   string
	}{
		{
			id:       1,
			label:    "Run total",
			sqlTable: "FROM run",
			format:   "table",
		},
		{
			id:       2,
			label:    "Run success rate",
			sqlTable: "FROM run_event",
			format:   "table",
		},
		{
			id:       5,
			label:    "Run state trend",
			sqlTable: "FROM run_event",
			format:   "time_series",
		},
		{
			id:       6,
			label:    "Failure reasons",
			sqlTable: "FROM run_event",
			format:   "time_series",
		},
		{
			id:       9,
			label:    "LLM Provider Attempts",
			sqlTable: "FROM llm_provider_attempt",
			format:   "time_series",
		},
		{
			id:       10,
			label:    "Provider failures",
			sqlTable: "FROM llm_provider_attempt",
			format:   "time_series",
		},
		{
			id:       11,
			label:    "Token trend",
			sqlTable: "FROM llm_provider_attempt",
			format:   "time_series",
		},
		{
			id:       12,
			label:    "Provider cost",
			sqlTable: "FROM llm_provider_attempt",
			format:   "time_series",
		},
		{
			id:       14,
			label:    "Pending reconciliation",
			sqlTable: "FROM llm_provider_attempt",
			format:   "time_series",
		},
		{
			id:       16,
			label:    "Agent tool calls",
			sqlTable: "FROM run_tool_operation",
			format:   "time_series",
		},
		{
			id:       17,
			label:    "Agent model calls",
			sqlTable: "FROM llm_logical_call",
			format:   "time_series",
		},
		{
			id:       19,
			label:    "Eligibility gate",
			sqlTable: "FROM run_eligibility_gate_result",
			format:   "time_series",
		},
		{
			id:       20,
			label:    "Agent degradation",
			sqlTable: "FROM run_result",
			format:   "time_series",
		},
	} {
		found := false
		for _, panel := range dashboard.Panels {
			if panel.ID != expected.id {
				continue
			}
			found = true
			if panel.Datasource.UID != "application-postgres" {
				t.Errorf(
					"%s panel datasource = %q, want application-postgres",
					expected.label,
					panel.Datasource.UID,
				)
			}
			if len(panel.Targets) != 1 {
				t.Errorf(
					"%s panel has %d targets, want 1",
					expected.label,
					len(panel.Targets),
				)
				continue
			}
			target := panel.Targets[0]
			if !target.RawQuery ||
				target.Format != expected.format ||
				!strings.Contains(target.RawSQL, expected.sqlTable) ||
				(expected.format == "time_series" &&
					!strings.Contains(
						target.RawSQL,
						"generate_series",
					)) {
				t.Errorf(
					"%s SQL target is invalid: %#v",
					expected.label,
					target,
				)
			}
		}
		if !found {
			t.Fatalf(
				"dashboard lacks %s panel",
				expected.label,
			)
		}
	}
	for _, panel := range dashboard.Panels {
		switch panel.ID {
		case 16:
			if panel.Title != "Agent 工具调用（近 5 分钟）" {
				t.Errorf(
					"Agent tool calls title = %q",
					panel.Title,
				)
			}
		case 9:
			if panel.Title != "LLM Provider Attempts（近 5 分钟）" {
				t.Errorf(
					"Provider Attempts title = %q",
					panel.Title,
				)
			}
		case 17:
			if panel.Title != "Agent 模型逻辑调用（近 5 分钟）" {
				t.Errorf(
					"Agent model calls title = %q",
					panel.Title,
				)
			}
		}
	}
	topPanels := map[int]bool{}
	for _, panel := range dashboard.Panels {
		if panel.ID < 1 || panel.ID > 4 {
			continue
		}
		topPanels[panel.ID] = true
		if panel.Options == nil {
			t.Errorf("panel %q has no options", panel.Title)
			continue
		}
		if panel.Options["graphMode"] != "none" {
			t.Errorf(
				"panel %q graphMode = %#v, want none",
				panel.Title,
				panel.Options["graphMode"],
			)
		}
		if panel.Options["textMode"] != "value" {
			t.Errorf(
				"panel %q textMode = %#v, want value",
				panel.Title,
				panel.Options["textMode"],
			)
		}
		if panel.ID == 1 && len(panel.Targets) != 1 {
			t.Errorf(
				"Run total panel has %d targets, want 1",
				len(panel.Targets),
			)
		}
		if panel.ID >= 2 &&
			panel.FieldConfig.Defaults["thresholds"] == nil {
			t.Errorf(
				"panel %q has no explicit thresholds",
				panel.Title,
			)
		}
		if panel.ID >= 3 &&
			!strings.Contains(panel.Description, "精确") {
			t.Errorf(
				"panel %q lacks exact percentile description",
				panel.Title,
			)
		}
	}
	if len(topPanels) != 4 {
		t.Fatalf("top-row panels found = %#v, want 1..4", topPanels)
	}
	if len(dashboard.Links) == 0 ||
		!strings.Contains(
			dashboard.Links[0].URL,
			"16686",
		) {
		t.Fatal("dashboard lacks Jaeger link")
	}
}

func TestRuntimeReliabilityDashboardAvoidsDuplicatePendingAndBlankZeros(
	t *testing.T,
) {
	root := filepath.Join("..", "..", "..")
	dashboard := readJSONFile[dashboardDocument](
		t,
		filepath.Join(
			root,
			"deploy",
			"observability",
			"grafana",
			"dashboards",
			"ai-reliability.json",
		),
	)
	panels := make(map[int]dashboardPanel, len(dashboard.Panels))
	for _, panel := range dashboard.Panels {
		panels[panel.ID] = panel
	}
	if panels[25].Title != "模型熔断状态" ||
		!strings.Contains(
			panels[25].Targets[0].Expression,
			MetricLLMProviderCircuitState,
		) {
		t.Fatalf("circuit state panel = %#v", panels[25])
	}
	if panels[26].Title != "政策回答模式（近 1 小时）" ||
		panels[26].Datasource.UID != "application-postgres" ||
		!strings.Contains(
			panels[26].Targets[0].RawSQL,
			"policy_answer_routing",
		) ||
		!strings.Contains(
			panels[26].Targets[0].RawSQL,
			"DETERMINISTIC_FALLBACK",
		) {
		t.Fatalf("policy answer mode panel = %#v", panels[26])
	}

	pending := panels[14]
	if pending.Datasource.UID != "application-postgres" {
		t.Fatalf(
			"pending panel datasource = %q",
			pending.Datasource.UID,
		)
	}
	if len(pending.Targets) != 1 ||
		!pending.Targets[0].RawQuery ||
		pending.Targets[0].Format != "time_series" {
		t.Fatalf("pending panel target is invalid: %#v", pending.Targets)
	}
	pendingSQL := pending.Targets[0].RawSQL
	for _, required := range []string{
		"FROM llm_provider_attempt",
		"llm_attempt_reconciliation",
		"PENDING_RECONCILIATION",
		"generate_series",
	} {
		if !strings.Contains(pendingSQL, required) {
			t.Errorf(
				"pending panel SQL lacks %q: %s",
				required,
				pendingSQL,
			)
		}
	}

	for _, panelID := range []int{13, 18} {
		panel := panels[panelID]
		if len(panel.Targets) != 1 ||
			!strings.Contains(
				panel.Targets[0].Expression,
				"or on() label_replace(",
			) {
			t.Errorf(
				"panel %d lacks explicit zero fallback: %#v",
				panelID,
				panel.Targets,
			)
		}
	}
	if expression := panels[13].Targets[0].Expression; !strings.Contains(
		expression,
		"llm_budget_rejections_series_start_time_seconds",
	) || !strings.Contains(
		expression,
		"increase(llm_budget_rejections_total[1h])",
	) || !strings.Contains(
		expression,
		"llm_budget_rejections_total and on (reason, service_instance_id)",
	) || strings.Count(
		expression,
		"and on (reason, service_instance_id)",
	) != 2 {
		t.Errorf(
			"budget rejection panel lacks per-instance first-sample window logic: %s",
			expression,
		)
	}
	if expression := panels[18].Targets[0].Expression; !strings.Contains(
		expression,
		"agent_recovery_series_start_time_seconds",
	) || !strings.Contains(
		expression,
		"increase(agent_recovery_total[1h])",
	) || !strings.Contains(
		expression,
		"agent_recovery_total and on (graph_name, reason, service_instance_id)",
	) || strings.Count(
		expression,
		"and on (graph_name, reason, service_instance_id)",
	) != 2 {
		t.Errorf(
			"worker takeover panel lacks per-instance first-sample window logic: %s",
			expression,
		)
	}
}

func TestRuntimeReliabilityDashboardUsesExactRunDurationQuantiles(
	t *testing.T,
) {
	root := filepath.Join("..", "..", "..")
	dashboard := readJSONFile[dashboardDocument](
		t,
		filepath.Join(
			root,
			"deploy",
			"observability",
			"grafana",
			"dashboards",
			"ai-reliability.json",
		),
	)
	expectedFormats := map[int]string{
		3:  "table",
		4:  "table",
		7:  "time_series",
		8:  "time_series",
		15: "time_series",
	}
	for _, panel := range dashboard.Panels {
		format, checked := expectedFormats[panel.ID]
		if !checked {
			continue
		}
		if panel.Datasource.UID != "application-postgres" {
			t.Errorf(
				"panel %d datasource = %q",
				panel.ID,
				panel.Datasource.UID,
			)
		}
		if len(panel.Targets) != 1 {
			t.Errorf(
				"panel %d has %d targets",
				panel.ID,
				len(panel.Targets),
			)
			continue
		}
		target := panel.Targets[0]
		if !target.RawQuery ||
			target.Format != format ||
			!strings.Contains(
				target.RawSQL,
				"percentile_cont(0.95)",
			) ||
			!strings.Contains(target.RawSQL, "FROM run_event") {
			t.Errorf(
				"panel %d is not an exact run_event percentile: %#v",
				panel.ID,
				target,
			)
		}
		if format == "time_series" &&
			!strings.Contains(target.RawSQL, "generate_series") {
			t.Errorf(
				"panel %d lacks rolling minute bounds",
				panel.ID,
			)
		}
		if panel.ID == 15 &&
			!strings.Contains(
				target.RawSQL,
				"agent_node_duration_samples",
			) {
			t.Errorf(
				"panel 15 lacks persisted node duration samples",
			)
		}
		delete(expectedFormats, panel.ID)
	}
	if len(expectedFormats) != 0 {
		t.Fatalf("missing exact duration panels: %#v", expectedFormats)
	}
}

func assertCollectorContract(
	t *testing.T,
	config collectorDocument,
	withLangfuse bool,
) {
	t.Helper()
	for _, receiver := range []string{"otlp"} {
		if _, exists := config.Receivers[receiver]; !exists {
			t.Fatalf("collector missing receiver %q", receiver)
		}
	}
	for _, processor := range []string{
		"memory_limiter",
		"batch",
	} {
		if _, exists := config.Processors[processor]; !exists {
			t.Fatalf("collector missing processor %q", processor)
		}
	}
	for _, exporter := range []string{
		"otlp/jaeger",
		"prometheus",
	} {
		if _, exists := config.Exporters[exporter]; !exists {
			t.Fatalf("collector missing exporter %q", exporter)
		}
	}
	prometheusExporter, ok :=
		config.Exporters["prometheus"].(map[string]any)
	if !ok {
		t.Fatalf(
			"prometheus exporter has invalid config: %#v",
			config.Exporters["prometheus"],
		)
	}
	if prometheusExporter["metric_expiration"] != "168h" {
		t.Fatalf(
			"prometheus metric_expiration = %#v, want 168h",
			prometheusExporter["metric_expiration"],
		)
	}
	_, hasLangfuse := config.Exporters["otlphttp/langfuse"]
	if hasLangfuse != withLangfuse {
		t.Fatalf(
			"langfuse exporter present = %v, want %v",
			hasLangfuse,
			withLangfuse,
		)
	}
	traces := config.Service.Pipelines["traces"]
	metrics := config.Service.Pipelines["metrics"]
	if !contains(traces.Exporters, "otlp/jaeger") ||
		!contains(metrics.Exporters, "prometheus") {
		t.Fatalf(
			"collector pipelines = traces %#v metrics %#v",
			traces,
			metrics,
		)
	}
	if withLangfuse &&
		!contains(traces.Exporters, "otlphttp/langfuse") {
		t.Fatal("optional collector lacks Langfuse trace exporter")
	}
}

func readYAMLFile[T any](t *testing.T, path string) T {
	t.Helper()
	body, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read %s: %v", path, err)
	}
	var value T
	if err := yaml.Unmarshal(body, &value); err != nil {
		t.Fatalf("parse YAML %s: %v", path, err)
	}
	return value
}

func readJSONFile[T any](t *testing.T, path string) T {
	t.Helper()
	body, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read %s: %v", path, err)
	}
	var value T
	if err := json.Unmarshal(body, &value); err != nil {
		t.Fatalf("parse JSON %s: %v", path, err)
	}
	return value
}

func contains(values []string, expected string) bool {
	for _, value := range values {
		if value == expected {
			return true
		}
	}
	return false
}
