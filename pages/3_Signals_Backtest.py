"""Signals & Backtest page.

Sections
    1. Live market intelligence (latest price + ML direction per horizon)
    2. Machine learning probability analysis
    3. Technical market analysis
    4. Early warning system
    5. Model performance evaluation (historical test results)
    6. Historical price uncertainty ranges
    7. Historical alert evaluation reports
    8. Percentile-based strategy backtest

Global styling (colours, fonts, panels) comes from app.py, so this page
does not set its own page config or CSS.
"""

import html
import re
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from database import get_price_history


# ==========================================================
# CONSTANTS
# ==========================================================

EMERALD = "#00D879"
GOLD = "#E5B83E"
RED = "#FF5252"
MUTED = "#657A75"

HORIZONS = (7, 14, 30)

MODEL_FILES = {
    7: "cardamom_direction_7d.pkl",
    14: "cardamom_direction_14d.pkl",
    30: "cardamom_direction_30d.pkl",
}

MIN_OBSERVATIONS = 31  # the 30-auction features need at least 31 prices

# Results from the earlier model evaluation. These are fixed numbers, so
# update them whenever the models are retrained (or load them from a report).
MODEL_PERFORMANCE = [
    {"Horizon": "7-Day", "Algorithm": "XGBoost",
     "Accuracy (%)": 54.43, "Balanced Accuracy (%)": 55.44, "F1 Score (%)": 61.23},
    {"Horizon": "14-Day", "Algorithm": "Random Forest",
     "Accuracy (%)": 54.23, "Balanced Accuracy (%)": 55.59, "F1 Score (%)": 56.80},
    {"Horizon": "30-Day", "Algorithm": "Extra Trees",
     "Accuracy (%)": 54.93, "Balanced Accuracy (%)": 58.21, "F1 Score (%)": 59.56},
]


# Fallback alert text (from the Phase 4 spec). Values stored in the trained
# alert configuration file always take priority over these.
ALERT_DEFAULTS = {
    "POTENTIAL PRICE RISE": {
        "title": "Potential Price Rise",
        "priority": "INFORMATIONAL",
        "message": "The models and indicators lean towards a price rise.",
        "action": "Monitor before buying.",
    },
    "POTENTIAL PRICE FALL": {
        "title": "Potential Price Fall",
        "priority": "IMPORTANT",
        "message": "The models and indicators lean towards a price fall.",
        "action": "Review existing inventory and buying decisions.",
    },
    "CONFLICTING SIGNALS - MONITOR": {
        "title": "Conflicting Signals",
        "priority": "CAUTION",
        "message": "The machine learning and technical signals disagree.",
        "action": "Wait for clearer market signals.",
    },
    "UNCERTAIN MARKET": {
        "title": "Uncertain Market",
        "priority": "NEUTRAL",
        "message": "There is no clear directional signal.",
        "action": "Avoid relying on directional predictions.",
    },
}

PRIORITY_COLORS = {
    "IMPORTANT": "#FF5252",
    "CAUTION": "#E5B83E",
    "INFORMATIONAL": "#00D879",
    "NEUTRAL": "#657A75",
}

# Metrics the historical alert evaluation report should contain
REQUIRED_EVALUATION_METRICS = {
    "Precision": "precision",
    "Recall": "recall",
    "F1 score": "f1",
    "Specificity": "specificity",
}

CONFUSION_ALIASES = {
    "TP": {"tp", "truepositive", "truepositives"},
    "FP": {"fp", "falsepositive", "falsepositives"},
    "FN": {"fn", "falsenegative", "falsenegatives"},
    "TN": {"tn", "truenegative", "truenegatives"},
}


# ==========================================================
# PATHS
# ==========================================================

