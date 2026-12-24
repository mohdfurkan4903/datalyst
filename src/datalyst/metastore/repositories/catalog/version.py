import psycopg


def bump_version(conn: psycopg.Connection, source_id: int) -> None:
    """Makes every process that keeps this catalog in memory load it again."""
    conn.execute(
        """
        UPDATE data_sources
        SET catalog_version = catalog_version + 1, last_synced_at = now(),
            updated_at = now()
        WHERE id = %s
        """,
        (source_id,),
    )
