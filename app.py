"""Pizza Hut UAE — live competitor price intelligence.

Every number on these pages is written by the automated collector
(`python -m src.live.run`, scheduled daily in GitHub Actions) from the brands'
own ordering sites and the delivery apps. Nothing is typed in by hand.
"""
import streamlit as st

from src.db.connection import get_database_url
from src.db.health import check_database_health
from src.live.store import ensure_live_schema
from src.live.ui import PAGES

st.set_page_config(page_title="Pizza Hut UAE — Live Competitor Prices", page_icon="🍕", layout="wide")

if get_database_url():
    health = check_database_health()
    if not health["connected"]:
        st.title("Database connection failed")
        st.error(f"Could not connect to PostgreSQL ({health['error_type'] or 'connection error'}). "
                 "Check the DATABASE_URL secret and app logs.")
        st.stop()


@st.cache_resource(show_spinner=False)
def _schema_ready() -> bool:
    ensure_live_schema()
    return True


_schema_ready()

with st.sidebar:
    st.markdown("### 🍕 Pizza Hut UAE\n**Live competitor prices**")
    st.caption("Pizza Hut · Domino's · Papa John's · Freedom Pizza\n\nCollected automatically every day.")
    page = st.radio("Navigation", list(PAGES), label_visibility="collapsed")
    if st.button("↻ Reload latest data"):
        st.cache_data.clear()
        st.rerun()

PAGES[page]()
