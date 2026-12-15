"""Calculator page (Phase 6).

Sections
    1. Basic cost calculator      4. Break-even calculator
    2. Wastage calculator         5. Target profit calculator
    3. Profit & loss calculator   6. Results & visualisation

Everything is calculated live from the visitor's own inputs. Nothing is
written to the database, a file or session storage beyond the current
browser session, and no personal trading records are kept.

Global styling comes from app.py, so this page sets no page config or CSS.
"""

import re

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

try:  # optional: only used to offer the latest auction price as a starting point
    from database import get_latest_price
except Exception:  # the calculator must work even without the database
    get_latest_price = None


# ==========================================================
# CONSTANTS
# ==========================================================

EMERALD = "#00D879"
GOLD = "#E5B83E"
RED = "#FF5252"
MUTED = "#657A75"
PALETTE = [EMERALD, GOLD, "#3498DB", "#E67E22", "#B084F5"]

# Example starting values (taken from the original calculator)
DEFAULTS = {
    "quantity": 100.0,
    "purchase_price": 2500.0,
    "transport": 2000.0,
    "loading": 500.0,
    "storage": 1000.0,
    "other": 3000.0,
    "wastage": 2.0,
    "selling_price": 2900.0,
    "target_roi": 10.0,
    "desired_profit": 15.0,
    "price_step": 100.0,
}


# ==========================================================
# HELPERS
# ==========================================================

def stretch(func, *args, **kwargs):
    """Fill the container width on both old and new Streamlit versions."""
    try:
        return func(*args, width="stretch", **kwargs)
    except Exception:
        return func(*args, use_container_width=True, **kwargs)


def inr(value: float, decimals: int = 2) -> str:
    """Indian rupee format with lakh/crore grouping, e.g. ₹1,25,000.50"""
    if value is None or pd.isna(value):
        return "–"
    sign = "-" if value < 0 else ""
    whole, _, fraction = f"{abs(value):.{decimals}f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        whole = f"{head},{tail}"
    return f"{sign}₹{whole}" + (f".{fraction}" if decimals else "")


def pct(value: float, signed: bool = False) -> str:
    if value is None or pd.isna(value):
        return "N/A"
    return f"{value:+.2f}%" if signed else f"{value:.2f}%"


def sign_color(value: float) -> str:
    if value is None or pd.isna(value):
        return MUTED
    if value > 0:
        return EMERALD
    if value < 0:
        return RED
    return GOLD


def kpi_card(label: str, value: str, sub: str = "", color: str = GOLD,
             large: bool = False) -> str:
    size = "30px" if large else "24px"
    return (
        '<div class="ci-stat" style="display:block;">'
        f'<p class="ci-label">{label}</p>'
        f'<p class="ci-value" style="color:{color};font-size:{size};">{value}</p>'
        f'<p style="color:{MUTED};font-size:11px;margin:2px 0 0;">{sub}</p>'
        '</div>'
    )


def show_cards(cards: list) -> None:
    for column, card in zip(st.columns(len(cards)), cards):
        with column:
            st.markdown(card, unsafe_allow_html=True)


def style_figure(fig, height: int = 380, x_title=None, y_title=None):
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


def price_for_roi(investment: float, saleable: float, roi_pct: float) -> float:
    """Selling price per kg that gives the requested ROI."""
    return investment * (1 + roi_pct / 100) / saleable


def price_for_margin(investment: float, saleable: float, margin_pct: float):
    """Selling price per kg that gives the requested profit margin
    (profit as a share of revenue). None if the margin is 100% or more."""
    if margin_pct >= 100:
        return None
    return investment / (saleable * (1 - margin_pct / 100))


def outcome(saleable: float, investment: float, price: float) -> dict:
    """Revenue, profit, margin and ROI for one selling price."""
    revenue = saleable * price
    profit = revenue - investment
    return {
        "revenue": revenue,
        "profit": profit,
        "margin": profit / revenue * 100 if revenue else np.nan,
        "roi": profit / investment * 100 if investment else np.nan,
    }


def reset_inputs() -> None:
    for key, value in DEFAULTS.items():
        st.session_state[key] = value


