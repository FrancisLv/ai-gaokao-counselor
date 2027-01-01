#!/usr/bin/env python3
"""运行受控只读查询版本化评测并保存不可变 EvalRun。"""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
ORCHESTRATOR = ROOT / "services" / "orchestrator"
if str(ORCHESTRATOR) not in sys.path:
    sys.path.insert(0, str(ORCHESTRATOR))

from eval.readonly_inquiry_eval import (  # noqa: E402
    PHASE3_DATASET,
    ReadonlyInquiryCaseOutcome,
    ReadonlyInquiryEvalDataset,
    build_contract_stub_outcomes,
    build_readonly_inquiry_eval_run,
    evaluate_readonly_inquiry_cases,
    load_readonly_inquiry_eval_dataset,
    parse_readonly_inquiry_outcome,
    verify_readonly_inquiry_eval_run,
)
from eval.agent_trajectory_eval import (  # noqa: E402
    AGENT_FAULT_INJECTED_DATASET,
)


DEFAULT_DATASET = (
    ROOT / "data" / "golden" / PHASE3_DATASET
)
SOURCE_FILES = (
    "api/gateway/v1/gateway.proto",
    "api/orchestrator/v1/orchestrator.proto",
    "data/golden/readonly-inquiry-policy-hunan-2025-v0.1.0-draft/manifest.json",
    "data/golden/readonly-inquiry-hunan-2025-v0.1.0-draft/manifest.json",
    "data/golden/readonly-inquiry-hunan-2025-v0.1.0/manifest.json",
    "data/golden/readonly-inquiry-hunan-2025-v0.2.0-draft/manifest.json",
    "data/golden/readonly-inquiry-hunan-2025-v0.3.0-draft/manifest.json",
    "data/golden/readonly-inquiry-hunan-2025-v0.3.1-draft/manifest.json",
    "data/golden/readonly-inquiry-hunan-2025-v0.3.2-draft/manifest.json",
    "scripts/build_readonly_inquiry_eval_datasets.py",
    "scripts/build_readonly_inquiry_v020_dataset.py",
    "scripts/build_readonly_inquiry_v030_dataset.py",
    "scripts/build_readonly_inquiry_v031_dataset.py",
    "scripts/build_readonly_inquiry_v032_dataset.py",
    "scripts/build_agent_trajectory_eval_datasets.py",
    "scripts/run_readonly_inquiry_eval.py",
    "scripts/run_readonly_inquiry_real_eval.py",
    "services/orchestrator/app/run_lifecycle/trajectory.py",
    "services/orchestrator/app/run_lifecycle/policy_answer.py",
    "services/orchestrator/app/run_lifecycle/policy_answer_routing.py",
    "services/orchestrator/app/run_lifecycle/readonly_inquiry.py",
    "services/orchestrator/app/run_lifecycle/report_explanation.py",
    "services/orchestrator/app/run_lifecycle/report_explain_agent.py",
    "services/orchestrator/app/run_lifecycle/service.py",
    "services/orchestrator/eval/eval_run.py",
    "services/orchestrator/eval/agent_trajectory_faults.py",
    "services/orchestrator/eval/agent_trajectory_eval.py",
    "services/orchestrator/eval/readonly_inquiry_eval.py",
)


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description="运行受控只读查询版本化评测集"
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET,
    )
    parser.add_argument("--output", type=Path, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--fixture",
        action="store_true",
        help=(
            "生成 CONTRACT_STUB 产物；只验证契约与门禁，"
            "不代表真实模型质量"
        ),
    )
    source.add_argument(
        "--outcomes",
        type=Path,
        help="已授权执行器导出的逐例 REAL_MODEL outcomes JSONL",
    )
    source.add_argument(
        "--fault-injected",
        action="store_true",
        help=(
            "运行 TEST-only 故障注入 harness；不代表真实模型"
            "回答质量"
        ),
    )
    parser.add_argument(
        "--environment",
        default="offline-local",
    )
    parser.add_argument(
        "--hardware-profile",
        default=platform.platform(),
    )
    parser.add_argument("--git-sha")
    parser.add_argument(
        "--cost-limit-micro-cny",
        type=int,
        default=0,
    )
    parser.add_argument(
        "--cost-confirmed-by",
        default="",
    )
    parser.add_argument(
        "--cost-confirmed-at",
        default="",
    )
    parser.add_argument(
        "--dsn",
        help="可选：把 EvalRun 写入不可变 eval_run_record",
    )
    parser.add_argument(
        "--review-output",
        type=Path,
        help="可选：生成中文人工审阅稿（不覆盖已有文件）",
    )
    parser.add_argument(
        "--baseline-signoff-output",
        type=Path,
        help="可选：生成 Agent 轨迹基线签核文件",
    )
    parser.add_argument(
        "--reviewer",
        default="",
        help="基线签核人（配合 --baseline-signoff-output）",
    )
    parser.add_argument(
        "--reviewed-at",
        default="",
        help="ISO-8601 基线签核时间（含时区）",
    )
    return parser.parse_args(argv)


