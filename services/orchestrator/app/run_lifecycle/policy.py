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
        conn = psycopg.connect(self._dsn, row_factory=dict_row, autocommit=True)
        try:
            # manifest 不可变；独立只读事务先读历史时点，不更改任务或审核时钟。
            with conn.transaction():
                conn.execute("SET TRANSACTION READ ONLY")
                row = conn.execute(
                    "SELECT manifest FROM release WHERE release_id = %s",
                    (query.release_id,),
                ).fetchone()
            try:
                demo = parse_historical_demo(query.release_id, row["manifest"]) if row else None
            except RunLifecycleError as exc:
                raise PolicyRetrievalError(exc.reason) from exc
            as_of = demo.retrieval_as_of if demo is not None else self._as_of
            if (
                query.mode in {"hybrid", "vector"}
                and self._embedder is None
                and self._embedding_model
            ):
                try:
                    from rag.embedder import Embedder

                    self._embedder = Embedder(
                        model_name=self._embedding_model,
                    )
                except Exception as exc:
                    if query.mode == "vector":
                        raise PolicyRetrievalError(
                            "VECTOR_UNAVAILABLE",
                            "query embedding model could not be loaded",
                        ) from exc
                    return RetrievePolicy(
                        conn,
                        today=(
                            (lambda: as_of)
                            if as_of is not None
                            else None
                        ),
                    ).retrieve(query)
            return RetrievePolicy(
                conn,
                embedder=self._embedder,
                today=(
                    (lambda: as_of)
                    if as_of is not None
                    else None
                ),
            ).retrieve(query)
        finally:
            conn.close()
