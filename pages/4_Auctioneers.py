"""Auctioneers page (Phase 5).

All figures come from the existing database functions:
    get_auctioneer_stats()   per-auctioneer summary (sessions, average price,
                             total arrived and sold quantity)
    get_recent_auctions(n)   auction-level records, used for highest/lowest
                             prices and historical price trends
    get_price_history()      daily market prices, used for the market average

Global styling comes from app.py, so this page sets no page config or CSS.
"""

import html

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from database import get_auctioneer_stats, get_price_history, get_recent_auctions


# ==========================================================
# CONSTANTS
# ==========================================================

EMERALD = "#00D879"
GOLD = "#E5B83E"
RED = "#FF5252"
MUTED = "#657A75"
PALETTE = [EMERALD, GOLD, "#3498DB", "#E67E22", "#B084F5", "#FF6B9D"]

AUCTION_LIMIT = 100_000  # large enough to cover every auction record
MAX_COMPARE = 6

SORT_OPTIONS = {
    "Average price (high to low)": ("avg_price", False),
    "Average price (low to high)": ("avg_price", True),
    "Total sold (high to low)": ("sold", False),
    "Auction sessions (high to low)": ("sessions", False),
    "Name (A-Z)": ("auctioneer", True),
}

STATS_COLUMNS = {
    "auctioneer": ["auctioneer", "auctioneer_name", "name"],
    "sessions": ["auction_sessions", "sessions", "auction_count"],
    "avg_price": ["average_price", "avg_price"],
    "arrived": ["total_arrived_kg", "qty_arrived_kg", "arrived_kg"],
    "sold": ["total_sold_kg", "qty_sold_kg", "sold_kg"],
    "highest": ["highest_price", "max_price", "maximum_price"],
    "lowest": ["lowest_price", "min_price", "minimum_price"],
}

RECORD_COLUMNS = {
    "date": ["auction_date", "date", "price_date"],
    "auctioneer": ["auctioneer", "auctioneer_name", "name"],
    "arrived": ["qty_arrived_kg", "total_arrived_kg"],
    "sold": ["qty_sold_kg", "total_sold_kg"],
    "highest": ["max_price"],
    "lowest": ["min_price"],
    "avg_price": ["avg_price", "average_price"],
}

PRICE_CANDIDATES = ["price_per_kg", "avg_price", "daily_avg_price", "price"]
DATE_CANDIDATES = ["price_date", "auction_date", "date"]


# ==========================================================
# SMALL HELPERS
# ==========================================================

def stretch(func, *args, **kwargs):
    """Fill the container width on both old and new Streamlit versions."""
    try:
        return func(*args, width="stretch", **kwargs)
    except Exception:
        return func(*args, use_container_width=True, **kwargs)


def kpi_card(label: str, value: str, sub: str = "", color: str = GOLD) -> str:
    return (
        '<div class="ci-stat" style="display:block;">'
        f'<p class="ci-label">{label}</p>'
        f'<p class="ci-value" style="color:{color};">{value}</p>'
        f'<p style="color:{MUTED};font-size:11px;margin:2px 0 0;">{sub}</p>'
        '</div>'
    )


def money(value) -> str:
    return "–" if pd.isna(value) else f"₹{value:,.2f}"


def quantity(value) -> str:
    return "–" if pd.isna(value) else f"{value:,.0f} kg"


def fmt_date(value) -> str:
    return "" if pd.isna(value) else f"{value:%d %b %Y}"


def style_figure(fig, height: int = 400, x_title=None, y_title=None):
    fig.update_layout(
        height=height,
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#A5B8B5", size=12),
        xaxis_title=x_title,
        yaxis_title=y_title,
        legend=dict(orientation="h", yanchor="bottom", y=1.02,
                    xanchor="left", x=0),
        margin=dict(l=10, r=10, t=30, b=10),
    )
    fig.update_xaxes(gridcolor="rgba(255,255,255,0.07)")
    fig.update_yaxes(gridcolor="rgba(255,255,255,0.07)")
    return fig


# ==========================================================
# DATA LOADING
# ==========================================================

def to_frame(raw) -> pd.DataFrame:
    """Turn a DataFrame, list of dicts or list of rows into a DataFrame."""
    if raw is None:
        return pd.DataFrame()
    if isinstance(raw, pd.DataFrame):
        return raw.copy()
    if isinstance(raw, list) and raw and not isinstance(raw[0], dict):
        raw = [dict(row) for row in raw]
    return pd.DataFrame(raw)


