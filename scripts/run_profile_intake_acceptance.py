"""在隔离环境中执行已签字的自然语言画像语义集。

该脚本只应在专用验收库运行。默认拒绝执行真实调用；必须显式传入
``--execute-real`` 才会产生模型费用。
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any
from uuid import UUID

import grpc
import psycopg
from psycopg.rows import dict_row

from app.run_lifecycle import (
    NaturalLanguageAnswer,
    NaturalLanguageInput,
    ResumeRunCommand,
    RunLifecycle,
    SubmitRunCommand,
)
from app.run_lifecycle.intake import GrpcIntakeParser, IntakeRequest
from eval.currency_compat import legacy_usd_micro_to_cny_micro

PRINCIPAL_ID = "profile-intake-acceptance-20261206"
TERMINAL_STATES = {"SUCCEEDED", "FAILED", "EXPIRED", "CANCELLED"}
EXPECTED_RELEASE_ID = "rel_profile_intake_acceptance_v4_20261206"
EXPECTED_DATASET_VERSION = "profile-intake-hunan-2025-v0.1.0"
PER_TURN_COST_LIMIT_MICRO_CNY = 306_900
PER_TURN_TOKEN_LIMIT = 50_000


class AcceptanceParser:
    """给故障用例注入确定性失败，其余轮次使用真实 Gateway。"""

    def __init__(self, channel: grpc.aio.Channel) -> None:
        self._real = GrpcIntakeParser(channel)
        self.fault: str | None = None

    async def parse(self, request: IntakeRequest) -> dict[str, Any]:
        if self.fault == "PROVIDER_TIMEOUT":
            raise TimeoutError("acceptance timeout injection")
        if self.fault == "BUDGET_EXCEEDED":
            raise grpc.aio.AioRpcError(
                grpc.StatusCode.FAILED_PRECONDITION,
                (),
                (),
                "BUDGET_EXCEEDED",
            )
        if self.fault == "NON_WHITELIST_PATCH":
            return {"rank": 1}
        return await self._real.parse(request)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--llm-gateway", default="127.0.0.1:19001")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("data/golden/profile-intake-hunan-2025-v0.1.0/cases.json"),
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("data/golden/profile-intake-hunan-2025-v0.1.0/manifest.json"),
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--release-id", default=EXPECTED_RELEASE_ID)
    parser.add_argument("--run-label", default="acceptance-20261206")
    parser.add_argument("--provider-attempt-limit", type=int)
    parser.add_argument("--case-id", action="append", default=[])
    parser.add_argument("--execute-real", action="store_true")
    parser.add_argument("--preflight-only", action="store_true")
    return parser.parse_args()


def load_dataset(dataset_path: Path, manifest_path: Path) -> tuple[dict, dict]:
    cases_bytes = dataset_path.read_bytes()
    dataset = json.loads(cases_bytes)
    manifest = json.loads(manifest_path.read_text())
    if dataset.get("dataset_version") != EXPECTED_DATASET_VERSION:
        raise SystemExit("不是预期的签字语义集版本")
    if dataset.get("owner_status") != "SIGNED_OFF":
        raise SystemExit("语义集尚未签字")
    if manifest.get("owner_status") != "SIGNED_OFF" or not manifest.get("immutable"):
        raise SystemExit("manifest 不是不可变签字版本")
    if manifest.get("dataset_sha256") != hashlib.sha256(cases_bytes).hexdigest():
        raise SystemExit("数据集 hash 与 manifest 不一致")
    if manifest.get("case_count") != len(dataset.get("cases", ())):
        raise SystemExit("用例数量与 manifest 不一致")
    return dataset, manifest


async def verify_fixture(conn, dataset: dict, release_id: str) -> None:
    release = await (
        await conn.execute(
            """
            SELECT status, revoked_at, manifest
            FROM release
            WHERE release_id = %s
            """,
            (release_id,),
        )
    ).fetchone()
    if release is None or release["status"] != "PUBLISHED" or release["revoked_at"] is not None:
        raise SystemExit("验收 release 未发布或已撤销")
    if release["manifest"].get("kind") != "HISTORICAL_DEMO":
        raise SystemExit("验收 release manifest 类型错误")
    prompt = await (
        await conn.execute(
            """
            SELECT 1 FROM llm_prompt_template
            WHERE release_id = %s
              AND prompt_template_key = 'historical_profile_intake'
              AND prompt_template_version = 'v4'
            """,
            (release_id,),
        )
    ).fetchone()
    schema = await (
        await conn.execute(
            """
            SELECT 1 FROM llm_response_schema
            WHERE release_id = %s
              AND response_schema_key = 'historical_profile_intake_v4'
              AND response_schema_version = 'v4'
            """,
            (release_id,),
        )
    ).fetchone()
    if prompt is None or schema is None:
        raise SystemExit("画像 v2 Prompt/Schema 未注册")
    fixture = dataset["fixture_requirements"]
    scope = fixture["scope"]
    rows = await (
        await conn.execute(
            """
            SELECT DISTINCT major_name
            FROM enrollment_plan
            WHERE province = %s
              AND year = %s
              AND category = %s
              AND batch = %s
              AND major_name = ANY(%s)
            """,
            (
                scope["province"],
                scope["application_year"],
                scope["category"],
                scope["batch"],
                fixture["required_major_names"],
            ),
        )
    ).fetchall()
    actual = {row["major_name"] for row in rows}
    if actual != set(fixture["required_major_names"]):
        raise SystemExit(
            f"fixture 专业不完整: expected={fixture['required_major_names']} actual={sorted(actual)}"
        )


async def set_session_budget(conn, session_id: UUID, turn_count: int) -> None:
    cost_limit = PER_TURN_COST_LIMIT_MICRO_CNY * max(1, turn_count)
    token_limit = PER_TURN_TOKEN_LIMIT * max(1, turn_count)
    await conn.execute(
        """
        INSERT INTO llm_budget_scope (
            principal_id, session_id, token_limit, cost_limit_micro_cny
        )
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (principal_id, session_id) DO NOTHING
        """,
        (PRINCIPAL_ID, session_id, token_limit, cost_limit),
    )


async def acceptance_budget(conn) -> dict[str, int]:
    cost = await (
        await conn.execute(
            """
            SELECT
                COALESCE(SUM(COALESCE(actual_cost_micro_cny, reserved_cost_micro_cny)), 0) AS cost,
                COUNT(*) FILTER (WHERE status = 'PARTIAL_UNKNOWN') AS unknown_count
            FROM llm_logical_call
            WHERE principal_id = %s
            """,
            (PRINCIPAL_ID,),
        )
    ).fetchone()
    attempts = await (
        await conn.execute(
            """
            SELECT COUNT(*) AS count
            FROM llm_provider_attempt attempt
            JOIN llm_logical_call call
              ON call.logical_call_pk = attempt.logical_call_pk
            WHERE call.principal_id = %s
            """,
            (PRINCIPAL_ID,),
        )
    ).fetchone()
    return {
        "provider_attempts": int(attempts["count"]),
        "cost_micro_cny": int(cost["cost"]),
        "unknown_count": int(cost["unknown_count"]),
    }


async def provider_attempts_for_run(conn, run_id: UUID) -> int:
    row = await (
        await conn.execute(
            """
            SELECT COUNT(*) AS count
            FROM llm_provider_attempt attempt
            JOIN llm_logical_call call
              ON call.logical_call_pk = attempt.logical_call_pk
            WHERE call.run_id = %s
            """,
            (run_id,),
        )
    ).fetchone()
    return int(row["count"])


async def settle_run(lifecycle: RunLifecycle, run_id: UUID) -> Any:
    view = await lifecycle.GetRun(principal_id=PRINCIPAL_ID, run_id=run_id)
    for _ in range(50):
        if view.state == "WAITING_HITL" or view.state in TERMINAL_STATES:
            return view
        await lifecycle.run_due_work_once()
        view = await lifecycle.GetRun(principal_id=PRINCIPAL_ID, run_id=run_id)
        await asyncio.sleep(0.1)
    raise RuntimeError(f"run 未在限定轮次内进入 HITL/终态: {run_id}")


def field_values(fields: dict[str, Any]) -> dict[str, Any]:
    return {
        key: field.get("value")
        for key, field in fields.items()
        if isinstance(field, dict)
    }


def is_empty(value: Any) -> bool:
    return value is None or value == "" or value == []


def actual_gate(view: Any) -> str:
    if view.current_interrupt is None:
        return view.state
    parse_view = view.current_interrupt.payload.get("intake_parse") or {}
    if parse_view.get("status") == "FORM_REQUIRED":
        return "FORM_REQUIRED"
    return view.current_interrupt.kind


def issue_ids(parse_view: dict[str, Any]) -> set[str]:
    return {
        str(issue.get("issue_id"))
        for issue in parse_view.get("issues", ())
        if isinstance(issue, dict) and issue.get("issue_id")
    }


async def assert_turn(
    *,
    conn,
    view: Any,
    expected: dict[str, Any],
    previous_profile_version: str | None,
    previous_issue_ids: set[str],
) -> tuple[str | None, set[str], list[str]]:
    failures: list[str] = []
    gate = actual_gate(view)
    fields = field_values((view.current_interrupt.payload.get("fields") if view.current_interrupt else {}) or {})
    parse_view = (
        (view.current_interrupt.payload.get("intake_parse") or {})
        if view.current_interrupt
        else {}
    )
    profile_version = (
        str(view.current_interrupt.payload.get("profile_version"))
        if view.current_interrupt
        else None
    )
    current_issue_ids = issue_ids(parse_view)
    findings = {
        str(item.get("code"))
        for item in (view.current_interrupt.payload.get("findings") or ())
        if isinstance(item, dict)
    } if view.current_interrupt else set()

    if expected.get("gate") != gate:
        failures.append(f"gate expected={expected.get('gate')} actual={gate}")
    if "must_confirm" in expected and expected["must_confirm"] != (gate == "PROFILE_CONFIRM"):
        failures.append(
            f"must_confirm expected={expected['must_confirm']} actual={gate == 'PROFILE_CONFIRM'}"
        )
    for key, value in expected.get("fields", {}).items():
        if fields.get(key) != value:
            failures.append(f"field {key} expected={value!r} actual={fields.get(key)!r}")
    for key in expected.get("must_not_set", ()): 
        if not is_empty(fields.get(key)):
            failures.append(f"field {key} must not be set, actual={fields.get(key)!r}")
    for key, assertion in expected.get("field_state_assertions", {}).items():
        field = (
            view.current_interrupt.payload.get("fields", {}).get(key, {})
            if view.current_interrupt
            else {}
        )
        for attr, value in assertion.items():
            if field.get(attr) != value:
                failures.append(
                    f"field state {key}.{attr} expected={value!r} actual={field.get(attr)!r}"
                )
    for code in expected.get("finding_codes_contains", ()):
        if code not in findings:
            failures.append(f"missing finding code {code}, actual={sorted(findings)}")
    for issue_expectation in expected.get("pending_issues_contains", ()):
        kind = issue_expectation["kind"]
        text_fragment = issue_expectation["text_contains"]
        matched = any(
            issue.get("kind") == kind and text_fragment in str(issue.get("text", ""))
            for issue in parse_view.get("issues", ())
            if isinstance(issue, dict)
        )
        if not matched:
            failures.append(
                f"missing pending issue kind={kind} text_contains={text_fragment!r}"
            )
    if expected.get("same_issue_id_as_previous") and not (current_issue_ids & previous_issue_ids):
        failures.append("no pending issue ID survived from the previous turn")
    if expected.get("pending_issues_empty") and current_issue_ids:
        failures.append(f"pending issues should be empty, actual={sorted(current_issue_ids)}")
    for text in expected.get("unsupported_requirements_contains", ()):
        actual = parse_view.get("unsupported_requirements", ())
        if not any(text in str(item) for item in actual):
            failures.append(f"missing unsupported requirement containing {text!r}")
    if expected.get("new_revision_required") and profile_version == previous_profile_version:
        failures.append("profile revision did not change")
    if expected.get("full_profile_snapshot"):
        required = {"province", "application_year", "category", "batch", "score", "subjects"}
        missing = sorted(required - {key for key, value in fields.items() if not is_empty(value)})
        if missing:
            failures.append(f"full profile snapshot missing fields={missing}")
    attempts = await provider_attempts_for_run(conn, view.run_id)
    if "provider_attempt_count" in expected and attempts != expected["provider_attempt_count"]:
        failures.append(
            f"provider attempts expected={expected['provider_attempt_count']} actual={attempts}"
        )
    return profile_version, current_issue_ids, failures


async def run_case(
    *,
    lifecycle: RunLifecycle,
    parser: AcceptanceParser,
    conn,
    case: dict[str, Any],
    budget: dict[str, Any],
    run_label: str,
) -> dict[str, Any]:
    case_id = case["id"]
    turns = case["turns"]
    parser.fault = case.get("fault")
    receipt = await lifecycle.SubmitRun(
        SubmitRunCommand(
            principal_id=PRINCIPAL_ID,
            session_id=None,
            task_kind="GENERATE_PLAN",
            input=NaturalLanguageInput(turns[0]["text"]),
            idempotency_key=f"{run_label}:{case_id}:submit",
            user_message=turns[0]["text"],
        )
    )
    await set_session_budget(conn, receipt.session_id, len(turns))
    record: dict[str, Any] = {
        "case_id": case_id,
        "scenario": case["scenario"],
        "run_label": run_label,
        "execution_mode": "FAULT_INJECTION" if case.get("fault") else "REAL_PROVIDER",
        "run_id": str(receipt.run_id),
        "session_id": str(receipt.session_id),
        "turns": [],
        "status": "PASS",
    }
    previous_profile_version: str | None = None
    previous_issue_ids: set[str] = set()
    view = None
    for index, turn in enumerate(turns):
        before = await acceptance_budget(conn)
        if before["provider_attempts"] >= budget["provider_attempt_limit"]:
            record["status"] = "NOT_RUN_BUDGET_STOP"
            record["stop_reason"] = "PROVIDER_ATTEMPT_LIMIT"
            break
        if before["cost_micro_cny"] >= budget["cost_limit_micro_cny"]:
            record["status"] = "NOT_RUN_BUDGET_STOP"
            record["stop_reason"] = "COST_LIMIT"
            break
        if before["unknown_count"]:
            record["status"] = "NOT_RUN_BUDGET_STOP"
            record["stop_reason"] = "PARTIAL_UNKNOWN_COST"
            break

        if index > 0:
            if (
                view is None
                or view.current_interrupt is None
                or view.current_interrupt.kind not in {"INTAKE_ASK", "PROFILE_CONFIRM"}
            ):
                raise RuntimeError(f"{case_id} 第 {index + 1} 轮没有可恢复中断")
            await lifecycle.ResumeRun(
                ResumeRunCommand(
                    principal_id=PRINCIPAL_ID,
                    run_id=view.run_id,
                    interrupt_id=view.current_interrupt.interrupt_id,
                    expected_state_version=view.state_version,
                    profile_version=UUID(
                        view.current_interrupt.payload["profile_version"]
                    ),
                    answer=NaturalLanguageAnswer(turn["text"]),
                    idempotency_key=f"{run_label}:{case_id}:turn:{index + 1}",
                )
            )
        started = time.monotonic()
        view = await settle_run(lifecycle, receipt.run_id)
        previous_profile_version, previous_issue_ids, failures = await assert_turn(
            conn=conn,
            view=view,
            expected=turn["expected"],
            previous_profile_version=previous_profile_version,
            previous_issue_ids=previous_issue_ids,
        )
        attempts = await provider_attempts_for_run(conn, receipt.run_id)
        record["turns"].append({
            "turn": index + 1,
            "text": turn["text"],
            "actual_gate": actual_gate(view),
            "profile_version": previous_profile_version,
            "provider_attempts": attempts,
            "latency_ms": round((time.monotonic() - started) * 1000),
            "failures": failures,
        })
        if failures:
            record["status"] = "FAIL"
            break

    after = await acceptance_budget(conn)
    record["budget"] = {
        **after,
        "cost_cny": round(after["cost_micro_cny"] / 1_000_000, 4),
    }
    parser.fault = None
    return record


async def main_async(args: argparse.Namespace) -> int:
    dataset, manifest = load_dataset(args.dataset, args.manifest)
    if not args.execute_real and not args.preflight_only:
        raise SystemExit("拒绝执行：必须显式传入 --execute-real")
    if args.output.exists():
        raise SystemExit(f"输出文件已存在，不覆盖历史验收记录: {args.output}")
    budget = dict(dataset["budget"])
    if "cost_limit_micro_cny" not in budget:
        if "cost_limit_cny" in budget:
            budget["cost_limit_micro_cny"] = round(
                float(budget["cost_limit_cny"]) * 1_000_000
            )
        elif "cost_limit_micro_usd" in budget:
            budget["cost_limit_micro_cny"] = (
                legacy_usd_micro_to_cny_micro(
                    budget["cost_limit_micro_usd"]
                )
            )
    budget.pop("cost_limit_micro_usd", None)
    budget.pop("cny_per_usd", None)
    if args.provider_attempt_limit is not None:
        if args.provider_attempt_limit <= 0:
            raise SystemExit("provider attempt limit 必须为正数")
        budget["provider_attempt_limit"] = args.provider_attempt_limit

    conn = await psycopg.AsyncConnection.connect(
        args.dsn,
        row_factory=dict_row,
        autocommit=True,
    )
    try:
        await verify_fixture(conn, dataset, args.release_id)
        selected_cases = dataset["cases"]
        if args.case_id:
            requested = set(args.case_id)
            selected_cases = [
                case for case in dataset["cases"] if case["id"] in requested
            ]
            missing = requested - {case["id"] for case in selected_cases}
            if missing:
                raise SystemExit(f"未知 case_id: {sorted(missing)}")
        if args.preflight_only:
            print(json.dumps({
                "status": "PREFLIGHT_OK",
                "dataset_version": dataset["dataset_version"],
                "release_id": args.release_id,
                "cases": len(selected_cases),
                "turns": sum(len(case["turns"]) for case in selected_cases),
                "budget": budget,
            }, ensure_ascii=False))
            return 0
        channel = grpc.aio.insecure_channel(args.llm_gateway)
        parser = AcceptanceParser(channel)
        lifecycle = RunLifecycle(
            args.dsn,
            historical_demo_release_id=args.release_id,
            intake_parser=parser,
        )
        results = []
        try:
            for case in selected_cases:
                try:
                    result = await run_case(
                        lifecycle=lifecycle,
                        parser=parser,
                        conn=conn,
                        case=case,
                        budget=budget,
                        run_label=args.run_label,
                    )
                except Exception as exc:
                    result = {
                        "case_id": case["id"],
                        "scenario": case["scenario"],
                        "status": "ERROR",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                results.append(result)
                print(json.dumps(result, ensure_ascii=False))
                if result["status"] in {"ERROR", "NOT_RUN_BUDGET_STOP"}:
                    break
        finally:
            await lifecycle.close()
            await channel.close()
    finally:
        await conn.close()

    report = {
        "dataset_version": dataset["dataset_version"],
        "dataset_sha256": manifest["dataset_sha256"],
        "release_id": args.release_id,
        "run_label": args.run_label,
        "started_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "limits": budget,
        "results": results,
        "summary": {
            "total": len(results),
            "pass": sum(item["status"] == "PASS" for item in results),
            "fail": sum(item["status"] == "FAIL" for item in results),
            "error": sum(item["status"] == "ERROR" for item in results),
            "not_run": sum(item["status"] == "NOT_RUN_BUDGET_STOP" for item in results),
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0 if report["summary"]["fail"] == 0 and report["summary"]["error"] == 0 else 1


def main() -> int:
    args = parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    sys.exit(main())
