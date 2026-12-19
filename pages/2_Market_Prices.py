import html
from datetime import timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from database import get_price_history

# Colours come from the app-wide theme in app.py
EMERALD = "#00D879"
GOLD = "#E5B83E"
RED = "#FF5252"
MUTED = "#657A75"

_ICON_PATHS = {
    "rupee": (
        '<path d="M6 3h12"/><path d="M6 8h12"/>'
        '<path d="m6 13 8.5 8"/><path d="M6 13h3"/>'
        '<path d="M9 13c6.667 0 6.667-10 0-10"/>'
    ),
    "trending_up": (
        '<polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/>'
        '<polyline points="17 6 23 6 23 12"/>'
    ),
    "trending_down": (
        '<polyline points="23 18 13.5 8.5 8.5 13.5 1 6"/>'
        '<polyline points="17 18 23 18 23 12"/>'
    ),
    "activity": '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    "calendar": (
        '<rect x="3" y="4" width="18" height="18" rx="2" ry="2"/>'
        '<line x1="16" y1="2" x2="16" y2="6"/>'
        '<line x1="8" y1="2" x2="8" y2="6"/>'
        '<line x1="3" y1="10" x2="21" y2="10"/>'
    ),
}


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def stretch(func, *args, **kwargs):
    """Fill the container width on both old and new Streamlit versions."""
    try:
        return func(*args, width="stretch", **kwargs)
    except Exception:
        return func(*args, use_container_width=True, **kwargs)


def icon(name, size=22, color=EMERALD):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" '
        f'height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="2" stroke-linecap="round" '
        f'stroke-linejoin="round">{_ICON_PATHS[name]}</svg>'
    )


def kpi_card(icon_name, label, value, sub="", sub_color=MUTED):
    return (
        '<div class="ci-stat">'
        f'<div class="ci-icon">{icon(icon_name)}</div>'
        '<div>'
        f'<p class="ci-label">{label}</p>'
        f'<p class="ci-value">{value}</p>'
        f'<p style="color:{sub_color};font-size:11px;margin:2px 0 0;">{sub}</p>'
        '</div></div>'
    )


def money(value):
    return f"₹{value:,.2f}"


def signed_change(diff, pct):
    """Coloured arrow text for a price change."""
    if diff is None or pd.isna(diff):
        return "–", MUTED
    if diff > 0:
        color, arrow = EMERALD, "▲"
    elif diff < 0:
        color, arrow = RED, "▼"
    else:
        color, arrow = MUTED, "•"
    pct_text = "" if pct is None or pd.isna(pct) else f" ({pct:+.2f}%)"
    return f"{arrow} ₹{abs(diff):,.2f}{pct_text}", color


def period_stats(d):
    first, last = d["price"].iloc[0], d["price"].iloc[-1]
    return {
        "avg": d["price"].mean(),
        "high": d["price"].max(),
        "low": d["price"].min(),
        "first": first,
        "last": last,
        "move_pct": (last / first - 1) * 100 if first else None,
        "n": len(d),
        "start": d["date"].iloc[0].strftime("%d %b %Y"),
        "end": d["date"].iloc[-1].strftime("%d %b %Y"),
    }


def insight_row(icon_name, text):
    return (
        '<div style="display:flex;gap:12px;align-items:flex-start;'
        'padding:10px 0;border-bottom:1px solid #203A35;">'
        f'<div style="flex-shrink:0;margin-top:2px;">{icon(icon_name, 18)}</div>'
        f'<div style="color:#A5B8B5;font-size:13px;line-height:1.5;">{text}</div>'
        '</div>'
    )


def strong(text):
    return f'<b style="color:#F1F5F4;">{text}</b>'


# --------------------------------------------------
# LOAD PUBLIC PRICE HISTORY (existing database only)
# --------------------------------------------------

DATE_CANDIDATES = ["price_date", "auction_date", "date"]
PRICE_CANDIDATES = ["price_per_kg", "avg_price", "daily_avg_price", "price"]

try:
    raw = get_price_history()
    if isinstance(raw, list) and raw and not isinstance(raw[0], dict):
        raw = [dict(row) for row in raw]
    df = pd.DataFrame(raw) if raw is not None else pd.DataFrame()
except Exception as error:
    st.error(f"Unable to load market data: {error}")
    st.stop()

