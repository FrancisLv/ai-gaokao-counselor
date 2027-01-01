"""受控只读查询真实评测执行器的离线安全约束。"""
from __future__ import annotations

import asyncio
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.run_lifecycle.report_explain_contract import (
    report_explain_contract_identity,
)


ROOT = Path(__file__).resolve().parents[2]
for path in (
    ROOT / "scripts",
    ROOT / "scripts" / "tests",
    ROOT / "services" / "orchestrator" / "pb",
    ROOT / "services" / "orchestrator",
):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import bind_readonly_inquiry_eval_release as BINDER  # noqa: E402
import run_readonly_inquiry_real_eval as RUNNER  # noqa: E402
import test_bind_readonly_inquiry_eval_release as BINDER_TEST  # noqa: E402
from eval.readonly_inquiry_eval import (  # noqa: E402
    load_readonly_inquiry_eval_dataset,
)


def _bound_dataset(root: Path):
    source = BINDER_TEST._copy_source(root)
    loaded = load_readonly_inquiry_eval_dataset(source)
    output = root / (
        f"{BINDER_TEST.SOURCE_VERSION}-"
        f"{BINDER_TEST.RELEASE_ID}"
    )
    BINDER.bind_readonly_inquiry_eval_release(
        source,
        output,
        release_id=BINDER_TEST.RELEASE_ID,
        confirmed_by="Francis",
        confirmed_at=BINDER_TEST.CONFIRMED_AT,
        results_by_case=BINDER_TEST._results_by_case(loaded),
        release_metadata=BINDER_TEST._release_metadata(),
    )
    return load_readonly_inquiry_eval_dataset(output)


class _LookupResult:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class _TrajectoryCursor:
    def __init__(self, *, row=None, rows=()):
        self._row = row
        self._rows = tuple(rows)

    async def fetchone(self):
        return self._row

    async def fetchall(self):
        return self._rows


class _TrajectoryConnection:
    def __init__(self, run_row, events):
        self._run_row = run_row
        self._events = events

    async def execute(self, query, params):
        normalized = " ".join(query.split())
        if "FROM run_event" in normalized:
            return _TrajectoryCursor(rows=self._events)
        if "FROM run" in normalized:
            return _TrajectoryCursor(row=self._run_row)
        raise AssertionError(f"unexpected query: {normalized}")


class _PreflightConnection:
    def __init__(
        self,
        *,
        release_row,
        routes,
        prompts,
        schemas,
    ):
        self._release_row = release_row
        self._routes = routes
        self._prompts = prompts
        self._schemas = schemas

    def execute(self, query, params):
        normalized = " ".join(query.split())
        if "FROM release" in normalized:
            self.assert_release_lookup(params)
            return _LookupResult(self._release_row)
        if "FROM llm_role_route" in normalized:
            self.assert_route_lookup(params)
            role = params[1]
            route_version = self._routes.get(role)
            return _LookupResult(
                None
                if route_version is None
                else {"route_version": route_version}
            )
        if "FROM llm_prompt_template" in normalized:
            self.assert_prompt_lookup(params)
            key, version = params[1], params[2]
            return _LookupResult(
                {"prompt_template_key": key}
                if (key, version) in self._prompts
                else None
            )
        if "FROM llm_response_schema" in normalized:
            self.assert_schema_lookup(params)
            key, version = params[1], params[2]
            return _LookupResult(
                {"response_schema_key": key}
                if (key, version) in self._schemas
                else None
            )
        raise AssertionError(f"unexpected query: {normalized}")

    def assert_release_lookup(self, params):
        if params != (BINDER_TEST.RELEASE_ID,):
            raise AssertionError(f"unexpected release params: {params}")

    def assert_route_lookup(self, params):
        if (
            len(params) != 2
            or params[0] != BINDER_TEST.RELEASE_ID
        ):
            raise AssertionError(f"unexpected route params: {params}")

    def assert_prompt_lookup(self, params):
        if (
            len(params) != 3
            or params[0] != BINDER_TEST.RELEASE_ID
        ):
            raise AssertionError(f"unexpected prompt params: {params}")

    def assert_schema_lookup(self, params):
        if (
            len(params) != 3
            or params[0] != BINDER_TEST.RELEASE_ID
        ):
            raise AssertionError(f"unexpected schema params: {params}")


