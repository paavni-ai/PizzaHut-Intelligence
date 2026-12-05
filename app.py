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
DECIDE = {
    "Competitor watch": BASE_PAGES["Competitor watch"],
    "Decision desk": du.page_desk,
    "Basket checkout": du.page_checkout,
    "Area map": du.page_map,
    "Offer designer": du.page_offers,
    "Offers & price moves": du.page_moves,
    "Pilot economics": du.page_finance,
}
REFERENCE = {k: v for k, v in BASE_PAGES.items() if k not in DECIDE}

st.set_page_config(page_title="Pizza Hut UAE · Market Intelligence", page_icon="🍕", layout="wide")
apply_styles()


def _slug(title: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in title.lower()).strip("-").replace("--", "-")


PAGE_OBJS = {title: st.Page(fn, title=title, url_path=_slug(title), default=(title == "Competitor watch"))
             for title, fn in {**DECIDE, **REFERENCE}.items()}
du.PAGE_REGISTRY = PAGE_OBJS
current = st.navigation(list(PAGE_OBJS.values()), position="hidden")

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
    st.markdown('<div class="nav-label">Watch &amp; decide</div>', unsafe_allow_html=True)
    for title, obj in PAGE_OBJS.items():
        if title in DECIDE:
            if title == current.title:
                st.markdown('<span class="nav-active"></span>', unsafe_allow_html=True)
            st.page_link(obj, label=title)
    st.markdown('<div class="nav-label">Reference</div>', unsafe_allow_html=True)
    for title, obj in PAGE_OBJS.items():
        if title in REFERENCE:
            if title == current.title:
                st.markdown('<span class="nav-active"></span>', unsafe_allow_html=True)
            st.page_link(obj, label=title)
    st.write("")
    st.markdown('<div class="foot">Pizza Hut vs 8 pizza chains across Talabat (17 UAE areas) and '
                'brand websites. Refreshed automatically every 6 hours.</div>', unsafe_allow_html=True)

current.run()