def use_latest_price(price: float) -> None:
    st.session_state["purchase_price"] = float(price)


# ==========================================================
# HEADER
# ==========================================================

st.markdown(
    """
<p style="color:#00D879;letter-spacing:3px;font-size:12px;font-weight:700;margin:0;">
INDIAN SMALL CARDAMOM MARKET
</p>
<h1 style="margin:2px 0 0;">Cardamom Profitability Calculator</h1>
<p style="color:#657A75;font-size:14px;margin:0 0 14px;">
Estimate investment, break-even price and expected profit. Results update
as you change the inputs.
</p>
""",
    unsafe_allow_html=True
)

# Key results are drawn here, at the top, once all inputs are known
top_results = st.container()

# ---------- quick actions ----------

latest_market_price = None
if get_latest_price is not None:
    try:
        latest = get_latest_price()
        if latest:
            latest_market_price = float(latest["price_per_kg"])
    except Exception:
        latest_market_price = None

action_left, action_right = st.columns([1, 3])
with action_left:
    st.button("Reset to example values", on_click=reset_inputs)
with action_right:
    if latest_market_price:
        st.button(
            f"Use latest auction price ({inr(latest_market_price, 0)}/kg) as purchase price",
            on_click=use_latest_price,
            args=(latest_market_price,),
        )

st.caption(
    "The starting numbers are examples only. Enter your own figures. "
    "Nothing you enter is saved to any database or file."
)


# ==========================================================
# 1. BASIC COST CALCULATOR
# ==========================================================

with st.container(border=True):
    st.markdown("### 1. Basic Cost Calculator")

    c1, c2 = st.columns(2)
    quantity = c1.number_input(
        "Purchase quantity (kg)", min_value=1.0, value=DEFAULTS["quantity"],
        step=10.0, key="quantity")
    purchase_price = c2.number_input(
        "Purchase price (₹/kg)", min_value=1.0, value=DEFAULTS["purchase_price"],
        step=50.0, key="purchase_price")

    c3, c4 = st.columns(2)
    transport = c3.number_input(
        "Transportation expenses (₹)", min_value=0.0, value=DEFAULTS["transport"],
        step=100.0, key="transport")
    loading = c4.number_input(
        "Loading / unloading expenses (₹)", min_value=0.0, value=DEFAULTS["loading"],
        step=100.0, key="loading")

    c5, c6 = st.columns(2)
    storage = c5.number_input(
        "Storage expenses (₹)", min_value=0.0, value=DEFAULTS["storage"],
        step=100.0, key="storage")
    other = c6.number_input(
        "Other expenses (₹)", min_value=0.0, value=DEFAULTS["other"],
        step=100.0, key="other")

    purchase_cost = quantity * purchase_price
    expenses = {
        "Transportation": transport,
        "Loading / unloading": loading,
        "Storage": storage,
        "Other expenses": other,
    }
    total_expenses = sum(expenses.values())
    total_investment = purchase_cost + total_expenses

    show_cards([
        kpi_card("Total Purchase Cost", inr(purchase_cost),
                 f"{quantity:,.0f} kg × {inr(purchase_price)}"),
        kpi_card("Total Additional Expenses", inr(total_expenses),
                 "Transport, loading, storage and other"),
        kpi_card("Total Investment", inr(total_investment),
                 "Purchase cost + expenses", EMERALD),
    ])


# ==========================================================
# 2. WASTAGE CALCULATOR
# ==========================================================

with st.container(border=True):
    st.markdown("### 2. Wastage Calculator")

    wastage = st.number_input(
        "Expected wastage (%)", min_value=0.0, max_value=100.0,
        value=DEFAULTS["wastage"], step=0.5, key="wastage")

    saleable_quantity = quantity * (1 - wastage / 100)
    lost_quantity = quantity - saleable_quantity

    if saleable_quantity <= 0:
        st.error("Saleable quantity must be greater than zero. Lower the wastage percentage.")
        st.stop()

    show_cards([
        kpi_card("Actual Saleable Quantity", f"{saleable_quantity:,.2f} kg",
                 f"{100 - wastage:.1f}% of purchased quantity", EMERALD),
        kpi_card("Quantity Lost to Wastage", f"{lost_quantity:,.2f} kg",
                 f"{wastage:.1f}% of purchased quantity", RED if lost_quantity else GOLD),
        kpi_card("Purchase Cost of Wasted Quantity", inr(lost_quantity * purchase_price),
                 "At your purchase price"),
    ])


