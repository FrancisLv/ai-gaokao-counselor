from __future__ import annotations

import copy
import os
import sys
import unittest
from pathlib import Path

import psycopg


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from seed_shared_policy_asset import (
    SharedPolicyAssetError,
    build_policy_draft,
    load_asset,
    seed_policy,
)


ROOT = Path(__file__).resolve().parents[2]
ASSET = (
    ROOT
    / "data"
    / "policies"
    / "national-physical-exam-guidance-2003.json"
)


class SharedPolicyAssetIntegrationTests(unittest.TestCase):
    def test_complete_policy_revision_is_seeded_idempotently(self) -> None:
        dsn = os.environ.get(
            "RULE_SOURCE_COVERAGE_TEST_DSN",
            "",
        ).strip()
        if not dsn:
            self.skipTest("RULE_SOURCE_COVERAGE_TEST_DSN 未设置")
        raw = copy.deepcopy(load_asset(ASSET))
        raw["policy_key"] = "test_physical_exam_guidance_2003"
        draft = build_policy_draft(raw)
        with psycopg.connect(dsn) as conn:
            required = conn.execute(
                """
                SELECT to_regclass('public.policy_doc'),
                       to_regclass('public.shared_policy_document'),
                       to_regclass('public.shared_policy_clause')
                """
            ).fetchone()
            if not all(required):
                self.skipTest("共享政策表尚未迁移")
        try:
            first = seed_policy(
                dsn,
                draft,
                activate=True,
                reviewed_by="shared-policy-test",
            )
            second = seed_policy(
                dsn,
                draft,
                activate=True,
                reviewed_by="shared-policy-test",
            )
            self.assertEqual(first, second)
            rebound = copy.deepcopy(raw)
            rebound["document_number"] = "教学〔2004〕4号"
            rebound["revision_label"] = "identity-rebind-rejected"
            with self.assertRaisesRegex(
                SharedPolicyAssetError,
                "SHARED_POLICY_IDENTITY_CONFLICT",
            ):
                seed_policy(
                    dsn,
                    build_policy_draft(rebound),
                    activate=False,
                    reviewed_by="",
                )
            with psycopg.connect(dsn) as conn:
                revision = conn.execute(
                    """
                    SELECT review_status, full_text,
                           content_sha256::text
                    FROM policy_doc
                    WHERE id = %s
                    """,
                    (draft.revision_id,),
                ).fetchone()
                self.assertEqual(revision[0], "ACTIVE")
                self.assertEqual(revision[1], draft.full_text)
                self.assertEqual(revision[2], draft.revision_sha256)
                clause_count = conn.execute(
                    """
                    SELECT count(*)
                    FROM shared_policy_clause
                    WHERE policy_revision_id = %s
                    """,
                    (draft.revision_id,),
                ).fetchone()[0]
                self.assertEqual(clause_count, 31)
                article = conn.execute(
                    """
                    SELECT text
                    FROM shared_policy_clause
                    WHERE policy_revision_id = %s
                      AND clause_path = 'article-3/item-5'
                    """,
                    (draft.revision_id,),
                ).fetchone()
                self.assertIn("镜片度数大于800度", article[0])
            mutation_conn = psycopg.connect(dsn)
            try:
                with self.assertRaises(psycopg.errors.CheckViolation):
                    mutation_conn.execute(
                        """
                        UPDATE policy_doc
                        SET full_text = full_text || '篡改'
                        WHERE id = %s
                        """,
                        (draft.revision_id,),
                    )
                mutation_conn.rollback()
            finally:
                mutation_conn.close()
            identity_conn = psycopg.connect(dsn)
            try:
                with self.assertRaises(psycopg.errors.CheckViolation):
                    identity_conn.execute(
                        """
                        UPDATE shared_policy_document
                        SET document_number = '教学〔2004〕4号'
                        WHERE policy_identity_id = %s
                        """,
                        (draft.policy_key,),
                    )
                identity_conn.rollback()
            finally:
                identity_conn.close()
        finally:
            with psycopg.connect(dsn) as conn:
                conn.execute(
                    "SET session_replication_role = replica"
                )
                conn.execute(
                    """
                    DELETE FROM eligibility_advisory_policy_reference
                    WHERE policy_revision_id = %s
                    """,
                    (draft.revision_id,),
                )
                conn.execute(
                    """
                    DELETE FROM shared_policy_clause
                    WHERE policy_revision_id = %s
                    """,
                    (draft.revision_id,),
                )
                conn.execute(
                    "DELETE FROM policy_doc WHERE id = %s",
                    (draft.revision_id,),
                )
                conn.execute(
                    """
                    DELETE FROM shared_policy_document
                    WHERE policy_identity_id = %s
                    """,
                    (draft.policy_key,),
                )
                conn.execute(
                    "SET session_replication_role = origin"
                )


if __name__ == "__main__":
    unittest.main()
