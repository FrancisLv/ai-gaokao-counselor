"""版本化 release 运维入口的离线参数与失败关闭约束。"""
from __future__ import annotations

from contextlib import redirect_stderr
import io
from pathlib import Path
import sys
import unittest


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import manage_versioned_release as RELEASE  # noqa: E402


class ManageVersionedReleaseTests(unittest.TestCase):
    def test_prepare_requires_actor_before_touching_database(self):
        with self.assertRaisesRegex(ValueError, "actor is required"):
            RELEASE.prepare_versioned_release(
                "unused-dsn",
                base_release_id="rel_base",
                actor=" ",
                algorithm_golden="unused",
            )

    def test_rollback_requires_actor_and_reason(self):
        with self.assertRaisesRegex(
            ValueError,
            "actor and reason are required",
        ):
            RELEASE.rollback_versioned_release(
                "unused-dsn",
                actor="Francis",
                reason=" ",
            )

    def test_activate_cli_requires_all_five_evidence_inputs(self):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                RELEASE.parse_args([
                    "activate",
                    "--dsn",
                    "unused-dsn",
                    "--release-id",
                    "rel_vp_" + "a" * 24,
                    "--actor",
                    "Francis",
                    "--algorithm-golden",
                    "/tmp/golden",
                ])

    def test_activate_readonly_inquiry_cli_requires_its_evidence_inputs(
        self,
    ):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                RELEASE.parse_args([
                    "activate-readonly-inquiry",
                    "--dsn",
                    "unused-dsn",
                    "--release-id",
                    "rel_vp_" + "a" * 24,
                    "--actor",
                    "Francis",
                    "--algorithm-golden",
                    "/tmp/golden",
                    "--distribution-gate",
                    "/tmp/distribution.json",
                    "--readonly-inquiry-eval",
                    "/tmp/readonly-eval.json",
                ])

        args = RELEASE.parse_args([
            "activate-readonly-inquiry",
            "--dsn",
            "unused-dsn",
            "--release-id",
            "rel_vp_" + "a" * 24,
            "--actor",
            "Francis",
            "--algorithm-golden",
            "/tmp/golden",
            "--distribution-gate",
            "/tmp/distribution.json",
            "--readonly-inquiry-eval",
            "/tmp/readonly-eval.json",
            "--human-signoff",
            "/tmp/signoff.json",
        ])
        self.assertEqual(
            args.command,
            "activate-readonly-inquiry",
        )

    def test_activate_agent_trajectory_cli_requires_all_evidence_inputs(
        self,
    ):
        required = [
            "--dsn",
            "unused-dsn",
            "--release-id",
            "rel_vp_" + "a" * 24,
            "--actor",
            "Francis",
            "--algorithm-golden",
            "/tmp/golden",
            "--distribution-gate",
            "/tmp/distribution.json",
        ]
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                RELEASE.parse_args([
                    "activate-agent-trajectory-eval",
                    *required,
                ])

        args = RELEASE.parse_args([
            "activate-agent-trajectory-eval",
            *required,
            "--agent-trajectory-eval",
            "/tmp/agent-eval.json",
            "--agent-trajectory-signoff",
            "/tmp/agent-signoff.json",
            "--fault-injected-eval",
            "/tmp/fault-eval.json",
            "--baseline-eval",
            "/tmp/baseline-eval.json",
            "--baseline-signoff",
            "/tmp/baseline-signoff.json",
            "--baseline-diff",
            "/tmp/baseline-diff.json",
            "--human-signoff",
            "/tmp/release-signoff.json",
            "--dry-run",
        ])
        self.assertEqual(
            args.command,
            "activate-agent-trajectory-eval",
        )
        self.assertTrue(args.dry_run)

    def test_prepare_uses_current_v3_runtime_defaults(self):
        args = RELEASE.parse_args([
            "prepare",
            "--dsn",
            "unused-dsn",
            "--base-release-id",
            "rel_base",
            "--actor",
            "Francis",
            "--algorithm-golden",
            "/tmp/golden",
        ])

        self.assertEqual(
            args.parameter_version,
            "weighted-hit-v2-defaults",
        )
        self.assertEqual(
            args.report_explain_contract,
            "report-explain-v3",
        )


if __name__ == "__main__":
    unittest.main()