def find_project_dir(*names: str) -> Path:
    """Find a project folder (e.g. Models) by walking up from this file.

    The old code assumed the folder sat exactly two levels above this file
    (parents[2]), which breaks if the project layout differs.
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        for name in names:
            candidate = parent / name
            if candidate.is_dir():
                return candidate
    return here.parents[1] / names[0]


MODEL_DIR = find_project_dir("Models", "models")
REPORT_DIR = find_project_dir("Reports", "reports")


# ==========================================================
# SMALL UI HELPERS
# ==========================================================

def stretch(func, *args, **kwargs):
    """Make an element fill its container on both old and new Streamlit.

    Newer versions use width="stretch"; older ones use use_container_width.
    """
    try:
        return func(*args, width="stretch", **kwargs)
    except Exception:
        return func(*args, use_container_width=True, **kwargs)


def kpi_card(label: str, value: str, sub: str = "", color: str = GOLD) -> str:
    """HTML KPI card that uses the shared theme classes from app.py."""
    return (
        '<div class="ci-stat" style="display:block;">'
        f'<p class="ci-label">{label}</p>'
        f'<p class="ci-value" style="color:{color};">{value}</p>'
        f'<p style="color:{MUTED};font-size:11px;margin:2px 0 0;">{sub}</p>'
        '</div>'
    )


def probability_bar(horizon: int, up: float, down: float) -> str:
    """Single split bar showing UP vs DOWN probability."""
    return (
        '<div style="margin:0 0 16px;">'
        '<div style="display:flex;justify-content:space-between;'
        'font-size:13px;color:#A5B8B5;margin-bottom:6px;">'
        f"<span>{horizon}-day direction</span>"
        f'<span><span style="color:{EMERALD};">UP {up:.1f}%</span>'
        f' &nbsp;|&nbsp; <span style="color:{RED};">DOWN {down:.1f}%</span></span>'
        '</div>'
        '<div style="display:flex;height:10px;border-radius:5px;'
        'overflow:hidden;background:#09201E;">'
        f'<div style="width:{up:.2f}%;background:{EMERALD};"></div>'
        f'<div style="width:{down:.2f}%;background:{RED};"></div>'
        '</div></div>'
    )


def direction_color(label: str) -> str:
    return {
        "UP": EMERALD, "UPWARD": EMERALD, "BULLISH": EMERALD,
        "DOWN": RED, "DOWNWARD": RED, "BEARISH": RED,
    }.get(label, GOLD)


def sign_color(value: float) -> str:
    if value > 0:
        return EMERALD
    if value < 0:
        return RED
    return GOLD


def style_figure(fig, height: int = 380, x_title=None, y_title=None):
    """Apply the shared dark theme to a Plotly figure."""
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
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="rgba(255,255,255,0.07)")
    return fig


def load_report(filename: str):
    """Read a CSV from the Reports folder. Returns None (with a warning)
    if it is missing or unreadable."""
    path = REPORT_DIR / filename

    if not path.exists():
        st.warning(f"Report not found: {filename}")
        return None

    try:
        return pd.read_csv(path)
    except Exception as error:
        st.warning(f"Unable to read {filename}: {error}")
        return None


def show_report(filename: str, title: str, caption: str = ""):
    """Show a CSV report as a table. Returns the DataFrame (or None)."""
    st.subheader(title)
    report = load_report(filename)

    if report is not None:
        stretch(st.dataframe, report, hide_index=True)
        if caption:
            st.caption(caption)

    return report


def normalize_name(text) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def missing_report_metrics(report: pd.DataFrame, required: dict) -> list:
    """Names of required metrics that appear nowhere in the report."""
    text = normalize_name(
        " ".join(map(str, report.columns))
        + " "
        + " ".join(report.astype(str).to_numpy().ravel())
    )
    return [label for label, keyword in required.items() if keyword not in text]


def find_confusion_columns(report: pd.DataFrame) -> dict:
    """Map TP/FP/FN/TN to the report's column names (empty if not all found)."""
    found = {}
    for column in report.columns:
        key = normalize_name(column)
        for short, aliases in CONFUSION_ALIASES.items():
            if key in aliases and short not in found:
                found[short] = column
    return found if len(found) == 4 else {}


def confusion_grid(label: str, tp, fp, fn, tn) -> str:
    def cell(value, good):
        number = pd.to_numeric(value, errors="coerce")
        text = "–" if pd.isna(number) else f"{number:,.0f}"
        tint = "0,216,121" if good else "255,82,82"
        return (
            f'<td class="r" style="background:rgba({tint},0.16);'
            f'font-weight:600;">{text}</td>'
        )

    return (
        '<p style="color:#F1F5F4;font-weight:600;margin:0 0 6px;">'
        f"{html.escape(label)}</p>"
        '<div class="ci-table-wrap"><table class="ci-table"><thead><tr>'
        '<th></th><th class="r">Predicted: alert</th>'
        '<th class="r">Predicted: no alert</th></tr></thead><tbody>'
        f'<tr><td>Actual: move</td>{cell(tp, True)}{cell(fn, False)}</tr>'
        f'<tr><td>Actual: no move</td>{cell(fp, False)}{cell(tn, True)}</tr>'
        '</tbody></table></div>'
    )


def render_confusion_matrices(report: pd.DataFrame, columns: dict) -> None:
    used = set(columns.values())
    label_columns = [
        c for c in report.columns
        if c not in used and not pd.api.types.is_numeric_dtype(report[c])
    ]

    grids = []
    for position, (_, row) in enumerate(report.head(12).iterrows(), start=1):
        label = " | ".join(str(row[c]) for c in label_columns) or f"Matrix {position}"
        grids.append(confusion_grid(
            label, row[columns["TP"]], row[columns["FP"]],
            row[columns["FN"]], row[columns["TN"]],
        ))

    for start in range(0, len(grids), 3):
        for column, grid in zip(st.columns(3), grids[start:start + 3]):
            with column:
                st.markdown(grid, unsafe_allow_html=True)


