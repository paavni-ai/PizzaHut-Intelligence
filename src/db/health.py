"""Read-only database connectivity check. Never exposes connection details."""
from typing import Any, Optional

from src.db.connection import get_connection, get_database_backend_config


def check_database_health(db_path: Optional[str] = None) -> dict[str, Any]:
    backend, source = get_database_backend_config()
    result: dict[str, Any] = {"backend": backend, "configuration_source": source,
                              "connected": False, "error_type": None}
    try:
        conn = get_connection(db_path)
        try:
            conn.execute("SELECT 1").fetchone()
            result["connected"] = True
        finally:
            conn.close()
    except Exception as exc:  # driver messages can include credentials; keep only the class name
        result["error_type"] = type(exc).__name__
    return result