if df.empty:
    st.warning("No historical price data is available.")
    st.stop()

date_col = next((c for c in DATE_CANDIDATES if c in df.columns), None)
price_col = next((c for c in PRICE_CANDIDATES if c in df.columns), None)

if not date_col or not price_col:
    st.error("The historical price data has an unexpected column structure.")
    st.write("Available columns:", list(df.columns))
    st.stop()

df = df[[date_col, price_col]].rename(
    columns={date_col: "date", price_col: "price"}
)
df["date"] = pd.to_datetime(df["date"], errors="coerce")
df["price"] = pd.to_numeric(df["price"], errors="coerce")
df = (
    df.dropna()
    .drop_duplicates("date", keep="last")
    .sort_values("date")
    .reset_index(drop=True)
)

if df.empty:
    st.warning("No valid historical price data is available.")
    st.stop()

# Calculated on the full history so short ranges still have complete values
df["change"] = df["price"].diff()
df["change_pct"] = df["price"].pct_change() * 100
df["ma30"] = df["price"].rolling(30).mean()

min_date = df["date"].min().date()
max_date = df["date"].max().date()


# --------------------------------------------------
# HEADER
# --------------------------------------------------

st.markdown(
    """
<p style="color:#00D879;letter-spacing:3px;font-size:12px;font-weight:700;margin:0;">
INDIAN SMALL CARDAMOM MARKET
</p>
<h1 style="margin:2px 0 0;">Historical Market Prices</h1>
<p style="color:#657A75;font-size:14px;margin:0 0 14px;">
Public auction price history, trends and period comparisons.
</p>
""",
    unsafe_allow_html=True
)


# --------------------------------------------------
# DATE FILTER (placed first because it drives every section below)
# --------------------------------------------------

presets = {
    "Last 30 days": 30,
    "Last 90 days": 90,
    "Last 6 months": 182,
    "Last 1 year": 365,
    "All data": None,
    "Custom range": "custom",
}

with st.container(border=True):
    st.markdown("##### Date Range")

    choice = st.radio(
        "Date range",
        list(presets.keys()),
        index=3,
        horizontal=True,
        label_visibility="collapsed"
    )

    if choice == "Custom range":
        picked = st.date_input(
            "Select start and end dates",
            value=(min_date, max_date),
            min_value=min_date,
            max_value=max_date
        )
        if not (isinstance(picked, (tuple, list)) and len(picked) == 2):
            st.info("Please select both a start date and an end date.")
            st.stop()
        start_date, end_date = picked
    elif presets[choice] is None:
        start_date, end_date = min_date, max_date
    else:
        start_date = max(min_date, max_date - timedelta(days=presets[choice]))
        end_date = max_date

filtered = df[
    (df["date"].dt.date >= start_date) & (df["date"].dt.date <= end_date)
].copy()

if filtered.empty:
    st.info("No prices are available for this date range.")
    st.stop()

st.caption(
    f"Showing {len(filtered):,} recorded auction prices from "
    f"{start_date:%d %b %Y} to {end_date:%d %b %Y}."
)


# --------------------------------------------------
# PRICE OVERVIEW (4 KPI CARDS)
# --------------------------------------------------

latest_row = filtered.iloc[-1]
high_row = filtered.loc[filtered["price"].idxmax()]
low_row = filtered.loc[filtered["price"].idxmin()]
average = filtered["price"].mean()

change_text, change_color = signed_change(
    latest_row["change"], latest_row["change_pct"]
)

kpis = [
    ("rupee", "Latest Price", money(latest_row["price"]),
     f"{change_text} vs previous auction", change_color),
    ("trending_up", "Highest Price", money(high_row["price"]),
     f"{high_row['date']:%d %b %Y}", MUTED),
    ("trending_down", "Lowest Price", money(low_row["price"]),
     f"{low_row['date']:%d %b %Y}", MUTED),
    ("activity", "Average Price", money(average),
     f"{len(filtered):,} auctions in range", MUTED),
]

for column, (icon_name, label, value, sub, sub_color) in zip(
    st.columns(4), kpis
):
    with column:
        st.markdown(
            kpi_card(icon_name, label, value, sub, sub_color),
            unsafe_allow_html=True
        )

st.write("")


