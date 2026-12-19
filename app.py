import base64
import logging
import threading
import time
from pathlib import Path

import streamlit as st

from data_job import (
    DEFAULT_HISTORY_CSV,
    INIT_LOCK_WAIT_SECONDS,
    database_status,
    initialise_database,
)

log = logging.getLogger("cardamom.app")

# set_page_config must be the first Streamlit command
st.set_page_config(
    page_title="Cardamom Market Intelligence",
    page_icon="🌱",
    layout="wide",
    initial_sidebar_state="expanded"
)

ASSETS = Path(__file__).parent / "assets"


# --------------------------------------------------
# AUTOMATIC DATABASE INITIALIZATION
# --------------------------------------------------

@st.cache_resource
def _initialisation_lock():
    """One lock shared by every session in this server process.
    (data_job.initialise_database adds a file lock for other processes.)"""
    return threading.Lock()


def _prepare_database():
    """
    Run the first-time load, one session at a time.

    The wait for other sessions (thread lock) and for other processes
    (file lock inside initialise_database) shares ONE deadline of
    INIT_LOCK_WAIT_SECONDS, so a visitor never waits longer than that
    in total. Raises TimeoutError when the wait runs out.
    """

    deadline = time.monotonic() + INIT_LOCK_WAIT_SECONDS

    lock = _initialisation_lock()

    if not lock.acquire(timeout=INIT_LOCK_WAIT_SECONDS):
        raise TimeoutError("Database initialization lock timed out.")

    try:
        initialise_database(
            lock_wait=max(0.0, deadline - time.monotonic())
        )
    finally:
        lock.release()


def initialize_public_database():
    """
    Make sure the public database is ready before any page loads.

    "Ready" means the tables exist, auction records and daily prices are
    stored, and the historical load left its completion record. A file
    that merely exists is not enough: an empty or half-loaded database is
    completed (nothing already stored is ever deleted), and a database
    that is already complete is left alone.

    Sessions that arrive during the first load wait for it instead of
    starting a second one.
    """

    state, _ = database_status()

    if state == "ready":
        return

    if state == "unreadable":
        log.error("Public database file is unreadable.")
        st.error(
            "The market database could not be opened. "
            "Please try again later."
        )
        st.stop()

    if not DEFAULT_HISTORY_CSV.exists():
        log.error("Historical auction dataset is missing.")
        st.error(
            "The historical auction dataset is missing, so the market "
            "data cannot be prepared."
        )
        st.stop()

    try:
        with st.spinner("Preparing historical cardamom market data..."):
            _prepare_database()

    except TimeoutError:
        log.error("Timed out waiting for another session to prepare data.")
        st.warning(
            "The market data is still being prepared. "
            "Please refresh this page in a minute."
        )
        st.stop()

    except Exception as error:
        # Full details go to the server log, not to the public page.
        log.exception("Database initialization failed")
        st.error(
            "The market data could not be prepared "
            f"({type(error).__name__}). Please try again later."
        )
        st.stop()


initialize_public_database()


# --------------------------------------------------
# IMAGE HELPER
# --------------------------------------------------

@st.cache_data(show_spinner=False)
def data_uri(filename: str):
    """Return a base64 data URI for assets/<filename>, or None if missing."""

    path = ASSETS / filename

    if not path.exists():
        return None

    mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }.get(path.suffix.lower(), "image/png")

    return (
        f"data:{mime};base64,"
        + base64.b64encode(path.read_bytes()).decode()
    )


# --------------------------------------------------
# GLOBAL STYLES
# --------------------------------------------------

GLOBAL_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

html, body, .stApp {
    font-family:'Inter',sans-serif;
}

.stApp {
    background:#020A0A;
    color:#F1F5F4;
}

.block-container {
    max-width:1600px;
    padding:2rem 2rem 3rem;
}

header[data-testid="stHeader"] {
    background:transparent;
}

h1, h2, h3, h4, h5 {
    font-family:'Inter',sans-serif;
    color:#F1F5F4 !important;
    font-weight:700 !important;
}

h1 {
    font-size:32px !important;
}

h2 {
    font-size:25px !important;
}

h3 {
    font-size:19px !important;
    font-weight:600 !important;
}

