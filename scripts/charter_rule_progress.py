"""Runtime progress state for resumable rule extraction."""
from __future__ import annotations

import psycopg


class PostgresRuleExtractionProgressReporter:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def record_running(self, *, batch_id: str) -> None:
        with psycopg.connect(
            self._dsn,
            autocommit=False,
        ) as conn:
            conn.execute(
                """
                INSERT INTO rule_extraction_batch_progress (
                    batch_id, state, recovery_count,
                    last_failure_code, last_failure_message,
                    retryable, updated_at
                ) VALUES (
                    %s::uuid, 'RUNNING', 0, '', '', FALSE,
                    clock_timestamp()
                )
                ON CONFLICT (batch_id) DO UPDATE SET
                    state = 'RUNNING',
                    last_failure_code = '',
                    last_failure_message = '',
                    retryable = FALSE,
                    updated_at = clock_timestamp()
                """,
                (batch_id,),
            )
            conn.commit()

    def record_recovery(
        self,
        *,
        batch_id: str,
        failure_code: str,
        failure_message: str,
    ) -> None:
        with psycopg.connect(
            self._dsn,
            autocommit=False,
        ) as conn:
            conn.execute(
                """
                INSERT INTO rule_extraction_batch_progress (
                    batch_id, state, recovery_count,
                    last_failure_code, last_failure_message,
                    retryable, updated_at
                ) VALUES (
                    %s::uuid, 'RECOVERING', 1, %s, %s, FALSE,
                    clock_timestamp()
                )
                ON CONFLICT (batch_id) DO UPDATE SET
                    state = 'RECOVERING',
                    recovery_count =
                        rule_extraction_batch_progress.recovery_count + 1,
                    last_failure_code = EXCLUDED.last_failure_code,
                    last_failure_message =
                        EXCLUDED.last_failure_message,
                    retryable = FALSE,
                    updated_at = clock_timestamp()
                """,
                (
                    batch_id,
                    failure_code[:128],
                    failure_message[:1000],
                ),
            )
            conn.commit()

    def record_infrastructure_failure(
        self,
        *,
        batch_id: str,
        failure_code: str,
        failure_message: str,
    ) -> None:
        with psycopg.connect(
            self._dsn,
            autocommit=False,
        ) as conn:
            conn.execute(
                """
                INSERT INTO rule_extraction_batch_progress (
                    batch_id, state, recovery_count,
                    last_failure_code, last_failure_message,
                    retryable, updated_at
                ) VALUES (
                    %s::uuid, 'INFRASTRUCTURE_FAILURE', 0,
                    %s, %s, TRUE, clock_timestamp()
                )
                ON CONFLICT (batch_id) DO UPDATE SET
                    state = 'INFRASTRUCTURE_FAILURE',
                    last_failure_code = EXCLUDED.last_failure_code,
                    last_failure_message =
                        EXCLUDED.last_failure_message,
                    retryable = TRUE,
                    updated_at = clock_timestamp()
                """,
                (
                    batch_id,
                    failure_code[:128],
                    failure_message[:1000],
                ),
            )
            conn.commit()
