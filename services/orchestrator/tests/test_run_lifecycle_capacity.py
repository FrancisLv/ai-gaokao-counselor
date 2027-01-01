from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from app.run_lifecycle import RunLifecycleError, SubmitRunCommand


class _Result:
    def __init__(self, count: int) -> None:
        self._count = count

    async def fetchone(self):
        return {"count": self._count}


class _Connection:
    def __init__(self, *, queued: int, active: int) -> None:
        self.queued = queued
        self.active = active

    async def execute(self, query: str, params=None):
        if "state = 'QUEUED'" in query and "principal_id" not in query:
            return _Result(self.queued)
        if "principal_id" in query:
            return _Result(self.active)
        raise AssertionError(query)


class RuntimeCapacityTests(unittest.IsolatedAsyncioTestCase):
    async def test_global_queue_limit_rejects_before_run_insert(self) -> None:
        from app.run_lifecycle import RunLifecycle

        with patch.dict(
            os.environ,
            {
                "ORCHESTRATOR_MAX_QUEUED_RUNS": "2",
                "ORCHESTRATOR_MAX_ACTIVE_RUNS_PER_PRINCIPAL": "5",
                "ORCHESTRATOR_MAX_ACTIVE_RUNS": "1",
            },
            clear=False,
        ):
            lifecycle = RunLifecycle("postgresql://unused")
        command = SubmitRunCommand(
            principal_id="principal-capacity",
            session_id=None,
            task_kind="GENERATE_PLAN",
            input=None,
            idempotency_key="capacity-global",
        )
        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle._enforce_runtime_capacity(
                _Connection(queued=2, active=0),
                command,
            )
        self.assertEqual(raised.exception.reason, "CAPACITY_EXCEEDED")
        await lifecycle.close()

    async def test_principal_active_limit_rejects(self) -> None:
        from app.run_lifecycle import RunLifecycle

        with patch.dict(
            os.environ,
            {
                "ORCHESTRATOR_MAX_QUEUED_RUNS": "10",
                "ORCHESTRATOR_MAX_ACTIVE_RUNS_PER_PRINCIPAL": "1",
                "ORCHESTRATOR_MAX_ACTIVE_RUNS": "1",
            },
            clear=False,
        ):
            lifecycle = RunLifecycle("postgresql://unused")
        command = SubmitRunCommand(
            principal_id="principal-capacity",
            session_id=None,
            task_kind="GENERATE_PLAN",
            input=None,
            idempotency_key="capacity-principal",
        )
        with self.assertRaises(RunLifecycleError) as raised:
            await lifecycle._enforce_runtime_capacity(
                _Connection(queued=0, active=1),
                command,
            )
        self.assertEqual(raised.exception.reason, "CAPACITY_EXCEEDED")
        await lifecycle.close()


if __name__ == "__main__":
    unittest.main()