h5 {
    font-size:15px !important;
    font-weight:600 !important;
}

p, label {
    color:#A5B8B5;
    font-family:'Inter',sans-serif;
}

hr {
    border-color:#203A35 !important;
}

section[data-testid="stSidebar"] {
    background:#031412;
    border-right:1px solid #203A35;
}

section[data-testid="stSidebar"] [data-testid="stSidebarContent"] {
    display:flex;
    flex-direction:column;
    padding-bottom:90px;
}

section[data-testid="stSidebar"] [data-testid="stSidebarHeader"] {
    order:-2;
    height:auto;
    min-height:0;
    padding:0.6rem 0.8rem 0;
    margin:0;
}

section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {
    order:-1;
    padding-top:0.25rem !important;
    padding-bottom:0 !important;
    margin:0;
}

section[data-testid="stSidebar"] [data-testid="stSidebarNav"] {
    padding-top:0;
    margin-top:0;
}

section[data-testid="stSidebar"] h2 {
    color:#E5B83E !important;
}

[data-testid="stSidebarNav"] a {
    border-radius:8px;
    transition:0.2s ease;
}

[data-testid="stSidebarNav"] a span {
    color:#A5B8B5;
    font-size:14px;
    font-weight:500;
}

[data-testid="stSidebarNav"] a:hover {
    background:#07251F;
}

[data-testid="stSidebarNav"] a[aria-current="page"] {
    background:#004F36;
}

[data-testid="stSidebarNav"] a[aria-current="page"] span {
    color:#FFFFFF;
    font-weight:600;
}

[data-testid="stNavSectionHeader"],
[data-testid="stSidebarNav"] header span {
    color:#00D879 !important;
    letter-spacing:3px;
    font-size:12px;
    font-weight:700;
}

.ci-sidebar-footer {
    position:fixed;
    bottom:20px;
    left:24px;
    width:250px;
    display:flex;
    align-items:center;
    gap:12px;
    border-top:1px solid #203A35;
    padding-top:14px;
    color:#657A75;
    font-size:13px;
    background:#031412;
    z-index:5;
}

div[data-testid="stVerticalBlockBorderWrapper"] {
    background:#07191A;
    border:1px solid #203A35;
    border-radius:10px;
}

div[data-testid="stPageLink"] a {
    justify-content:flex-end;
    color:#00D879 !important;
    font-size:13px;
    font-weight:600;
}

div[data-testid="stMetric"] {
    background:#07191A;
    border:1px solid #203A35;
    border-radius:12px;
    padding:16px;
}

div[data-testid="stMetricLabel"] p {
    color:#A5B8B5 !important;
    font-size:12px;
}

div[data-testid="stMetricValue"] {
    color:#E5B83E !important;
    font-weight:700;
}

.stButton > button,
.stDownloadButton > button {
    background:#004F36;
    color:#F1F5F4;
    border:1px solid #00A85A;
    border-radius:8px;
    font-weight:600;
}

.stButton > button:hover,
.stDownloadButton > button:hover {
    background:#00A85A;
    color:#020A0A;
    border-color:#00D879;
}

input, textarea {
    background-color:#09201E !important;
    color:#F1F5F4 !important;
    border:1px solid #203A35 !important;
    border-radius:7px !important;
}

div[data-baseweb="select"] > div {
    background-color:#09201E;
    border-color:#203A35;
    color:#F1F5F4;
}

div[data-testid="stDataFrame"] {
    border:1px solid #203A35;
    border-radius:10px;
    overflow:hidden;
}

.ci-stat {
    display:flex;
    align-items:center;
    gap:16px;
    background:#07191A;
    border:1px solid #203A35;
    border-radius:12px;
    padding:16px 18px;
}

.ci-icon {
    width:48px;
    height:48px;
    border-radius:50%;
    background:#09201E;
    display:flex;
    align-items:center;
    justify-content:center;
    flex-shrink:0;
}

.ci-label {
    color:#A5B8B5;
    font-size:13px;
    margin:0;
}

.ci-value {
    color:#E5B83E;
    font-size:24px;
    font-weight:700;
    margin:2px 0 0;
}

