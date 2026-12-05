"""Pizza Hut UAE — market intelligence dashboard.

Every figure is written by the automated collector (`python -m src.live.run`,
scheduled twice daily in GitHub Actions) from live ordering platforms.
"""
import streamlit as st

from src.db.connection import get_database_url
from src.db.health import check_database_health
from src.live.store import ensure_live_schema, schema_version
from src.live import decision_ui as du
from src.live.ui import PAGES as BASE_PAGES, apply_styles

# Decision tools first, then the reference pages.
PAGES = {
    "Decision desk": du.page_desk,
    "Basket checkout": du.page_checkout,
    "Area map": du.page_map,
    "Offer designer": du.page_offers,
    "Offers & price moves": du.page_moves,
    "Pilot economics": du.page_finance,
    **BASE_PAGES,
}

st.set_page_config(page_title="Pizza Hut UAE · Market Intelligence", page_icon="🍕", layout="wide")
apply_styles()

if get_database_url():
    health = check_database_health()
    if not health["connected"]:
        st.error("The data service is temporarily unavailable. Please try again shortly.")
        st.stop()


@st.cache_resource(show_spinner=False)
def _schema_ready(version: str) -> bool:
    # Keyed by schema version: a deploy that changes the tables re-runs the upgrade.
    ensure_live_schema()
    return True


_schema_ready(schema_version())

token = st.query_params.get("unsubscribe")
if token:
    from src.live.store import unsubscribe
    if unsubscribe(str(token)):
        st.success("You've been unsubscribed from the morning briefing.")
    else:
        st.info("This unsubscribe link has already been used or is not valid.")
    st.query_params.clear()

with st.sidebar:
    st.markdown('<div class="brand">Pizza Hut <span>UAE</span></div>'
                '<div class="brand-sub">Market Intelligence</div>', unsafe_allow_html=True)
    st.write("")
    page = st.radio("Navigation", list(PAGES), label_visibility="collapsed", key="nav")
    st.write("")
    st.markdown('<div class="foot">Pizza Hut vs 8 pizza chains across Talabat (17 UAE areas) and '
                'brand websites. Refreshed automatically every 6 hours.</div>', unsafe_allow_html=True)

PAGES[page]()