# ==========================================================
# 3. PROFIT & LOSS CALCULATOR
# ==========================================================

with st.container(border=True):
    st.markdown("### 3. Profit & Loss Calculator")

    selling_price = st.number_input(
        "Expected selling price (₹/kg)", min_value=0.0,
        value=DEFAULTS["selling_price"], step=50.0, key="selling_price")

    result = outcome(saleable_quantity, total_investment, selling_price)
    net_profit = result["profit"]
    revenue = result["revenue"]

    show_cards([
        kpi_card("Total Selling Revenue", inr(revenue),
                 f"{saleable_quantity:,.2f} kg × {inr(selling_price)}"),
        kpi_card("Net Profit / Loss", inr(net_profit),
                 "Revenue − total investment", sign_color(net_profit)),
        kpi_card("Profit Margin", pct(result["margin"]),
                 "Profit as a share of revenue", sign_color(result["margin"])),
        kpi_card("Return on Investment (ROI)", pct(result["roi"]),
                 "Profit as a share of investment", sign_color(result["roi"])),
    ])

    if net_profit > 0:
        st.success(f"Expected profit: {inr(net_profit)}")
    elif net_profit < 0:
        st.error(f"Expected loss: {inr(abs(net_profit))}")
    else:
        st.info("You are exactly at the break-even point.")


# ==========================================================
# 4. BREAK-EVEN CALCULATOR
# ==========================================================

break_even_price = total_investment / saleable_quantity
minimum_price = float(np.ceil(break_even_price))

with st.container(border=True):
    st.markdown("### 4. Break-even Calculator")

    target_roi = st.number_input(
        "Target ROI (%)", min_value=0.0, value=DEFAULTS["target_roi"],
        step=1.0, key="target_roi")

    roi_price = price_for_roi(total_investment, saleable_quantity, target_roi)
    cushion = (selling_price / break_even_price - 1) * 100

    show_cards([
        kpi_card("Break-even Selling Price", f"{inr(break_even_price)}/kg",
                 "Total investment ÷ saleable quantity", GOLD),
        kpi_card("Minimum Price to Avoid Loss", f"{inr(minimum_price, 0)}/kg",
                 "Break-even rounded up to the next rupee"),
        kpi_card(f"Price for {target_roi:g}% ROI", f"{inr(roi_price)}/kg",
                 "Required selling price for your target", EMERALD),
        kpi_card("Your Price vs Break-even", pct(cushion, signed=True),
                 "Safety margin above (or below) break-even", sign_color(cushion)),
    ])


# ==========================================================
# 5. TARGET PROFIT CALCULATOR
# ==========================================================

