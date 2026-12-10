"""Redacted connectivity and schema compatibility for runtime readiness."""

from __future__ import annotations
from typing import Any
from report_qa.config import settings

from .schema_contract import REQUIRED_SCHEMA_REVISION, schema_status


def postgres_health() -> dict[str, Any]:
    """No secret, DSN or raw driver error appears in this public probe."""
    if settings.persistence_backend != "postgres":
        return {"configured": False, "status": "disabled", "backend": "json"}
    try:
        import psycopg

        with psycopg.connect(
            settings.database_url, connect_timeout=3, prepare_threshold=None
        ) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL statement_timeout='2s'")
                cursor.execute(
                    "SELECT current_database(),current_schema(),to_regclass('public.alembic_version') IS NOT NULL"
                )
                database, schema, has_version = cursor.fetchone()
                revisions = []
                if has_version:
                    cursor.execute(
                        "SELECT version_num FROM public.alembic_version ORDER BY version_num"
                    )
                    revisions = [row[0] for row in cursor.fetchall()]
        return {
            "configured": True,
            "backend": "postgres",
            "database": database,
            "schema": schema,
            **schema_status(revisions),
        }
    except ModuleNotFoundError:
        return {
            "configured": True,
            "status": "missing_driver",
            "backend": "postgres",
            "error_code": "POSTGRES_DRIVER_MISSING",
        }
    except Exception as exc:
        return {
            "configured": True,
            "status": "unavailable",
            "backend": "postgres",
            "error_code": type(exc).__name__,
        }