# ==========================================================
# DATA LOADING
# ==========================================================

def load_prices() -> pd.DataFrame:
    """Clean, sorted price history with one row per auction date."""
    raw = get_price_history()

    if isinstance(raw, list) and raw and not isinstance(raw[0], dict):
        raw = [dict(row) for row in raw]  # e.g. sqlite3.Row objects

    prices = pd.DataFrame(raw) if raw is not None else pd.DataFrame()
    if prices.empty:
        return prices

    prices["price_date"] = pd.to_datetime(prices["price_date"], errors="coerce")
    prices["price_per_kg"] = pd.to_numeric(prices["price_per_kg"], errors="coerce")

    return (
        prices.dropna(subset=["price_date", "price_per_kg"])
        .sort_values("price_date")
        .drop_duplicates(subset=["price_date"], keep="last")
        .reset_index(drop=True)
    )


def models_signature(directory: Path) -> tuple:
    """Changes whenever a model file changes, so retrained models reload."""
    return tuple(
        (path.name, path.stat().st_mtime_ns)
        for path in sorted(directory.glob("*.pkl"))
    )


@st.cache_resource(show_spinner="Loading machine learning models...")
def load_models(model_dir: str, signature: tuple):
    directory = Path(model_dir)

    models = {
        horizon: joblib.load(directory / MODEL_FILES[horizon])
        for horizon in HORIZONS
    }
    feature_config = joblib.load(directory / "cardamom_feature_config.pkl")
    uncertainty_config = joblib.load(directory / "cardamom_uncertainty_config.pkl")
    alert_config = joblib.load(directory / "cardamom_alert_config.pkl")

    return models, feature_config, uncertainty_config, alert_config


# ==========================================================
# FEATURE ENGINEERING (must match the Forecast page and training)
# ==========================================================

def prepare_features(prices: pd.DataFrame) -> pd.DataFrame:
    df = prices[["price_date", "price_per_kg"]].rename(
        columns={"price_date": "Date", "price_per_kg": "Daily_Avg_Price"}
    )
    df = df.dropna().sort_values("Date").reset_index(drop=True)

    if df.empty:
        raise ValueError("No historical price data available.")

    price = df["Daily_Avg_Price"]

    for period in (1, 3, 7, 14):
        df[f"Price_Change_{period}"] = price.diff(period)

    for period in (7, 14, 30):
        df[f"Price_MA_{period}"] = price.rolling(period).mean()
        df[f"Volatility_{period}"] = price.rolling(period).std()
        df[f"Relative_Volatility_{period}"] = df[f"Volatility_{period}"] / price * 100
        df[f"Momentum_{period}"] = price.pct_change(period) * 100

    df["Trend_Strength_7_30"] = (
        (df["Price_MA_7"] - df["Price_MA_30"]) / df["Price_MA_30"] * 100
    )
    df["Trend_Strength_14_30"] = (
        (df["Price_MA_14"] - df["Price_MA_30"]) / df["Price_MA_30"] * 100
    )

    for period in (1, 2, 3, 7, 14, 30):
        df[f"Price_Lag_{period}"] = price.shift(period)

    df["Avg_Change_7"] = df["Price_Change_1"].rolling(7).mean()
    df["Avg_Change_30"] = df["Price_Change_1"].rolling(30).mean()

    df["Days_Between_Auctions"] = df["Date"].diff().dt.days

    df["Month"] = df["Date"].dt.month
    df["Day_of_Week"] = df["Date"].dt.day_of_week
    df["Quarter"] = df["Date"].dt.quarter
    df["Month_Sin"] = np.sin(2 * np.pi * df["Month"] / 12)
    df["Month_Cos"] = np.cos(2 * np.pi * df["Month"] / 12)

    return df


# ==========================================================
# SIGNAL LOGIC
# ==========================================================

def calculate_technical_signal(row: pd.Series) -> str:
    momentum = [row[f"Momentum_{period}"] for period in (7, 14, 30)]
    trend = [row["Trend_Strength_7_30"], row["Trend_Strength_14_30"]]

    negative_momentum = sum(value < 0 for value in momentum)
    positive_momentum = sum(value > 0 for value in momentum)
    negative_trend = sum(value < 0 for value in trend)
    positive_trend = sum(value > 0 for value in trend)

    if negative_momentum >= 2 and negative_trend >= 1:
        return "BEARISH"
    if positive_momentum >= 2 and positive_trend >= 1:
        return "BULLISH"
    return "MIXED"


