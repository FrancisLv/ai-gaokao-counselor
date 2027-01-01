from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "build_runtime_resilience_load_report.py"


def load_module():
    spec = importlib.util.spec_from_file_location(
        "build_runtime_resilience_load_report",
        SCRIPT,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RuntimeResilienceLoadReportTests(unittest.TestCase):
    def test_builds_markdown_and_rejects_unexpected_errors(self) -> None:
        module = load_module()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            components = {
                "llmgw": {
                    "component": "llm_gateway",
                    "scenarios": [
                        {
                            "name": "normal",
                            "requests": 100,
                            "successful": 100,
                            "expected_rejected": 0,
                            "unexpected_errors": 0,
                            "error_rate": 0,
                            "latency_ms": {
                                "p95_ms": 20,
                                "p99_ms": 30,
                            },
                            "metrics": {"settled_micro_usd": 20000},
                            "passed": True,
                        }
                    ],
                },
                "gateway": {
                    "component": "gateway",
                    "scenarios": [{"name": "rate", "passed": True}],
                },
                "orchestrator": {
                    "component": "orchestrator",
                    "scenarios": [
                        {
                            "name": "queue",
                            "queue_peak": 8,
                            "queue_wait_ms": {"samples": 2, "p95_ms": 10},
                            "passed": True,
                        }
                    ],
                },
            }
            paths = []
            for name, payload in components.items():
                path = root / f"{name}.json"
                path.write_text(__import__("json").dumps(payload))
                paths.append((name, path))

            payload = module.build_payload(paths, ["修复一个问题"])
            markdown = module.render_markdown(payload)

            self.assertTrue(payload["passed"])
            self.assertEqual(payload["findings"], ["修复一个问题"])
            self.assertIn("运行时韧性完整压测报告", markdown)
            self.assertIn("$0.0200", markdown)
            self.assertIn("峰值 8", markdown)
            self.assertIn("修复一个问题", markdown)


if __name__ == "__main__":
    unittest.main()
