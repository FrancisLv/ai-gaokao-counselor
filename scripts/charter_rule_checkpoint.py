"""Immutable per-batch checkpoints for resumable rule extraction."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Protocol

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from canonical_json import sha256_json


class RuleExtractionCheckpointError(ValueError):
    code = "RULE_EXTRACTION_CHECKPOINT_ERROR"


class RuleExtractionCheckpointIdentityMismatch(
    RuleExtractionCheckpointError
):
    code = "RULE_EXTRACTION_CHECKPOINT_IDENTITY_MISMATCH"


class RuleExtractionCheckpointPlanMismatch(RuleExtractionCheckpointError):
    code = "RULE_EXTRACTION_CHECKPOINT_PLAN_MISMATCH"


class RuleExtractionCheckpointConflict(RuleExtractionCheckpointError):
    code = "RULE_EXTRACTION_CHECKPOINT_CONFLICT"


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {
            str(key): _jsonable(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return str(value)


@dataclass(frozen=True)
class RuleExtractionCheckpointIdentity:
    extraction_version: str
    source_snapshot_sha256: str
    prompt_key: str
    prompt_version: str
    schema_key: str
    schema_version: str
    model_id: str
    extraction_skill_sha256: str
    rollout_policy_version: str
    unitization_version: str
    hard_cue_inventory_version: str
    max_units_per_request: int

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def identity_sha256(self) -> str:
        return sha256_json(self.as_dict())


@dataclass(frozen=True)
class RuleExtractionCheckpointPlan:
    batch_id: str
    source_revision_id: str
    identity_sha256: str
    context_sha256: str
    total_batches: int
    total_units: int


@dataclass(frozen=True)
class RuleExtractionCheckpoint:
    batch_id: str
    initial_batch_index: int
    source_revision_id: str
    identity: RuleExtractionCheckpointIdentity
    context_sha256: str
    unit_ids: tuple[str, ...]
    outcomes: tuple[Mapping[str, Any], ...]
    candidates: tuple[Mapping[str, Any], ...]
    attempt_count: int
    recovery_path: tuple[Mapping[str, Any], ...] = ()
    prefilter_observations: tuple[Mapping[str, Any], ...] = ()
    clause_contexts: tuple[Mapping[str, Any], ...] = ()
    clause_context_fallbacks: tuple[Mapping[str, Any], ...] = ()
    completed_at: str = ""

    @property
    def content_sha256(self) -> str:
        payload = {
            "batch_id": self.batch_id,
            "initial_batch_index": self.initial_batch_index,
            "source_revision_id": self.source_revision_id,
            "identity": self.identity.as_dict(),
            "context_sha256": self.context_sha256,
            "unit_ids": list(self.unit_ids),
            "outcomes": _jsonable(self.outcomes),
            "candidates": _jsonable(self.candidates),
            "attempt_count": self.attempt_count,
            "recovery_path": _jsonable(self.recovery_path),
        }
        if self.prefilter_observations:
            payload["prefilter_observations"] = _jsonable(
                self.prefilter_observations
            )
        if self.clause_contexts:
            payload["clause_contexts"] = _jsonable(
                self.clause_contexts
            )
        if self.clause_context_fallbacks:
            payload["clause_context_fallbacks"] = _jsonable(
                self.clause_context_fallbacks
            )
        return sha256_json(payload)


class RuleExtractionCheckpointStore(Protocol):
    def record_plan(self, plan: RuleExtractionCheckpointPlan) -> None:
        ...

    def load_batch(
        self,
        batch_id: str,
    ) -> tuple[RuleExtractionCheckpoint, ...]:
        ...

    def save(self, checkpoint: RuleExtractionCheckpoint) -> None:
        ...


class PostgresRuleExtractionCheckpointStore:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def record_plan(self, plan: RuleExtractionCheckpointPlan) -> None:
        with psycopg.connect(
            self._dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            conn.execute(
                """
                INSERT INTO rule_extraction_batch_plan (
                    batch_id, source_revision_id, identity_sha256,
                    context_sha256, total_batches, total_units
                ) VALUES (
                    %s::uuid, %s::uuid, %s, %s, %s, %s
                )
                ON CONFLICT (batch_id, source_revision_id) DO NOTHING
                """,
                (
                    plan.batch_id,
                    plan.source_revision_id,
                    plan.identity_sha256,
                    plan.context_sha256,
                    plan.total_batches,
                    plan.total_units,
                ),
            )
            existing = conn.execute(
                """
                SELECT identity_sha256, context_sha256,
                       total_batches, total_units
                FROM rule_extraction_batch_plan
                WHERE batch_id = %s::uuid
                  AND source_revision_id = %s::uuid
                """,
                (plan.batch_id, plan.source_revision_id),
            ).fetchone()
            if existing is None:
                raise RuleExtractionCheckpointError(
                    "RULE_EXTRACTION_CHECKPOINT_PLAN_MISSING"
                )
            if str(existing["identity_sha256"]) != plan.identity_sha256:
                raise RuleExtractionCheckpointIdentityMismatch(
                    "RULE_EXTRACTION_CHECKPOINT_IDENTITY_MISMATCH:"
                    + plan.source_revision_id
                )
            if (
                str(existing["context_sha256"]) != plan.context_sha256
                or int(existing["total_batches"]) != plan.total_batches
                or int(existing["total_units"]) != plan.total_units
            ):
                raise RuleExtractionCheckpointPlanMismatch(
                    "RULE_EXTRACTION_CHECKPOINT_PLAN_MISMATCH:"
                    + plan.source_revision_id
                )
            conn.commit()

    def load_batch(
        self,
        batch_id: str,
    ) -> tuple[RuleExtractionCheckpoint, ...]:
        with psycopg.connect(
            self._dsn,
            row_factory=dict_row,
            autocommit=True,
        ) as conn:
            rows = conn.execute(
                """
                SELECT batch_id::text, initial_batch_index,
                       source_revision_id::text, extraction_version,
                       source_snapshot_sha256, prompt_key, prompt_version,
                       schema_key, schema_version, model_id,
                       extraction_skill_sha256, rollout_policy_version,
                       unitization_version,
                       hard_cue_inventory_version,
                       max_units_per_request, context_sha256,
                       unit_ids, outcomes, candidates, attempt_count,
                       recovery_path, prefilter_observations,
                       clause_contexts, clause_context_fallbacks,
                       checkpoint_sha256, completed_at
                FROM rule_extraction_batch_checkpoint
                WHERE batch_id = %s::uuid
                ORDER BY initial_batch_index
                """,
                (batch_id,),
            ).fetchall()
        checkpoints: list[RuleExtractionCheckpoint] = []
        for row in rows:
            identity = RuleExtractionCheckpointIdentity(
                extraction_version=str(row["extraction_version"]),
                source_snapshot_sha256=str(
                    row["source_snapshot_sha256"]
                ),
                prompt_key=str(row["prompt_key"]),
                prompt_version=str(row["prompt_version"]),
                schema_key=str(row["schema_key"]),
                schema_version=str(row["schema_version"]),
                model_id=str(row["model_id"]),
                extraction_skill_sha256=str(
                    row["extraction_skill_sha256"]
                ),
                rollout_policy_version=str(
                    row["rollout_policy_version"] or ""
                ),
                unitization_version=str(row["unitization_version"]),
                hard_cue_inventory_version=str(
                    row["hard_cue_inventory_version"]
                ),
                max_units_per_request=int(
                    row["max_units_per_request"]
                ),
            )
            outcomes = tuple(
                dict(outcome)
                for outcome in (row["outcomes"] or [])
            )
            candidates = tuple(
                dict(candidate)
                for candidate in (row["candidates"] or [])
            )
            recovery_path = tuple(
                dict(item)
                for item in (row["recovery_path"] or [])
            )
            prefilter_observations = tuple(
                dict(item)
                for item in (row["prefilter_observations"] or [])
            )
            clause_contexts = tuple(
                dict(item)
                for item in (row["clause_contexts"] or [])
            )
            clause_context_fallbacks = tuple(
                dict(item)
                for item in (
                    row["clause_context_fallbacks"] or []
                )
            )
            completed_at = row["completed_at"]
            checkpoint = RuleExtractionCheckpoint(
                batch_id=str(row["batch_id"]),
                initial_batch_index=int(
                    row["initial_batch_index"]
                ),
                source_revision_id=str(
                    row["source_revision_id"]
                ),
                identity=identity,
                context_sha256=str(row["context_sha256"]),
                unit_ids=tuple(
                    str(unit_id) for unit_id in row["unit_ids"]
                ),
                outcomes=outcomes,
                candidates=candidates,
                attempt_count=int(row["attempt_count"]),
                recovery_path=recovery_path,
                prefilter_observations=prefilter_observations,
                clause_contexts=clause_contexts,
                clause_context_fallbacks=clause_context_fallbacks,
                completed_at=(
                    completed_at.isoformat()
                    if completed_at is not None
                    else ""
                ),
            )
            if (
                checkpoint.content_sha256
                != str(row["checkpoint_sha256"])
            ):
                raise RuleExtractionCheckpointError(
                    "RULE_EXTRACTION_CHECKPOINT_SHA256_MISMATCH:"
                    f"{checkpoint.initial_batch_index}"
                )
            checkpoints.append(checkpoint)
        return tuple(checkpoints)

    def save(self, checkpoint: RuleExtractionCheckpoint) -> None:
        checkpoint_sha256 = checkpoint.content_sha256
        unit_ids_sha256 = sha256_json(list(checkpoint.unit_ids))
        identity = checkpoint.identity
        with psycopg.connect(
            self._dsn,
            row_factory=dict_row,
            autocommit=False,
        ) as conn:
            inserted = conn.execute(
                """
                INSERT INTO rule_extraction_batch_checkpoint (
                    batch_id, initial_batch_index, source_revision_id,
                    extraction_version, source_snapshot_sha256,
                    prompt_key, prompt_version, schema_key,
                    schema_version, model_id,
                    extraction_skill_sha256, rollout_policy_version,
                    unitization_version,
                    hard_cue_inventory_version,
                    max_units_per_request, context_sha256,
                    unit_ids, unit_ids_sha256, outcomes, candidates,
                    attempt_count, recovery_path,
                    prefilter_observations, clause_contexts,
                    clause_context_fallbacks,
                    checkpoint_sha256
                ) VALUES (
                    %s::uuid, %s, %s::uuid, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (batch_id, initial_batch_index)
                DO NOTHING
                RETURNING batch_id
                """,
                (
                    checkpoint.batch_id,
                    checkpoint.initial_batch_index,
                    checkpoint.source_revision_id,
                    identity.extraction_version,
                    identity.source_snapshot_sha256,
                    identity.prompt_key,
                    identity.prompt_version,
                    identity.schema_key,
                    identity.schema_version,
                    identity.model_id,
                    identity.extraction_skill_sha256,
                    identity.rollout_policy_version,
                    identity.unitization_version,
                    identity.hard_cue_inventory_version,
                    identity.max_units_per_request,
                    checkpoint.context_sha256,
                    list(checkpoint.unit_ids),
                    unit_ids_sha256,
                    Jsonb(list(checkpoint.outcomes)),
                    Jsonb(list(checkpoint.candidates)),
                    checkpoint.attempt_count,
                    Jsonb(list(checkpoint.recovery_path)),
                    Jsonb(
                        list(checkpoint.prefilter_observations)
                    ),
                    Jsonb(list(checkpoint.clause_contexts)),
                    Jsonb(
                        list(checkpoint.clause_context_fallbacks)
                    ),
                    checkpoint_sha256,
                ),
            ).fetchone()
            if inserted is None:
                existing = conn.execute(
                    """
                    SELECT checkpoint_sha256
                    FROM rule_extraction_batch_checkpoint
                    WHERE batch_id = %s::uuid
                      AND initial_batch_index = %s
                    """,
                    (
                        checkpoint.batch_id,
                        checkpoint.initial_batch_index,
                    ),
                ).fetchone()
                if (
                    existing is None
                    or str(existing["checkpoint_sha256"])
                    != checkpoint_sha256
                ):
                    raise RuleExtractionCheckpointConflict(
                        "RULE_EXTRACTION_CHECKPOINT_CONFLICT:"
                        f"{checkpoint.initial_batch_index}"
                    )
                conn.commit()
                return
            conn.commit()
