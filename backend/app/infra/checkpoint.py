from __future__ import annotations

"""LangGraph PostgreSQL checkpointer lifecycle."""

from contextlib import AbstractContextManager
from typing import Any


class PostgresCheckpointRuntime:
    """Own a PostgresSaver context and initialize its schema once."""

    def __init__(self, dsn: str) -> None:
        if not dsn:
            raise ValueError("POSTGRES_DSN is required for PostgreSQL checkpoints")
        self.dsn = dsn
        self._context: AbstractContextManager[Any] | None = None
        self.saver: Any | None = None

    def open(self) -> Any:
        from langgraph.checkpoint.postgres import PostgresSaver

        self._context = PostgresSaver.from_conn_string(self.dsn)
        self.saver = self._context.__enter__()
        self.saver.setup()
        return self.saver

    def close(self) -> None:
        if self._context is not None:
            self._context.__exit__(None, None, None)
            self._context = None
            self.saver = None