def standardize(df: pd.DataFrame, mapping: dict) -> pd.DataFrame:
    """Keep only known columns, renamed to the page's standard names."""
    out = pd.DataFrame(index=df.index)
    for key, candidates in mapping.items():
        column = next((c for c in candidates if c in df.columns), None)
        if column is not None:
            out[key] = df[column]
    return out


def load_records() -> pd.DataFrame:
    """Auction-level records (empty DataFrame if unavailable)."""
    try:
        records = standardize(to_frame(get_recent_auctions(AUCTION_LIMIT)), RECORD_COLUMNS)
    except Exception:
        return pd.DataFrame()

    if records.empty or not {"date", "auctioneer"} <= set(records.columns):
        return pd.DataFrame()

    records["date"] = pd.to_datetime(records["date"], errors="coerce")
    records["auctioneer"] = records["auctioneer"].astype(str).str.strip()
    for column in ("arrived", "sold", "highest", "lowest", "avg_price"):
        if column in records.columns:
            records[column] = pd.to_numeric(records[column], errors="coerce")

    return records.dropna(subset=["date"]).reset_index(drop=True)


def extreme_rows(records: pd.DataFrame, column: str, highest: bool) -> pd.DataFrame:
    """Per auctioneer: the highest (or lowest) price and the date it happened."""
    valid = records.dropna(subset=[column])
    if valid.empty:
        return pd.DataFrame(columns=[column, "date"])
    grouped = valid.groupby("auctioneer")[column]
    index = grouped.idxmax() if highest else grouped.idxmin()
    return valid.loc[index].set_index("auctioneer")[[column, "date"]]


def build_summary(stats: pd.DataFrame, records: pd.DataFrame) -> pd.DataFrame:
    """One row per auctioneer with every metric the page needs."""
    if not stats.empty and {"auctioneer", "avg_price"} <= set(stats.columns):
        summary = stats.copy()
    elif not records.empty and "avg_price" in records.columns:
        # Fallback: build the summary directly from the auction records
        summary = records.groupby("auctioneer").agg(
            sessions=("auctioneer", "size"),
            avg_price=("avg_price", "mean"),
            **({"arrived": ("arrived", "sum")} if "arrived" in records else {}),
            **({"sold": ("sold", "sum")} if "sold" in records else {}),
        ).reset_index()
    else:
        return pd.DataFrame()

    summary["auctioneer"] = summary["auctioneer"].astype(str).str.strip()
    for column in ("sessions", "avg_price", "arrived", "sold", "highest", "lowest"):
        if column in summary.columns:
            summary[column] = pd.to_numeric(summary[column], errors="coerce")
        else:
            summary[column] = np.nan

    if not records.empty:
        by_name = records.groupby("auctioneer")

        if summary["sessions"].isna().all():
            summary["sessions"] = summary["auctioneer"].map(by_name.size())

        # Highest and lowest prices (with dates) from the auction records
        high_col = "highest" if "highest" in records.columns else "avg_price"
        low_col = "lowest" if "lowest" in records.columns else "avg_price"
        if high_col in records.columns:
            highs = extreme_rows(records, high_col, True)
            summary["highest"] = summary["auctioneer"].map(highs[high_col])
            summary["highest_date"] = summary["auctioneer"].map(highs["date"])
        if low_col in records.columns:
            lows = extreme_rows(records, low_col, False)
            summary["lowest"] = summary["auctioneer"].map(lows[low_col])
            summary["lowest_date"] = summary["auctioneer"].map(lows["date"])

        summary["last_auction"] = summary["auctioneer"].map(by_name["date"].max())

    for column in ("highest_date", "lowest_date", "last_auction"):
        if column not in summary.columns:
            summary[column] = pd.NaT

    summary["sell_through"] = (
        summary["sold"] / summary["arrived"].replace(0, np.nan) * 100
    )

    return summary


