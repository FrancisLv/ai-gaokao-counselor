from types import SimpleNamespace
import unittest

from app.run_lifecycle.backfill import (
    MAX_ELIGIBILITY_BACKFILL_ROUNDS,
    build_backfill_prompt,
    collect_missing_eligibility_fields,
)
from app.run_lifecycle.models import RunLifecycleError
from app.run_lifecycle.service import RunLifecycle


def eligibility(*groups):
    return SimpleNamespace(groups=groups)


def group(key, *majors):
    return SimpleNamespace(group_key=key, majors=majors)


def major(*fields):
    return SimpleNamespace(missing_fields=fields)


class EligibilityBackfillTests(unittest.TestCase):
    def test_collects_only_missing_fields_and_counts_affected_groups(self):
        fields, count = collect_missing_eligibility_fields(
            eligibility(
                group("A", major("physical_exam.color_vision")),
                group("A", major("physical_exam.color_vision")),
                group("B", major("")),
            )
        )
        self.assertEqual(
            fields,
            ("physical_exam.color_vision",),
        )
        self.assertEqual(count, 1)

    def test_builds_one_consolidated_prompt(self):
        prompt = build_backfill_prompt(
            missing_fields=(
                "single_subject_scores.英语",
                "physical_exam.color_vision",
            ),
            profile_fields={},
            ask_round=0,
            affected_group_count=3,
        )
        self.assertIsNotNone(prompt)
        self.assertEqual(
            sorted(prompt["fields"]),
            [
                "physical_exam.color_vision",
                "single_subject_scores.英语",
            ],
        )
        self.assertEqual(prompt["affected_group_count"], 3)

    def test_requests_drawing_foundation_only_when_rule_requires_it(self):
        prompt = build_backfill_prompt(
            missing_fields=("aptitude.drawing_foundation",),
            profile_fields={},
            ask_round=0,
            affected_group_count=1,
        )

        self.assertIsNotNone(prompt)
        self.assertEqual(
            list(prompt["fields"]),
            ["aptitude.drawing_foundation"],
        )
        self.assertEqual(
            prompt["findings"][0]["field_keys"],
            ["aptitude.drawing_foundation"],
        )

    def test_declined_or_unknown_fields_are_not_asked_again(self):
        prompt = build_backfill_prompt(
            missing_fields=(
                "physical_exam.color_vision",
                "physical_exam.hearing",
            ),
            profile_fields={
                "physical_exam.color_vision": {"state": "DECLINED"},
                "physical_exam.hearing": {"state": "UNKNOWN"},
            },
            ask_round=1,
            affected_group_count=2,
        )
        self.assertIsNone(prompt)

    def test_round_cap_stops_new_backfill(self):
        prompt = build_backfill_prompt(
            missing_fields=("physical_exam.height_cm",),
            profile_fields={},
            ask_round=MAX_ELIGIBILITY_BACKFILL_ROUNDS,
            affected_group_count=1,
        )
        self.assertIsNone(prompt)

    def test_backfill_patch_rejects_invalid_typed_values(self):
        with self.assertRaises(RunLifecycleError) as context:
            RunLifecycle._normalize_user_profile_patch(
                {
                    "physical_exam.uncorrected_vision_left_tenths": {
                        "state": "PROVIDED",
                        "source": "USER_FORM",
                        "value": 48.0,
                    }
                }
            )
        self.assertEqual(context.exception.reason, "PROFILE_INVALID_VALUE")

    def test_backfill_patch_accepts_vision_tenths_and_enum(self):
        normalized = RunLifecycle._normalize_user_profile_patch(
            {
                "physical_exam.uncorrected_vision_left_tenths": {
                    "state": "PROVIDED",
                    "source": "USER_FORM",
                    "value": 48,
                },
                "physical_exam.color_vision": {
                    "state": "PROVIDED",
                    "source": "USER_FORM",
                    "value": "NORMAL",
                },
            }
        )
        self.assertEqual(
            normalized["physical_exam.uncorrected_vision_left_tenths"]["value"],
            48,
        )

    def test_backfill_patch_accepts_drawing_foundation_enum(self):
        normalized = RunLifecycle._normalize_user_profile_patch(
            {
                "aptitude.drawing_foundation": {
                    "state": "PROVIDED",
                    "source": "USER_FORM",
                    "value": "CONFIRMED",
                }
            }
        )

        self.assertEqual(
            normalized["aptitude.drawing_foundation"]["value"],
            "CONFIRMED",
        )


if __name__ == "__main__":
    unittest.main()
