"""权威本科专业目录快照与读取 adapter。"""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import threading
from typing import Any, Protocol

import psycopg
from psycopg.rows import dict_row


class MajorCatalogUnavailable(RuntimeError):
    """当前报考年没有可用的完整 sealed 专业目录。"""


@dataclass(frozen=True, slots=True)
class MajorCatalogSnapshot:
    """不可变的年度专业目录视图。"""

    catalog_version: str
    application_year: int
    major_names: tuple[str, ...]

    def __post_init__(self) -> None:
        version = str(self.catalog_version or "").strip()
        if not version:
            raise ValueError("major catalog version is required")
        if self.application_year <= 0:
            raise ValueError(
                "major catalog application year must be positive"
            )
        names = tuple(sorted({
            str(name).strip()
            for name in self.major_names
            if str(name).strip()
        }))
        if not names:
            raise ValueError(
                "major catalog snapshot requires at least one major"
            )
        object.__setattr__(self, "catalog_version", version)
        object.__setattr__(self, "major_names", names)


class MajorCatalog(Protocol):
    """按报考年提供完整专业目录快照。"""

    async def snapshot(
        self,
        application_year: int,
    ) -> MajorCatalogSnapshot: ...


class StaticMajorCatalog:
    """测试和离线回放使用的固定目录 adapter。"""

    def __init__(
        self,
        snapshots: Sequence[MajorCatalogSnapshot],
    ) -> None:
        by_year: dict[int, MajorCatalogSnapshot] = {}
        for snapshot in snapshots:
            if snapshot.application_year in by_year:
                raise ValueError(
                    "duplicate static major catalog year: "
                    f"{snapshot.application_year}"
                )
            by_year[snapshot.application_year] = snapshot
        self._by_year = by_year

    async def snapshot(
        self,
        application_year: int,
    ) -> MajorCatalogSnapshot:
        snapshot = self._by_year.get(application_year)
        if snapshot is None:
            raise MajorCatalogUnavailable(
                "complete major catalog unavailable for "
                f"{application_year}"
            )
        return snapshot


ConnectionFactory = Callable[[], Any]


class PostgresMajorCatalog:
    """从 sealed/COMPLETE 目录表读取并缓存年度快照。"""

    def __init__(
        self,
        dsn: str,
        *,
        connection_factory: ConnectionFactory | None = None,
    ) -> None:
        self._dsn = dsn
        self._connection_factory = (
            connection_factory
            or self._default_connection
        )
        self._cache: dict[int, MajorCatalogSnapshot] = {}
        self._cache_lock = threading.Lock()

    def _default_connection(self):
        return psycopg.connect(
            self._dsn,
            row_factory=dict_row,
        )

    async def snapshot(
        self,
        application_year: int,
    ) -> MajorCatalogSnapshot:
        if application_year <= 0:
            raise MajorCatalogUnavailable(
                "major catalog requires a positive year"
            )
        cached = self._cache.get(application_year)
        if cached is not None:
            return cached
        snapshot = await asyncio.to_thread(
            self._snapshot_sync,
            application_year,
        )
        with self._cache_lock:
            existing = self._cache.get(application_year)
            if existing is not None:
                return existing
            self._cache[application_year] = snapshot
        return snapshot

    def _snapshot_sync(
        self,
        application_year: int,
    ) -> MajorCatalogSnapshot:
        try:
            with self._connection_factory() as conn:
                conn.execute("SET TRANSACTION READ ONLY")
                version_row = conn.execute(
                    """
                    SELECT
                        catalog_version,
                        effective_year
                    FROM major_catalog_version
                    WHERE coverage_status = 'COMPLETE'
                      AND is_sealed = TRUE
                      AND effective_year <= %s
                    ORDER BY
                        effective_year DESC,
                        created_at DESC,
                        catalog_version DESC
                    LIMIT 1
                    """,
                    (application_year,),
                ).fetchone()
                if version_row is None:
                    raise MajorCatalogUnavailable(
                        "complete sealed major catalog unavailable "
                        f"for {application_year}"
                    )
                catalog_version = str(
                    version_row["catalog_version"]
                )
                rows = conn.execute(
                    """
                    SELECT major_name
                    FROM major_catalog_major
                    WHERE catalog_version = %s
                    ORDER BY
                        class_code,
                        member_order
                    """,
                    (catalog_version,),
                ).fetchall()
        except MajorCatalogUnavailable:
            raise
        except psycopg.Error as exc:
            raise MajorCatalogUnavailable(
                "major catalog database unavailable"
            ) from exc
        names = tuple(
            str(row["major_name"]).strip()
            for row in rows
            if str(row.get("major_name") or "").strip()
        )
        if not names:
            raise MajorCatalogUnavailable(
                "complete major catalog has no majors: "
                f"{catalog_version}"
            )
        return MajorCatalogSnapshot(
            catalog_version=catalog_version,
            application_year=int(
                version_row["effective_year"]
            ),
            major_names=names,
        )


__all__ = (
    "MajorCatalog",
    "MajorCatalogSnapshot",
    "MajorCatalogUnavailable",
    "PostgresMajorCatalog",
    "StaticMajorCatalog",
)
