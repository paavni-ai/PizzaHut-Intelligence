"""Pizza Hut UAE — market intelligence dashboard.

Every figure is written by the automated collector (`python -m src.live.run`,
scheduled twice daily in GitHub Actions) from live ordering platforms.
"""
import streamlit as st

from src.db.connection import get_database_url
from src.db.health import check_database_health
from src.live.store import ensure_live_schema, schema_version
from src.live import decision_ui as du
from src.live import evidence_ui as eu
from src.live.ui import PAGES as BASE_PAGES, apply_styles

# Sidebar groups, in order. The first page is the landing page.
TODAY = {
    "Findings": eu.page_findings,
    "Competitor watch": BASE_PAGES["Competitor watch"],
}
DECIDE = {
    "Decision desk": du.page_desk,
    "Basket checkout": du.page_checkout,
    "Area map": du.page_map,
    "Offer designer": du.page_offers,
    "Bundle value": eu.page_bundles,
    "Offers & price moves": du.page_moves,
    "Pilot economics": du.page_finance,
}
EVIDENCE = {
    "Evidence locker": eu.page_evidence,
    "Data and calendar": eu.page_data,
    "How numbers are made": eu.page_method,
    "Data status": BASE_PAGES["Data status"],
}
GROUPS = {"Today": TODAY, "Decide": DECIDE, "Evidence &amp; data": EVIDENCE}
_used = {t for g in GROUPS.values() for t in g}
REFERENCE = {k: v for k, v in BASE_PAGES.items() if k not in _used}
GROUPS["Reference"] = REFERENCE

st.set_page_config(page_title="Pizza Hut UAE · Market Intelligence", page_icon="🍕", layout="wide")
apply_styles()


def _slug(title: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in title.lower()).strip("-").replace("--", "-")


PAGE_OBJS = {title: st.Page(fn, title=title, url_path=_slug(title), default=(title == "Findings"))
             for title, fn in {t: f for g in GROUPS.values() for t, f in g.items()}.items()}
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
    for group, pages in GROUPS.items():
        st.markdown(f'<div class="nav-label">{group}</div>', unsafe_allow_html=True)
        for title in pages:
            if title == current.title:
                st.markdown('<span class="nav-active"></span>', unsafe_allow_html=True)
            st.page_link(PAGE_OBJS[title], label=title)
    st.write("")
    st.markdown('<div class="foot">Pizza Hut vs 8 pizza chains across Talabat (17 UAE areas) and '
                'brand websites. Refreshed automatically every 6 hours.</div>', unsafe_allow_html=True)

current.run()
