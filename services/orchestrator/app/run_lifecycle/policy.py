"""RunLifecycle 到 RetrievePolicy 的后台适配器。"""
from __future__ import annotations

import asyncio
from datetime import date

import psycopg
from psycopg.rows import dict_row

from app.run_lifecycle.historical_demo import parse_historical_demo
from app.run_lifecycle.models import RunLifecycleError
from rag.policy_retrieval import (
    PolicyRetrievalError,
    PolicyRetrievalQuery,
    PolicyRetrievalResult,
    RetrievePolicy,
)


class PostgresPolicyRetriever:
    """为每次 POLICY_QA 创建独立只读连接，避免共享同步连接跨线程。"""

    def __init__(
        self,
        dsn: str,
        *,
        embedding_model: str | None = None,
        as_of: date | None = None,
    ) -> None:
        self._dsn = dsn
        self._embedding_model = embedding_model
        self._as_of = as_of
        self._embedder = None

    async def retrieve(
        self,
        query: PolicyRetrievalQuery,
    ) -> PolicyRetrievalResult:
        return await asyncio.to_thread(self._retrieve_sync, query)

    def _retrieve_sync(
        self,
        query: PolicyRetrievalQuery,
    ) -> PolicyRetrievalResult:
        self._ensure_embedder(query.mode)
        conn = psycopg.connect(self._dsn, row_factory=dict_row)
        try:
            # manifest 与实际检索共用同一只读快照，不能只保护 manifest 查询。
            with conn.transaction():
                conn.execute("SET TRANSACTION READ ONLY")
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
        ).retrieve(query)

    def _ensure_embedder(self, mode: str) -> None:
        if (
            mode not in {"hybrid", "vector"}
            or self._embedder is not None
            or not self._embedding_model
        ):
            return
        try:
            from rag.embedder import Embedder

            self._embedder = Embedder(model_name=self._embedding_model)
        except Exception as exc:
            if mode == "vector":
                raise PolicyRetrievalError(
                    "VECTOR_UNAVAILABLE",
                    "query embedding model could not be loaded",
                ) from exc
            # Hybrid can still run the keyword path with the same hard filters.
            self._embedder = None