def generate_predictions(X: pd.DataFrame, models: dict) -> dict:
    """UP/DOWN probability (in %) and direction for every horizon."""
    results = {}

    for horizon, model in models.items():
        classes = list(model.classes_)
        if 0 not in classes or 1 not in classes:
            raise ValueError(
                f"The {horizon}-day model must have classes 0 (down) and 1 (up)."
            )

        probabilities = model.predict_proba(X)[0]
        up = probabilities[classes.index(1)] * 100
        down = probabilities[classes.index(0)] * 100

        results[horizon] = {
            "UP": up,
            "DOWN": down,
            "Direction": "UP" if up >= 50 else "DOWN",
        }

    return results


def combined_direction(predictions: dict) -> str:
    """Majority vote across horizons (used by the card and the alert)."""
    up_votes = sum(r["Direction"] == "UP" for r in predictions.values())
    down_votes = len(predictions) - up_votes

    if up_votes >= 2:
        return "UPWARD"
    if down_votes >= 2:
        return "DOWNWARD"
    return "MIXED"


def determine_alert(combined: str, technical: str) -> str:
    if combined == "UPWARD":
        if technical == "BEARISH":
            return "CONFLICTING SIGNALS - MONITOR"
        return "POTENTIAL PRICE RISE"

    if combined == "DOWNWARD":
        if technical == "BULLISH":
            return "CONFLICTING SIGNALS - MONITOR"
        return "POTENTIAL PRICE FALL"

    if technical != "MIXED":
        return "CONFLICTING SIGNALS - MONITOR"
    return "UNCERTAIN MARKET"


def build_uncertainty_table(uncertainty_config: dict, latest_price: float) -> pd.DataFrame:
    rows = []

    for item in uncertainty_config.get("error_ranges", []):
        try:
            horizon = str(item["Horizon"]).replace("-day", "")
            rows.append({
                "Horizon": f"{horizon} Days",
                "90% Reference Lower": round(latest_price + item["Lower_90_Error"], 2),
                "90% Reference Upper": round(latest_price + item["Upper_90_Error"], 2),
                "95% Reference Lower": round(latest_price + item["Lower_95_Error"], 2),
                "95% Reference Upper": round(latest_price + item["Upper_95_Error"], 2),
            })
        except KeyError:
            continue  # skip incomplete entries instead of crashing the page

    return pd.DataFrame(rows)


# ==========================================================
# BACKTEST
# ==========================================================

@st.cache_data(show_spinner=False)
def run_backtest(
    prices: pd.DataFrame, lookback: int, lower_pct: int, upper_pct: int
) -> pd.DataFrame:
    """Percentile strategy: buy at/below the lower percentile of the last
    `lookback` auctions, sell at/above the upper percentile, otherwise hold.

    The test starts at the first auction that has a full lookback window, so
    the strategy and buy-and-hold are compared over the same period.
    """
    data = prices[["price_date", "price_per_kg"]].rename(
        columns={"price_date": "Date", "price_per_kg": "Price"}
    )

    window = data["Price"].rolling(lookback, min_periods=lookback)
    data["Buy_Threshold"] = window.quantile(lower_pct / 100)
    data["Sell_Threshold"] = window.quantile(upper_pct / 100)

    data = data.dropna(subset=["Buy_Threshold", "Sell_Threshold"]).reset_index(drop=True)
    if data.empty:
        return data

    # SELL is listed first so it wins if both thresholds are equal
    data["Signal"] = np.select(
        [data["Price"] >= data["Sell_Threshold"],
         data["Price"] <= data["Buy_Threshold"]],
        ["SELL", "BUY"],
        default="HOLD",
    )

    # BUY -> 1, SELL -> 0, HOLD keeps the previous position
    data["Position"] = (
        data["Signal"].map({"BUY": 1, "SELL": 0}).ffill().fillna(0).astype(int)
    )

    data["Auction_Return"] = data["Price"].pct_change().fillna(0)
    # The position held after yesterday's signal earns today's return
    data["Strategy_Return"] = (
        data["Position"].shift(1).fillna(0) * data["Auction_Return"]
    )

    data["Strategy_Value"] = (1 + data["Strategy_Return"]).cumprod()
    data["Hold_Value"] = (1 + data["Auction_Return"]).cumprod()

    return data


def summarize_backtest(data: pd.DataFrame) -> dict:
    def max_drawdown(values: pd.Series) -> float:
        return float((values / values.cummax() - 1).min() * 100)

    entered = (data["Position"] == 1) & (data["Position"].shift(1, fill_value=0) == 0)

    return {
        "strategy_return": (data["Strategy_Value"].iloc[-1] - 1) * 100,
        "hold_return": (data["Hold_Value"].iloc[-1] - 1) * 100,
        "strategy_drawdown": max_drawdown(data["Strategy_Value"]),
        "hold_drawdown": max_drawdown(data["Hold_Value"]),
        "entries": int(entered.sum()),
        "time_in_market": float(data["Position"].mean() * 100),
        "buy_days": int((data["Signal"] == "BUY").sum()),
        "sell_days": int((data["Signal"] == "SELL").sum()),
    }


