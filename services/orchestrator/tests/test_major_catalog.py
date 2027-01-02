from __future__ import annotations

import unittest

import psycopg

from app.run_lifecycle.major_catalog import (
    MajorCatalogSnapshot,
    MajorCatalogUnavailable,
    PostgresMajorCatalog,
    StaticMajorCatalog,
)


class _Result:
    def __init__(
        self,
        *,
        row=None,
        rows=None,
    ) -> None:
        self._row = row
        self._rows = rows or []

    def fetchone(self):
        return self._row

    def fetchall(self):
        return self._rows


class _Connection:
    def __init__(
        self,
        *,
        version_row=None,
        major_rows=None,
        error: Exception | None = None,
    ) -> None:
        self.version_row = version_row
        self.major_rows = major_rows or []
        self.error = error
        self.executions: list[tuple[str, object]] = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def execute(self, query: str, params=None):
        self.executions.append((query, params))
        if self.error is not None:
            raise self.error
        normalized = " ".join(query.split())
        if normalized.startswith("SET TRANSACTION READ ONLY"):
            return _Result()
        if "FROM major_catalog_version" in normalized:
            return _Result(row=self.version_row)
        if "SELECT major_name" in normalized:
            return _Result(rows=self.major_rows)
        raise AssertionError(f"unexpected query: {normalized}")


class MajorCatalogTests(
    unittest.IsolatedAsyncioTestCase
):
    async def test_snapshot_normalizes_and_locks_professional_names(
        self,
    ):
        snapshot = MajorCatalogSnapshot(
            catalog_version=" catalog-v1 ",
            application_year=2025,
            major_names=(
                "计算机科学与技术",
                "动画",
                "计算机科学与技术",
                " ",
            ),
        )

        self.assertEqual(
            snapshot.catalog_version,
            "catalog-v1",
        )
        self.assertEqual(
            snapshot.major_names,
            ("动画", "计算机科学与技术"),
        )
        with self.assertRaises(ValueError):
            MajorCatalogSnapshot(
                catalog_version="catalog-v1",
                application_year=2025,
                major_names=(),
            )

    async def test_static_adapter_returns_exact_year_or_unavailable(
        self,
    ):
        snapshot = MajorCatalogSnapshot(
            catalog_version="catalog-v1",
            application_year=2025,
            major_names=("动画",),
        )
        catalog = StaticMajorCatalog((snapshot,))

        self.assertEqual(
            await catalog.snapshot(2025),
            snapshot,
        )
        with self.assertRaises(MajorCatalogUnavailable):
            await catalog.snapshot(2024)

    async def test_postgres_adapter_reads_sealed_complete_catalog(
        self,
    ):
        connection = _Connection(
            version_row={
                "catalog_version": "catalog-2025",
                "effective_year": 2025,
            },
            major_rows=(
                {"major_name": "计算机科学与技术"},
                {"major_name": "动画"},
            ),
        )
        calls = 0

        def connection_factory():
            nonlocal calls
            calls += 1
            return connection

        catalog = PostgresMajorCatalog(
            "postgresql://unused",
            connection_factory=connection_factory,
        )

        snapshot = await catalog.snapshot(2025)

        self.assertEqual(calls, 1)
        self.assertEqual(
            snapshot.catalog_version,
            "catalog-2025",
        )
        self.assertEqual(
            snapshot.major_names,
            ("动画", "计算机科学与技术"),
        )
        version_query = next(
            query
            for query, _params in connection.executions
            if "FROM major_catalog_version" in query
        )
        self.assertIn(
            "coverage_status = 'COMPLETE'",
            version_query,
        )
        self.assertIn("is_sealed = TRUE", version_query)
        self.assertIn("effective_year <= %s", version_query)

        self.assertEqual(
            await catalog.snapshot(2025),
            snapshot,
        )
        self.assertEqual(calls, 1)

    async def test_postgres_adapter_fails_closed_without_complete_catalog(
        self,
    ):
        catalog = PostgresMajorCatalog(
            "postgresql://unused",
            connection_factory=lambda: _Connection(),
        )
        with self.assertRaises(MajorCatalogUnavailable):
            await catalog.snapshot(2025)

        unavailable = PostgresMajorCatalog(
            "postgresql://unused",
            connection_factory=lambda: _Connection(
                error=psycopg.OperationalError("unavailable")
            ),
        )
        with self.assertRaises(MajorCatalogUnavailable):
            await unavailable.snapshot(2025)


if __name__ == "__main__":
    unittest.main()
