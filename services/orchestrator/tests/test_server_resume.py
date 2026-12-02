"""Orchestrator ResumeRun protobuf 到领域答案的转换。"""

from __future__ import annotations

from unittest import IsolatedAsyncioTestCase
from uuid import UUID

from api.orchestrator.v1 import orchestrator_pb2 as pb


class _Context:
    @staticmethod
    def invocation_metadata():
        return (("x-principal-id", "principal-test"),)


class _Lifecycle:
    def __init__(self) -> None:
        self.command = None

    async def ResumeRun(self, command):
        from app.run_lifecycle import RunReceipt

        self.command = command
        return RunReceipt(
            accepted=True,
            reason=None,
            run_id=command.run_id,
            session_id=UUID("00000000-0000-0000-0000-000000000002"),
            state="QUEUED",
            stage="ELIGIBILITY_BACKFILL",
            state_version=command.expected_state_version + 1,
            first_event_seq=1,
        )


class ResumeRunConversionTests(IsolatedAsyncioTestCase):
    async def test_answer_fields_are_converted_from_the_nested_map(self):
        from app.server import OrchestratorServicer

        lifecycle = _Lifecycle()
        servicer = OrchestratorServicer(lifecycle=lifecycle)
        request = pb.ResumeRunRequest(
            run_id="00000000-0000-0000-0000-000000000001",
            interrupt_id="00000000-0000-0000-0000-000000000003",
            expected_state_version=4,
            profile_version="00000000-0000-0000-0000-000000000004",
            idempotency_key="answer-fields",
            answer_fields=pb.AnswerFields(
                fields={
                    "single_subject_scores.英语": pb.ProfileFieldView(
                        state="PROVIDED",
                        source="USER_FORM",
                        int_value=120,
                    )
                }
            ),
        )

        reply = await servicer.ResumeRun(request, _Context())

        self.assertTrue(reply.accepted)
        self.assertEqual(
            lifecycle.command.answer.fields,
            {
                "single_subject_scores.英语": {
                    "state": "PROVIDED",
                    "source": "USER_FORM",
                    "value": 120,
                }
            },
        )