def load_market_prices() -> pd.DataFrame:
    """Daily market price history as columns date and price."""
    prices = to_frame(get_price_history())
    if prices.empty:
        return pd.DataFrame(columns=["date", "price"])

    date_col = next((c for c in DATE_CANDIDATES if c in prices.columns), None)
    price_col = next((c for c in PRICE_CANDIDATES if c in prices.columns), None)
    if not date_col or not price_col:
        return pd.DataFrame(columns=["date", "price"])

    market = prices[[date_col, price_col]].rename(
        columns={date_col: "date", price_col: "price"}
    )
    market["date"] = pd.to_datetime(market["date"], errors="coerce")
    market["price"] = pd.to_numeric(market["price"], errors="coerce")
    return market.dropna().sort_values("date").reset_index(drop=True)


def trend_data(records: pd.DataFrame, names: list, start, monthly: bool) -> pd.DataFrame:
    data = records[records["auctioneer"].isin(names)]
    if start is not None:
        data = data[data["date"] >= start]
    data = data.dropna(subset=["avg_price"])

    if monthly:
        return (
            data.set_index("date")
            .groupby("auctioneer")["avg_price"]
            .resample("MS").mean()
            .reset_index()
        )
    return data.groupby(["auctioneer", "date"], as_index=False)["avg_price"].mean()


def comparison_table(rows: pd.DataFrame) -> str:
    """HTML table comparing the selected auctioneers side by side."""
    metrics = [
        ("Auction sessions", "sessions", "{:,.0f}"),
        ("Average price", "avg_price", "₹{:,.2f}"),
        ("Highest price", "highest", "₹{:,.2f}"),
        ("Lowest price", "lowest", "₹{:,.2f}"),
        ("Total arrived (kg)", "arrived", "{:,.0f}"),
        ("Total sold (kg)", "sold", "{:,.0f}"),
        ("Sell-through", "sell_through", "{:.1f}%"),
        ("Vs market average", "diff_pct", "{:+.2f}%"),
    ]

    head = "".join(
        f'<th class="r">{html.escape(str(name))}</th>' for name in rows["auctioneer"]
    )

    body = ""
    for label, column, pattern in metrics:
        if rows[column].isna().all():
            continue
        cells = ""
        for value in rows[column]:
            text = "–" if pd.isna(value) else pattern.format(value)
            style = ""
            if column == "diff_pct" and not pd.isna(value):
                style = f' style="color:{EMERALD if value > 0 else RED};font-weight:600;"'
            cells += f'<td class="r"{style}>{text}</td>'
        body += f"<tr><td>{label}</td>{cells}</tr>"

    return (
        '<div class="ci-table-wrap"><table class="ci-table">'
        f'<thead><tr><th>Metric</th>{head}</tr></thead><tbody>{body}</tbody>'
        '</table></div>'
    )


# ==========================================================
# HEADER
# ==========================================================

st.markdown(
    """
<p style="color:#00D879;letter-spacing:3px;font-size:12px;font-weight:700;margin:0;">
INDIAN SMALL CARDAMOM MARKET
</p>
<h1 style="margin:2px 0 0;">Auctioneer Analysis</h1>
<p style="color:#657A75;font-size:14px;margin:0 0 14px;">
Compare auctioneer prices, trading activity and historical price trends.
</p>
""",
    unsafe_allow_html=True
)


# ==========================================================
# LOAD DATA
# ==========================================================

try:
    stats = standardize(to_frame(get_auctioneer_stats()), STATS_COLUMNS)
    records = load_records()
    summary = build_summary(stats, records)
    market = load_market_prices()
except Exception as error:
    st.error(f"Unable to load auctioneer data: {error}")
    st.stop()

if summary.empty:
    st.warning("No auctioneer data is available.")
    st.stop()

if records.empty:
    st.info(
        "Auction-level records are unavailable, so highest/lowest prices "
        "and historical trends are not shown."
    )
elif len(records) >= AUCTION_LIMIT:
    st.warning("The auction record limit was reached. Some history may be missing.")

market_average = market["price"].mean() if not market.empty else summary["avg_price"].mean()

summary["diff"] = summary["avg_price"] - market_average
summary["diff_pct"] = summary["diff"] / market_average * 100
summary["position"] = np.select(
    [summary["diff"] > 0, summary["diff"] < 0],
    ["Above Market", "Below Market"],
    default="At Market",
)


# ==========================================================
# OVERVIEW KPI CARDS
# ==========================================================

total_arrived = summary["arrived"].sum(min_count=1)
total_sold = summary["sold"].sum(min_count=1)
overall_sell_through = (
    total_sold / total_arrived * 100
    if pd.notna(total_arrived) and total_arrived else np.nan
)