# ==========================================================
# HEADER
# ==========================================================

st.markdown(
    """
<p style="color:#00D879;letter-spacing:3px;font-size:12px;font-weight:700;margin:0;">
INDIAN SMALL CARDAMOM MARKET
</p>
<h1 style="margin:2px 0 0;">Signals &amp; Backtest</h1>
<p style="color:#657A75;font-size:14px;margin:0 0 14px;">
Machine learning predictions, early warnings and historical strategy evaluation.
</p>
""",
    unsafe_allow_html=True
)

st.divider()


# ==========================================================
# LOAD DATA AND MODELS
# ==========================================================

try:
    prices = load_prices()
except Exception as error:
    st.error(f"Unable to load historical prices: {error}")
    st.stop()

if prices.empty:
    st.warning("Historical price data is unavailable.")
    st.stop()

if len(prices) < MIN_OBSERVATIONS:
    st.warning(
        f"At least {MIN_OBSERVATIONS} historical observations are needed "
        f"(found {len(prices)})."
    )
    st.stop()

try:
    models, feature_config, uncertainty_config, alert_config = load_models(
        str(MODEL_DIR), models_signature(MODEL_DIR)
    )
except Exception as error:
    st.error(f"Unable to load ML models from {MODEL_DIR}: {error}")
    st.stop()


# ==========================================================
# GENERATE LIVE PREDICTIONS
# ==========================================================

try:
    feature_data = prepare_features(prices)
    feature_columns = feature_config["feature_columns"]

    missing = [c for c in feature_columns if c not in feature_data.columns]
    if missing:
        raise ValueError(f"Missing features: {missing}")

    latest_features = feature_data.iloc[[-1]]
    X_latest = latest_features[feature_columns]

    if X_latest.isnull().any().any():
        raise ValueError("The latest observation contains missing ML features.")

    predictions = generate_predictions(X_latest, models)

    latest_price = float(latest_features["Daily_Avg_Price"].iloc[0])
    latest_date = latest_features["Date"].iloc[0]

    technical_signal = calculate_technical_signal(latest_features.iloc[0])
    ml_direction = combined_direction(predictions)
    final_alert = determine_alert(ml_direction, technical_signal)

    # Saved configuration wins; the spec defaults fill any missing fields
    alert_details = {
        **ALERT_DEFAULTS[final_alert],
        **alert_config.get(final_alert, {}),
    }

except Exception as error:
    st.error(f"Unable to generate ML predictions: {error}")
    st.stop()


# ==========================================================
# 1. LIVE MARKET INTELLIGENCE
# ==========================================================

st.header("1. Live Market Intelligence")
st.caption(f"Latest available auction data: {latest_date:%d %B %Y}")

cards = [kpi_card("Latest Market Price", f"₹{latest_price:,.2f}", "per kg")]
for horizon in HORIZONS:
    result = predictions[horizon]
    cards.append(kpi_card(
        f"{horizon}-Day Prediction",
        result["Direction"],
        f"UP {result['UP']:.1f}% | DOWN {result['DOWN']:.1f}%",
        direction_color(result["Direction"]),
    ))

for column, card in zip(st.columns(4), cards):
    with column:
        st.markdown(card, unsafe_allow_html=True)

st.divider()


# ==========================================================
# 2. MACHINE LEARNING PROBABILITY ANALYSIS
# ==========================================================

st.header("2. Machine Learning Probability Analysis")

probability_df = pd.DataFrame([
    {
        "Forecast Horizon": f"{horizon} Days",
        "UP Probability (%)": round(predictions[horizon]["UP"], 2),
        "DOWN Probability (%)": round(predictions[horizon]["DOWN"], 2),
        "Total (%)": round(predictions[horizon]["UP"] + predictions[horizon]["DOWN"], 1),
        "Predicted Direction": predictions[horizon]["Direction"],
    }
    for horizon in HORIZONS
])

stretch(st.dataframe, probability_df, hide_index=True)

st.markdown(
    "".join(
        probability_bar(h, predictions[h]["UP"], predictions[h]["DOWN"])
        for h in HORIZONS
    ),
    unsafe_allow_html=True
)

st.caption("Probabilities are model estimates, not guaranteed price movements.")

st.divider()


# ==========================================================
# 3. TECHNICAL MARKET ANALYSIS
# ==========================================================

st.header("3. Technical Market Analysis")

col1, col2 = st.columns(2)

with col1:
    st.markdown(
        kpi_card("Technical Direction", technical_signal, "Momentum and trend",
                 direction_color(technical_signal)),
        unsafe_allow_html=True
    )

with col2:
    st.markdown(
        kpi_card("Combined ML Direction", ml_direction, "Majority of 7, 14 and 30-day models",
                 direction_color(ml_direction)),
        unsafe_allow_html=True
    )

st.write("")

latest_row = latest_features.iloc[0]
indicator_cards = []

