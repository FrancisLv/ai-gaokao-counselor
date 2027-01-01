"""#165：指标名称、低基数标签与敏感字段边界。"""
from __future__ import annotations

import unittest
from unittest.mock import patch

from opentelemetry import metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

from app import observability_metrics as runtime_metrics


class RuntimeMetricsTests(unittest.TestCase):
    def test_histogram_series_start_is_stable_across_observations(self):
        with patch.dict(
            runtime_metrics._RUN_QUEUE_WAIT_SERIES_START,
            {},
            clear=True,
        ), patch(
            "app.observability_metrics.time.time",
            side_effect=[100.0, 200.0],
        ) as clock:
            runtime_metrics.record_run_queue_wait(
                "GENERATE_PLAN",
                1.0,
            )
            runtime_metrics.record_run_queue_wait(
                "GENERATE_PLAN",
                2.0,
            )
            self.assertEqual(clock.call_count, 1)
            self.assertEqual(
                dict(runtime_metrics._RUN_QUEUE_WAIT_SERIES_START),
                {("GENERATE_PLAN",): 100.0},
            )

    def test_event_counter_series_start_is_stable(self):
        with patch.dict(
            runtime_metrics._AGENT_RECOVERY_SERIES_START,
            {},
            clear=True,
        ), patch(
            "app.observability_metrics.time.time",
            side_effect=[100.0, 200.0],
        ) as agent_clock:
            runtime_metrics.record_agent_recovery(
                "policy_answer_agent",
                "WORKER_TAKEOVER",
            )
            runtime_metrics.record_agent_recovery(
                "policy_answer_agent",
                "WORKER_TAKEOVER",
            )
            self.assertEqual(agent_clock.call_count, 1)
            self.assertEqual(
                dict(
                    runtime_metrics
                    ._AGENT_RECOVERY_SERIES_START
                ),
                {
                    (
                        "policy_answer_agent",
                        "WORKER_TAKEOVER",
                    ): 100.0,
                },
            )

        with patch.dict(
            runtime_metrics._LLM_BUDGET_REJECTIONS_SERIES_START,
            {},
            clear=True,
        ), patch(
            "app.observability_metrics.time.time",
            side_effect=[100.0, 200.0],
        ) as budget_clock:
            runtime_metrics.record_llm_budget_rejection(
                "BUDGET_EXCEEDED",
            )
            runtime_metrics.record_llm_budget_rejection(
                "BUDGET_EXCEEDED",
            )
            self.assertEqual(budget_clock.call_count, 1)
            self.assertEqual(
                dict(
                    runtime_metrics
                    ._LLM_BUDGET_REJECTIONS_SERIES_START
                ),
                {("BUDGET_EXCEEDED",): 100.0},
            )

    def test_histogram_buckets_cover_short_and_multi_second_runs(self):
        buckets = runtime_metrics.HISTOGRAM_BUCKETS
        self.assertEqual(list(buckets), sorted(set(buckets)))
        self.assertTrue({
            0.3,
            0.4,
            1.0,
            2.0,
            6.0,
            7.0,
            8.0,
            12.0,
            15.0,
            20.0,
            25.0,
        }.issubset(buckets))

    def test_contract_metrics_use_closed_labels(self):
        reader = InMemoryMetricReader()
        provider = MeterProvider(metric_readers=(reader,))
        metrics.set_meter_provider(provider)
        secret = "sk-live-SECRET_METRIC"

        runtime_metrics.record_run_submitted("GENERATE_PLAN")
        runtime_metrics.record_run_terminal(
            "POLICY_QA",
            "FAILED",
            "release_id=secret/run-id",
        )
        runtime_metrics.record_run_queue_wait(
            "EXPLAIN_RESULT",
            1.5,
        )
        runtime_metrics.record_run_active_execution(
            "REVISE_PLAN",
            "SUCCEEDED",
            2.5,
        )
        runtime_metrics.record_agent_node_duration(
            "report_explanation_agent",
            "compose_answer",
            "SUCCEEDED",
            0.4,
        )
        runtime_metrics.record_agent_tool_call(
            "search_bound_policy",
            "READ_ONLY",
            "SUCCEEDED",
        )
        runtime_metrics.record_agent_model_call(
            "report_explain",
            "deepseek-v4-pro",
            "SUCCEEDED",
        )
        runtime_metrics.record_agent_recovery(
            "policy_answer_agent",
            "WORKER_TAKEOVER",
        )
        runtime_metrics.record_agent_degraded(
            "POLICY_QA",
            "MODEL_TIMEOUT",
        )
        runtime_metrics.record_llm_provider_attempt(
            "report_explain",
            "deepseek-v4-pro",
            "deepseek",
            "SUCCEEDED",
        )
        runtime_metrics.record_llm_provider_cost(
            "report_explain",
            "deepseek-v4-pro",
            "deepseek",
            1234,
        )
        runtime_metrics.record_llm_provider_tokens(
            "report_explain",
            "deepseek-v4-pro",
            "deepseek",
            120,
            30,
        )
        runtime_metrics.record_llm_budget_rejection(
            "BUDGET_EXCEEDED",
        )
        runtime_metrics.adjust_llm_reconciliation_pending(
            "PROVIDER_TIMEOUT",
            2,
        )
        runtime_metrics.record_eligibility_gate_result(
            "GENERATE_PLAN",
            "PARTIAL",
        )
        runtime_metrics.record_policy_answer(
            "DETERMINISTIC",
            "ANSWERED",
        )
        runtime_metrics.record_run_submitted(secret)
        runtime_metrics.record_run_terminal(
            secret,
            secret,
            secret,
        )
        runtime_metrics.record_run_queue_wait(secret, 1)
        runtime_metrics.record_run_active_execution(
            secret,
            secret,
            1,
        )
        runtime_metrics.record_agent_node_duration(
            secret,
            secret,
            secret,
            1,
        )
        runtime_metrics.record_agent_tool_call(
            secret,
            secret,
            secret,
        )
        runtime_metrics.record_agent_model_call(
            secret,
            secret,
            secret,
        )
        runtime_metrics.record_agent_recovery(secret, secret)
        runtime_metrics.record_agent_degraded(secret, secret)
        runtime_metrics.record_llm_provider_attempt(
            secret,
            secret,
            secret,
            secret,
        )
        runtime_metrics.record_llm_provider_cost(
            secret,
            secret,
            secret,
            1,
        )
        runtime_metrics.record_llm_provider_tokens(
            secret,
            secret,
            secret,
            1,
            1,
        )
        runtime_metrics.record_llm_budget_rejection(secret)
        runtime_metrics.adjust_llm_reconciliation_pending(
            secret,
            1,
        )
        runtime_metrics.record_eligibility_gate_result(
            secret,
            secret,
        )
        runtime_metrics.record_policy_answer(secret, secret)

        data = reader.get_metrics_data()
        self.assertIsNotNone(data)
        seen: set[str] = set()
        forbidden_keys = {
            "run_id",
            "session_id",
            "principal_id",
            "agent_execution_id",
            "result_version",
            "parent_result_version",
            "checkpoint_thread_id",
            "lease_owner",
        }
        for resource in data.resource_metrics:
            for scope in resource.scope_metrics:
                for metric in scope.metrics:
                    seen.add(metric.name)
                    for point in metric.data.data_points:
                        attrs = dict(point.attributes)
                        self.assertFalse(
                            forbidden_keys & set(attrs)
                        )
                        self.assertNotIn(
                            secret,
                            repr(attrs),
                        )
                        self.assertNotEqual(
                            attrs.get("terminal_reason"),
                            "release_id=secret/run-id",
                        )

        self.assertEqual(
            seen,
            {
                runtime_metrics.RUN_SUBMITTED_TOTAL,
                runtime_metrics.RUN_TERMINAL_TOTAL,
                runtime_metrics.RUN_QUEUE_WAIT_SECONDS,
                runtime_metrics.RUN_ACTIVE_EXECUTION_SECONDS,
                runtime_metrics.AGENT_NODE_DURATION_SECONDS,
                runtime_metrics.AGENT_TOOL_CALLS_TOTAL,
                runtime_metrics.AGENT_MODEL_CALLS_TOTAL,
                runtime_metrics.AGENT_RECOVERY_TOTAL,
                runtime_metrics.AGENT_DEGRADED_TOTAL,
                runtime_metrics.LLM_PROVIDER_ATTEMPTS_TOTAL,
                runtime_metrics.LLM_PROVIDER_COST_MICRO_CNY_TOTAL,
                runtime_metrics.LLM_PROVIDER_TOKENS_TOTAL,
                runtime_metrics.LLM_BUDGET_REJECTIONS_TOTAL,
                runtime_metrics.LLM_RECONCILIATION_PENDING,
                runtime_metrics.ELIGIBILITY_GATE_RESULTS_TOTAL,
                runtime_metrics.POLICY_ANSWER_TOTAL,
                runtime_metrics.RUN_QUEUE_WAIT_SERIES_START_TIME_SECONDS,
                runtime_metrics.RUN_ACTIVE_EXECUTION_SERIES_START_TIME_SECONDS,
                runtime_metrics.AGENT_NODE_DURATION_SERIES_START_TIME_SECONDS,
                runtime_metrics.AGENT_RECOVERY_SERIES_START_TIME_SECONDS,
                runtime_metrics.LLM_BUDGET_REJECTIONS_SERIES_START_TIME_SECONDS,
            },
        )


if __name__ == "__main__":
    unittest.main()