top_avg = summary.loc[summary["avg_price"].idxmax()]
low_avg = summary.loc[summary["avg_price"].idxmin()]

row_one = [
    kpi_card("Total Auctioneers", f"{len(summary):,}", "In the historical database"),
    kpi_card("Market Average", money(market_average),
             "Average of all historical daily prices"),
    kpi_card("Total Quantity Arrived", quantity(total_arrived),
             "" if pd.isna(total_arrived) else f"≈ {total_arrived / 1000:,.0f} tonnes"),
    kpi_card("Total Quantity Sold", quantity(total_sold),
             "" if pd.isna(overall_sell_through)
             else f"Sell-through {overall_sell_through:.1f}%"),
]

for column, card in zip(st.columns(4), row_one):
    with column:
        st.markdown(card, unsafe_allow_html=True)

st.write("")

row_two = []

if summary["highest"].notna().any():
    best = summary.loc[summary["highest"].idxmax()]
    worst = summary.loc[summary["lowest"].idxmin()]
    row_two += [
        kpi_card("Highest Auction Price", money(best["highest"]),
                 f"{best['auctioneer']} · {fmt_date(best['highest_date'])}", EMERALD),
        kpi_card("Lowest Auction Price", money(worst["lowest"]),
                 f"{worst['auctioneer']} · {fmt_date(worst['lowest_date'])}", RED),
    ]

row_two += [
    kpi_card("Highest Average Price", money(top_avg["avg_price"]),
             str(top_avg["auctioneer"]), EMERALD),
    kpi_card("Lowest Average Price", money(low_avg["avg_price"]),
             str(low_avg["auctioneer"]), GOLD),
]

for column, card in zip(st.columns(len(row_two)), row_two):
    with column:
        st.markdown(card, unsafe_allow_html=True)

st.write("")


# ==========================================================
# SEARCH AND FILTER
# ==========================================================

with st.container(border=True):
    st.markdown("##### Search & Filter")

    c1, c2, c3, c4 = st.columns([2, 1.3, 1.5, 1.7])

    query = c1.text_input("Search auctioneer", placeholder="Type a name...")
    position_filter = c2.selectbox(
        "Market position", ["All", "Above Market", "Below Market"]
    )

    max_sessions = int(summary["sessions"].max()) if summary["sessions"].notna().any() else 0
    if max_sessions > 0:
        min_sessions = c3.slider("Minimum auction sessions", 0, max_sessions, 0)
    else:
        min_sessions = 0
        c3.caption("Session counts are unavailable.")

    sort_label = c4.selectbox("Sort by", list(SORT_OPTIONS.keys()))

filtered = summary.copy()

if query.strip():
    filtered = filtered[
        filtered["auctioneer"].str.contains(query.strip(), case=False, regex=False)
    ]
if position_filter != "All":
    filtered = filtered[filtered["position"] == position_filter]
if min_sessions > 0:
    filtered = filtered[filtered["sessions"] >= min_sessions]

sort_column, ascending = SORT_OPTIONS[sort_label]
filtered = filtered.sort_values(sort_column, ascending=ascending, na_position="last")

st.caption(f"Showing {len(filtered)} of {len(summary)} auctioneers.")

if filtered.empty:
    st.info("No auctioneers match your search and filters.")
    st.stop()


# ==========================================================
# PRICE VS MARKET  +  QUANTITY CHARTS
# ==========================================================

chart_height = max(380, 26 * len(filtered) + 110)
price_col, quantity_col = st.columns(2)

with price_col:
    with st.container(border=True):
        st.markdown("### Average Price vs Market")

        ordered = filtered.sort_values("avg_price", ascending=False)

        price_fig = go.Figure(go.Bar(
            y=ordered["auctioneer"],
            x=ordered["diff"],
            base=market_average,
            orientation="h",
            marker_color=[EMERALD if d > 0 else GOLD for d in ordered["diff"]],
            customdata=np.stack([ordered["avg_price"], ordered["diff_pct"]], axis=-1),
            hovertemplate=(
                "%{y}<br>Average price: ₹%{customdata[0]:,.2f}"
                "<br>Vs market: %{customdata[1]:+.2f}%<extra></extra>"
            ),
        ))
        price_fig.add_vline(
            x=market_average, line_dash="dash", line_color="#F1F5F4",
            annotation_text=f"Market ₹{market_average:,.0f}",
            annotation_font_color="#F1F5F4",
        )
        style_figure(price_fig, chart_height, x_title="Average price (₹/kg)")
        price_fig.update_yaxes(autorange="reversed", showgrid=False)
        price_fig.update_layout(showlegend=False)

        stretch(st.plotly_chart, price_fig, config={"displayModeBar": False})
        st.caption(
            "Bars start at the market average. Emerald = above market, "
            "gold = below market."
        )

