"""Seed a clearly synthetic, release-bound eligibility fixture for local acceptance."""
from __future__ import annotations

import argparse
import json

import psycopg
from psycopg.types.json import Jsonb


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--release-id", default="rel_legacy_v1")
    parser.add_argument(
        "--university-id",
        type=int,
        required=True,
        help="仅对这一个学校写入验收覆盖，禁止生成省级空范围覆盖",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    with psycopg.connect(args.dsn, autocommit=False) as conn:
        database = conn.execute("SELECT current_database()").fetchone()[0]
        if not any(
            marker in database.lower()
            for marker in ("test", "acceptance")
        ):
            raise SystemExit(f"拒绝写入非测试/验收数据库: {database}")

        release = conn.execute(
            "SELECT status FROM release WHERE release_id = %s FOR UPDATE",
            (args.release_id,),
        ).fetchone()
        if release is None:
            raise SystemExit(f"release 不存在: {args.release_id}")
        if args.university_id <= 0:
            raise SystemExit("--university-id 必须为正整数")
        university = conn.execute(
            "SELECT name FROM university WHERE id = %s AND release_id = %s",
            (args.university_id, args.release_id),
        ).fetchone()
        if university is None:
            raise SystemExit(
                f"学校不在 release 中: {args.university_id} {args.release_id}"
            )
        coverage_scope = {
            "province": "湖南",
            "application_year": 2025,
            "batch": "本科批",
            "university_id": args.university_id,
        }
        coverage_notes = (
            f"技术验收合成夹具：仅覆盖学校 {args.university_id}"
            f"（{university[0]}），不代表其他学校章程已审核。"
        )
        unsafe_coverage = conn.execute(
            """
            SELECT scope::text
            FROM rule_coverage
            WHERE release_id = %s
              AND status = 'FULL'
              AND (
                  scope->>'university_id' IS NULL
                  OR scope->>'university_id' = ''
              )
            LIMIT 1
            """,
            (args.release_id,),
        ).fetchone()
        if unsafe_coverage is not None:
            raise SystemExit(
                "release 已存在无学校 ID 的 FULL 覆盖，拒绝混入："
                f"{unsafe_coverage[0]}"
            )

        conn.execute(
            """
            UPDATE release
            SET status = 'STAGING', published_at = NULL
            WHERE release_id = %s
            """,
            (args.release_id,),
        )
        conn.execute(
            """
            INSERT INTO eligibility_profile_field (
                release_id, field_key, value_type, allowed_values,
                description, created_at
            )
            SELECT %s, field_key, value_type, allowed_values,
                   description, created_at
            FROM eligibility_profile_field_template
            ON CONFLICT (release_id, field_key) DO NOTHING
            """,
            (args.release_id,),
        )
        conn.execute(
            """
            INSERT INTO rule_coverage (
                release_id, rule_type, scope, status,
                covered_data_sources, notes
            )
            VALUES (
                %s, 'SUBJECT_REQUIREMENT', %s::jsonb, 'FULL',
                '["major_admission", "enrollment_plan"]'::jsonb,
                %s
            )
            ON CONFLICT DO NOTHING
            """,
            (
                args.release_id,
                Jsonb(coverage_scope),
                coverage_notes,
            ),
        )
        batch_id = conn.execute(
            """
            INSERT INTO rule_extraction_batch (
                release_id, source_snapshot_sha256, status,
                prompt_template_key, prompt_template_version,
                response_schema_key, response_schema_version,
                model_id, created_by
            ) VALUES (
                %s, repeat('c', 64), 'REVIEW_READY',
                'm8_rule_extract', 'v1',
                'm8_rule_extract_v1', 'v1',
                'deepseek-v4-pro', 'acceptance-seed'
            )
            RETURNING batch_id
            """,
            (args.release_id,),
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO rule_coverage_attestation (
                release_id, rule_type, scope, batch_id,
                source_snapshot_sha256, reviewed_by, notes
            )
            VALUES (
                %s, 'SUBJECT_REQUIREMENT', %s::jsonb, %s,
                repeat('c', 64), 'acceptance-reviewer',
                %s
            )
            ON CONFLICT (release_id, rule_type, scope_key) DO NOTHING
            """,
            (
                args.release_id,
                Jsonb(coverage_scope),
                batch_id,
                coverage_notes,
            ),
        )

        for category in ("物理类", "历史类"):
            rule_id = f"acceptance-category-{category}"
            rule_key = "synthetic-category-subject-coverage"
            existing = conn.execute(
                """
                SELECT review_status
                FROM rule_version
                WHERE rule_id = %s AND version = 1
                """,
                (rule_id,),
            ).fetchone()
            if existing is None:
                expression = {
                    "op": "NOT",
                    "child": {
                        "op": "EQ",
                        "field": "category",
                        "value": category,
                    },
                }
                conn.execute(
                    """
                    INSERT INTO rule_version (
                        rule_id, version, rule_key, rule_type, scope,
                        required_profile_fields, expression,
                        outcome_when_true, reason_code, review_status,
                        release_id, source_evidence, created_by
                    )
                    VALUES (
                        %s, 1, %s, 'SUBJECT_REQUIREMENT', %s,
                        '["category"]'::jsonb, %s, 'FAIL',
                        'SYNTHETIC_CATEGORY_MISMATCH', 'DRAFT',
                        NULL, %s, 'acceptance-seed'
                    )
                    """,
                    (
                        rule_id,
                        rule_key,
                        Jsonb({"category": category}),
                        Jsonb(expression),
                        Jsonb(
                            [
                                {
                                    "evidence_id": (
                                        f"synthetic:{args.release_id}:{category}"
                                    ),
                                    "evidence_type": "DOCUMENT",
                                    "release_id": args.release_id,
                                    "content_sha256": (
                                        f"synthetic-{category}-v1"
                                    ),
                                }
                            ]
                        ),
                    ),
                )
                conn.execute(
                    """
                    UPDATE rule_version
                    SET review_status = 'REVIEWED',
                        reviewed_by = 'acceptance-reviewer',
                        reviewed_at = NOW()
                    WHERE rule_id = %s AND version = 1
                    """,
                    (rule_id,),
                )
                conn.execute(
                    """
                    UPDATE rule_version
                    SET review_status = 'PUBLISHED',
                        release_id = %s,
                        published_by = 'acceptance-publisher',
                        published_at = NOW()
                    WHERE rule_id = %s AND version = 1
                    """,
                    (args.release_id, rule_id),
                )
            elif existing[0] != "PUBLISHED":
                raise SystemExit(
                    f"已有规则不是 PUBLISHED 状态: {rule_id} {existing[0]}"
                )

        conn.execute(
            """
            UPDATE release
            SET status = 'PUBLISHED', published_at = NOW()
            WHERE release_id = %s
            """,
            (args.release_id,),
        )
        conn.commit()
        print(
            json.dumps(
                {
                    "release_id": args.release_id,
                    "coverage": "FULL",
                    "university_id": args.university_id,
                    "rules": [
                        "acceptance-category-物理类",
                        "acceptance-category-历史类",
                    ],
                    "synthetic": True,
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