with st.container(border=True):
    st.markdown("### 5. Target Profit Calculator")

    c1, c2 = st.columns(2)
    desired_profit = c1.number_input(
        "Desired profit (%)", min_value=0.0, value=DEFAULTS["desired_profit"],
        step=1.0, key="desired_profit")
    basis = c2.radio(
        "Profit percentage is measured on",
        ["Total investment (ROI)", "Selling revenue (margin)"],
        horizontal=True)

    if basis.startswith("Total investment"):
        target_price = price_for_roi(total_investment, saleable_quantity, desired_profit)
    else:
        target_price = price_for_margin(total_investment, saleable_quantity, desired_profit)

    if target_price is None:
        st.error("A profit margin of 100% or more cannot be reached. Enter a lower percentage.")
        target_price = break_even_price
        target_result = outcome(saleable_quantity, total_investment, target_price)
    else:
        target_result = outcome(saleable_quantity, total_investment, target_price)
        show_cards([
            kpi_card("Required Selling Price", f"{inr(target_price)}/kg",
                     f"For {desired_profit:g}% profit", EMERALD),
            kpi_card("Expected Profit", inr(target_result["profit"]),
                     "At the required price", sign_color(target_result["profit"])),
            kpi_card("Expected Revenue", inr(target_result["revenue"]),
                     f"{saleable_quantity:,.2f} kg saleable"),
            kpi_card("Change from Your Price", inr(target_price - selling_price),
                     "Required price − your expected price per kg",
                     sign_color(selling_price - target_price)),
        ])

    st.markdown("##### Compare different selling prices")

    c3, c4 = st.columns(2)
    price_step = c3.number_input(
        "Price step (₹/kg)", min_value=1.0, value=DEFAULTS["price_step"],
        step=10.0, key="price_step")
    extra_text = c4.text_input(
        "Extra prices to compare (comma separated)", placeholder="e.g. 2750, 3100")

    # Build the comparison table: a ladder around your price plus key prices
    labelled = {}

    def add_price(price: float, label: str) -> None:
        if price is None or price <= 0:
            return
        key = round(float(price), 2)
        labelled.setdefault(key, []).append(label)

    for k in range(-4, 5):
        add_price(selling_price + k * price_step, "Your price" if k == 0 else "")
    add_price(break_even_price, "Break-even")
    add_price(roi_price, f"{target_roi:g}% ROI target")
    add_price(target_price, f"{desired_profit:g}% desired profit")

    for piece in extra_text.split(","):
        try:
            add_price(float(piece.strip()), "Custom")
        except ValueError:
            continue

    scenario_rows = []
    for price, labels in sorted(labelled.items()):
        scenario = outcome(saleable_quantity, total_investment, price)
        status = "Profit" if scenario["profit"] > 0.005 else (
            "Loss" if scenario["profit"] < -0.005 else "Break-even")
        scenario_rows.append({
            "Selling Price (₹/kg)": price,
            "Note": ", ".join(label for label in labels if label),
            "Revenue (₹)": scenario["revenue"],
            "Net Profit / Loss (₹)": scenario["profit"],
            "Profit Margin (%)": scenario["margin"],
            "ROI (%)": scenario["roi"],
            "Result": status,
        })

    scenario_df = pd.DataFrame(scenario_rows)

    stretch(
        st.dataframe, scenario_df, hide_index=True,
        column_config={
            "Selling Price (₹/kg)": st.column_config.NumberColumn(format="₹%.2f"),
            "Revenue (₹)": st.column_config.NumberColumn(format="₹%.2f"),
            "Net Profit / Loss (₹)": st.column_config.NumberColumn(format="₹%.2f"),
            "Profit Margin (%)": st.column_config.NumberColumn(format="%.2f"),
            "ROI (%)": st.column_config.NumberColumn(format="%.2f"),
        },
    )
    st.download_button(
        "Download price comparison (CSV)",
        scenario_df.round(2).to_csv(index=False).encode("utf-8"),
        file_name="cardamom_price_comparison.csv",
        mime="text/csv",
    )


# ==========================================================
# KEY RESULTS AT THE TOP (filled now that every input is known)
# ==========================================================

with top_results:
    st.markdown("### Key Results")

    show_cards([
        kpi_card("Total Investment", inr(total_investment),
                 f"{inr(purchase_cost, 0)} purchase + {inr(total_expenses, 0)} expenses",
                 GOLD, large=True),
        kpi_card("Break-even Price", f"{inr(break_even_price)}/kg",
                 f"On {saleable_quantity:,.2f} kg saleable", GOLD, large=True),
        kpi_card("Expected Profit / Loss", inr(net_profit),
                 f"At {inr(selling_price)}/kg · margin {pct(result['margin'])}",
                 sign_color(net_profit), large=True),
        kpi_card("ROI", pct(result["roi"]),
                 f"Target {target_roi:g}% needs {inr(roi_price)}/kg",
                 sign_color(result["roi"]), large=True),
    ])

    st.write("")


# ==========================================================
# 6. RESULTS & VISUALISATION
# ==========================================================

st.markdown("### 6. Results & Visualisation")

# ---------- investment + revenue breakdown ----------

left, right = st.columns(2)

