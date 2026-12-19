# Cardamom Market Intelligence

A data science application for analysing the Indian small-cardamom auction market and exploring potential price movements using historical auction data, machine learning, technical indicators, and interactive market analytics.

## Overview

Cardamom Market Intelligence brings auction data and analytical tools together in one Streamlit application. It is designed to help users understand historical price behaviour, monitor market conditions, compare auctioneer activity, and explore possible upward or downward price movements.

The project places particular emphasis on **directional forecasting and early-warning signals** rather than presenting a future price as certain.

## Key Features

### 1. Market Dashboard
- Latest available auction price and date.
- Historical market statistics and interactive charts.
- Recent auction activity and data-coverage information.
- Data freshness information.

### 2. Market Price Analysis
- Historical price exploration with date filters.
- Moving-average and trend analysis.
- Interactive visualisations and historical data downloads.

### 3. Market Signals and Backtesting
- Technical market indicators.
- Bullish, bearish, mixed, and conflicting-signal views.
- Historical signal evaluation and backtesting.
- Strategy comparisons.

### 4. Auctioneer Analysis
- Auctioneer-level price comparisons.
- Arrival and quantity-sold analysis.
- Historical auctioneer activity and trends.

### 5. Trading Profitability Calculator
- Purchase cost and additional expense calculations.
- Wastage-adjusted saleable quantity.
- Break-even selling price.
- Estimated profit/loss and target return on investment (ROI).

### 6. Machine Learning Forecasts
The application uses three trained classification models to estimate the likely direction of price movement over different horizons.

| Forecast horizon | Model |
|---|---|
| 7 days | XGBoost Classifier |
| 14 days | Random Forest Classifier |
| 30 days | Extra Trees Classifier |

The forecast interface also presents prediction probabilities, technical indicators, historical error-based reference ranges, and early-warning messages. These outputs are analytical estimates, not guarantees.

## Model Evaluation

The following results are from the project's historical test-set evaluation.

| Horizon | Accuracy | Balanced accuracy |
|---|---:|---:|
| 7 days | 54.43% | 55.44% |
| 14 days | 54.23% | 55.59% |
| 30 days | 54.93% | 58.21% |

Balanced accuracy is included because it accounts for performance across both directional classes. These historical results do not guarantee future performance. Model performance may change as new market data becomes available.

## Data Source and Updates

The project uses historical small-cardamom auction data and collects current auction information from the Spices Board India website:

- [Spices Board India – Daily Price](https://www.indianspices.com/marketing/price/domestic/daily-price-small.html)

Auction information is stored in a local SQLite database. The collection process checks for new auction records and updates the daily price data while retaining existing records.

A GitHub Actions workflow is included to run scheduled collection and database verification. Its configured schedule is **10:00 AM and 6:00 PM India Standard Time (IST)**, with a manual workflow trigger also available. Scheduled updates depend on GitHub Actions being enabled and the workflow completing successfully. If no newer auction is published, the application should continue to show the latest available auction date rather than inventing a new price.

## Technology Stack

| Area | Technologies |
|---|---|
| Programming language | Python |
| Data processing | Pandas, NumPy |
| Machine learning | Scikit-learn, XGBoost |
| Model loading | Joblib |
| Visualisation | Plotly |
| Web application | Streamlit |
| Database | SQLite |
| Automation | GitHub Actions |

## Project Structure

```text
Cardamom-Market-Intelligence/
│
├── app.py
├── database.py
├── data_job.py
├── run_collection.py
├── styles.py
├── requirements.txt
├── README.md
│
├── Models/
│   ├── cardamom_direction_7d.pkl
│   ├── cardamom_direction_14d.pkl
│   ├── cardamom_direction_30d.pkl
│   ├── cardamom_feature_config.pkl
│   ├── cardamom_uncertainty_config.pkl
│   └── cardamom_alert_config.pkl
│
├── data/
│   └── historical_auctions.csv
│
├── assets/
│
├── diagnostics/
│   └── pre_deployment_check.py
│
├── .github/
│   └── workflows/
│       └── daily_update.yml
│
└── pages/
    ├── 1_Dashboard.py
    ├── 2_Market_Prices.py
    ├── 3_Signals_Backtest.py
    ├── 4_Auctioneers.py
    ├── 5_Calculator.py
    └── 6_Forecast.py
```

The SQLite database is created and populated from the historical data when required; it is not required to be committed as a database file in the repository.

## Installation and Local Setup

### Prerequisites
- Python 3.12
- Git

### 1. Clone the repository

```bash
git clone https://github.com/Sarukesh-e/Cardamom-Market-Intelligence.git
cd Cardamom-Market-Intelligence
```

### 2. Create a virtual environment

```bash
python -m venv .venv
```

### 3. Activate the environment

**Windows PowerShell:**

```powershell
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**

```bash
source .venv/bin/activate
```

### 4. Install dependencies

```bash
python -m pip install -r requirements.txt
```

### 5. Run the application

```bash
streamlit run app.py
```

Streamlit will provide a local URL to open the application in your browser.

## Data Collection and Verification

The project includes scripts for collecting auction information and checking database consistency.

Preview the collection without applying database changes:

```bash
python data_job.py --preview
```

Run the collection process:

```bash
python run_collection.py
```

Verify database consistency:

```bash
python data_job.py --verify
```

Check whether stored data matches the latest available auction information on the official source:

```bash
python data_job.py --freshness
```

Run these commands from the project root with the project virtual environment activated. Review the script output before running any operation that writes to the database. Keep a backup before manual database maintenance.

## Project Objective

The objective is to transform historical cardamom auction information into useful market intelligence. The application combines descriptive analysis, auctioneer comparisons, technical indicators, directional machine learning models, and trading calculations in a single interface.

The forecasting component is intended to support market monitoring by highlighting possible price direction and uncertainty. It does not replace independent market research or trading judgement.

## Limitations

- Auction data availability depends on publication by the source website.
- A non-auction day does not imply that the previous price has changed.
- Historical data may contain gaps or irregular auction intervals.
- Machine learning models are trained on historical observations and may not adapt immediately to structural market changes.
- Prediction probabilities and historical error ranges are estimates and should be interpreted cautiously.
- Backtest results do not guarantee real-world trading performance.

## Disclaimer

This project is intended for educational, analytical, and research purposes only. It is not financial advice and does not guarantee price movements, profits, or trading outcomes. Users are responsible for independently evaluating market conditions and any decisions they make.

## Project Information

- **Project:** Cardamom Market Intelligence
- **Domain:** Data Science, Machine Learning, and Market Analytics
- **Application:** Python and Streamlit
- **Data source:** Spices Board India
- **Repository:** [Cardamom Market Intelligence on GitHub](https://github.com/Sarukesh-e/Cardamom-Market-Intelligence)
