"""版本化 release 运行时配置与旧路径兼容。"""
from __future__ import annotations

import unittest


class ReleaseRuntimeConfigTests(unittest.TestCase):
    def test_legacy_manifest_keeps_old_algorithm_and_explanation_contract(self):
        from app.run_lifecycle.release_runtime import (
            resolve_release_runtime_config,
        )

        config = resolve_release_runtime_config({"legacy": True})

        self.assertEqual(
            config.probability_algorithm_version,
            "weighted-hit-v1",
        )
        self.assertEqual(config.probability_parameter_version, "")
        self.assertEqual(
            config.report_explain_contract_version,
            "report-explain-v1",
        )

    def test_explicit_v2_release_runtime_config_is_resolved(self):
        from app.run_lifecycle.release_runtime import (
            resolve_release_runtime_config,
        )

        config = resolve_release_runtime_config({
            "runtime_config": {
                "probability_algorithm_version": "weighted-hit-v2",
                "probability_parameter_version": (
                    "weighted-hit-v2-defaults"
                ),
                "report_explain_contract_version": "report-explain-v2",
            }
        })

        self.assertEqual(
            config.probability_algorithm_version,
            "weighted-hit-v2",
        )
        self.assertEqual(
            config.probability_parameter_version,
            "weighted-hit-v2-defaults",
        )
        self.assertEqual(
            config.report_explain_contract_version,
            "report-explain-v2",
        )

    def test_incomplete_or_unknown_runtime_config_fails_closed(self):
        from app.run_lifecycle.release_runtime import (
            ReleaseRuntimeConfigError,
            resolve_release_runtime_config,
        )

        invalid = (
            {"runtime_config": {}},
            {
                "runtime_config": {
                    "probability_algorithm_version": "weighted-hit-v999",
                    "probability_parameter_version": "",
                    "report_explain_contract_version": (
                        "report-explain-v2"
                    ),
                }
            },
            {
                "runtime_config": {
                    "probability_algorithm_version": "weighted-hit-v2",
                    "probability_parameter_version": "",
                    "report_explain_contract_version": (
                        "report-explain-v2"
                    ),
                }
            },
            {
                "runtime_config": {
                    "probability_algorithm_version": "weighted-hit-v2",
                    "probability_parameter_version": (
                        "weighted-hit-v2-defaults"
                    ),
                    "report_explain_contract_version": (
                        "report-explain-v999"
                    ),
                }
            },
        )
        for manifest in invalid:
            with self.subTest(manifest=manifest):
                with self.assertRaises(ReleaseRuntimeConfigError):
                    resolve_release_runtime_config(manifest)


if __name__ == "__main__":
    unittest.main()