for period in (7, 14, 30):
    value = float(latest_row[f"Momentum_{period}"])
    indicator_cards.append(kpi_card(
        f"{period}-Day Momentum", f"{value:+.2f}%",
        f"Price change over {period} auctions", sign_color(value)
    ))

for label, key, sub in (
    ("Trend Strength (7 vs 30)", "Trend_Strength_7_30", "7-auction vs 30-auction average"),
    ("Trend Strength (14 vs 30)", "Trend_Strength_14_30", "14-auction vs 30-auction average"),
):
    value = float(latest_row[key])
    indicator_cards.append(kpi_card(label, f"{value:+.2f}%", sub, sign_color(value)))

for column, card in zip(st.columns(5), indicator_cards):
    with column:
        st.markdown(card, unsafe_allow_html=True)

st.caption(
    "BULLISH: at least two of the three momentum readings and at least one "
    "trend reading are positive. BEARISH: the same, but negative. "
    "MIXED: no clear technical direction."
)

st.divider()


# ==========================================================
# 4. EARLY WARNING SYSTEM
# ==========================================================

st.header("4. Early Warning System")

st.subheader(alert_details["title"])

priority = str(alert_details.get("priority", "NEUTRAL")).upper()
badge_color = PRIORITY_COLORS.get(priority, MUTED)

st.markdown(
    f'<span style="color:{badge_color};border:1px solid {badge_color};'
    'border-radius:6px;padding:3px 10px;font-size:12px;font-weight:700;'
    f'letter-spacing:1px;">PRIORITY: {html.escape(priority)}</span>',
    unsafe_allow_html=True
)

message = alert_details.get("message", "")

if priority == "IMPORTANT":
    st.error(f"IMPORTANT ALERT\n\n{message}")
elif priority == "CAUTION":
    st.warning(f"CAUTION\n\n{message}")
elif priority == "INFORMATIONAL":
    st.success(f"INFORMATIONAL ALERT\n\n{message}")
else:
    st.info(f"NEUTRAL ALERT\n\n{message}")

st.write(f"**Recommended action:** {alert_details.get('action', '')}")

st.divider()


# ==========================================================
# 5. MODEL PERFORMANCE EVALUATION
# ==========================================================

st.header("5. Model Performance Evaluation")
st.caption(
    "Previously evaluated test-period performance. "
    "These are historical results, not live prediction accuracy."
)

performance_df = pd.DataFrame(MODEL_PERFORMANCE)

stretch(st.dataframe, performance_df, hide_index=True)

# Comparison of all three horizons
performance_fig = go.Figure()
horizon_labels = performance_df["Horizon"] + " (" + performance_df["Algorithm"] + ")"

for metric, color in (
    ("Accuracy (%)", EMERALD),
    ("Balanced Accuracy (%)", GOLD),
    ("F1 Score (%)", "#3498DB"),
):
    performance_fig.add_trace(go.Bar(
        x=horizon_labels,
        y=performance_df[metric],
        name=metric,
        marker_color=color,
        text=performance_df[metric].map("{:.2f}%".format),
        textposition="outside",
    ))

style_figure(performance_fig, height=360, y_title="Score (%)")
performance_fig.update_layout(barmode="group")
performance_fig.update_yaxes(range=[0, 80])

stretch(st.plotly_chart, performance_fig, config={"displayModeBar": False})

st.info(
    "The models show modest directional performance. "
    "Treat their predictions as experimental decision-support signals."
)

st.divider()


# ==========================================================
# 6. HISTORICAL PRICE UNCERTAINTY
# ==========================================================

st.header("6. Historical Price Uncertainty")
st.caption(
    "Reference ranges based on historical test-period prediction errors. "
    "These are not guaranteed future price intervals."
)

uncertainty_df = build_uncertainty_table(uncertainty_config, latest_price)

if uncertainty_df.empty:
    st.info("No uncertainty ranges are available.")
else:
    stretch(st.dataframe, uncertainty_df, hide_index=True)

    range_fig = go.Figure()

    for index, row in uncertainty_df.reset_index(drop=True).iterrows():
        for level, color, width in (("95%", "rgba(229,184,62,0.55)", 8),
                                    ("90%", EMERALD, 16)):
            range_fig.add_trace(go.Scatter(
                x=[row[f"{level} Reference Lower"], row[f"{level} Reference Upper"]],
                y=[row["Horizon"], row["Horizon"]],
                mode="lines",
                line=dict(color=color, width=width),
                name=f"{level} reference range",
                legendgroup=level,
                showlegend=(index == 0),
                hovertemplate=f"{level} range: ₹%{{x:,.2f}}<extra>{row['Horizon']}</extra>",
            ))

    range_fig.add_vline(
        x=latest_price, line_dash="dash", line_color=GOLD,
        annotation_text=f"Latest price ₹{latest_price:,.2f}",
        annotation_font_color=GOLD,
    )
    style_figure(range_fig, height=300, x_title="Reference price (₹/kg)")
    range_fig.update_yaxes(autorange="reversed")

    stretch(st.plotly_chart, range_fig, config={"displayModeBar": False})

    st.caption(
        "Each range is the latest recorded price plus the 90% or 95% "
        "historical prediction error. These are historical error-based "
        "reference ranges, not guaranteed future prices."
    )