# --------------------------------------------------
# PRICE TREND CHART  +  MARKET INSIGHTS
# --------------------------------------------------

chart_col, insight_col = st.columns([2, 1])

with chart_col:
    with st.container(border=True):
        st.markdown("### Price Trend")

        show_ma = st.checkbox("Show 30-auction moving average", value=False)

        low = float(filtered["price"].min())
        high = float(filtered["price"].max())
        pad = max((high - low) * 0.12, 1)

        fig = go.Figure()

        fig.add_trace(go.Scatter(
            x=filtered["date"],
            y=filtered["price"],
            mode="lines",
            name="Auction price",
            line=dict(color=EMERALD, width=2.2),
            fill="tozeroy",
            fillcolor="rgba(0,216,121,0.10)",
            hovertemplate="%{x|%d %b %Y}<br>₹%{y:,.2f}<extra></extra>"
        ))

        if show_ma:
            fig.add_trace(go.Scatter(
                x=filtered["date"],
                y=filtered["ma30"],
                mode="lines",
                name="30-auction average",
                line=dict(color=GOLD, width=1.6),
                hovertemplate="%{x|%d %b %Y}<br>₹%{y:,.2f}<extra></extra>"
            ))

        fig.add_trace(go.Scatter(
            x=[high_row["date"]], y=[high_row["price"]],
            mode="markers", name="Period high",
            marker=dict(color=EMERALD, size=11, symbol="star"),
            hovertemplate="High: ₹%{y:,.2f}<extra></extra>"
        ))
        fig.add_trace(go.Scatter(
            x=[low_row["date"]], y=[low_row["price"]],
            mode="markers", name="Period low",
            marker=dict(color=RED, size=11, symbol="star"),
            hovertemplate="Low: ₹%{y:,.2f}<extra></extra>"
        ))

        fig.update_layout(
            height=430,
            template="plotly_dark",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font=dict(color="#A5B8B5", size=12),
            xaxis_title="Auction Date",
            yaxis_title="Price (₹/kg)",
            hovermode="x unified",
            legend=dict(orientation="h", yanchor="bottom", y=1.02,
                        xanchor="left", x=0),
            margin=dict(l=10, r=10, t=30, b=10)
        )
        fig.update_xaxes(showgrid=False)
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
        st.caption("All prices are recorded auction prices. Missing dates are not filled.")

with insight_col:
    with st.container(border=True):
        st.markdown("### Market Insights")

        rows = []
        first_price = filtered["price"].iloc[0]
        last_price = filtered["price"].iloc[-1]

        # 1. Trend over the selected range
        if len(filtered) > 1 and first_price:
            move = (last_price / first_price - 1) * 100
            if abs(move) < 0.5:
                verb, ic = "was broadly flat", "activity"
            elif move > 0:
                verb, ic = "rose", "trending_up"
            else:
                verb, ic = "fell", "trending_down"
            rows.append(insight_row(
                ic,
                f"Over the selected range the price {verb} "
                f"{strong(f'{move:+.2f}%')}, from {money(first_price)} on "
                f"{filtered['date'].iloc[0]:%d %b %Y} to {money(last_price)} "
                f"on {filtered['date'].iloc[-1]:%d %b %Y}."
            ))

        # 2. Position inside the range
        if high > low:
            position = (last_price - low) / (high - low) * 100
            rows.append(insight_row(
                "activity",
                f"The latest price sits {strong(f'{position:.0f}%')} of the way "
                f"between the period low ({money(low)}) and high ({money(high)})."
            ))

        # 3. Versus the 30-auction average
        ma_now = filtered["ma30"].iloc[-1]
        if pd.notna(ma_now) and ma_now:
            gap = (last_price / ma_now - 1) * 100
            side = "above" if gap >= 0 else "below"
            rows.append(insight_row(
                "activity",
                f"The latest price is {strong(f'{abs(gap):.2f}% {side}')} its "
                f"30-auction average of {money(ma_now)}."
            ))

        # 4 & 5. Single-auction moves and up/down share
        moves = filtered["price"].diff().dropna()
        if len(moves) > 0:
            best, worst = moves.idxmax(), moves.idxmin()
            rows.append(insight_row(
                "trending_up",
                f"Largest single-auction rise: {strong(money(moves[best]))} on "
                f"{filtered.loc[best, 'date']:%d %b %Y}. Largest fall: "
                f"{strong(money(abs(moves[worst])))} on "
                f"{filtered.loc[worst, 'date']:%d %b %Y}."
            ))

            ups = (moves > 0).sum() / len(moves) * 100
            downs = (moves < 0).sum() / len(moves) * 100
            typical = filtered["price"].pct_change().abs().mean() * 100
            rows.append(insight_row(
                "calendar",
                f"Prices rose in {strong(f'{ups:.0f}%')} of auctions and fell in "
                f"{strong(f'{downs:.0f}%')}. The typical auction-to-auction move "
                f"is about {strong(f'{typical:.2f}%')}."
            ))

        if rows:
            st.markdown("".join(rows), unsafe_allow_html=True)
        else:
            st.info("Not enough data in this range for insights.")

        st.caption(
            "Descriptive statistics of recorded prices. They are not forecasts."
        )