def git_value(*args: str) -> str:
    return subprocess.check_output(
        ("git", "-C", str(ROOT), *args),
        text=True,
    ).strip()


def source_tree_sha256() -> str:
    digest = hashlib.sha256()
    for relative_path in SOURCE_FILES:
        digest.update(relative_path.encode("utf-8"))
        digest.update(b"\0")
        digest.update((ROOT / relative_path).read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def load_outcomes(
    path: Path,
    dataset: ReadonlyInquiryEvalDataset,
) -> dict[str, ReadonlyInquiryCaseOutcome]:
    try:
        payloads = [
            json.loads(line)
            for line in path.read_text(
                encoding="utf-8"
            ).splitlines()
            if line.strip()
        ]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(
            "outcomes file is unreadable or invalid JSONL"
        ) from exc
    expected_ids = {
        str(case["case_id"]) for case in dataset.cases
    }
    outcomes: dict[str, ReadonlyInquiryCaseOutcome] = {}
    for payload in payloads:
        outcome = parse_readonly_inquiry_outcome(payload)
        if outcome.case_id in outcomes:
            raise ValueError(
                f"duplicate outcome case_id: {outcome.case_id}"
            )
        outcomes[outcome.case_id] = outcome
    actual_ids = set(outcomes)
    if actual_ids != expected_ids:
        missing = sorted(expected_ids - actual_ids)
        extra = sorted(actual_ids - expected_ids)
        raise ValueError(
            "outcomes do not match dataset: "
            f"missing={missing}, extra={extra}"
        )
    return outcomes


def write_immutable_json(
    path: Path,
    payload: dict[str, Any],
) -> None:
    rendered = _render_json(payload)
    if path.exists():
        existing_bytes = path.read_bytes()
        try:
            existing = json.loads(
                existing_bytes.decode("utf-8")
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                "refusing to overwrite immutable evaluation artifact"
            ) from exc
        if (
            existing_bytes == _render_json(existing)
            and existing.get("eval_run_id")
            == payload.get("eval_run_id")
            and _without_generated_at(existing)
            == _without_generated_at(payload)
        ):
            return
        raise RuntimeError(
            "refusing to overwrite immutable evaluation artifact"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(rendered)


def write_immutable_text(
    path: Path,
    content: bytes,
) -> None:
    if path.exists():
        if path.read_bytes() == content:
            return
        raise RuntimeError(
            "refusing to overwrite immutable review artifact"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(content)


def _render_json(payload: dict[str, Any]) -> bytes:
    return (
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


def _without_generated_at(
    payload: dict[str, Any],
) -> dict[str, Any]:
    return {
        key: value
        for key, value in payload.items()
        if key != "generated_at"
    }


def _cost_authorization(
    args,
    generated_at: str,
) -> dict[str, Any] | None:
    if args.cost_limit_micro_cny < 0:
        raise ValueError(
            "cost_limit_micro_cny cannot be negative"
        )
    if bool(args.cost_limit_micro_cny) != bool(
        args.cost_confirmed_by.strip()
    ):
        raise ValueError(
            "费用上限与 confirmed_by 必须同时提供"
        )
    if args.cost_limit_micro_cny <= 0:
        if args.cost_confirmed_at.strip():
            raise ValueError(
                "未提供费用上限时不能填写 confirmed_at"
            )
        return None
    confirmed_at = (
        args.cost_confirmed_at.strip()
        or generated_at
    )
    try:
        datetime.fromisoformat(confirmed_at)
    except ValueError as exc:
        raise ValueError(
            "cost_confirmed_at must be ISO-8601"
        ) from exc
    return {
        "confirmed_at": confirmed_at,
        "confirmed_by": args.cost_confirmed_by.strip(),
        "cost_limit_micro_cny": (
            args.cost_limit_micro_cny
        ),
    }


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
        dataset = load_readonly_inquiry_eval_dataset(
            args.dataset
        )
        if (
            dataset.manifest.get("dataset_version")
            == AGENT_FAULT_INJECTED_DATASET
            and not args.fault_injected
        ):
            raise ValueError(
                "fault-injected dataset requires "
                "--fault-injected"
            )
        if args.fault_injected:
            if (
                dataset.manifest.get("dataset_version")
                != AGENT_FAULT_INJECTED_DATASET
            ):
                raise ValueError(
                    "--fault-injected only accepts the "
                    "fault-injected dataset"
                )
            from eval.agent_trajectory_faults import (
                build_fault_injected_outcomes,
            )

            execution_mode = "FAULT_INJECTED"
            outcomes = build_fault_injected_outcomes(
                dataset
            )
        else:
            execution_mode = (
                "CONTRACT_STUB"
                if args.fixture
                else "REAL_MODEL"
            )
            outcomes = (
                build_contract_stub_outcomes(dataset)
                if args.fixture
                else load_outcomes(args.outcomes, dataset)
            )
        generated_at = (
            datetime.now(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
        )
        authorization = _cost_authorization(
            args,
            generated_at,
        )
        report = evaluate_readonly_inquiry_cases(
            dataset,
            outcomes,
            execution_mode=execution_mode,
            cost_authorization=authorization,
        )
        contract = dataset.manifest["contract_identity"]
        git_sha = args.git_sha or git_value(
            "rev-parse", "HEAD"
        )
        dirty = bool(
            git_value(
                "status",
                "--porcelain",
                "--untracked-files=no",
            )
        )
        payload = build_readonly_inquiry_eval_run(
            dataset,
            report,
            run_identity={
                "git_sha": git_sha,
                "source_tree_sha256": source_tree_sha256(),
                "worktree_dirty": dirty,
                "release_id": dataset.manifest["release_id"],
                "environment": args.environment,
                "hardware_profile": args.hardware_profile,
                "python_version": platform.python_version(),
                **contract,
            },
            generated_at=generated_at,
            cost_authorization=authorization,
        )
        verify_readonly_inquiry_eval_run(payload)
        write_immutable_json(args.output, payload)
        if args.review_output is not None:
            from eval.agent_trajectory_eval import (
                render_trajectory_review_markdown,
            )

            write_immutable_text(
                args.review_output,
                render_trajectory_review_markdown(
                    dataset,
                    outcomes,
                ),
            )
        if args.baseline_signoff_output is not None:
            from eval.agent_trajectory_eval import (
                build_agent_trajectory_baseline_signoff,
            )

            signoff = (
                build_agent_trajectory_baseline_signoff(
                    payload,
                    reviewer=args.reviewer,
                    reviewed_at=args.reviewed_at,
                )
            )
            write_immutable_json(
                args.baseline_signoff_output,
                signoff,
            )
        persisted = ""
        if args.dsn:
            from eval.eval_run import persist_eval_run

            record, replayed = asyncio.run(
                persist_eval_run(args.dsn, payload)
            )
            persisted = (
                f" persisted={record.eval_run_id}"
                f" replayed={str(replayed).lower()}"
            )
        print(
            f"eval_run_id={payload['eval_run_id']} "
            f"hard_gate={payload['hard_gate_status']} "
            f"release_gate={payload['release_gate_status']} "
            f"output={args.output}{persisted}"
        )
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