st.divider()


# ==========================================================
# 7. HISTORICAL ALERT EVALUATION
# ==========================================================

st.header("7. Historical Alert Evaluation")

evaluation_df = show_report(
    "phase4_final_alert_evaluation.csv",
    "Rise and Fall Alert Performance",
)

if evaluation_df is not None:
    missing_metrics = missing_report_metrics(
        evaluation_df, REQUIRED_EVALUATION_METRICS
    )
    if missing_metrics:
        st.info(
            "This report does not contain: " + ", ".join(missing_metrics) + "."
        )

st.subheader("Historical Confusion Matrices")

confusion_df = load_report("phase4_confusion_matrices.csv")

if confusion_df is not None:
    confusion_columns = find_confusion_columns(confusion_df)

    if confusion_columns:
        render_confusion_matrices(confusion_df, confusion_columns)
        with st.expander("View raw confusion matrix report"):
            stretch(st.dataframe, confusion_df, hide_index=True)
    else:
        stretch(st.dataframe, confusion_df, hide_index=True)
        st.caption(
            "True/false positive and negative columns were not recognised, "
            "so the raw report is shown."
        )

coverage_df = show_report(
    "phase4_alert_coverage.csv",
    "Historical Alert Coverage",
    "Directional coverage measures how often the system generated a "
    "rise or fall alert. It is not prediction accuracy.",
)

st.divider()


# ==========================================================
# 8. HISTORICAL TRADING STRATEGY BACKTEST
# ==========================================================

st.header("8. Historical Trading Strategy Backtest")
st.caption(
    "Independent percentile-based strategy simulation. "
    "This is not the same as the ML model evaluation."
)

st.subheader("Strategy Settings")

col1, col2 = st.columns(2)

with col1:
    lower_percentile = st.slider("Buy Percentile", 5, 40, 20)
with col2:
    upper_percentile = st.slider("Sell Percentile", 60, 95, 80)

lookback = st.slider(
    "Historical Lookback (Auctions)", min_value=20, max_value=250,
    value=90, step=10
)

if lower_percentile >= upper_percentile:
    st.error("Buy percentile must be lower than sell percentile.")
    st.stop()

backtest = run_backtest(prices, lookback, lower_percentile, upper_percentile)

if len(backtest) < 2:
    st.warning(
        "Not enough history for this lookback. Choose a shorter lookback."
    )
    st.stop()

stats = summarize_backtest(backtest)

strategy_color = EMERALD if stats["strategy_return"] >= 0 else RED
hold_color = EMERALD if stats["hold_return"] >= 0 else RED

metric_cards = [
    kpi_card("Strategy Return", f"{stats['strategy_return']:.2f}%",
             f"Time in market: {stats['time_in_market']:.0f}%", strategy_color),
    kpi_card("Buy & Hold Return", f"{stats['hold_return']:.2f}%",
             "Same period", hold_color),
    kpi_card("Maximum Drawdown", f"{stats['strategy_drawdown']:.2f}%",
             f"Buy & hold: {stats['hold_drawdown']:.2f}%", RED),
    kpi_card("Trades Entered", f"{stats['entries']:,}",
             "Times the strategy moved into a position"),
]

for column, card in zip(st.columns(4), metric_cards):
    with column:
        st.markdown(card, unsafe_allow_html=True)

signal_total_cards = [
    kpi_card("Total BUY Signals", f"{stats['buy_days']:,}",
             "Auctions at or below the buy threshold", EMERALD),
    kpi_card("Total SELL Signals", f"{stats['sell_days']:,}",
             "Auctions at or above the sell threshold", RED),
    kpi_card("Total Signals", f"{stats['buy_days'] + stats['sell_days']:,}",
             "BUY and SELL combined"),
]

for column, card in zip(st.columns(3), signal_total_cards):
    with column:
        st.markdown(card, unsafe_allow_html=True)

st.caption(
    f"Backtest period: {backtest['Date'].iloc[0]:%d %b %Y} to "
    f"{backtest['Date'].iloc[-1]:%d %b %Y} ({len(backtest):,} auctions). "
    "It starts once a full lookback window is available."
)

st.divider()

# ---------- Strategy vs buy & hold chart ----------

st.subheader("Strategy vs Buy & Hold")

