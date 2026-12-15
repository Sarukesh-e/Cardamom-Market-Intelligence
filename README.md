# 🌱 Cardamom Market Intelligence

### An AI-Powered Market Analytics and Price Forecasting Platform

A data science project focused on analysing the Indian small cardamom auction market using historical auction data, machine learning, technical indicators and interactive financial analytics.

The platform helps users explore historical market prices, analyse auctioneer performance, understand market signals and examine potential price movements.

---

## 🚀 Key Features

### 1. Market Dashboard
- Latest recorded auction price.
- Historical market statistics.
- Interactive price charts.
- Recent auction activity.
- Historical data coverage.

### 2. Market Price Analysis
- Historical price exploration.
- Custom date filtering.
- Moving averages.
- Market trend analysis.
- Historical price downloads.

### 3. Machine Learning & Backtesting
- 7-day, 14-day and 30-day directional predictions.
- Machine learning model evaluation.
- Market early-warning signals.
- Historical backtesting.
- Buy-and-hold strategy comparison.

### 4. Auctioneer Analysis
- Auctioneer performance comparison.
- Average auction price analysis.
- Arrivals versus sold quantity.
- Historical auctioneer trends.

### 5. Trading Profitability Calculator
- Purchase cost calculation.
- Transportation and additional expenses.
- Wastage calculation.
- Break-even selling price.
- Profit and loss estimation.
- Target ROI calculation.

### 6. Price Forecasting
Three trained machine learning models:

| Forecast Horizon | Algorithm |
|---|---|
| 7 Days | XGBoost Classifier |
| 14 Days | Random Forest Classifier |
| 30 Days | Extra Trees Classifier |

Additional analysis includes:
- Technical market indicators.
- Bullish and bearish signals.
- Machine learning prediction probabilities.
- Historical price reference ranges.
- Early-warning alerts.

---

## 🤖 Machine Learning Performance

Historical test-set evaluation:

| Horizon | Accuracy | Balanced Accuracy |
|---|---:|---:|
| 7 Days | 54.43% | 55.44% |
| 14 Days | 54.23% | 55.59% |
| 30 Days | 54.93% | 58.21% |

These results represent historical model evaluation, not guaranteed future performance.

---

## 🛠️ Technologies Used

**Programming:** Python

**Data Processing:** Pandas, NumPy

**Machine Learning:** Scikit-learn, XGBoost

**Model Management:** Joblib

**Visualization:** Plotly

**Web Application:** Streamlit

**Database:** SQLite

**Development Environment:** VS Code, Jupyter Notebook

---

## 📂 Project Structure

```text
Cardamom_Market_Intelligence/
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
├── assets/
│   └── cardamom.jpg
│
├── data/
│   └── historical_auctions.csv
│
└── pages/
    ├── 1_Dashboard.py
    ├── 2_Market_Prices.py
    ├── 3_Signals_Backtest.py
    ├── 4_Auctioneers.py
    ├── 5_Calculator.py
    └── 6_Forecast.py
```

---

## ⚙️ Installation and Setup

### 1. Clone the repository

```bash
git clone https://github.com/Sarukesh-e/Cardamom-Market-Intelligence.git
```

### 2. Navigate to the project directory

```bash
cd Cardamom-Market-Intelligence
```

### 3. Create a virtual environment

```bash
python -m venv .venv
```

### 4. Activate the environment

Windows:

```bash
.venv\Scripts\activate
```

### 5. Install dependencies

```bash
pip install -r requirements.txt
```

### 6. Run the application

```bash
streamlit run app.py
```

The application will open in your browser.

---

## 📊 Project Objective

The primary objective is to develop a market intelligence platform that transforms historical cardamom auction data into meaningful analytical insights.

Instead of focusing only on numerical price prediction, this project explores directional market forecasting and early-warning signals to help users understand potential market movements.

---

## ⚠️ Disclaimer

This platform is developed for educational, analytical and research purposes.

Machine learning predictions, market signals and historical price ranges are experimental and should not be treated as guaranteed market outcomes or financial advice.

Historical performance does not guarantee future results.

---

## 👨‍💻 Project Information

**Project:** Cardamom Market Intelligence

**Domain:** Data Science, Machine Learning and Financial Analytics

**Application:** Python + Streamlit

**Repository:** [GitHub – Cardamom Market Intelligence](https://github.com/Sarukesh-e/Cardamom-Market-Intelligence)