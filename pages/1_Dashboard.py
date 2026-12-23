import base64
import html
from pathlib import Path
from datetime import datetime, timedelta, timezone

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from database import (
    get_latest_price,
    get_price_history,
    get_recent_auctions,
    get_date_range,
    get_data_freshness,
    get_database_summary,
)

# This file lives in pages/, so assets/ is one folder up.
ASSETS = Path(__file__).resolve().parent.parent / "assets"


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def stretch(func, *args, **kwargs):
    """Fill the container width on both old and new Streamlit versions."""
    try:
        return func(*args, width="stretch", **kwargs)
    except TypeError:
        return func(*args, use_container_width=True, **kwargs)


@st.cache_data(show_spinner=False)
def data_uri(filename):
    path = ASSETS / filename
    if not path.exists():
        return None
    mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }.get(path.suffix.lower(), "image/png")
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


_ICON_PATHS = {
    "database": (
        '<ellipse cx="12" cy="5" rx="9" ry="3"/>'
        '<path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/>'
        '<path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/>'
    ),
    "users": (
        '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/>'
        '<circle cx="9" cy="7" r="4"/>'
        '<path d="M23 21v-2a4 4 0 0 0-3-3.87"/>'
        '<path d="M16 3.13a4 4 0 0 1 0 7.75"/>'
    ),
    "calendar": (
        '<rect x="3" y="4" width="18" height="18" rx="2" ry="2"/>'
        '<line x1="16" y1="2" x2="16" y2="6"/>'
        '<line x1="8" y1="2" x2="8" y2="6"/>'
        '<line x1="3" y1="10" x2="21" y2="10"/>'
    ),
    "rupee": (
        '<path d="M6 3h12"/><path d="M6 8h12"/>'
        '<path d="m6 13 8.5 8"/><path d="M6 13h3"/>'
        '<path d="M9 13c6.667 0 6.667-10 0-10"/>'
    ),
    "clock": (
        '<circle cx="12" cy="12" r="10"/>'
        '<polyline points="12 6 12 12 16 14"/>'
    ),
    "info": (
        '<circle cx="12" cy="12" r="10"/>'
        '<line x1="12" y1="16" x2="12" y2="12"/>'
        '<line x1="12" y1="8" x2="12.01" y2="8"/>'
    ),
}


def icon(name, size=22, color="#00D879"):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" '
        f'height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="2" stroke-linecap="round" '
        f'stroke-linejoin="round">{_ICON_PATHS[name]}</svg>'
    )


def stat_card(icon_name, label, value):
    return (
        '<div class="ci-stat">'
        f'<div class="ci-icon">{icon(icon_name)}</div>'
        '<div>'
        f'<p class="ci-label">{label}</p>'
        f'<p class="ci-value">{value}</p>'
        '</div></div>'
    )


def info_item(icon_name, label, value):
    return (
        '<div class="ci-item">'
        f'{icon(icon_name, 22)}'
        '<div>'
        f'<p class="ci-item-label">{label}</p>'
        f'<p class="ci-item-value">{html.escape(str(value))}</p>'
        '</div></div>'
    )


def auction_table(df):
    columns = [
        ("auction_date", "Date", False, None),
        ("auctioneer", "Auctioneer", False, None),
        ("qty_arrived_kg", "Arrived (kg)", True, "{:,.0f}"),
        ("qty_sold_kg", "Sold (kg)", True, "{:,.0f}"),
        ("avg_price", "Avg. Price (₹)", True, "{:,.2f}"),
    ]
    columns = [c for c in columns if c[0] in df.columns]

    head = "".join(
        f'<th class="{"r" if right else ""}">{label}</th>'
        for _, label, right, _ in columns
    )

    body = ""
    for _, row in df.iterrows():
        cells = ""
        for key, _, right, fmt in columns:
            value = row[key]
            if fmt:
                try:
                    value = fmt.format(float(value))
                except (TypeError, ValueError):
                    pass
            cells += (
                f'<td class="{"r" if right else ""}">'
                f"{html.escape(str(value))}</td>"
            )
        body += f"<tr>{cells}</tr>"

    return (
        '<div class="ci-table-wrap"><table class="ci-table">'
        f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"
    )


# --------------------------------------------------
# DATE CLARITY: INDIA TIME AND LATEST AUCTION AGE
# --------------------------------------------------

INDIA_TIME = timezone(timedelta(hours=5, minutes=30))


def today_in_india():
    return datetime.now(INDIA_TIME).date()


def format_long_date(value):
    return f"{value:%A}, {value.day} {value:%B %Y}"


def get_auction_age(auction_day, today):
    """Return (label, colour, explanation) from calendar days only.

    No weekday or holiday schedule is assumed:
      today          green
      yesterday      gold
      2-7 days ago   amber
      over 7 days    red
    """

    days = (today - auction_day).days

    if days == 0:
        return ("Today's auction", "#3FB950",
            "This is today's recorded auction.")

    if days < 0:
        return ("Future auction date", "#F85149",
            "The recorded auction date is ahead of today's date. Check the data.")

    if days == 1:
        return ("Yesterday's auction", "#D4AF37",
                "This is the latest recorded auction. Today's auction "
                "result may be published later.")

    return (
        f"{days} days ago",
        "#E3A008" if days <= 7 else "#F85149",
        f"The latest recorded auction was {days} days ago. Check the "
        "latest data collection before relying on this price.",
    )