.ci-table-wrap {
    overflow-x:auto;
}

.ci-table {
    width:100%;
    border-collapse:collapse;
    font-size:13px;
}

.ci-table th {
    background:#004F36;
    color:#A5B8B5;
    text-align:left;
    padding:10px 12px;
    font-weight:600;
}

.ci-table td {
    color:#E6ECEA;
    padding:9px 12px;
    border-bottom:1px solid #203A35;
}

.ci-table .r {
    text-align:right;
}

.ci-row {
    display:flex;
}

.ci-item {
    display:flex;
    align-items:center;
    gap:12px;
    flex:1;
    padding:4px 14px;
    border-left:1px solid #203A35;
}

.ci-item:first-child {
    border-left:none;
    padding-left:0;
}

.ci-item-label {
    color:#657A75;
    font-size:12px;
    margin:0;
}

.ci-item-value {
    color:#E5B83E;
    font-size:14px;
    font-weight:600;
    margin:2px 0 0;
}

@media (max-width: 1024px) {
    .block-container {
        padding:1.2rem;
    }
}

@media (max-width: 768px) {
    .block-container {
        padding:1rem;
    }

    h1 {
        font-size:26px !important;
    }

    .ci-row {
        flex-direction:column;
        gap:12px;
    }

    .ci-item {
        border-left:none;
        padding-left:0;
    }

    .ci-sidebar-footer {
        display:none;
    }
}
</style>
"""

st.markdown(GLOBAL_CSS, unsafe_allow_html=True)


# --------------------------------------------------
# SIDEBAR: BRAND + PLATFORM INFO + FOOTER
# --------------------------------------------------

logo = data_uri("logo.png")

logo_html = (
    f'<img src="{logo}" style="width:170px;max-width:100%;">'
    if logo else ""
)

leaf_svg = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="26" height="26" '
    'viewBox="0 0 24 24" fill="none" stroke="#00D879" stroke-width="1.8" '
    'stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10Z"/>'
    '<path d="M2 21c0-3 1.85-5.36 5.08-6C9.5 14.52 12 13 13 12"/>'
    '</svg>'
)

with st.sidebar:
    st.markdown(
        f"""
<div style="text-align:center;padding:10px 0 6px;">
{logo_html}
<h2 style="font-family:Georgia,serif;letter-spacing:2px;margin:6px 0 4px;">CARDAMOM</h2>
<p style="color:#00D879;letter-spacing:4px;font-size:12px;font-weight:600;margin:0;">MARKET INTELLIGENCE</p>
</div>

<hr style="margin:18px 0 14px;">

<p style="color:#E5B83E;letter-spacing:2px;font-size:11px;font-weight:700;margin:0 0 6px;">
PUBLIC MARKET PLATFORM
</p>

<p style="color:#A5B8B5;font-size:14px;margin:0 0 10px;">
Indian Small Cardamom Market
</p>

<p style="color:#657A75;font-size:13px;margin:0 0 6px;">
Historical Data • Analytics • Forecasts
</p>

<hr style="margin:14px 0;">

<div class="ci-sidebar-footer">
{leaf_svg}
<span>Market intelligence for informed decisions.</span>
</div>
""",
        unsafe_allow_html=True
    )


# --------------------------------------------------
# PAGE NAVIGATION
# --------------------------------------------------

pages = {
    "Market": [
        st.Page(
            "pages/1_Dashboard.py",
            title="Dashboard",
            icon=":material/home:",
            default=True
        ),
        st.Page(
            "pages/2_Market_Prices.py",
            title="Market Prices",
            icon=":material/trending_up:"
        ),
        st.Page(
            "pages/3_Signals_Backtest.py",
            title="Signals & Backtest",
            icon=":material/target:"
        ),
    ],

    "Analysis": [
        st.Page(
            "pages/4_Auctioneers.py",
            title="Auctioneers",
            icon=":material/apartment:"
        ),
        st.Page(
            "pages/5_Calculator.py",
            title="Calculator",
            icon=":material/calculate:"
        ),
        st.Page(
            "pages/6_Forecast.py",
            title="Forecast",
            icon=":material/show_chart:"
        ),
    ],
}

navigation = st.navigation(pages)
navigation.run()