with quantity_col:
    with st.container(border=True):
        st.markdown("### Quantity Arrived vs Sold")

        if filtered["arrived"].notna().any() or filtered["sold"].notna().any():
            by_arrived = filtered.sort_values("arrived", ascending=False)

            quantity_fig = go.Figure()
            quantity_fig.add_trace(go.Bar(
                y=by_arrived["auctioneer"], x=by_arrived["arrived"],
                name="Arrived (kg)", orientation="h", marker_color=GOLD,
                hovertemplate="%{y}<br>Arrived: %{x:,.0f} kg<extra></extra>",
            ))
            quantity_fig.add_trace(go.Bar(
                y=by_arrived["auctioneer"], x=by_arrived["sold"],
                name="Sold (kg)", orientation="h", marker_color=EMERALD,
                hovertemplate="%{y}<br>Sold: %{x:,.0f} kg<extra></extra>",
            ))
            style_figure(quantity_fig, chart_height, x_title="Quantity (kg)")
            quantity_fig.update_layout(barmode="group")
            quantity_fig.update_yaxes(autorange="reversed", showgrid=False)

            stretch(st.plotly_chart, quantity_fig, config={"displayModeBar": False})
        else:
            st.info("Quantity information is unavailable.")


# ==========================================================
# AUCTIONEER SUMMARY TABLE + CSV
# ==========================================================

with st.container(border=True):
    st.markdown("### Auctioneer Summary")

    labels = [
        ("auctioneer", "Auctioneer"),
        ("sessions", "Auction Sessions"),
        ("avg_price", "Average Price (₹/kg)"),
        ("highest", "Highest Price (₹/kg)"),
        ("lowest", "Lowest Price (₹/kg)"),
        ("arrived", "Total Arrived (kg)"),
        ("sold", "Total Sold (kg)"),
        ("sell_through", "Sell-Through (%)"),
        ("diff", "Vs Market (₹/kg)"),
        ("diff_pct", "Vs Market (%)"),
        ("position", "Market Position"),
        ("last_auction", "Last Auction"),
    ]
    present = [
        (key, label) for key, label in labels
        if key == "auctioneer" or filtered[key].notna().any()
    ]

    table = filtered[[key for key, _ in present]].rename(columns=dict(present))

    config = {
        "Auction Sessions": st.column_config.NumberColumn(format="%d"),
        "Average Price (₹/kg)": st.column_config.NumberColumn(format="₹%.2f"),
        "Highest Price (₹/kg)": st.column_config.NumberColumn(format="₹%.2f"),
        "Lowest Price (₹/kg)": st.column_config.NumberColumn(format="₹%.2f"),
        "Total Arrived (kg)": st.column_config.NumberColumn(format="%.0f"),
        "Total Sold (kg)": st.column_config.NumberColumn(format="%.0f"),
        "Sell-Through (%)": st.column_config.NumberColumn(format="%.1f"),
        "Vs Market (₹/kg)": st.column_config.NumberColumn(format="%.2f"),
        "Vs Market (%)": st.column_config.NumberColumn(format="%.2f"),
        "Last Auction": st.column_config.DateColumn(format="YYYY-MM-DD"),
    }

    stretch(
        st.dataframe, table, hide_index=True,
        height=min(740, 38 * len(table) + 42), column_config=config,
    )

    export = table.copy()
    if "Last Auction" in export.columns:
        export["Last Auction"] = export["Last Auction"].dt.strftime("%Y-%m-%d")

    left, right = st.columns([3, 1])
    with left:
        st.caption("Click a column header to sort the table.")
    with right:
        st.download_button(
            "Download auctioneer data (CSV)",
            export.round(2).to_csv(index=False).encode("utf-8"),
            file_name="cardamom_auctioneer_summary.csv",
            mime="text/csv",
        )


