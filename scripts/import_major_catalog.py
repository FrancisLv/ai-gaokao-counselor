#!/usr/bin/env python3
"""Import an immutable national undergraduate major catalog version."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from major_class_resolution_store import (
    import_major_catalog_version,
    normalize_major_catalog_import,
)


def _load_catalog_file(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("目录文件顶层必须是 JSON 对象")
    required = (
        "catalog_version",
        "effective_year",
        "source_uri",
        "classes",
    )
    missing = [
        key
        for key in required
        if key not in payload or payload[key] in (None, "", [])
    ]
    if missing:
        raise ValueError(
            "目录文件缺少字段：" + "、".join(missing)
        )
    if not isinstance(payload["classes"], list):
        raise ValueError("classes 必须是数组")
    return payload


def _summary(payload: dict[str, Any]) -> dict[str, Any]:
    classes = list(payload["classes"])
    major_types = sorted(
        {
            str(member["major_type"])
            for class_item in classes
            for member in class_item.get("members") or []
        }
    )
    return {
        "catalog_version": payload["catalog_version"],
        "effective_year": payload["effective_year"],
        "source_uri": payload["source_uri"],
        "coverage_status": payload["coverage_status"],
        "content_sha256": payload["content_sha256"],
        "class_count": len(classes),
        "member_count": sum(
            len(class_item.get("members") or [])
            for class_item in classes
        ),
        "major_types": major_types,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "导入按报考年生效的不可变国家本科专业目录版本。"
        )
    )
    parser.add_argument(
        "--file",
        required=True,
        type=Path,
        help="目录 JSON 文件路径",
    )
    parser.add_argument(
        "--dsn",
        default=os.environ.get("AI_GAOKAO_DATABASE_URL", ""),
        help=(
            "PostgreSQL DSN；默认读取 AI_GAOKAO_DATABASE_URL"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只校验目录并输出哈希，不写入数据库",
    )
    args = parser.parse_args(argv)
    raw = _load_catalog_file(args.file)
    normalized = normalize_major_catalog_import(
        catalog_version=str(raw["catalog_version"]),
        effective_year=int(raw["effective_year"]),
        source_uri=str(raw["source_uri"]),
        coverage_status=str(
            raw.get("coverage_status") or "COMPLETE"
        ),
        classes=raw["classes"],
    )
    if args.dry_run:
        print(
            json.dumps(
                _summary(normalized),
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    dsn = str(args.dsn or "").strip()
    if not dsn:
        parser.error(
            "缺少 --dsn 或环境变量 AI_GAOKAO_DATABASE_URL"
        )
    with psycopg.connect(
        dsn,
        autocommit=False,
        row_factory=dict_row,
    ) as conn:
        try:
            imported = import_major_catalog_version(
                conn,
                catalog_version=str(raw["catalog_version"]),
                effective_year=int(raw["effective_year"]),
                source_uri=str(raw["source_uri"]),
                coverage_status=str(
                    raw.get("coverage_status") or "COMPLETE"
                ),
                classes=raw["classes"],
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    print(
        json.dumps(
            {
                **_summary(normalized),
                "catalog_version": imported.catalog_version,
                "content_sha256": imported.content_sha256,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"导入国家专业目录失败：{exc}", file=sys.stderr)
        raise SystemExit(1)