# --------------------------------------------------
# LOAD MARKET DATA
# --------------------------------------------------

try:
    latest_price = get_latest_price()
    summary = get_database_summary()
    date_range = get_date_range() or {}
    freshness = get_data_freshness() or {}
    history = get_price_history()
    recent_auctions = get_recent_auctions(10)

    if not latest_price:
        st.warning("No market price data is available.")
        st.stop()

    price = float(latest_price["price_per_kg"])
    price_date = latest_price["price_date"]

    # Convert the stored auction date safely to a Python date.
    auction_day = pd.to_datetime(price_date).date()
    today = today_in_india()
    today_label = format_long_date(today)
    auction_label = format_long_date(auction_day)
    age_label, age_colour, age_note = get_auction_age(auction_day, today)

except Exception as error:
    st.error("Unable to load dashboard data.")
    st.exception(error)
    st.stop()


# --------------------------------------------------
# HEADER
# --------------------------------------------------

st.markdown(
    """
<p style="color:#00D879;letter-spacing:3px;font-size:12px;font-weight:700;margin:0;">
INDIAN SMALL CARDAMOM MARKET
</p>
<h1 style="margin:2px 0 0;">Market Overview</h1>
<p style="color:#657A75;font-size:14px;margin:0 0 14px;">
Historical market performance and auction intelligence.
</p>
""",
    unsafe_allow_html=True
)


# --------------------------------------------------
# LATEST RECORDED AUCTION PRICE BANNER
# --------------------------------------------------

photo = data_uri("cardamom.jpg")

if photo:
    hero_bg = (
        "linear-gradient(90deg,#062A20 0%,#062A20 40%,rgba(6,42,32,0) 100%),"
        f"url('{photo}') right center/cover no-repeat"
    )
else:
    hero_bg = "linear-gradient(120deg,#062A20,#07191A)"

st.markdown(
    f"""
<div style="background:{hero_bg};border:1px solid #00A85A;border-radius:10px;padding:24px 30px;margin:6px 0 22px;min-height:140px;">
<p style="color:#00D879;font-size:12px;letter-spacing:2px;font-weight:700;margin:0 0 6px;">
LATEST RECORDED AUCTION PRICE
</p>
<div style="color:#E5B83E;font-size:38px;font-weight:700;line-height:1.2;">
₹{price:,.2f}
<span style="font-size:16px;color:#A5B8B5;font-weight:400;">&nbsp;/ kg</span>
</div>
<div style="display:flex;flex-wrap:wrap;gap:12px;margin-top:16px;">
    <div style="background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.12);border-radius:8px;padding:10px 14px;min-width:220px;">
        <p style="color:#A5B8B5;font-size:11px;letter-spacing:1px;margin:0 0 4px;">TODAY (INDIA)</p>
        <p style="color:#FFFFFF;font-size:15px;font-weight:600;margin:0;">{today_label}</p>
    </div>
    <div style="background:rgba(255,255,255,0.06);border:1px solid rgba(255,255,255,0.12);border-radius:8px;padding:10px 14px;min-width:220px;">
        <p style="color:#A5B8B5;font-size:11px;letter-spacing:1px;margin:0 0 4px;">PRICE FROM AUCTION ON</p>
        <p style="color:#FFFFFF;font-size:15px;font-weight:600;margin:0;">{auction_label}</p>
        <p style="color:{age_colour};font-size:12px;font-weight:700;margin:4px 0 0;">{age_label}</p>
    </div>
</div>
<p style="color:#A5B8B5;font-size:12px;margin:12px 0 0;">
    This price belongs to the auction held on {auction_label}; it is not automatically today's price. {age_note}
</p>
</div>
""",
    unsafe_allow_html=True
)


# --------------------------------------------------
# MARKET STATISTICS
# --------------------------------------------------

st.markdown("### Market Statistics")

stats = [
    ("database", "Auction Records", f"{summary['auction_records']:,}"),
    ("users", "Auctioneers", f"{summary['auctioneers']:,}"),
    ("calendar", "Price Records", f"{date_range.get('total_price_days', 0):,}"),
    ("rupee", "Latest Price", f"₹{price:,.2f}"),
]

for column, (icon_name, label, value) in zip(st.columns(4), stats):
    with column:
        st.markdown(stat_card(icon_name, label, value), unsafe_allow_html=True)

st.write("")


# --------------------------------------------------
# TWO-COLUMN ANALYSIS AREA
#   left : price chart, then historical data coverage
#   right: recent auctions, then data information
# --------------------------------------------------

left, right = st.columns([1.45, 1])

# ---------- LEFT: HISTORICAL PRICE PERFORMANCE ----------