with left:
    with st.container(border=True):
        st.markdown("##### Investment Breakdown")

        parts = {"Purchase cost": purchase_cost, **expenses}
        parts = {name: value for name, value in parts.items() if value > 0}

        donut = go.Figure(go.Pie(
            labels=list(parts.keys()),
            values=list(parts.values()),
            hole=0.58,
            marker=dict(colors=PALETTE, line=dict(color="#07191A", width=2)),
            customdata=[inr(v) for v in parts.values()],
            hovertemplate="%{label}<br>%{customdata}<br>%{percent}<extra></extra>",
            textinfo="percent",
            sort=False,
        ))
        donut.add_annotation(
            text=f"Total<br><b>{inr(total_investment, 0)}</b>",
            showarrow=False, font=dict(size=14, color="#F1F5F4"),
        )
        style_figure(donut, 340)
        donut.update_layout(legend=dict(orientation="h", y=-0.1, x=0))

        stretch(st.plotly_chart, donut, config={"displayModeBar": False})

with right:
    with st.container(border=True):
        st.markdown("##### Revenue Breakdown")

        gross_revenue = quantity * selling_price
        wastage_loss = lost_quantity * selling_price

        revenue_fig = go.Figure(go.Waterfall(
            x=["Gross revenue<br>(all purchased kg)", "Lost to wastage", "Net revenue<br>(saleable kg)"],
            y=[gross_revenue, -wastage_loss, revenue],
            measure=["absolute", "relative", "total"],
            text=[inr(gross_revenue, 0), inr(-wastage_loss, 0), inr(revenue, 0)],
            textposition="outside",
            connector=dict(line=dict(color="#203A35")),
            increasing=dict(marker=dict(color=EMERALD)),
            decreasing=dict(marker=dict(color=RED)),
            totals=dict(marker=dict(color=GOLD)),
            hoverinfo="x+text",
        ))
        style_figure(revenue_fig, 340)
        revenue_fig.update_layout(showlegend=False)
        revenue_fig.update_yaxes(tickformat=",")

        stretch(st.plotly_chart, revenue_fig, config={"displayModeBar": False})

# ---------- profit / loss summary ----------

with st.container(border=True):
    st.markdown("##### Profit / Loss Summary")

    steps = [("Net revenue", revenue, "absolute"),
             ("Purchase cost", -purchase_cost, "relative")]
    steps += [(name, -value, "relative") for name, value in expenses.items() if value > 0]
    steps.append(("Net profit / loss", net_profit, "total"))

    summary_fig = go.Figure(go.Waterfall(
        x=[name for name, _, _ in steps],
        y=[value for _, value, _ in steps],
        measure=[kind for _, _, kind in steps],
        text=[inr(value, 0) for _, value, _ in steps],
        textposition="outside",
        connector=dict(line=dict(color="#203A35")),
        increasing=dict(marker=dict(color=EMERALD)),
        decreasing=dict(marker=dict(color=RED)),
        totals=dict(marker=dict(color=EMERALD if net_profit >= 0 else RED)),
        hoverinfo="x+text",
    ))
    style_figure(summary_fig, 380, y_title="Amount (₹)")
    summary_fig.update_layout(showlegend=False)
    summary_fig.update_yaxes(tickformat=",")

    stretch(st.plotly_chart, summary_fig, config={"displayModeBar": False})

# ---------- interactive profit comparison chart ----------

