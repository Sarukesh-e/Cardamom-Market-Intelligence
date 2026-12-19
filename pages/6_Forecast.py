import streamlit as st
import pandas as pd
import numpy as np
import joblib

from pathlib import Path
from database import get_price_history

# Global styling comes from app.py. Do not import styles.py or call
# st.set_page_config here: the old styles file would override the new theme
# on this page only.


st.title("📈 Cardamom Price Forecast")
st.caption(
    "Experimental machine-learning forecasts based on historical auction prices."
)


# --------------------------------------------------
# SMALL HELPERS
# --------------------------------------------------

def stretch(func, *args, **kwargs):
    """Fill the container width on both old and new Streamlit versions."""
    try:
        return func(*args, width="stretch", **kwargs)
    except TypeError:
        return func(*args, use_container_width=True, **kwargs)


def find_project_dir(*names):
    """Find a project folder (e.g. Models) by walking up from this file."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        for name in names:
            candidate = parent / name
            if candidate.is_dir():
                return candidate
    return here.parents[1] / names[0]


# --------------------------------------------------
# MODEL FILE LOCATIONS
# --------------------------------------------------

MODEL_DIR = find_project_dir("Models", "models")


# --------------------------------------------------
# LOAD MODELS AND CONFIGURATIONS
# --------------------------------------------------

def models_signature(directory):
    """Changes whenever a model file changes, so retrained models reload."""
    return tuple(
        (path.name, path.stat().st_mtime_ns)
        for path in sorted(directory.glob("*.pkl"))
    )


@st.cache_resource
def load_forecast_models(model_dir, signature):

    directory = Path(model_dir)

    models = {}

    for horizon in [7, 14, 30]:

        model_path = (
            directory / f"cardamom_direction_{horizon}d.pkl"
        )

        models[horizon] = joblib.load(model_path)

    feature_config = joblib.load(
        directory / "cardamom_feature_config.pkl"
    )

    uncertainty_config = joblib.load(
        directory / "cardamom_uncertainty_config.pkl"
    )

    alert_config = joblib.load(
        directory / "cardamom_alert_config.pkl"
    )

    return (
        models,
        feature_config,
        uncertainty_config,
        alert_config
    )


# --------------------------------------------------
# FEATURE ENGINEERING
# --------------------------------------------------

def prepare_features(price_data):

    df = pd.DataFrame(price_data).copy()

    if df.empty:
        raise ValueError("No historical price data available.")

    df["Date"] = pd.to_datetime(df["price_date"])

    df["Daily_Avg_Price"] = pd.to_numeric(
        df["price_per_kg"],
        errors="coerce"
    )

    df = (
        df[["Date", "Daily_Avg_Price"]]
        .dropna()
        .sort_values("Date")
        .reset_index(drop=True)
    )

    price = df["Daily_Avg_Price"]

    # Price changes
    for period in [1, 3, 7, 14]:

        df[f"Price_Change_{period}"] = price.diff(period)

    # Moving averages
    for period in [7, 14, 30]:

        df[f"Price_MA_{period}"] = (
            price.rolling(period).mean()
        )

    # Volatility
    for period in [7, 14, 30]:

        df[f"Volatility_{period}"] = (
            price.rolling(period).std()
        )

    # Relative volatility
    for period in [7, 14, 30]:

        df[f"Relative_Volatility_{period}"] = (
            df[f"Volatility_{period}"]
            / price
            * 100
        )

    # Momentum
    for period in [7, 14, 30]:

        df[f"Momentum_{period}"] = (
            price.pct_change(period) * 100
        )

    # Trend strength
    df["Trend_Strength_7_30"] = (
        (df["Price_MA_7"] - df["Price_MA_30"])
        / df["Price_MA_30"]
        * 100
    )

    df["Trend_Strength_14_30"] = (
        (df["Price_MA_14"] - df["Price_MA_30"])
        / df["Price_MA_30"]
        * 100
    )

    # Lag features
    for period in [1, 2, 3, 7, 14, 30]:

        df[f"Price_Lag_{period}"] = price.shift(period)

    # Average changes
    df["Avg_Change_7"] = (
        df["Price_Change_1"].rolling(7).mean()
    )

    df["Avg_Change_30"] = (
        df["Price_Change_1"].rolling(30).mean()
    )

    # Auction interval
    df["Days_Between_Auctions"] = (
        df["Date"].diff().dt.days
    )

    # Calendar features
    df["Month"] = df["Date"].dt.month
    df["Day_of_Week"] = df["Date"].dt.day_of_week
    df["Quarter"] = df["Date"].dt.quarter

    df["Month_Sin"] = np.sin(
        2 * np.pi * df["Month"] / 12
    )

    df["Month_Cos"] = np.cos(
        2 * np.pi * df["Month"] / 12
    )

    return df


# --------------------------------------------------
# TECHNICAL SIGNAL
# --------------------------------------------------

def calculate_technical_signal(row):

    momentum_values = [
        row["Momentum_7"],
        row["Momentum_14"],
        row["Momentum_30"]
    ]

    trend_values = [
        row["Trend_Strength_7_30"],
        row["Trend_Strength_14_30"]
    ]

    negative_momentum = sum(
        value < 0 for value in momentum_values
    )

    positive_momentum = sum(
        value > 0 for value in momentum_values
    )

    negative_trend = sum(
        value < 0 for value in trend_values
    )

    positive_trend = sum(
        value > 0 for value in trend_values
    )

    if negative_momentum >= 2 and negative_trend >= 1:

        return "BEARISH"

    elif positive_momentum >= 2 and positive_trend >= 1:

        return "BULLISH"

    return "MIXED"


# --------------------------------------------------
# MAIN FORECAST
# --------------------------------------------------

try:

    models, feature_config, uncertainty_config, alert_config = (
        load_forecast_models(str(MODEL_DIR), models_signature(MODEL_DIR))
    )

    price_data = get_price_history()

    df = prepare_features(price_data)

    feature_columns = feature_config["feature_columns"]

    latest_row = df.iloc[-1]

    model_input = df[feature_columns].tail(1)

    if model_input.isnull().any().any():

        raise ValueError(
            "Latest auction record does not contain all required features."
        )

    latest_price = float(latest_row["Daily_Avg_Price"])

    latest_date = latest_row["Date"]

    # --------------------------------------------------
    # LATEST PRICE
    # --------------------------------------------------

    st.subheader("Latest Market Information")

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Latest Auction Price",
        f"₹{latest_price:,.2f}/kg"
    )

    col2.metric(
        "Latest Auction Date",
        latest_date.strftime("%d %b %Y")
    )

    col3.metric(
        "Historical Records",
        f"{len(df):,}"
    )

    st.divider()

    # --------------------------------------------------
    # MODEL PREDICTIONS
    # --------------------------------------------------

    st.subheader("Machine Learning Predictions")

    predictions = []

    for horizon in [7, 14, 30]:

        model = models[horizon]

        probabilities = model.predict_proba(model_input)[0]

        up_index = list(model.classes_).index(1)

        up_probability = float(
            probabilities[up_index] * 100
        )

        down_probability = 100 - up_probability

        direction = (
            "UP"
            if up_probability >= 50
            else "DOWN"
        )

        predictions.append({

            "Horizon": f"{horizon}-day",

            "Model": type(model).__name__,

            "Direction": direction,

            "UP Probability": up_probability,

            "DOWN Probability": down_probability

        })

    prediction_df = pd.DataFrame(predictions)

    cols = st.columns(3)

    for index, prediction in enumerate(predictions):

        with cols[index]:

            direction = prediction["Direction"]

            st.markdown(
                f"### {prediction['Horizon']}"
            )

            st.markdown(
                f"**{prediction['Model']}**"
            )

            st.metric(
                "Predicted Direction",
                direction
            )

            st.progress(
                prediction["UP Probability"] / 100
            )

            st.caption(
                f"UP: {prediction['UP Probability']:.2f}%"
            )

            st.caption(
                f"DOWN: {prediction['DOWN Probability']:.2f}%"
            )

    st.divider()

    # --------------------------------------------------
    # TECHNICAL ANALYSIS
    # --------------------------------------------------

    st.subheader("Technical Market Analysis")

    technical_signal = calculate_technical_signal(
        latest_row
    )

    st.metric(
        "Technical Signal",
        technical_signal
    )

    # --------------------------------------------------
    # FINAL ALERT
    # --------------------------------------------------

    up_votes = sum(
        item["Direction"] == "UP"
        for item in predictions
    )

    down_votes = sum(
        item["Direction"] == "DOWN"
        for item in predictions
    )

    if up_votes >= 2:

        ml_direction = "UPWARD"

    elif down_votes >= 2:

        ml_direction = "DOWNWARD"

    else:

        ml_direction = "MIXED"

    # NOTE: this rule is stricter than the one on the Signals & Backtest page.
    # When the technical signal is MIXED, this page shows UNCERTAIN MARKET,
    # while the Signals page shows a rise or fall alert. Keep both pages on
    # the same rule once you decide which one is correct.
    if ml_direction == "UPWARD" and technical_signal == "BEARISH":
        alert_type = "CONFLICTING SIGNALS - MONITOR"
    elif ml_direction == "DOWNWARD" and technical_signal == "BULLISH":
        alert_type = "CONFLICTING SIGNALS - MONITOR"
    elif ml_direction == "UPWARD":
        alert_type = "POTENTIAL PRICE RISE"
    elif ml_direction == "DOWNWARD":
        alert_type = "POTENTIAL PRICE FALL"
    else:
        alert_type = "UNCERTAIN MARKET"
    alert = alert_config[alert_type]

    st.divider()

    st.subheader("Market Early Warning")

    st.markdown(
        f"### {alert['title']}"
    )

    st.info(
        f"**Priority:** {alert['priority']}\n\n"
        f"{alert['message']}\n\n"
        f"**Suggested action:** {alert['action']}"
    )

    # --------------------------------------------------
    # HISTORICAL PRICE REFERENCE RANGES
    # --------------------------------------------------

    st.divider()

    st.subheader("Historical Price Reference Ranges")

    st.caption(
        "These are historical error-based reference ranges "
        "around the latest price using the previous-price baseline. "
        "They are not guaranteed future prices."
    )

    error_ranges = uncertainty_config["error_ranges"]

    range_rows = []

    for item in error_ranges:

        lower_90 = latest_price + item["Lower_90_Error"]
        upper_90 = latest_price + item["Upper_90_Error"]

        lower_95 = latest_price + item["Lower_95_Error"]
        upper_95 = latest_price + item["Upper_95_Error"]

        range_rows.append({

            "Horizon": item["Horizon"],

            "90% Lower Reference": lower_90,

            "90% Upper Reference": upper_90,

            "95% Lower Reference": lower_95,

            "95% Upper Reference": upper_95

        })

    range_df = pd.DataFrame(range_rows)

    stretch(
        st.dataframe,
        range_df.style.format({
            "90% Lower Reference": "₹{:,.2f}",
            "90% Upper Reference": "₹{:,.2f}",
            "95% Lower Reference": "₹{:,.2f}",
            "95% Upper Reference": "₹{:,.2f}"
        }),
        hide_index=True
    )

    # --------------------------------------------------
    # MODEL PERFORMANCE
    # --------------------------------------------------

    st.divider()

    st.subheader("Historical Model Evaluation")

    st.caption(
        "Previously evaluated test-period results. "
        "These are not guarantees of future performance."
    )

    performance = pd.DataFrame([

        {
            "Horizon": "7-day",
            "Model": "XGBoost",
            "Accuracy (%)": 54.43,
            "Balanced Accuracy (%)": 55.44,
            "F1 Score (%)": 61.23
        },

        {
            "Horizon": "14-day",
            "Model": "Random Forest",
            "Accuracy (%)": 54.23,
            "Balanced Accuracy (%)": 55.59,
            "F1 Score (%)": 56.80
        },

        {
            "Horizon": "30-day",
            "Model": "Extra Trees",
            "Accuracy (%)": 54.93,
            "Balanced Accuracy (%)": 58.21,
            "F1 Score (%)": 59.56
        }

    ])

    stretch(
        st.dataframe,
        performance,
        hide_index=True
    )

    st.warning(
        "The directional models have modest historical performance. "
        "Treat their predictions as experimental indicators, "
        "not standalone buying or selling recommendations."
    )

    # --------------------------------------------------
    # DISCLAIMER
    # --------------------------------------------------

    st.divider()

    st.caption(
        "Forecasts are based on historical auction data and "
        "machine-learning models. Market conditions can change. "
        "These outputs are informational and are not financial advice."
    )


except Exception as error:

    st.error(
        f"Forecast could not be generated: {error}"
    )

    st.info(
        "Please check the public database and model files."
    )
