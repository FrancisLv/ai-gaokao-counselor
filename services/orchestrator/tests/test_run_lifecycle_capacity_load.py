"""并发排队容量压测：真实 PostgreSQL 事务下验证队列上限与 claim 并发。"""
from __future__ import annotations

import asyncio
import json
import math
import os
from pathlib import Path
import time
from unittest.mock import patch

from run_lifecycle_support import RunLifecyclePostgresTest


def _latency_stats(values_ms: list[float]) -> dict[str, float | int]:
    if not values_ms:
        return {
            "samples": 0,
            "p50_ms": 0,
            "p95_ms": 0,
            "p99_ms": 0,
            "max_ms": 0,
        }
    ordered = sorted(values_ms)

    def percentile(fraction: float) -> float:
        rank = max(1, min(len(ordered), math.ceil(fraction * len(ordered))))
        return round(ordered[rank - 1], 3)

    return {
        "samples": len(ordered),
        "p50_ms": percentile(0.50),
        "p95_ms": percentile(0.95),
        "p99_ms": percentile(0.99),
        "max_ms": round(ordered[-1], 3),
    }


def _write_report(report: dict) -> None:
    raw_path = os.getenv("RUNTIME_LOAD_ORCHESTRATOR_REPORT", "").strip()
    if not raw_path:
        return
    path = Path(raw_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


class RuntimeCapacityLoadTests(RunLifecyclePostgresTest):
    async def test_concurrent_submit_queue_capacity_and_claim_wait(self) -> None:
        from app.run_lifecycle import (
            RunLifecycle,
            RunLifecycleError,
            StructuredProfileInput,
            SubmitRunCommand,
        )

        class ClaimOnlyLifecycle(RunLifecycle):
            def __init__(self, *args, **kwargs) -> None:
                super().__init__(*args, **kwargs)
                self.claimed: list[dict] = []

            async def _process_profile_run_in_attempt(self, run_id) -> None:
                conn = await self._connect(autocommit=True)
                try:
                    row = await self._claim_run(conn, run_id)
                    if row is not None:
                        self.claimed.append(dict(row))
                finally:
                    await conn.close()

        await self.seed_release()
        limits = {
            "ORCHESTRATOR_MAX_QUEUED_RUNS": "8",
            "ORCHESTRATOR_MAX_ACTIVE_RUNS_PER_PRINCIPAL": "100",
            "ORCHESTRATOR_MAX_ACTIVE_RUNS": "2",
        }
        with patch.dict(os.environ, limits, clear=False):
            lifecycle = RunLifecycle(self.dsn)
        self.addAsyncCleanup(lifecycle.close)

        requests = 32
        semaphore = asyncio.Semaphore(12)
        profile_input = StructuredProfileInput(
            province="湖南",
            application_year=2025,
            category="物理类",
            batch="本科批",
            score=600,
            subjects=("物理", "化学", "生物"),
        )

        async def submit(index: int) -> dict:
            async with semaphore:
                started = time.perf_counter()
                try:
                    receipt = await lifecycle.SubmitRun(
                        SubmitRunCommand(
                            principal_id=f"capacity-load-{index:03d}",
                            session_id=None,
                            task_kind="GENERATE_PLAN",
                            input=profile_input,
                            idempotency_key=f"capacity-load-{index:03d}",
                        )
                    )
                    return {
                        "latency_ms": (time.perf_counter() - started) * 1000,
                        "accepted": True,
                        "run_id": str(receipt.run_id),
                        "reason": "",
                        "unexpected": False,
                    }
                except RunLifecycleError as exc:
                    return {
                        "latency_ms": (time.perf_counter() - started) * 1000,
                        "accepted": False,
                        "run_id": "",
                        "reason": exc.reason,
                        "unexpected": exc.reason != "CAPACITY_EXCEEDED",
                    }
                except Exception:
                    return {
                        "latency_ms": (time.perf_counter() - started) * 1000,
                        "accepted": False,
                        "run_id": "",
                        "reason": "UNEXPECTED_EXCEPTION",
                        "unexpected": True,
                    }

        results = await asyncio.gather(
            *(submit(index) for index in range(requests))
        )
        accepted = [result for result in results if result["accepted"]]
        expected_rejected = [
            result
            for result in results
            if not result["accepted"]
            and result["reason"] == "CAPACITY_EXCEEDED"
        ]
        unexpected = [result for result in results if result["unexpected"]]

        conn = await self._connect()
        try:
            queued_before_claim = int(
                (
                    await (
                        await conn.execute(
                            "SELECT count(*)::int AS count FROM run "
                            "WHERE state = 'QUEUED'"
                        )
                    ).fetchone()
                )["count"]
            )
            total_runs = int(
                (
                    await (
                        await conn.execute(
                            "SELECT count(*)::int AS count FROM run"
                        )
                    ).fetchone()
                )["count"]
            )
            queued_run_ids = [
                row["run_id"]
                for row in await (
                    await conn.execute(
                        "SELECT run_id FROM run "
                        "WHERE state = 'QUEUED' "
                        "ORDER BY created_at, run_id"
                    )
                ).fetchall()
            ]
        finally:
            await conn.close()

        workers: list[ClaimOnlyLifecycle] = []
        with patch.dict(os.environ, limits, clear=False):
            for index in range(4):
                worker = ClaimOnlyLifecycle(
                    self.dsn,
                    worker_owner=f"capacity-load-worker-{index}",
                )
                workers.append(worker)
                self.addAsyncCleanup(worker.close)

        async def claim_one(
            worker: ClaimOnlyLifecycle,
            run_id,
        ) -> int:
            before = len(worker.claimed)
            await worker._process_profile_run_in_attempt(run_id)
            return len(worker.claimed) - before

        claim_counts = await asyncio.gather(
            *(
                claim_one(
                    workers[index % len(workers)],
                    run_id,
                )
                for index, run_id in enumerate(queued_run_ids)
            )
        )
        claimed_rows = [
            row
            for worker in workers
            for row in worker.claimed
        ]
        per_worker_counts = [
            sum(claim_counts[index::len(workers)])
            for index in range(len(workers))
        ]
        max_claims_per_worker = max(per_worker_counts, default=0)

        queue_wait_ms: list[float] = []
        for row in claimed_rows:
            created_at = row.get("created_at")
            started_at = row.get("active_execution_started_at")
            if created_at is not None and started_at is not None:
                queue_wait_ms.append(
                    max(0.0, (started_at - created_at).total_seconds() * 1000)
                )

        conn = await self._connect()
        try:
            queued_after_claim = int(
                (
                    await (
                        await conn.execute(
                            "SELECT count(*)::int AS count FROM run "
                            "WHERE state = 'QUEUED'"
                        )
                    ).fetchone()
                )["count"]
            )
            running_after_claim = int(
                (
                    await (
                        await conn.execute(
                            "SELECT count(*)::int AS count FROM run "
                            "WHERE state = 'RUNNING'"
                        )
                    ).fetchone()
                )["count"]
            )
        finally:
            await conn.close()

        distinct_accepted_runs = {
            result["run_id"] for result in accepted
        }
        passed = (
            not unexpected
            and len(accepted) == 8
            and len(expected_rejected) == 24
            and queued_before_claim == 8
            and total_runs == 8
            and len(distinct_accepted_runs) == 8
            and queued_after_claim == 6
            and running_after_claim == 2
            and len(claimed_rows) == 2
            and max_claims_per_worker <= 2
        )
        report = {
            "component": "orchestrator",
            "scenarios": [
                {
                    "name": "queue_capacity",
                    "description": (
                        "真实 PostgreSQL 下 12 并发提交 32 个生成任务，"
                        "全站队列上限 8、全局活跃执行上限 2。"
                    ),
                    "requests": requests,
                    "valid_samples": len(accepted) + len(expected_rejected),
                    "successful": len(accepted),
                    "expected_rejected": len(expected_rejected),
                    "unexpected_errors": len(unexpected),
                    "error_rate": len(unexpected) / requests,
                    "latency_ms": _latency_stats(
                        [result["latency_ms"] for result in results]
                    ),
                    "queue_peak": queued_before_claim,
                    "queue_wait_ms": _latency_stats(queue_wait_ms),
                    "provider_calls": 0,
                    "metrics": {
                        "total_runs_after_submit": total_runs,
                        "queued_before_claim": queued_before_claim,
                        "queued_after_claim": queued_after_claim,
                        "running_after_claim": running_after_claim,
                        "claimed_runs": len(claimed_rows),
                        "max_claims_per_worker": max_claims_per_worker,
                    },
                    "notes": [
                        "拒绝码：CAPACITY_EXCEEDED",
                        "所有允许的 run 均有唯一 run_id，无重复创建",
                        "8 个不同 run 并发 claim 时全局最多领取 2 个任务",
                    ],
                    "passed": passed,
                }
            ],
        }
        _write_report(report)
        self.assertTrue(
            passed,
            msg=(
                "并发排队压测未通过："
                f"accepted={len(accepted)}, rejected={len(expected_rejected)}, "
                f"queue_peak={queued_before_claim}, total_runs={total_runs}, "
                f"queued_after_claim={queued_after_claim}, "
                f"running_after_claim={running_after_claim}, "
                f"claimed={len(claimed_rows)}, "
                f"max_claims_per_worker={max_claims_per_worker}, "
                f"unexpected={unexpected}"
            ),
        )


if __name__ == "__main__":
    import unittest

    unittest.main()