# --------------------------------------------------
# PRICE COMPARISON
# --------------------------------------------------

with st.container(border=True):
    st.markdown("### Price Comparison")

    compare_modes = {
        "Recent 30 vs previous 30 auctions": 30,
        "Recent 90 vs previous 90 auctions": 90,
        "Recent 365 vs previous 365 auctions": 365,
        "Custom periods": "custom",
    }

    mode = st.selectbox("Compare", list(compare_modes.keys()), index=1)

    period_a = period_b = None
    label_a = label_b = ""

    if compare_modes[mode] == "custom":
        default_b_start = max(min_date, max_date - timedelta(days=29))
        default_a_end = max(min_date, max_date - timedelta(days=30))
        default_a_start = max(min_date, max_date - timedelta(days=59))

        c1, c2 = st.columns(2)
        with c1:
            a_range = st.date_input(
                "Period A (earlier)",
                value=(default_a_start, default_a_end),
                min_value=min_date, max_value=max_date, key="cmp_a"
            )
        with c2:
            b_range = st.date_input(
                "Period B (later)",
                value=(default_b_start, max_date),
                min_value=min_date, max_value=max_date, key="cmp_b"
            )

        valid = all(
            isinstance(r, (tuple, list)) and len(r) == 2
            for r in (a_range, b_range)
        )
        if valid:
            period_a = df[(df["date"].dt.date >= a_range[0])
                          & (df["date"].dt.date <= a_range[1])]
            period_b = df[(df["date"].dt.date >= b_range[0])
                          & (df["date"].dt.date <= b_range[1])]
            label_a, label_b = "Period A", "Period B"
        else:
            st.info("Please select a start and an end date for both periods.")
    else:
        n = compare_modes[mode]
        if len(df) >= 2 * n:
            period_b = df.iloc[-n:]
            period_a = df.iloc[-2 * n:-n]
            label_a, label_b = f"Previous {n} auctions", f"Recent {n} auctions"
        else:
            st.info(
                f"At least {2 * n} recorded auctions are needed for this "
                "comparison."
            )

    if period_a is not None and period_b is not None:
        if period_a.empty or period_b.empty:
            st.info("One of the selected periods has no recorded prices.")
        else:
            a, b = period_stats(period_a), period_stats(period_b)

            def diff_cell(key):
                diff = b[key] - a[key]
                pct = diff / a[key] * 100 if a[key] else None
                text, color = signed_change(diff, pct)
                return f'<span style="color:{color};font-weight:600;">{text}</span>'

            def head(label, s):
                return (
                    f"{html.escape(label)}<br>"
                    f'<span style="color:#657A75;font-size:11px;font-weight:400;">'
                    f'{s["start"]} → {s["end"]}</span>'
                )

            metric_rows = [
                ("Average price", "avg"),
                ("Highest price", "high"),
                ("Lowest price", "low"),
                ("First price in period", "first"),
                ("Last price in period", "last"),
            ]

            body = ""
            for name, key in metric_rows:
                body += (
                    f"<tr><td>{name}</td>"
                    f'<td class="r">{money(a[key])}</td>'
                    f'<td class="r">{money(b[key])}</td>'
                    f'<td class="r">{diff_cell(key)}</td></tr>'
                )

            def pct_text(v):
                return "–" if v is None else f"{v:+.2f}%"

            body += (
                "<tr><td>Change within period</td>"
                f'<td class="r">{pct_text(a["move_pct"])}</td>'
                f'<td class="r">{pct_text(b["move_pct"])}</td>'
                '<td class="r">–</td></tr>'
                "<tr><td>Recorded auctions</td>"
                f'<td class="r">{a["n"]:,}</td>'
                f'<td class="r">{b["n"]:,}</td>'
                '<td class="r">–</td></tr>'
            )

            st.markdown(
                '<div class="ci-table-wrap"><table class="ci-table">'
                "<thead><tr><th>Metric</th>"
                f'<th class="r">{head(label_a, a)}</th>'
                f'<th class="r">{head(label_b, b)}</th>'
                '<th class="r">Difference (B vs A)</th></tr></thead>'
                f"<tbody>{body}</tbody></table></div>",
                unsafe_allow_html=True
            )

            # Overlay chart: both periods aligned by auction number
            cmp_fig = go.Figure()
            for data, name, color in (
                (period_a, label_a, GOLD),
                (period_b, label_b, EMERALD),
            ):
                cmp_fig.add_trace(go.Scatter(
                    x=list(range(1, len(data) + 1)),
                    y=data["price"],
                    mode="lines",
                    name=name,
                    line=dict(color=color, width=2),
                    customdata=data["date"].dt.strftime("%d %b %Y"),
                    hovertemplate=(
                        name + "<br>Auction %{x}<br>%{customdata}"
                        "<br>₹%{y:,.2f}<extra></extra>"
                    )
                ))
            cmp_fig.update_layout(
                height=320,
                template="plotly_dark",
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                font=dict(color="#A5B8B5", size=12),
                xaxis_title="Auction number within period",
                yaxis_title="Price (₹/kg)",
                legend=dict(orientation="h", yanchor="bottom", y=1.02,
                            xanchor="left", x=0),
                margin=dict(l=10, r=10, t=30, b=10)
            )
            cmp_fig.update_xaxes(showgrid=False)
            cmp_fig.update_yaxes(
                tickformat=",", gridcolor="rgba(255,255,255,0.07)"
            )
            stretch(
                st.plotly_chart,
                cmp_fig,
                config={"displayModeBar": False}
            )