with st.container(border=True):
    st.markdown("##### Profit Comparison by Selling Price")

    key_prices = [p for p in (break_even_price, selling_price, roi_price, target_price) if p > 0]
    low = max(1.0, min(key_prices) * 0.85)
    high = max(key_prices) * 1.15
    prices_axis = np.linspace(low, high, 120)
    profit_axis = saleable_quantity * prices_axis - total_investment
    roi_axis = profit_axis / total_investment * 100

    curve = go.Figure()
    curve.add_trace(go.Scatter(
        x=prices_axis, y=np.clip(profit_axis, 0, None), mode="lines",
        line=dict(width=0), fill="tozeroy", fillcolor="rgba(0,216,121,0.18)",
        hoverinfo="skip", showlegend=False))
    curve.add_trace(go.Scatter(
        x=prices_axis, y=np.clip(profit_axis, None, 0), mode="lines",
        line=dict(width=0), fill="tozeroy", fillcolor="rgba(255,82,82,0.18)",
        hoverinfo="skip", showlegend=False))
    curve.add_trace(go.Scatter(
        x=prices_axis, y=profit_axis, mode="lines", name="Net profit / loss",
        line=dict(color="#F1F5F4", width=2),
        customdata=np.stack([roi_axis], axis=-1),
        hovertemplate=("Selling price: ₹%{x:,.2f}/kg<br>Net: ₹%{y:,.2f}"
                       "<br>ROI: %{customdata[0]:.2f}%<extra></extra>")))

    markers = [
        ("Break-even", break_even_price, "#F1F5F4"),
        ("Your price", selling_price, EMERALD),
        (f"{target_roi:g}% ROI target", roi_price, GOLD),
    ]
    for name, x, color in markers:
        curve.add_trace(go.Scatter(
            x=[x], y=[saleable_quantity * x - total_investment],
            mode="markers", name=f"{name} ({inr(x, 0)})",
            marker=dict(color=color, size=12, symbol="diamond",
                        line=dict(color="#07191A", width=1)),
            hovertemplate=f"{name}<br>₹%{{x:,.2f}}/kg<extra></extra>"))

    curve.add_hline(y=0, line_color="#657A75", line_width=1)
    style_figure(curve, 420, x_title="Selling price (₹/kg)", y_title="Net profit / loss (₹)")
    curve.update_layout(hovermode="x unified")
    curve.update_yaxes(tickformat=",")

    stretch(st.plotly_chart, curve, config={"displayModeBar": False})
    st.caption(
        "Green area = profit, red area = loss. Hover over the line to see "
        "profit and ROI at any selling price."
    )

# ---------- download the calculation ----------

inputs_rows = [
    ("Inputs", "Purchase quantity", quantity, "kg"),
    ("Inputs", "Purchase price", purchase_price, "₹/kg"),
    ("Inputs", "Transportation expenses", transport, "₹"),
    ("Inputs", "Loading / unloading expenses", loading, "₹"),
    ("Inputs", "Storage expenses", storage, "₹"),
    ("Inputs", "Other expenses", other, "₹"),
    ("Inputs", "Expected wastage", wastage, "%"),
    ("Inputs", "Expected selling price", selling_price, "₹/kg"),
    ("Inputs", "Target ROI", target_roi, "%"),
    ("Inputs", "Desired profit", desired_profit, "%"),
    ("Inputs", "Desired profit measured on", basis, ""),
]
results_rows = [
    ("Cost", "Total purchase cost", purchase_cost, "₹"),
    ("Cost", "Total additional expenses", total_expenses, "₹"),
    ("Cost", "Total investment", total_investment, "₹"),
    ("Wastage", "Saleable quantity", saleable_quantity, "kg"),
    ("Wastage", "Quantity lost to wastage", lost_quantity, "kg"),
    ("Profit & loss", "Total selling revenue", revenue, "₹"),
    ("Profit & loss", "Net profit / loss", net_profit, "₹"),
    ("Profit & loss", "Profit margin", result["margin"], "%"),
    ("Profit & loss", "ROI", result["roi"], "%"),
    ("Break-even", "Break-even selling price", break_even_price, "₹/kg"),
    ("Break-even", "Minimum price to avoid loss", minimum_price, "₹/kg"),
    ("Break-even", "Required price for target ROI", roi_price, "₹/kg"),
    ("Target profit", "Required price for desired profit", target_price, "₹/kg"),
    ("Target profit", "Expected profit at required price", target_result["profit"], "₹"),
]

export = pd.DataFrame(inputs_rows + results_rows,
                      columns=["Section", "Item", "Value", "Unit"])
export["Value"] = export["Value"].apply(
    lambda v: round(v, 2) if isinstance(v, (int, float, np.floating)) and not pd.isna(v) else v
)

st.download_button(
    "Download calculation (CSV)",
    export.to_csv(index=False).encode("utf-8"),
    file_name="cardamom_profit_calculation.csv",
    mime="text/csv",
)


# ==========================================================
# DISCLAIMER
# ==========================================================

st.warning(
    "This calculator provides estimates only. Actual profitability may vary "
    "due to market price changes, quality differences, storage conditions "
    "and additional trading expenses."
)