with left:

    with st.container(border=True):
        st.markdown("### Historical Price Performance")

        if history:
            price_df = pd.DataFrame(history)
            price_df["price_date"] = pd.to_datetime(price_df["price_date"])
            price_df = price_df.sort_values("price_date")

            periods = {
                "Last 30 auction days": 30,
                "Last 90 auction days": 90,
                "Last 180 auction days": 180,
                "Last 365 auction days": 365,
                "All historical data": None,
            }

            picker, _ = st.columns([1, 1])
            with picker:
                period = st.selectbox(
                    "Chart period",
                    list(periods.keys()),
                    index=1
                )

            days = periods[period]
            chart_df = price_df.tail(days) if days else price_df

            low = float(chart_df["price_per_kg"].min())
            high = float(chart_df["price_per_kg"].max())
            pad = max((high - low) * 0.12, 1)

            fig = go.Figure()
            fig.add_trace(go.Scatter(
                x=chart_df["price_date"],
                y=chart_df["price_per_kg"],
                mode="lines",
                line=dict(color="#00D879", width=2.2),
                fill="tozeroy",
                fillcolor="rgba(0,216,121,0.12)",
                hovertemplate="%{x|%d %b %Y}<br>₹%{y:,.2f}<extra></extra>"
            ))
            fig.update_layout(
                height=320,
                template="plotly_dark",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                font=dict(color="#A5B8B5", size=12),
                showlegend=False,
                xaxis_title="Auction Date",
                yaxis_title="Price (₹/kg)",
                margin=dict(l=10, r=10, t=10, b=10),
                hovermode="x unified"
            )
            fig.update_xaxes(showgrid=False, tickformat="%b %Y")
            fig.update_yaxes(
                range=[low - pad, high + pad],
                tickformat=",",
                gridcolor="rgba(255,255,255,0.07)"
            )

            stretch(
                st.plotly_chart,
                fig,
                config={"displayModeBar": False}
            )

            cap, dl = st.columns([2, 1])
            with cap:
                st.caption(
                    "Historical prices represent actual recorded auction prices."
                )
            with dl:
                st.download_button(
                    "Download price history (CSV)",
                    price_df[["price_date", "price_per_kg"]]
                    .to_csv(index=False).encode("utf-8"),
                    file_name="cardamom_price_history.csv",
                    mime="text/csv"
                )
        else:
            st.info("Historical price information is unavailable.")

    # ---------- LEFT: HISTORICAL DATA COVERAGE ----------

    with st.container(border=True):
        st.markdown("##### Historical Data Coverage")
        st.markdown(
            '<div class="ci-row">'
            + info_item("calendar", "First Auction",
                        date_range.get("first_date") or "Unavailable")
            + info_item("calendar", "Most Recent Auction",
                        date_range.get("latest_date") or "Unavailable")
            + info_item("calendar", "Total Price Days",
                        f"{date_range.get('total_price_days', 0):,}")
            + "</div>",
            unsafe_allow_html=True
        )

# ---------- RIGHT: RECENT AUCTION ACTIVITY ----------

with right:

    with st.container(border=True):
        st.markdown("### Recent Auction Activity")

        if recent_auctions:
            auction_df = pd.DataFrame(recent_auctions).head(5)
            st.markdown(auction_table(auction_df), unsafe_allow_html=True)
            # Opens the full auction history page (sorting, filtering,
            # pagination and download belong on that page).
            try:
                st.page_link(
                    "pages/4_Auctioneers.py",
                    label="View all auctions →"
                )
            except Exception:
                # page_link only works when the page is registered in app.py
                st.caption("Open the Auctioneers page for the full auction list.")
        else:
            st.info("No recent auction records are available.")

    # ---------- RIGHT: DATA INFORMATION ----------

    with st.container(border=True):
        st.markdown("##### Data Information")
        st.markdown(
            '<div class="ci-row">'
            + info_item("calendar", "Price Shown Is For Auction On",
                        auction_label)
            + info_item("calendar", "Today (India)", today_label)
            + info_item("clock", "Last Successful Collection",
                        freshness.get("last_successful_collection") or "Unavailable")
            + "</div>",
            unsafe_allow_html=True
        )


# --------------------------------------------------
# DATA SOURCE & DISCLAIMER
# --------------------------------------------------

st.markdown(
    f"""
<div style="display:flex;align-items:center;gap:22px;background:#17190D;border:1px solid #81702A;border-radius:10px;padding:16px 22px;margin-top:14px;">
<div style="display:flex;align-items:center;gap:10px;min-width:230px;">
{icon("info", 22, "#E5B83E")}
<span style="color:#E5B83E;font-weight:700;font-size:14px;">Data Source &amp; Disclaimer</span>
</div>
<div style="color:#A5B8B5;font-size:11px;line-height:1.6;">
Market information is based on historical auction records and available auction data from Spices Board India.<br>
Historical performance does not guarantee future prices. Forecasts and market signals are experimental analytical information, not guaranteed trading recommendations.
</div>
</div>
""",
    unsafe_allow_html=True
)