# --------------------------------------------------
# PRICE HISTORY TABLE  +  CSV DOWNLOAD
# --------------------------------------------------

with st.container(border=True):
    st.markdown("### Price History")

    query = st.text_input(
        "Search",
        placeholder="Search by date (e.g. 2026-12) or price (e.g. 2684)"
    )

    table = filtered.sort_values("date", ascending=False)[
        ["date", "price", "change", "change_pct"]
    ].copy()

    if query.strip():
        q = query.strip().lower().replace(",", "")
        date_text = table["date"].dt.strftime("%Y-%m-%d")
        price_text = table["price"].round(2).astype(str)
        table = table[
            date_text.str.contains(q, regex=False)
            | price_text.str.contains(q, regex=False)
        ]

    table = table.rename(columns={
        "date": "Date",
        "price": "Price (₹/kg)",
        "change": "Change (₹)",
        "change_pct": "Change (%)",
    })

    if table.empty:
        st.info("No records match your search.")
    else:
        stretch(
            st.dataframe,
            table,
            hide_index=True,
            height=420,
            column_config={
                "Date": st.column_config.DateColumn(format="YYYY-MM-DD"),
                "Price (₹/kg)": st.column_config.NumberColumn(format="₹%.2f"),
                "Change (₹)": st.column_config.NumberColumn(format="%.2f"),
                "Change (%)": st.column_config.NumberColumn(format="%.2f"),
            }
        )

        export = table.copy()
        export["Date"] = export["Date"].dt.strftime("%Y-%m-%d")

        left, right = st.columns([3, 1])
        with left:
            st.caption(
                f"{len(table):,} records. Click a column header to sort."
            )
        with right:
            st.download_button(
                "Download filtered data (CSV)",
                export.to_csv(index=False).encode("utf-8"),
                file_name=(
                    f"cardamom_prices_{start_date:%Y%m%d}_{end_date:%Y%m%d}.csv"
                ),
                mime="text/csv"
            )


st.caption(
    "Source: Spices Board India auction records. Historical prices do not "
    "guarantee future prices."
)
