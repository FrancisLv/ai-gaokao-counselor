"""RunLifecycle 到 RetrievePolicy 的后台适配器。"""
from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import date
import re
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app.run_lifecycle.historical_demo import parse_historical_demo
from app.run_lifecycle.models import RunLifecycleError
from eval.policy_snapshot import (
    PolicySnapshotError,
    parse_release_policy_snapshot,
)
from eval.release_evaluation_target import (
    EVALUATION_TARGET_STAGING,
    ReleaseEvaluationTargetError,
    normalize_evaluation_target,
    validate_release_for_evaluation,
)
from rag.policy_retrieval import (
    ApplicabilityScope,
    PolicyRetrievalError,
    PolicyRetrievalQuery,
    PolicyRetrievalResult,
    RetrievePolicy,
    open_read_only_snapshot,
)
from rag.policy_snapshot_binding import (
    verify_release_policy_snapshot,
)


class PostgresPolicyRetriever:
    """为每次 POLICY_QA 创建独立只读连接，避免共享同步连接跨线程。"""

    def __init__(
        self,
        dsn: str,
        *,
        embedding_model: str | None = None,
        as_of: date | None = None,
        evaluation_release_id: str | None = None,
        evaluation_target: str = EVALUATION_TARGET_STAGING,
        strict_embedding: bool = False,
    ) -> None:
        self._dsn = dsn
        self._embedding_model = embedding_model
        self._as_of = as_of
        cleaned_evaluation_release_id = str(
            evaluation_release_id or ""
        ).strip()
        self._evaluation_release_id = (
            cleaned_evaluation_release_id
            if cleaned_evaluation_release_id
            else None
        )
        self._strict_embedding = bool(
            strict_embedding or self._evaluation_release_id is not None
        )
        self._evaluation_target = normalize_evaluation_target(
            evaluation_target
        )
        self._embedder = None

    async def retrieve(
        self,
        query: PolicyRetrievalQuery,
    ) -> PolicyRetrievalResult:
        return await asyncio.to_thread(self._retrieve_sync, query)

    async def has_bound_policy_document(
        self,
        *,
        release_id: str,
        school_id: str,
        scope: ApplicabilityScope,
    ) -> bool:
        """只读判断目标 release 是否有该学校当前范围内的章程快照。"""
        return await asyncio.to_thread(
            self._has_bound_policy_document_sync,
            release_id,
            school_id,
            scope,
        )

    def _has_bound_policy_document_sync(
        self,
        release_id: str,
        school_id: str,
        scope: ApplicabilityScope,
    ) -> bool:
        school = str(school_id or "").strip()
        application_year = scope.application_year
        if not school or application_year is None:
            return False
        conn = psycopg.connect(self._dsn, row_factory=dict_row)
        try:
            with open_read_only_snapshot(conn):
                row = conn.execute(
                    """
                    SELECT manifest, revoked_at
                    FROM release
                    WHERE release_id = %s
                    """,
                    (release_id,),
                ).fetchone()
                if row is None or row["revoked_at"] is not None:
                    return False
                try:
                    snapshot = parse_release_policy_snapshot(
                        row["manifest"]
                    )
                except ValueError:
                    return False
                if snapshot is None:
                    return False
                try:
                    policy_as_of = date.fromisoformat(
                        str(snapshot["policy_as_of"])
                    )
                except (KeyError, TypeError, ValueError):
                    return False
                for document in snapshot.get("documents", ()):
                    if (
                        document.get("school_id") != school
                        or document.get("document_type")
                        != "charter"
                        or int(document.get("chunk_count") or 0) < 1
                    ):
                        continue
                    for applicability in document.get(
                        "applicability", ()
                    ):
                        regions = set(
                            applicability.get("regions") or ()
                        )
                        categories = set(
                            applicability.get("categories") or ()
                        )
                        batches = set(
                            applicability.get("batches") or ()
                        )
                        if (
                            "全国" not in regions
                            and scope.province not in regions
                        ):
                            continue
                        if (
                            scope.category != "不限"
                            and "不限" not in categories
                            and scope.category not in categories
                        ):
                            continue
                        if (
                            scope.batch != "不限"
                            and "不限" not in batches
                            and scope.batch not in batches
                        ):
                            continue
                        try:
                            valid_from = date.fromisoformat(
                                str(applicability["valid_from"])
                            )
                            raw_valid_to = applicability.get(
                                "valid_to"
                            )
                            valid_to = (
                                date.fromisoformat(
                                    str(raw_valid_to)
                                )
                                if raw_valid_to
                                else None
                            )
                        except (KeyError, TypeError, ValueError):
                            continue
                        if (
                            valid_from.year > application_year
                            or (
                                valid_to is not None
                                and valid_to.year
                                < application_year
                            )
                        ):
                            continue
                        if valid_from > policy_as_of or (
                            valid_to is not None
                            and policy_as_of > valid_to
                        ):
                            continue
                        return True
                return False
        except (psycopg.Error, OSError):
            return False
        finally:
            conn.close()

    async def academic_unit_names(
        self,
        *,
        school_id: str,
        scope: ApplicabilityScope,
        major_group: str,
        major_names: Sequence[str],
    ) -> tuple[str, ...]:
        """读取当前专业组已审核规则中的学院范围，仅用于条款筛选。"""
        return await asyncio.to_thread(
            self._academic_unit_names_sync,
            school_id=school_id,
            scope=scope,
            major_group=major_group,
            major_names=tuple(major_names),
        )

    async def major_catalog_classes(
        self,
        *,
        application_year: int,
        major_names: Sequence[str],
    ) -> tuple[dict[str, str], ...]:
        """读取教育部专业目录中候选专业的专业类，用于宽泛类别提醒兜底。"""
        return await asyncio.to_thread(
            self._major_catalog_classes_sync,
            application_year=application_year,
            major_names=tuple(major_names),
        )

    def _major_catalog_classes_sync(
        self,
        *,
        application_year: int,
        major_names: tuple[str, ...],
    ) -> tuple[dict[str, str], ...]:
        names = tuple(
            dict.fromkeys(
                str(name).strip()
                for name in major_names
                if str(name).strip()
            )
        )
        if application_year <= 0 or not names:
            return ()
        conn = psycopg.connect(self._dsn, row_factory=dict_row)
        try:
            with open_read_only_snapshot(conn):
                rows = conn.execute(
                    """
                    SELECT DISTINCT ON (major.major_name)
                           major.major_name,
                           btrim(class.class_code::text)
                             AS class_code,
                           class.class_name
                    FROM major_catalog_major major
                    JOIN major_catalog_class class
                      ON class.catalog_version
                         = major.catalog_version
                     AND class.class_code = major.class_code
                    JOIN major_catalog_version version
                      ON version.catalog_version
                         = major.catalog_version
                    WHERE major.major_name = ANY(%s::text[])
                      AND version.effective_year <= %s
                      AND version.coverage_status = 'COMPLETE'
                      AND version.is_sealed
                    ORDER BY major.major_name,
                             version.effective_year DESC,
                             version.created_at DESC
                    """,
                    (list(names), application_year),
                ).fetchall()
        finally:
            conn.close()
        return tuple(
            {
                "major_name": str(row["major_name"]).strip(),
                "class_code": str(row["class_code"]).strip(),
                "class_name": str(row["class_name"]).strip(),
            }
            for row in rows
            if str(row["major_name"]).strip()
        )

    def _academic_unit_names_sync(
        self,
        *,
        school_id: str,
        scope: ApplicabilityScope,
        major_group: str,
        major_names: tuple[str, ...],
    ) -> tuple[str, ...]:
        school = str(school_id or "").strip()
        normalized_group = re.sub(
            r"[（）()\s]+",
            "",
            str(major_group or ""),
        )
        names = tuple(
            dict.fromkeys(
                str(name).strip()
                for name in major_names
                if str(name).strip()
            )
        )
        if not school or (not normalized_group and not names):
            return ()
        conn = psycopg.connect(self._dsn, row_factory=dict_row)
        try:
            with open_read_only_snapshot(conn):
                rows = conn.execute(
                    """
                    SELECT DISTINCT btrim(unit_name) AS academic_unit_name
                    FROM rule_template_plan_binding binding
                    JOIN rule_template template
                      ON template.template_id = binding.template_id
                    JOIN university
                      ON university.id = template.university_id
                    CROSS JOIN LATERAL
                      unnest(template.academic_unit_names) AS unit_name
                    WHERE university.school_id = %s
                      AND binding.province = %s
                      AND binding.application_year = %s
                      AND (%s = '不限' OR binding.category = %s)
                      AND (%s = '不限' OR binding.batch = %s)
                      AND binding.status = 'COMPLETE'
                      AND cardinality(
                            binding.academic_unit_resolution_ids
                          ) > 0
                      AND cardinality(
                            binding.unresolved_academic_unit_names
                          ) = 0
                      AND btrim(unit_name) <> ''
                      AND EXISTS (
                            SELECT 1
                            FROM jsonb_array_elements(
                                   binding.matched_offers
                                 ) AS offer
                            WHERE regexp_replace(
                                    COALESCE(
                                      offer->>'major_group',
                                      ''
                                    ),
                                    '[（）()[:space:]]',
                                    '',
                                    'g'
                                  ) = %s
                               OR (
                                    offer->>'major_name' <> ''
                                    AND offer->>'major_name'
                                        = ANY(%s::text[])
                                  )
                          )
                    ORDER BY academic_unit_name
                    """,
                    (
                        school,
                        scope.province,
                        scope.application_year,
                        scope.category,
                        scope.category,
                        scope.batch,
                        scope.batch,
                        normalized_group,
                        list(names),
                    ),
                ).fetchall()
        finally:
            conn.close()
        return tuple(
            dict.fromkeys(
                str(row["academic_unit_name"]).strip()
                for row in rows
                if str(row["academic_unit_name"]).strip()
            )
        )

    def _retrieve_sync(
        self,
        query: PolicyRetrievalQuery,
    ) -> PolicyRetrievalResult:
        self._ensure_embedder(query.mode)
        conn = psycopg.connect(self._dsn, row_factory=dict_row)
        try:
            # manifest 与实际检索共用同一只读快照，不能只保护 manifest 查询。
            with open_read_only_snapshot(conn):
                return self._retrieve_in_read_only_transaction(conn, query)
        finally:
            conn.close()

    def _retrieve_in_read_only_transaction(
        self,
        conn,
        query: PolicyRetrievalQuery,
    ) -> PolicyRetrievalResult:
        row = conn.execute(
            "SELECT manifest FROM release WHERE release_id = %s",
            (query.release_id,),
        ).fetchone()
        try:
            demo = parse_historical_demo(query.release_id, row["manifest"]) if row else None
        except RunLifecycleError as exc:
            raise PolicyRetrievalError(exc.reason) from exc
        as_of = demo.retrieval_as_of if demo is not None else self._as_of
        return RetrievePolicy(
            conn,
            embedder=self._embedder,
            today=(
                (lambda: as_of)
                if as_of is not None
                else None
            ),
            evaluation_release_id=(
                self._evaluation_release_id
                if query.release_id == self._evaluation_release_id
                else None
            ),
            fail_on_vector_unavailable=self._strict_embedding,
        ).retrieve_in_read_only_transaction(query)

    def preflight_evaluation(
        self,
        release_id: str,
    ) -> dict[str, Any]:
        """在真实模型调用前校验评测 release、快照和 embedding。"""
        if (
            not self._strict_embedding
            or self._evaluation_release_id != release_id
        ):
            raise ValueError(
                "评测预检必须绑定唯一 release 并启用严格 embedding"
            )
        conn = psycopg.connect(self._dsn, row_factory=dict_row)
        try:
            with open_read_only_snapshot(conn):
                try:
                    release = validate_release_for_evaluation(
                        conn,
                        release_id,
                        self._evaluation_target,
                    )
                except ReleaseEvaluationTargetError as exc:
                    raise PolicyRetrievalError(
                        "RELEASE_UNAVAILABLE",
                        str(exc),
                    ) from exc
                try:
                    snapshot = verify_release_policy_snapshot(
                        conn,
                        release_id,
                        release["manifest"],
                    )
                except PolicySnapshotError as exc:
                    raise PolicyRetrievalError(
                        "RETRIEVAL_CONFIG_MISMATCH",
                        str(exc),
                    ) from exc
                if snapshot is None:
                    raise PolicyRetrievalError(
                        "RETRIEVAL_CONFIG_MISMATCH",
                        "目标 STAGING release 缺少政策快照",
                    )
                if not snapshot["documents"]:
                    raise PolicyRetrievalError(
                        "RETRIEVAL_CONFIG_MISMATCH",
                        "目标 STAGING release 的政策快照没有文档",
                    )
        except PolicyRetrievalError:
            raise
        except psycopg.Error as exc:
            raise PolicyRetrievalError(
                "RETRIEVAL_UNAVAILABLE",
                "真实评测政策快照预检无法连接数据库",
            ) from exc
        finally:
            conn.close()

        snapshot_model = str(snapshot["embedding_model"])
        if (
            self._embedding_model is not None
            and self._embedding_model != snapshot_model
        ):
            raise PolicyRetrievalError(
                "INDEX_MODEL_MISMATCH",
                "配置的 embedding 模型与 release 快照不一致",
            )
        try:
            embedder = self._create_embedder(snapshot_model)
        except Exception as exc:
            raise PolicyRetrievalError(
                "VECTOR_UNAVAILABLE",
                "release 绑定的 embedding 模型无法加载",
            ) from exc
        if (
            getattr(embedder, "model_name", None) != snapshot_model
            or getattr(embedder, "dim", None)
            != snapshot["embedding_dim"]
        ):
            raise PolicyRetrievalError(
                "INDEX_MODEL_MISMATCH",
                "已加载的 embedding 模型与 release 快照不一致",
            )
        self._embedding_model = snapshot_model
        self._embedder = embedder
        return snapshot

    @staticmethod
    def _create_embedder(model_name: str):
        from rag.embedder import Embedder

        return Embedder(model_name=model_name)

    def _ensure_embedder(self, mode: str) -> None:
        if mode not in {"hybrid", "vector"} or self._embedder is not None:
            return
        if not self._embedding_model:
            if self._strict_embedding:
                raise PolicyRetrievalError(
                    "VECTOR_UNAVAILABLE",
                    "query embedding model is not configured",
                )
            return
        try:
            self._embedder = self._create_embedder(
                self._embedding_model
            )
        except Exception as exc:
            if self._strict_embedding or mode == "vector":
                raise PolicyRetrievalError(
                    "VECTOR_UNAVAILABLE",
                    "query embedding model could not be loaded",
                ) from exc
            # Hybrid can still run the keyword path with the same hard filters.
            self._embedder = None
