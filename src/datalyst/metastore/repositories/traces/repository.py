from datetime import timedelta

from datalyst.metastore.repositories.traces.log_lines import LogLines
from datalyst.metastore.repositories.traces.span_storage import SpanStorage
from datalyst.metastore.repositories.traces.trace_reading import TraceReading


class TraceRepository(SpanStorage, TraceReading, LogLines):
    """Traces, their spans and the log lines. Every part works on its own and has
    its own file."""

    def purge(self, older_than: timedelta) -> int:
        """Delete traces, spans and log lines older than ``older_than``. Returns how
        many traces that were."""
        with self._pool.connection() as conn:
            removed = conn.execute(
                "DELETE FROM traces WHERE started_at < now() - %s", (older_than,)
            ).rowcount
            conn.execute(
                "DELETE FROM spans WHERE started_at < now() - %s", (older_than,)
            )
            conn.execute(
                "DELETE FROM log_records WHERE created_at < now() - %s", (older_than,)
            )
        return removed