# ==========================================================
# AUCTIONEER COMPARISON
# ==========================================================

with st.container(border=True):
    st.markdown("### Auctioneer Performance Comparison")

    all_names = summary.sort_values("sessions", ascending=False)["auctioneer"].tolist()

    selected = st.multiselect(
        f"Select auctioneers to compare (up to {MAX_COMPARE})",
        options=all_names,
        default=all_names[:3],
        max_selections=MAX_COMPARE,
    )

    if len(selected) < 2:
        st.info("Select at least two auctioneers to compare them.")
    else:
        chosen = summary.set_index("auctioneer").loc[selected].reset_index()
        st.markdown(comparison_table(chosen), unsafe_allow_html=True)


# ==========================================================
# HISTORICAL PRICE TRENDS
# ==========================================================

with st.container(border=True):
    st.markdown("### Auctioneer Price Trends")

    if records.empty or "avg_price" not in records.columns:
        st.info("Auction-level records are needed to show price trends.")
    elif not selected:
        st.info("Select auctioneers in the comparison section above to see their trends.")
    else:
        c1, c2, c3 = st.columns([1.5, 1.5, 1.5])

        periods = {
            "Last 1 year": 365,
            "Last 3 years": 365 * 3,
            "Last 5 years": 365 * 5,
            "All history": None,
        }
        period = c1.selectbox("Period", list(periods.keys()), index=1)
        aggregation = c2.selectbox("Aggregation", ["Monthly average", "Each auction"])
        show_market = c3.checkbox("Show market average line", value=True)

        monthly = aggregation == "Monthly average"
        days = periods[period]
        start = records["date"].max() - pd.Timedelta(days=days) if days else None

        trend = trend_data(records, selected, start, monthly)

        if trend.empty:
            st.info("No auction records for the selected auctioneers in this period.")
        else:
            fig = go.Figure()

            for index, name in enumerate(selected):
                series = trend[trend["auctioneer"] == name]
                if series.empty:
                    continue
                fig.add_trace(go.Scatter(
                    x=series["date"], y=series["avg_price"],
                    mode="lines+markers",
                    name=name,
                    line=dict(color=PALETTE[index % len(PALETTE)], width=2),
                    marker=dict(size=4),
                    hovertemplate=f"{name}<br>%{{x|%d %b %Y}}<br>₹%{{y:,.2f}}<extra></extra>",
                ))

            if show_market and not market.empty:
                market_trend = market if start is None else market[market["date"] >= start]
                if monthly:
                    market_trend = (
                        market_trend.set_index("date")["price"]
                        .resample("MS").mean().reset_index()
                    )
                fig.add_trace(go.Scatter(
                    x=market_trend["date"], y=market_trend["price"],
                    mode="lines", name="Market average",
                    line=dict(color="#F1F5F4", width=1.4, dash="dot"),
                    hovertemplate="Market<br>%{x|%d %b %Y}<br>₹%{y:,.2f}<extra></extra>",
                ))

            style_figure(fig, 440, x_title="Auction Date", y_title="Average price (₹/kg)")
            fig.update_layout(hovermode="x unified")
            fig.update_xaxes(showgrid=False)

            stretch(st.plotly_chart, fig, config={"displayModeBar": False})

            left, right = st.columns([3, 1])
            with left:
                st.caption(
                    "Lines show each auctioneer's average auction price. "
                    "Months without auctions are left blank, not estimated."
                )
            with right:
                trend_export = trend.rename(
                    columns={"auctioneer": "Auctioneer", "date": "Date",
                             "avg_price": "Average Price (₹/kg)"}
                )
                trend_export["Date"] = trend_export["Date"].dt.strftime("%Y-%m-%d")
                st.download_button(
                    "Download trend data (CSV)",
                    trend_export.round(2).to_csv(index=False).encode("utf-8"),
                    file_name="cardamom_auctioneer_trends.csv",
                    mime="text/csv",
                )


# ==========================================================
# NOTES
# ==========================================================

st.info(
    "Above-market and below-market comparisons use each auctioneer's "
    "historical average against the overall historical daily price average. "
    "These are descriptive comparisons, not proof of auctioneer performance."
)

st.caption(
    "Source: Spices Board India auction records. "
    "Historical data does not guarantee future prices."
)
