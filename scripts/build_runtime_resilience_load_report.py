#!/usr/bin/env python3
"""汇总运行时韧性压测结果并生成 JSON 与中文报告。"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import subprocess
import sys


def load_report(path: Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"压测结果必须是对象: {path}")
    return payload


def git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def format_money(micro_usd: int) -> str:
    return f"${micro_usd / 1_000_000:.4f}"


def scenario_row(component: str, scenario: dict) -> str:
    latency = scenario.get("latency_ms") or {}
    queue = scenario.get("queue_wait_ms") or {}
    metrics = scenario.get("metrics") or {}
    queue_text = "—"
    if scenario.get("queue_peak"):
        queue_text = f"峰值 {scenario['queue_peak']}"
        if queue.get("samples"):
            queue_text += f" / 等待 P95 {queue.get('p95_ms', 0):.3f}ms"
    cost = metrics.get("settled_micro_usd")
    cost_text = format_money(int(cost)) if cost is not None else "—"
    return (
        f"| {component} | {scenario['name']} | "
        f"{scenario.get('requests', 0)} | "
        f"{scenario.get('successful', 0)} | "
        f"{scenario.get('expected_rejected', 0)} | "
        f"{scenario.get('unexpected_errors', 0)} | "
        f"{float(scenario.get('error_rate', 0)) * 100:.2f}% | "
        f"{float(latency.get('p95_ms', 0)):.3f}ms | "
        f"{float(latency.get('p99_ms', 0)):.3f}ms | "
        f"{queue_text} | {cost_text} | "
        f"{'通过' if scenario.get('passed') else '未通过'} |"
    )


def render_markdown(payload: dict) -> str:
    summary = payload["summary"]
    lines = [
        "# 运行时韧性完整压测报告",
        "",
        f"- 生成时间（UTC）：`{payload['generated_at']}`",
        f"- Git SHA：`{payload['git_sha'] or 'unknown'}`",
        "- 环境：隔离 PostgreSQL + miniredis + fake provider",
        "- 真实付费模型调用：否",
        "- 覆盖：正常并发、排队/容量拒绝、共享限流、账号/全站预算拒绝、熔断恢复、紧急停止",
        "",
        "## 结论",
        "",
        f"**{'通过' if payload['passed'] else '未通过'}**",
        "",
        f"- 请求总数：{summary['requests']}",
        f"- 成功：{summary['successful']}",
        f"- 预期拒绝：{summary['expected_rejected']}",
        f"- 意外失败：{summary['unexpected_errors']}",
        f"- 意外错误率：{summary['error_rate'] * 100:.2f}%",
        f"- 场景数：{summary['scenarios']}",
        "",
        "## 场景结果",
        "",
        "| 组件 | 场景 | 请求 | 成功 | 预期拒绝 | 意外失败 | 错误率 | P95 | P99 | 队列 | 费用 | 结论 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- |",
    ]
    for component in payload["components"]:
        for scenario in component.get("scenarios", []):
            lines.append(scenario_row(component["component"], scenario))
    if payload.get("findings"):
        lines.extend(["", "## 压测发现并已修复的问题", ""])
        for finding in payload["findings"]:
            lines.append(f"- {finding}")
    lines.extend(
        [
            "",
            "## 口径说明",
            "",
            "- `expected_rejected` 是压测主动触发且符合契约的限流、容量或预算拒绝，不计入意外错误率。",
            "- 延迟单位均为毫秒；P95/P99 使用 nearest-rank。",
            "- 费用来自 PostgreSQL 权威账本的实际结算金额；该轮 fake provider 成本仅用于验证记账一致性。",
            "- 正常场景包含 100 个有效成功样本；其他场景使用独立隔离 schema 运行，不修改 active release。",
            "- 报告中不包含账号密码、Cookie、模型密钥、真实 IP 或用户数据。",
            "",
        ]
    )
    return "\n".join(lines)


def build_payload(
    component_paths: list[tuple[str, Path]],
    findings: list[str],
) -> dict:
    components = [load_report(path) for _, path in component_paths]
    scenarios = [
        scenario
        for component in components
        for scenario in component.get("scenarios", [])
    ]
    requests = sum(int(item.get("requests", 0)) for item in scenarios)
    successful = sum(int(item.get("successful", 0)) for item in scenarios)
    expected_rejected = sum(
        int(item.get("expected_rejected", 0)) for item in scenarios
    )
    unexpected_errors = sum(
        int(item.get("unexpected_errors", 0)) for item in scenarios
    )
    passed = all(bool(item.get("passed")) for item in scenarios)
    return {
        "version": 1,
        "suite": "runtime-resilience-acceptance-load",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_sha": git_sha(),
        "passed": passed,
        "environment": {
            "mode": "isolated",
            "database": "PostgreSQL test database with isolated schemas",
            "redis": "miniredis",
            "provider": "fake provider",
            "real_paid_model": False,
            "os": platform.platform(),
            "architecture": platform.machine(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
        },
        "summary": {
            "scenarios": len(scenarios),
            "requests": requests,
            "successful": successful,
            "expected_rejected": expected_rejected,
            "unexpected_errors": unexpected_errors,
            "error_rate": (
                unexpected_errors / requests if requests else 0.0
            ),
        },
        "components": components,
        "findings": findings,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--llmgw", type=Path, required=True)
    parser.add_argument("--gateway", type=Path, required=True)
    parser.add_argument("--orchestrator", type=Path, required=True)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-md", type=Path, required=True)
    parser.add_argument("--finding", action="append", default=[])
    args = parser.parse_args()

    payload = build_payload(
        [
            ("llm_gateway", args.llmgw),
            ("gateway", args.gateway),
            ("orchestrator", args.orchestrator),
        ],
        args.finding,
    )
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    args.output_md.parent.mkdir(parents=True, exist_ok=True)
    args.output_md.write_text(
        render_markdown(payload),
        encoding="utf-8",
    )
    return 0 if payload["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
