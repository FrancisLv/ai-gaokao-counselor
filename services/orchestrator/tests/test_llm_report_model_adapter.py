"""报告叙事 LLMGateway adapter 的稳定错误原因测试。"""
from __future__ import annotations

import asyncio
import unittest

import grpc
from google.protobuf import any_pb2
from google.rpc import error_details_pb2, status_pb2

from app.run_lifecycle.llm_report import GrpcReportNarrativeWriter
from app.run_lifecycle.report import (
    ReportNarrativeRequest,
    ReportNarrativeUnavailable,
)


class _FailingCall:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def __call__(self, request, metadata=None):
        raise self.error


class _FailingChannel:
    def __init__(self, error: Exception) -> None:
        self.call = _FailingCall(error)

    def unary_unary(self, *_args, **_kwargs):
        return self.call

    def unary_stream(self, *_args, **_kwargs):
        return None


def _request() -> ReportNarrativeRequest:
    return ReportNarrativeRequest(
        principal_id="principal-1",
        session_id="session-1",
        run_id="run-1",
        release_id="release-1",
        profile_version="profile-1",
        result_version="result-1",
        candidate_count=2,
        scope_label="湖南物理类",
        forbidden_fragments=(),
    )


def _rpc_error(
    *,
    code: grpc.StatusCode,
    reason: str,
) -> grpc.aio.AioRpcError:
    info = error_details_pb2.ErrorInfo(
        reason=reason,
        domain="llmgw",
    )
    detail = any_pb2.Any()
    detail.Pack(info)
    status = status_pb2.Status(
        code=code.value[0],
        message="gateway rejected",
        details=[detail],
    )
    return grpc.aio.AioRpcError(
        code,
        (),
        ((
            "grpc-status-details-bin",
            status.SerializeToString(),
        ),),
        "gateway rejected",
    )


class GrpcReportNarrativeWriterTests(unittest.TestCase):
    def test_emergency_stop_preserves_model_calls_disabled_reason(self):
        channel = _FailingChannel(
            _rpc_error(
                code=grpc.StatusCode.UNAVAILABLE,
                reason="MODEL_CALLS_DISABLED",
            )
        )
        writer = GrpcReportNarrativeWriter(channel)

        with self.assertRaises(
            ReportNarrativeUnavailable
        ) as raised:
            asyncio.run(writer.compose(_request()))

        self.assertEqual(
            raised.exception.reason,
            "MODEL_CALLS_DISABLED",
        )
