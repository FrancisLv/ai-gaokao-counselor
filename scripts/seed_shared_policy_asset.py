"""Validate and seed a reviewed shared official policy asset."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping

import psycopg


class SharedPolicyAssetError(ValueError):
    """A shared policy asset violates the controlled contract."""


@dataclass(frozen=True)
class ClauseDraft:
    clause_id: str
    parent_clause_id: str | None
    clause_path: str
    ordinal: int
    heading: str
    text: str
    char_start: int
    char_end: int
    content_sha256: str


@dataclass(frozen=True)
class PolicyDraft:
    policy_key: str
    title: str
    document_number: str
    issuers: tuple[str, ...]
    jurisdiction: str
    aliases: tuple[str, ...]
    official_url: str
    user_facing_url: str
    backup_url: str
    promulgated_on: date
    published_on: date
    retrieved_at: datetime
    validity_note: str
    revision_label: str
    revision_id: str
    revision_sha256: str
    full_text: str
    clauses: tuple[ClauseDraft, ...]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _required_string(raw: Mapping[str, Any], field: str) -> str:
    value = raw.get(field)
    if not isinstance(value, str) or not value.strip():
        raise SharedPolicyAssetError(f"SHARED_POLICY_FIELD_REQUIRED:{field}")
    return value.strip()


def _required_string_list(
    raw: Mapping[str, Any],
    field: str,
    *,
    allow_empty: bool = False,
) -> tuple[str, ...]:
    value = raw.get(field)
    if not isinstance(value, list):
        raise SharedPolicyAssetError(f"SHARED_POLICY_LIST_REQUIRED:{field}")
    if not allow_empty and not value:
        raise SharedPolicyAssetError(f"SHARED_POLICY_LIST_EMPTY:{field}")
    result = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise SharedPolicyAssetError(f"SHARED_POLICY_LIST_INVALID:{field}")
        result.append(item.strip())
    if len(set(result)) != len(result):
        raise SharedPolicyAssetError(f"SHARED_POLICY_LIST_DUPLICATE:{field}")
    return tuple(result)


def _required_date(raw: Mapping[str, Any], field: str) -> date:
    value = _required_string(raw, field)
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise SharedPolicyAssetError(
            f"SHARED_POLICY_DATE_INVALID:{field}"
        ) from exc


def _required_datetime(raw: Mapping[str, Any], field: str) -> datetime:
    value = _required_string(raw, field)
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise SharedPolicyAssetError(
            f"SHARED_POLICY_DATETIME_INVALID:{field}"
        ) from exc


def _required_url(
    raw: Mapping[str, Any],
    field: str,
    *,
    schemes: tuple[str, ...],
) -> str:
    value = _required_string(raw, field)
    if not value.startswith(schemes):
        raise SharedPolicyAssetError(
            f"SHARED_POLICY_URL_SCHEME_INVALID:{field}"
        )
    return value


def load_asset(path: Path) -> Mapping[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SharedPolicyAssetError("SHARED_POLICY_ASSET_INVALID") from exc
    if not isinstance(raw, dict):
        raise SharedPolicyAssetError("SHARED_POLICY_ASSET_OBJECT_REQUIRED")
    return raw


def build_policy_draft(
    raw: Mapping[str, Any],
) -> PolicyDraft:
    policy_key = _required_string(raw, "policy_key")
    if not re.fullmatch(r"[a-z0-9_]{3,80}", policy_key):
        raise SharedPolicyAssetError("SHARED_POLICY_KEY_INVALID")
    document = raw.get("document")
    if not isinstance(document, Mapping):
        raise SharedPolicyAssetError("SHARED_POLICY_DOCUMENT_REQUIRED")
    document_heading = _required_string(document, "heading")
    sections = document.get("sections")
    if not isinstance(sections, list) or not sections:
        raise SharedPolicyAssetError("SHARED_POLICY_SECTIONS_REQUIRED")

    full_text = ""
    clause_spans: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    ordinal = 0

    def append_text(text: str) -> tuple[int, int]:
        nonlocal full_text
        if full_text:
            full_text += "\n"
        start = len(full_text)
        full_text += text
        return start, len(full_text)

    def add_item(
        item: Mapping[str, Any],
        parent_path: str,
    ) -> None:
        nonlocal ordinal
        item_key = _required_string(item, "key")
        if not re.fullmatch(r"[a-z0-9-]+", item_key):
            raise SharedPolicyAssetError(
                f"SHARED_POLICY_CLAUSE_KEY_INVALID:{item_key}"
            )
        clause_path = f"{parent_path}/{item_key}"
        if clause_path in seen_keys:
            raise SharedPolicyAssetError(
                f"SHARED_POLICY_CLAUSE_DUPLICATE:{clause_path}"
            )
        seen_keys.add(clause_path)
        item_text = _required_string(item, "text")
        start, _ = append_text(item_text)
        children = item.get("items", [])
        if not isinstance(children, list):
            raise SharedPolicyAssetError(
                f"SHARED_POLICY_CLAUSE_ITEMS_INVALID:{clause_path}"
            )
        for child in children:
            if not isinstance(child, Mapping):
                raise SharedPolicyAssetError(
                    f"SHARED_POLICY_CLAUSE_ITEM_INVALID:{clause_path}"
                )
            add_item(child, clause_path)
        end = len(full_text)
        ordinal += 1
        clause_spans.append(
            {
                "clause_path": clause_path,
                "parent_path": parent_path,
                "ordinal": ordinal,
                "heading": "",
                "start": start,
                "end": end,
            }
        )

    append_text(document_heading)
    for section in sections:
        if not isinstance(section, Mapping):
            raise SharedPolicyAssetError("SHARED_POLICY_SECTION_INVALID")
        section_key = _required_string(section, "key")
        if not re.fullmatch(r"article-[0-9]+", section_key):
            raise SharedPolicyAssetError(
                f"SHARED_POLICY_SECTION_KEY_INVALID:{section_key}"
            )
        if section_key in seen_keys:
            raise SharedPolicyAssetError(
                f"SHARED_POLICY_CLAUSE_DUPLICATE:{section_key}"
            )
        seen_keys.add(section_key)
        section_heading = _required_string(section, "heading")
        section_start, _ = append_text(section_heading)
        items = section.get("items")
        if not isinstance(items, list) or not items:
            raise SharedPolicyAssetError(
                f"SHARED_POLICY_SECTION_ITEMS_REQUIRED:{section_key}"
            )
        for item in items:
            if not isinstance(item, Mapping):
                raise SharedPolicyAssetError(
                    f"SHARED_POLICY_ITEM_INVALID:{section_key}"
                )
            add_item(item, section_key)
        trailing = section.get("trailing_text")
        if trailing is not None:
            if not isinstance(trailing, str) or not trailing.strip():
                raise SharedPolicyAssetError(
                    f"SHARED_POLICY_TRAILING_INVALID:{section_key}"
                )
            append_text(trailing.strip())
        section_end = len(full_text)
        ordinal += 1
        clause_spans.append(
            {
                "clause_path": section_key,
                "parent_path": None,
                "ordinal": ordinal,
                "heading": section_heading,
                "start": section_start,
                "end": section_end,
            }
        )

    required_clauses = raw.get("required_clause_paths", ["article-1"])
    if (
        not isinstance(required_clauses, list)
        or not required_clauses
        or any(
            not isinstance(path, str)
            or not re.fullmatch(
                r"article-[0-9]+(?:/item-[0-9]+)*",
                path,
            )
            for path in required_clauses
        )
    ):
        raise SharedPolicyAssetError(
            "SHARED_POLICY_REQUIRED_CLAUSE_PATHS_INVALID"
        )
    if any(path not in seen_keys for path in required_clauses):
        raise SharedPolicyAssetError(
            "SHARED_POLICY_REQUIRED_CLAUSES_MISSING"
        )

    ordered_spans = sorted(
        clause_spans,
        key=lambda span: (
            span["clause_path"].count("/"),
            span["ordinal"],
        ),
    )
    for ordinal, span in enumerate(ordered_spans, start=1):
        span["ordinal"] = ordinal
    promulgated_on = _required_date(raw, "promulgated_on")
    published_on = _required_date(raw, "published_on")
    retrieved_at = _required_datetime(raw, "retrieved_at")
    official_url = _required_url(
        raw,
        "official_url",
        schemes=("http://", "https://"),
    )
    user_facing_url = _required_url(
        raw,
        "user_facing_url",
        schemes=("https://",),
    )
    backup_url = _required_url(
        raw,
        "backup_url",
        schemes=("https://",),
    )
    revision_sha256 = _sha256(
        json.dumps(
            {
                "policy_key": policy_key,
                "title": _required_string(raw, "title"),
                "document_number": _required_string(
                    raw,
                    "document_number",
                ),
                "issuers": list(_required_string_list(raw, "issuers")),
                "jurisdiction": _required_string(raw, "jurisdiction"),
                "aliases": list(_required_string_list(raw, "aliases")),
                "official_url": official_url,
                "user_facing_url": user_facing_url,
                "backup_url": backup_url,
                "promulgated_on": promulgated_on.isoformat(),
                "published_on": published_on.isoformat(),
                "retrieved_at": retrieved_at.isoformat(),
                "validity_note": _required_string(raw, "validity_note"),
                "revision_label": _required_string(
                    raw,
                    "revision_label",
                ),
                "full_text": full_text,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    )
    revision_id = (
        f"policy_revision_{policy_key}_{revision_sha256[:16]}"
    )
    parent_ids = {
        span["clause_path"]: "policy_clause_"
        + _sha256(
            f"{revision_id}\0{span['clause_path']}"
        )[:24]
        for span in ordered_spans
    }
    clauses = []
    for span in ordered_spans:
        parent_path = span["parent_path"]
        text = full_text[span["start"] : span["end"]]
        clauses.append(
            ClauseDraft(
                clause_id=parent_ids[span["clause_path"]],
                parent_clause_id=(
                    parent_ids[parent_path]
                    if parent_path is not None
                    else None
                ),
                clause_path=span["clause_path"],
                ordinal=span["ordinal"],
                heading=span["heading"],
                text=text,
                char_start=span["start"],
                char_end=span["end"],
                content_sha256=_sha256(text),
            )
        )
    clauses.sort(key=lambda clause: clause.ordinal)
    children = {
        clause.parent_clause_id
        for clause in clauses
        if clause.parent_clause_id is not None
    }
    if any(
        clause.parent_clause_id and clause.parent_clause_id not in parent_ids.values()
        for clause in clauses
    ):
        raise SharedPolicyAssetError("SHARED_POLICY_CLAUSE_PARENT_MISSING")
    if len(children) == len(clauses):
        raise SharedPolicyAssetError("SHARED_POLICY_CLAUSE_TREE_INVALID")

    return PolicyDraft(
        policy_key=policy_key,
        title=_required_string(raw, "title"),
        document_number=_required_string(raw, "document_number"),
        issuers=_required_string_list(raw, "issuers"),
        jurisdiction=_required_string(raw, "jurisdiction"),
        aliases=_required_string_list(raw, "aliases"),
        official_url=official_url,
        user_facing_url=user_facing_url,
        backup_url=backup_url,
        promulgated_on=promulgated_on,
        published_on=published_on,
        retrieved_at=retrieved_at,
        validity_note=_required_string(raw, "validity_note"),
        revision_label=_required_string(raw, "revision_label"),
        revision_id=revision_id,
        revision_sha256=revision_sha256,
        full_text=full_text,
        clauses=tuple(clauses),
    )


def seed_policy(
    dsn: str,
    draft: PolicyDraft,
    *,
    activate: bool,
    reviewed_by: str,
) -> dict[str, Any]:
    reviewed_by = reviewed_by.strip()
    if activate and not reviewed_by:
        raise SharedPolicyAssetError(
            "SHARED_POLICY_REVIEWER_REQUIRED_FOR_ACTIVATION"
        )
    with psycopg.connect(dsn, autocommit=False) as conn:
        with conn.transaction():
            existing_identity = conn.execute(
                """
                SELECT document_number, issuers, jurisdiction
                FROM shared_policy_document
                WHERE policy_identity_id = %s
                """,
                (draft.policy_key,),
            ).fetchone()
            if existing_identity is not None and (
                existing_identity[0] != draft.document_number
                or set(existing_identity[1]) != set(draft.issuers)
                or existing_identity[2] != draft.jurisdiction
            ):
                raise SharedPolicyAssetError(
                    "SHARED_POLICY_IDENTITY_CONFLICT"
                )
            conn.execute(
                """
                INSERT INTO shared_policy_document (
                    policy_identity_id, canonical_title, document_number,
                    issuers, jurisdiction, aliases
                ) VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (policy_identity_id) DO UPDATE SET
                    canonical_title = EXCLUDED.canonical_title,
                    aliases = EXCLUDED.aliases
                """,
                (
                    draft.policy_key,
                    draft.title,
                    draft.document_number,
                    list(draft.issuers),
                    draft.jurisdiction,
                    list(draft.aliases),
                ),
            )
            existing = conn.execute(
                """
                SELECT content_sha256
                FROM policy_doc
                WHERE id = %s
                """,
                (draft.revision_id,),
            ).fetchone()
            if existing is not None and existing[0] != draft.revision_sha256:
                raise SharedPolicyAssetError(
                    "SHARED_POLICY_REVISION_IDENTITY_CONFLICT"
                )
            conn.execute(
                """
                INSERT INTO policy_doc (
                    id, title, issuer, effective_year, region, source_uri,
                    raw_path, document_type, issuer_type, issuer_id, school_id,
                    fetched_at, content_sha256, raw_storage_uri,
                    policy_identity_id, revision_label, document_number,
                    issuers, official_url, user_facing_url, backup_url,
                    promulgated_on, published_on, full_text, review_status,
                    reviewed_by, reviewed_at, validity_note
                ) VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, 'physical_exam', 'national', %s, NULL,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, 'PENDING_REVIEW',
                    NULL, NULL, %s
                )
                ON CONFLICT (id) DO NOTHING
                """,
                (
                    draft.revision_id,
                    draft.title,
                    "、".join(draft.issuers),
                    draft.promulgated_on.year,
                    draft.jurisdiction,
                    draft.official_url,
                    draft.policy_key,
                    draft.policy_key,
                    draft.retrieved_at,
                    draft.revision_sha256,
                    draft.revision_id,
                    draft.policy_key,
                    draft.revision_label,
                    draft.document_number,
                    list(draft.issuers),
                    draft.official_url,
                    draft.user_facing_url,
                    draft.backup_url,
                    draft.promulgated_on,
                    draft.published_on,
                    draft.full_text,
                    draft.validity_note,
                ),
            )
            if activate:
                conn.execute(
                    """
                    UPDATE policy_doc
                    SET review_status = 'SUPERSEDED'
                    WHERE policy_identity_id = %s
                      AND review_status = 'ACTIVE'
                      AND id <> %s
                    """,
                    (draft.policy_key, draft.revision_id),
                )
                conn.execute(
                    """
                    UPDATE policy_doc
                    SET review_status = 'ACTIVE',
                        reviewed_by = %s,
                        reviewed_at = clock_timestamp()
                    WHERE id = %s
                    """,
                    (reviewed_by, draft.revision_id),
                )
            for clause in draft.clauses:
                conn.execute(
                    """
                    INSERT INTO shared_policy_clause (
                        policy_clause_id, policy_revision_id,
                        parent_clause_id, clause_path, ordinal, heading,
                        text, char_start, char_end, content_sha256
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s
                    )
                    ON CONFLICT (policy_clause_id) DO NOTHING
                    """,
                    (
                        clause.clause_id,
                        draft.revision_id,
                        clause.parent_clause_id,
                        clause.clause_path,
                        clause.ordinal,
                        clause.heading,
                        clause.text,
                        clause.char_start,
                        clause.char_end,
                        clause.content_sha256,
                    ),
                )
    return {
        "policy_identity_id": draft.policy_key,
        "policy_revision_id": draft.revision_id,
        "revision_sha256": draft.revision_sha256,
        "clause_count": len(draft.clauses),
        "activated": activate,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--asset", required=True, type=Path)
    parser.add_argument("--activate", action="store_true")
    parser.add_argument("--reviewed-by", default="")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    draft = build_policy_draft(load_asset(args.asset))
    result = seed_policy(
        args.dsn,
        draft,
        activate=args.activate,
        reviewed_by=args.reviewed_by,
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