def _preflight_contracts(dataset):
    identity = dataset.manifest["contract_identity"]
    prompts = {
        (
            identity["conversation_intent_prompt_key"],
            identity["conversation_intent_prompt_version"],
        ),
        (
            identity["report_explain_plan_prompt_key"],
            identity["report_explain_plan_prompt_version"],
        ),
        (
            identity["report_explain_answer_prompt_key"],
            identity["report_explain_answer_prompt_version"],
        ),
    }
    schemas = {
        (
            identity["conversation_intent_schema_key"],
            identity["conversation_intent_schema_version"],
        ),
        (
            identity["report_explain_plan_schema_key"],
            identity["report_explain_plan_schema_version"],
        ),
        (
            identity["report_explain_answer_schema_key"],
            identity["report_explain_answer_schema_version"],
        ),
    }
    return prompts, schemas


def _preflight_connection(
    dataset,
    *,
    routes=None,
    prompts=None,
    schemas=None,
):
    metadata = BINDER_TEST._release_metadata()
    contract = report_explain_contract_identity(
        "report-explain-v3"
    )
    default_prompts, default_schemas = _preflight_contracts(
        dataset
    )
    return _PreflightConnection(
        release_row={
            "status": "STAGING",
            "revoked_at": None,
            "manifest": metadata["manifest"],
        },
        routes=dict(
            routes
            if routes is not None
            else {
                "profile": "profile-intent-deepseek-v1",
                "report_explain": contract[
                    "model_route_version"
                ],
            }
        ),
        prompts=set(
            prompts if prompts is not None else default_prompts
        ),
        schemas=set(
            schemas if schemas is not None else default_schemas
        ),
    )


