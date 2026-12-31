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
		Name string `yaml:"name"`
		UID  string `yaml:"uid"`
		Type string `yaml:"type"`
		URL  string `yaml:"url"`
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

type dashboardDocument struct {
	Title string `json:"title"`
	Links []struct {
		URL string `json:"url"`
	} `json:"links"`
	Panels []struct {
		ID          int            `json:"id"`
		Title       string         `json:"title"`
		Description string         `json:"description"`
		Options     map[string]any `json:"options"`
		FieldConfig struct {
			Defaults map[string]any `json:"defaults"`
		} `json:"fieldConfig"`
		Targets []struct {
			Expression   string `json:"expr"`
			LegendFormat string `json:"legendFormat"`
		} `json:"targets"`
	} `json:"panels"`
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
		if !strings.HasPrefix(datasource.URL, "http://") {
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
					"dashboard panel %q uses rate() without a first-sample fallback",
					panel.Title,
				)
			}
			if strings.Contains(target.Expression, "increase(") &&
				!strings.Contains(target.Expression, " offset ") {
				t.Errorf(
					"dashboard panel %q uses increase() without a first-sample fallback",
					panel.Title,
				)
			}
		}
	}
	queryText := expressions.String()
	for _, metricName := range []string{
		MetricRunSubmitted,
		MetricRunTerminal,
		MetricRunQueueWait + "_bucket",
		MetricRunActiveExecution + "_bucket",
		MetricAgentNodeDuration + "_bucket",
		MetricAgentToolCalls,
		MetricAgentModelCalls,
		MetricAgentRecovery,
		MetricAgentDegraded,
		MetricLLMProviderAttempts,
		MetricLLMProviderTokens,
		MetricLLMProviderCostMicroUSD,
		MetricLLMBudgetRejections,
		MetricLLMReconciliationPending,
		MetricEligibilityGateResults,
	} {
		if !strings.Contains(queryText, metricName) {
			t.Errorf(
				"dashboard does not query metric %q",
				metricName,
			)
		}
	}
	for _, expected := range []struct {
		id     int
		label  string
		metric string
	}{
		{
			id:     9,
			label:  "LLM Provider Attempts",
			metric: MetricLLMProviderAttempts,
		},
		{
			id:     17,
			label:  "Agent 模型逻辑调用",
			metric: MetricAgentModelCalls,
		},
	} {
		found := false
		for _, panel := range dashboard.Panels {
			if panel.ID != expected.id {
				continue
			}
			found = true
			if !strings.Contains(panel.Title, "近 5 分钟估算") {
				t.Errorf(
					"%s panel title must identify the estimated window: %q",
					expected.label,
					panel.Title,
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
			expression := strings.TrimSpace(
				panel.Targets[0].Expression,
			)
			if !strings.HasPrefix(expression, "round(") ||
				!strings.Contains(expression, expected.metric) {
				t.Errorf(
					"%s expression must round the estimated count: %q",
					expected.label,
					expression,
				)
			}
			if panel.FieldConfig.Defaults["unit"] != "short" ||
				panel.FieldConfig.Defaults["decimals"] != float64(0) {
				t.Errorf(
					"%s must display integer counts: %#v",
					expected.label,
					panel.FieldConfig.Defaults,
				)
			}
			if !strings.Contains(panel.Description, "近 5 分钟") ||
				!strings.Contains(panel.Description, "四舍五入") {
				t.Errorf(
					"%s description is incomplete: %q",
					expected.label,
					panel.Description,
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
			!strings.Contains(panel.Description, "直方图近似") {
			t.Errorf(
				"panel %q lacks approximation description",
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