fig = go.Figure()
fig.add_trace(go.Scatter(
    x=backtest["Date"], y=backtest["Strategy_Value"], mode="lines",
    name="Strategy", line=dict(color=EMERALD, width=2.2),
    hovertemplate="%{x|%d %b %Y}<br>Strategy: %{y:.3f}<extra></extra>"
))
fig.add_trace(go.Scatter(
    x=backtest["Date"], y=backtest["Hold_Value"], mode="lines",
    name="Buy & hold", line=dict(color=GOLD, width=1.8),
    hovertemplate="%{x|%d %b %Y}<br>Buy & hold: %{y:.3f}<extra></extra>"
))
style_figure(fig, height=400, x_title="Auction Date", y_title="Growth of 1.0 invested")
fig.update_layout(hovermode="x unified")

stretch(st.plotly_chart, fig, config={"displayModeBar": False})

st.divider()

# ---------- Latest strategy signal ----------

st.subheader("Latest Strategy Signal")

latest = backtest.iloc[-1]

if latest["Signal"] == "BUY":
    st.success("BUY SIGNAL: price is at or below the selected lower percentile.")
elif latest["Signal"] == "SELL":
    st.error("SELL SIGNAL: price is at or above the selected upper percentile.")
else:
    st.info("HOLD SIGNAL: price is between the selected percentile thresholds.")

signal_cards = [
    kpi_card("Latest Auction Price", f"₹{latest['Price']:,.2f}",
             f"{latest['Date']:%d %B %Y}"),
    kpi_card("Buy Threshold", f"₹{latest['Buy_Threshold']:,.2f}",
             f"{lower_percentile}th percentile"),
    kpi_card("Sell Threshold", f"₹{latest['Sell_Threshold']:,.2f}",
             f"{upper_percentile}th percentile"),
]

for column, card in zip(st.columns(3), signal_cards):
    with column:
        st.markdown(card, unsafe_allow_html=True)

st.divider()

# ---------- Recent signal history ----------

st.subheader("Recent Signal History")

signal_history = (
    backtest[backtest["Signal"].isin(["BUY", "SELL"])]
    .tail(30)
    .sort_values("Date", ascending=False)
)

if signal_history.empty:
    st.info("No BUY or SELL signals found for this setting.")
else:
    stretch(
        st.dataframe,
        signal_history[["Date", "Price", "Signal", "Buy_Threshold", "Sell_Threshold"]],
        hide_index=True,
        column_config={
            "Date": st.column_config.DateColumn(format="YYYY-MM-DD"),
            "Price": st.column_config.NumberColumn("Price (₹/kg)", format="₹%.2f"),
            "Buy_Threshold": st.column_config.NumberColumn("Buy Threshold", format="₹%.2f"),
            "Sell_Threshold": st.column_config.NumberColumn("Sell Threshold", format="₹%.2f"),
        },
    )

# ---------- Download ----------

st.download_button(
    "Download Backtest CSV",
    backtest.to_csv(index=False).encode("utf-8"),
    file_name="cardamom_strategy_backtest.csv",
    mime="text/csv",
)


# ==========================================================
# PHASE 4 SYSTEM CHECK (runtime version of the completion checklist)
# ==========================================================

with st.expander("Phase 4 system check"):
    checks = [
        ("All three ML models load", len(models) == len(HORIZONS)),
        ("All three predictions display", len(predictions) == len(HORIZONS)),
        ("UP/DOWN probabilities total about 100%",
         all(abs(r["UP"] + r["DOWN"] - 100) < 0.5 for r in predictions.values())),
        ("Technical signal works",
         technical_signal in ("BULLISH", "BEARISH", "MIXED")),
        ("All four alert categories are configured",
         all(key in alert_config for key in ALERT_DEFAULTS)),
        ("Historical alert evaluation loads", evaluation_df is not None),
        ("Confusion matrices load", confusion_df is not None),
        ("Alert coverage loads", coverage_df is not None),
        ("Uncertainty ranges display", len(uncertainty_df) >= len(HORIZONS)),
        ("Backtest calculations work",
         bool(np.isfinite(stats["strategy_return"])) and not backtest.empty),
        ("Historical signal table has data", not signal_history.empty),
    ]

    for label, passed in checks:
        st.markdown(f"{'✅' if passed else '❌'} {label}")

    st.caption(
        "Visual items (theme, responsive layout) cannot be checked "
        "automatically. Review them in the browser."
    )


# ==========================================================
# DISCLAIMER
# ==========================================================

st.divider()

st.warning(
    "IMPORTANT DISCLAIMER: Machine learning predictions and historical "
    "signals are experimental decision-support tools. The percentile "
    "backtest excludes transaction costs, transportation, storage, wastage "
    "and execution delays. Historical performance does not guarantee future "
    "results. Do not make trading decisions based only on these signals."
)

st.caption(
    "CARDAMOM MARKET INTELLIGENCE | "
    "Historical Data • Machine Learning • Market Analytics"
)
