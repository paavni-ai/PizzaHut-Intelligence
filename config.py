"""Paths. DATABASE_URL (env or Streamlit secrets) selects PostgreSQL; otherwise a local SQLite file is used."""
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("PIZZA_DATA_DIR", PROJECT_ROOT / "data")).expanduser().resolve()
DEFAULT_DB_PATH = Path(os.environ.get("PIZZA_DB_PATH", DATA_DIR / "pizza_intelligence.db")).expanduser().resolve()
