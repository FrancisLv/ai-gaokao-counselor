"""Convert legacy charter TXT/JSON pairs into a charter import package."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

from rag.etl import iter_charter_files, parse_json_meta


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--university-map",
        type=Path,
        required=False,
        help="JSON object: external school_id or school name -> internal university id",
    )
    parser.add_argument(
        "--url-enrichment",
        type=Path,
        required=False,
        help="output from scripts/enrich_charter_urls.py",
    )
    parser.add_argument(
        "--shared-source",
        action="append",
        default=[],
        metavar="SOURCE=UNIVERSITY_ID,...",
        help=(
            "expand one charter shared by multiple universities, keyed by the "
            "source JSON/TXT file name or stem; repeat for multiple sources"
        ),
    )
    parser.add_argument("--province", default="湖南")
    parser.add_argument(
        "--categories",
        default="物理类,历史类",
        help="comma-separated categories",
    )
    parser.add_argument("--batch", default="本科批")
    return parser.parse_args()


def parse_shared_sources(values: list[str]) -> dict[str, list[int]]:
    shared_sources: dict[str, list[int]] = {}
    for raw_value in values:
        source, separator, ids_value = raw_value.partition("=")
        source_key = Path(source.strip()).stem
        if not separator or not source_key or not ids_value.strip():
            raise ValueError(
                "shared source must use SOURCE=UNIVERSITY_ID,... format"
            )
        university_ids: list[int] = []
        for item in ids_value.split(","):
            try:
                university_id = int(item.strip())
            except ValueError as error:
                raise ValueError(
                    f"invalid shared source university id: {item!r}"
                ) from error
            if university_id <= 0:
                raise ValueError(
                    f"invalid shared source university id: {university_id}"
                )
            if university_id not in university_ids:
                university_ids.append(university_id)
        if not university_ids:
            raise ValueError("shared source requires at least one university id")
        if source_key in shared_sources:
            raise ValueError(f"duplicate shared source: {source_key}")
        shared_sources[source_key] = university_ids
    return shared_sources


def safe_name(value: str) -> str:
    value = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff._-]+", "_", value).strip("_")
    return value[:80] or "charter"


def acquired_at(meta, txt_path: Path) -> str:
    if meta.update_time:
        for parser in (
            lambda value: datetime.fromisoformat(value),
            lambda value: datetime.strptime(value, "%Y-%m-%d %H:%M:%S"),
            lambda value: datetime.strptime(value, "%Y-%m-%d"),
        ):
            try:
                value = parser(meta.update_time)
                if value.tzinfo is None:
                    value = value.replace(tzinfo=timezone.utc)
                return value.isoformat()
            except ValueError:
                continue
    return datetime.fromtimestamp(
        txt_path.stat().st_mtime,
        tz=timezone.utc,
    ).isoformat()


def make_document(
    *,
    meta: Any,
    json_path: Path,
    txt_path: Path,
    university_id: int,
    school_id: str,
    province: str,
    categories: list[str],
    batch: str,
    enrichment: dict[str, Any],
    file_name: str | None = None,
) -> dict[str, Any]:
    output_name = file_name or (
        safe_name(
            f"{meta.school_name}_{meta.year}_{json_path.stem}"
        )
        + ".txt"
    )
    official_source_uri = enrichment.get("official_source_uri") or ""
    return {
        "university_id": int(university_id),
        "school_id": school_id or f"legacy-{university_id}",
        "application_year": int(meta.year),
        "title": meta.title or f"{meta.school_name}{meta.year}年招生章程",
        "provinces": [province],
        "categories": categories,
        "batches": [batch],
        "source_uri": official_source_uri,
        "acquired_from_uri": (
            enrichment.get("acquired_from_uri") or meta.url or ""
        ),
        "source_uri_type": enrichment.get("source_uri_type") or "",
        "acquired_at": acquired_at(meta, txt_path),
        "acquired_method": "LEGACY_LOCAL_ARCHIVE",
        "effective_from": f"{int(meta.year):04d}-01-01",
        "file_name": output_name,
        "_source_path": str(txt_path),
        "_source_file": json_path.name,
    }


def build_package(
    *,
    input_dir: Path,
    output_dir: Path,
    university_map: dict[str, Any],
    province: str,
    categories: list[str],
    batch: str,
    url_enrichment: dict[str, Any] | None = None,
    shared_sources: dict[str, list[int]] | None = None,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    documents = []
    skipped = []
    conflicts = []
    shared_source_inputs: dict[str, tuple[Any, Path, Path, dict[str, Any]]] = {}
    selected: dict[tuple[str, int], tuple[float, dict[str, Any]]] = {}
    shared_sources = {
        Path(source).stem: university_ids
        for source, university_ids in (shared_sources or {}).items()
    }
    for json_path, txt_path in iter_charter_files(input_dir):
        meta = parse_json_meta(json_path)
        external_id = str(meta.school_id or "").strip()
        enrichment = (url_enrichment or {}).get(json_path.name, {})
        if json_path.stem in shared_sources:
            shared_source_inputs[json_path.stem] = (
                meta,
                json_path,
                txt_path,
                enrichment,
            )
            continue
        university_id = enrichment.get("university_id")
        if university_id is None:
            university_id = university_map.get(external_id)
        if university_id is None:
            university_id = university_map.get(meta.school_name)
        if university_id is None:
            skipped.append(
                {
                    "file": txt_path.name,
                    "reason": "UNIVERSITY_NOT_MAPPED",
                    "school_id": external_id,
                    "school_name": meta.school_name,
                }
            )
            continue
        identity = (str(university_id), int(meta.year))
        document = make_document(
            meta=meta,
            json_path=json_path,
            txt_path=txt_path,
            university_id=int(university_id),
            school_id=external_id,
            province=province,
            categories=categories,
            batch=batch,
            enrichment=enrichment,
        )
        previous = selected.get(identity)
        if previous is not None:
            conflicts.append(
                {
                    "identity": list(identity),
                    "kept": document["_source_path"],
                    "replaced": previous[1]["_source_path"],
                }
            )
            if txt_path.stat().st_mtime <= previous[0]:
                continue
        selected[identity] = (txt_path.stat().st_mtime, document)

    missing_shared_sources = set(shared_sources) - set(shared_source_inputs)
    if missing_shared_sources:
        raise ValueError(
            "shared source file not found: "
            + ", ".join(sorted(missing_shared_sources))
        )
    shared_source_overrides = []
    for source_key, university_ids in shared_sources.items():
        meta, json_path, txt_path, enrichment = shared_source_inputs[source_key]
        expanded_documents = []
        for university_id in university_ids:
            identity = (str(university_id), int(meta.year))
            previous = selected.pop(identity, None)
            previous_document = previous[1] if previous is not None else None
            school_id = (
                previous_document["school_id"]
                if previous_document is not None
                else str(enrichment.get("school_id") or "")
            )
            file_name = (
                previous_document["file_name"]
                if previous_document is not None
                else safe_name(
                    f"{meta.school_name}_{university_id}_{meta.year}_"
                    f"{json_path.stem}"
                )
                + ".txt"
            )
            document = make_document(
                meta=meta,
                json_path=json_path,
                txt_path=txt_path,
                university_id=university_id,
                school_id=school_id,
                province=province,
                categories=categories,
                batch=batch,
                enrichment=enrichment,
                file_name=file_name,
            )
            selected[identity] = (txt_path.stat().st_mtime, document)
            expanded_documents.append(
                {
                    "university_id": university_id,
                    "school_id": document["school_id"],
                    "file_name": document["file_name"],
                    "replaced_file": (
                        previous_document["file_name"]
                        if previous_document is not None
                        else None
                    ),
                }
            )
        shared_source_overrides.append(
            {
                "file": txt_path.name,
                "university_ids": university_ids,
                "reason": "one charter is shared by multiple universities",
                "documents": expanded_documents,
            }
        )

    missing_official_urls = []
    for _, document in sorted(
        selected.values(),
        key=lambda item: (
            item[1]["school_id"],
            item[1]["application_year"],
        ),
    ):
        source_path = Path(document.pop("_source_path"))
        source_file = document.pop("_source_file")
        if not document["source_uri"]:
            missing_official_urls.append(
                {
                    "file": source_file,
                    "school_name": document["title"],
                    "university_id": document["university_id"],
                }
            )
        shutil.copy2(source_path, output_dir / document["file_name"])
        documents.append(document)
    manifest = {"schema_version": 1, "documents": documents}
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    report = {
        "source_documents": sum(1 for _ in iter_charter_files(input_dir)),
        "documents": len(documents),
        "skipped": skipped,
        "duplicates": conflicts,
        "missing_official_urls": missing_official_urls,
        "shared_source_overrides": shared_source_overrides,
    }
    (output_dir / "migration-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report


def main() -> None:
    args = parse_args()
    university_map = (
        json.loads(args.university_map.read_text(encoding="utf-8"))
        if args.university_map
        else {}
    )
    if not isinstance(university_map, dict):
        raise SystemExit("university_map must be a JSON object")
    categories = [
        item.strip()
        for item in args.categories.split(",")
        if item.strip()
    ]
    url_enrichment = None
    if args.url_enrichment:
        url_enrichment = json.loads(
            args.url_enrichment.read_text(encoding="utf-8")
        ).get("documents", {})
    report = build_package(
        input_dir=args.input_dir,
        output_dir=args.output_dir,
        university_map=university_map,
        province=args.province,
        categories=categories,
        batch=args.batch,
        url_enrichment=url_enrichment,
        shared_sources=parse_shared_sources(args.shared_source),
    )
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