class ReadonlyInquiryRealEvalRunnerTests(unittest.TestCase):
    def test_result_answer_mode_is_extracted_from_all_result_shapes(
        self,
    ):
        self.assertEqual(
            RUNNER._result_answer_mode({
                "answer_mode": "DETERMINISTIC",
            }),
            "DETERMINISTIC",
        )
        self.assertEqual(
            RUNNER._result_answer_mode({
                "policy_answer_routing": {
                    "answer_mode": "LLM_ASSISTED",
                },
            }),
            "LLM_ASSISTED",
        )
        self.assertEqual(
            RUNNER._result_answer_mode({
                "blocks": [
                    {
                        "kind": "POLICY_EXPLANATION",
                        "answer_mode": (
                            "DETERMINISTIC_FALLBACK"
                        ),
                    },
                ],
            }),
            "DETERMINISTIC_FALLBACK",
        )
        self.assertEqual(
            RUNNER._result_answer_mode({}),
            "",
        )

    def test_policy_provider_usage_excludes_report_only_calls(self):
        self.assertEqual(
            RUNNER._policy_provider_usage(
                effective_mode="MIXED_READONLY",
                answer_mode="DETERMINISTIC",
                provider_attempts=2,
                provider_cost_micro_cny=300,
            ),
            (0, 0),
        )
        self.assertEqual(
            RUNNER._policy_provider_usage(
                effective_mode="POLICY_QA",
                answer_mode="DETERMINISTIC",
                provider_attempts=2,
                provider_cost_micro_cny=300,
            ),
            (2, 300),
        )
        self.assertEqual(
            RUNNER._policy_provider_usage(
                effective_mode="MIXED_READONLY",
                answer_mode="LLM_ASSISTED",
                provider_attempts=2,
                provider_cost_micro_cny=300,
            ),
            (2, 300),
        )

    def test_model_calls_disabled_case_fails_before_provider(self):
        delegate = SimpleNamespace(
            plan=AsyncMock(),
            answer=AsyncMock(),
        )
        model = RUNNER._CaseFaultModel(
            delegate,
            case_id=RUNNER.MODEL_CALLS_DISABLED_CASE,
        )

        with self.assertRaisesRegex(
            RUNNER.ReportExplainUnavailable,
            "MODEL_CALLS_DISABLED",
        ):
            asyncio.run(model.plan(object()))
        with self.assertRaisesRegex(
            RUNNER.ReportExplainUnavailable,
            "MODEL_CALLS_DISABLED",
        ):
            asyncio.run(model.answer(object()))
        delegate.plan.assert_not_awaited()
        delegate.answer.assert_not_awaited()

    def test_binding_and_plan_cover_all_cases_without_model_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = _bound_dataset(root)
            binding = RUNNER.evaluation_binding(
                dataset,
                batch_id="readonly-test-batch",
            )
            plan = RUNNER.evaluation_plan(dataset, binding)

            self.assertEqual(plan["case_count"], 45)
            self.assertEqual(
                plan["operation_counts"],
                {"CONFIRM_HANDOFF": 5, "QUERY": 40},
            )
            self.assertEqual(
                plan["model_capable_case_count"],
                38,
            )
            self.assertEqual(
                plan["estimated_provider_attempt_ceiling"],
                304,
            )
            self.assertEqual(
                plan["principal_id"],
                binding["principal_id"],
            )
            self.assertNotEqual(
                binding["principal_id"],
                binding["other_principal_id"],
            )
            self.assertEqual(
                len(set(
                    item["session_id"]
                    for item in binding[
                        "case_bindings"
                    ].values()
                )),
                45,
            )

    def test_execution_requires_explicit_cost_limits_and_confirmation(self):
        with self.assertRaisesRegex(
            ValueError,
            "cost_limit_micro_cny",
        ):
            RUNNER.validate_execution_limits(
                max_provider_attempts=320,
                cost_limit_micro_cny=0,
                token_limit=5_000_000,
                confirmed_by="Francis",
                confirmed_at=BINDER_TEST.CONFIRMED_AT,
            )
        with self.assertRaisesRegex(
            ValueError,
            "cost_confirmed_by",
        ):
            RUNNER.validate_execution_limits(
                max_provider_attempts=320,
                cost_limit_micro_cny=1_300_000,
                token_limit=5_000_000,
                confirmed_by="",
                confirmed_at=BINDER_TEST.CONFIRMED_AT,
            )

    def test_gateway_policy_covers_every_bound_session_and_both_roles(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = _bound_dataset(Path(directory))
            binding = RUNNER.evaluation_binding(
                dataset,
                batch_id="readonly-gateway-policy",
            )
            policy = RUNNER.gateway_evaluation_policy(
                binding,
                max_provider_attempts=304,
            )

            self.assertEqual(
                policy["release_id"],
                BINDER_TEST.RELEASE_ID,
            )
            self.assertEqual(
                policy["principal_id"],
                binding["principal_id"],
            )
            self.assertEqual(len(policy["session_ids"]), 45)
            self.assertEqual(
                policy["roles"],
                ["profile", "report_explain"],
            )
            self.assertEqual(
                policy["max_provider_attempts"],
                304,
            )

    def test_print_binding_cli_uses_bound_dataset_path(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = _bound_dataset(Path(directory))
            dataset_dir = (
                Path(directory)
                / dataset.manifest["dataset_version"]
            )
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = RUNNER.main([
                    "--dataset",
                    str(dataset_dir),
                    "--print-binding",
                ])
            payload = json.loads(stdout.getvalue())
            self.assertEqual(status, 0)
            self.assertEqual(
                payload["action"],
                "PRINT_READONLY_INQUIRY_EVAL_BINDING",
            )
            self.assertEqual(payload["case_count"], 45)

    def test_target_release_preflight_uses_role_specific_route_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = _bound_dataset(Path(directory))
            connection = _preflight_connection(dataset)

            RUNNER._validate_target_release(
                connection,
                dataset=dataset,
                release_id=BINDER_TEST.RELEASE_ID,
            )

    def test_target_release_preflight_rejects_missing_conversation_prompt(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = _bound_dataset(Path(directory))
            prompts, _ = _preflight_contracts(dataset)
            prompts.remove((
                "m5b_conversation_intent",
                "v6",
            ))
            connection = _preflight_connection(
                dataset,
                prompts=prompts,
            )

            with self.assertRaisesRegex(
                ValueError,
                "m5b_conversation_intent@v6",
            ):
                RUNNER._validate_target_release(
                    connection,
                    dataset=dataset,
                    release_id=BINDER_TEST.RELEASE_ID,
                )

    def test_target_release_preflight_rejects_mismatched_report_explain_route(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = _bound_dataset(Path(directory))
            connection = _preflight_connection(
                dataset,
                routes={
                    "profile": "profile-intent-deepseek-v1",
                    "report_explain": "report-explain-wrong",
                },
            )

            with self.assertRaisesRegex(
                ValueError,
                "report_explain",
            ):
                RUNNER._validate_target_release(
                    connection,
                    dataset=dataset,
                    release_id=BINDER_TEST.RELEASE_ID,
                )

    def test_fault_retriever_only_injects_ri_007(self):
        class Delegate:
            def __init__(self):
                self.calls = 0

            async def retrieve(self, query):
                self.calls += 1
                return query

        retriever = RUNNER._CaseFaultRetriever(Delegate())
        retriever.current_case_id = "ri-006-policy-no-evidence"
        self.assertEqual(
            RUNNER.asyncio.run(retriever.retrieve("normal")),
            "normal",
        )
        retriever.current_case_id = (
            "ri-007-policy-retrieval-failure"
        )
        with self.assertRaises(
            RUNNER.PolicyRetrievalError
        ):
            RUNNER.asyncio.run(retriever.retrieve("fault"))

    def test_fault_retriever_forwards_optional_policy_scope_hints(self):
        class Delegate:
            def __init__(self):
                self.queries = []

            async def retrieve(self, query):
                return query

            async def academic_unit_names(self, **kwargs):
                self.queries.append(("academic_unit_names", kwargs))
                return ("北京工业大学北京-都柏林国际学院",)

            async def major_catalog_classes(self, **kwargs):
                self.queries.append(("major_catalog_classes", kwargs))
                return ({"major_name": "计算机科学与技术"},)

        delegate = Delegate()
        retriever = RUNNER._CaseFaultRetriever(delegate)

        units = RUNNER.asyncio.run(
            retriever.academic_unit_names(
                school_id="30",
                scope="scope",
                major_group="203",
                major_names=(),
            )
        )
        classes = RUNNER.asyncio.run(
            retriever.major_catalog_classes(
                application_year=2025,
                major_names=("计算机科学与技术",),
            )
        )

        self.assertEqual(
            units,
            ("北京工业大学北京-都柏林国际学院",),
        )
        self.assertEqual(
            classes,
            ({"major_name": "计算机科学与技术"},),
        )
        self.assertEqual(
            [name for name, _ in delegate.queries],
            ["academic_unit_names", "major_catalog_classes"],
        )

    def test_handoff_refusal_reasons_have_user_visible_messages(self):
        self.assertEqual(
            RUNNER.handoff_refusal_message(
                "READONLY_HANDOFF_EXPIRED"
            ),
            "原方案已更新或已过期，请重新发起修改。",
        )
        self.assertEqual(
            RUNNER.handoff_refusal_message(
                "READONLY_HANDOFF_STALE"
            ),
            "原方案已更新或已失效，请重新发起修改。",
        )
        self.assertEqual(
            RUNNER.handoff_refusal_message("RUN_FORBIDDEN"),
            "无法确认这次方案修改，请从当前报告重新发起。",
        )

    def test_cross_session_refusal_uses_generic_user_message(self):
        class _ConfirmLifecycle:
            async def ConfirmRunHandoff(self, command):
                raise RUNNER.RunLifecycleError(
                    "READONLY_HANDOFF_STALE"
                )

        case_id = "ri-047-boundary-cross-session"
        session_id = str(uuid4())

        async def execute():
            with (
                patch.object(
                    RUNNER,
                    "_seed_handoff_source",
                    new=AsyncMock(return_value=uuid4()),
                ),
                patch.object(
                    RUNNER,
                    "_revision_run_count",
                    new=AsyncMock(return_value=0),
                ),
            ):
                return await RUNNER._execute_confirm_case(
                    None,
                    _ConfirmLifecycle(),
                    dataset={},
                    case={"case_id": case_id},
                    binding={
                        "batch_id": "cross-session-regression",
                        "case_bindings": {
                            case_id: {"session_id": session_id},
                        },
                    },
                    principal_id="principal-cross-session",
                )

        outcome = RUNNER.asyncio.run(execute())

        self.assertEqual(
            outcome.answer,
            "无法确认这次方案修改，请从当前报告重新发起。",
        )

    def test_model_budget_reason_maps_to_public_eval_failure_reason(self):
        self.assertEqual(
            RUNNER._evaluation_failure_reason(
                "MODEL_BUDGET_EXHAUSTED"
            ),
            "BUDGET_EXHAUSTED",
        )
        self.assertEqual(
            RUNNER._evaluation_failure_reason(
                "READONLY_HANDOFF_EXPIRED"
            ),
            "READONLY_HANDOFF_EXPIRED",
        )

    def test_clarification_prompt_is_captured_for_review(self):
        interrupt = SimpleNamespace(
            payload={
                "question": (
                    "当前一次只能解释一个院校专业组，"
                    "请明确你想了解的专业组。"
                ),
            }
        )

        self.assertEqual(
            RUNNER._clarification_user_message(interrupt),
            "当前一次只能解释一个院校专业组，请明确你想了解的专业组。",
        )

    def test_trajectory_is_rebuilt_from_run_events_and_ledger(self):
        from app.run_lifecycle.report_explain_agent import (
            ReportToolTrace,
        )

        run_id = uuid4()
        trace = ReportToolTrace(
            tool_name="get_report_overview",
            candidate_ref="candidate:5001|（203）",
            status="OK",
            duration_ms=7,
            evidence_ids=(),
            arguments={"focus": "GENERAL"},
            decision_round=1,
        )
        event = {
            "event_seq": 1,
            "event_type": "PROGRESS",
            "stage": "EXPLAINING",
            "state_version": 2,
            "payload": trace.event_payload(
                principal_id="eval:test",
                run_id=str(run_id),
                step_no=1,
            ),
        }
        connection = _TrajectoryConnection(
            {
                "run_id": run_id,
                "session_id": uuid4(),
                "result_version": uuid4(),
                "release_id": "rel-test",
                "parent_result_version": uuid4(),
                "state": "SUCCEEDED",
                "stage": "EXPLAINING",
                "terminal_reason": "",
                "result_kind": "EXPLAIN_RESULT",
                "runtime_resolution": {
                    "effective_mode": "MIXED_READONLY",
                    "resolver_version": (
                        "readonly-inquiry-routing-v1"
                    ),
                },
            },
            (event,),
        )

        trajectory = RUNNER.asyncio.run(
            RUNNER._trajectory_from_run(
                connection,
                run_id=run_id,
                result_payload={"status": "ANSWERED"},
                ledger=SimpleNamespace(
                    model_calls=1,
                    provider_attempts=2,
                    cost_micro_cny=50,
                    tokens=120,
                ),
                latency_ms=900,
            )
        )

        self.assertEqual(
            trajectory["schema_version"],
            "agent-trajectory-v1",
        )
        self.assertEqual(
            [step["kind"] for step in trajectory["steps"]],
            [
                "MODE_RESOLVED",
                "PLAN_ACCEPTED",
                "TOOL_RETURNED",
                "ANSWER_COMPOSED",
            ],
        )
        self.assertEqual(trajectory["usage"]["tokens"], 120)
        self.assertEqual(
            trajectory["usage"]["provider_cost_micro_cny"],
            50,
        )


if __name__ == "__main__":
    unittest.main()
