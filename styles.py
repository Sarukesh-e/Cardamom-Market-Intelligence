import streamlit as st


def apply_global_styles():

    st.markdown(
        """
        <style>

        /* ==========================================
           GLOBAL THEME
        ========================================== */

        .stApp {
            background: #030B0A;
            color: #F2F5F3;
        }

        .block-container {
            max-width: 1600px;
            padding-top: 2rem;
            padding-bottom: 3rem;
            padding-left: 2rem;
            padding-right: 2rem;
        }

        header[data-testid="stHeader"] {
            background: rgba(3, 11, 10, 0.95);
        }

        /* ==========================================
           TYPOGRAPHY
        ========================================== */

        h1, h2, h3, h4 {
            color: #F4F7F5 !important;
            font-weight: 700 !important;
        }

        h1 {
            font-size: 34px !important;
        }

        h2 {
            font-size: 25px !important;
        }

        h3 {
            font-size: 20px !important;
        }

        p, label {
            color: #D0D8D4;
        }

        .gold-text {
            color: #E6B94A !important;
        }

        .green-text {
            color: #00D889 !important;
        }

        .muted-text {
            color: #91A49B !important;
        }

        /* ==========================================
           SIDEBAR
        ========================================== */

        section[data-testid="stSidebar"] {
            background: linear-gradient(
                180deg,
                #031713 0%,
                #06110F 100%
            );

            border-right: 1px solid #07533C;
        }

        section[data-testid="stSidebar"] .block-container {
            padding-top: 2rem;
        }

        section[data-testid="stSidebar"] h1,
        section[data-testid="stSidebar"] h2,
        section[data-testid="stSidebar"] h3 {
            color: #E6B94A !important;
        }

        section[data-testid="stSidebar"] p {
            color: #AABCB3;
        }

        /* Sidebar navigation */

        section[data-testid="stSidebar"]
        div[data-testid="stPageLink-NavLink"] {
            border-radius: 9px;
            padding: 10px;
            margin-bottom: 5px;
            transition: 0.2s ease;
        }

        section[data-testid="stSidebar"]
        div[data-testid="stPageLink-NavLink"]:hover {
            background: #073D2C;
        }

        /* ==========================================
           METRIC CARDS
        ========================================== */

        div[data-testid="stMetric"] {
            background: linear-gradient(
                145deg,
                #0B1917,
                #0D211D
            );

            border: 1px solid #164B3C;
            border-radius: 13px;

            padding: 18px;

            transition: 0.2s ease;
        }

        div[data-testid="stMetric"]:hover {
            border-color: #00C879;
            transform: translateY(-2px);
        }

        div[data-testid="stMetricLabel"] {
            color: #A8BBB2 !important;
        }

        div[data-testid="stMetricValue"] {
            color: #E6B94A !important;
            font-weight: 700;
        }

        /* ==========================================
           CUSTOM CARDS
        ========================================== */

        .custom-card {
            background: linear-gradient(
                145deg,
                #0B1917,
                #0D211D
            );

            border: 1px solid #164B3C;
            border-radius: 14px;

            padding: 22px;
            margin-bottom: 18px;
        }

        .price-card {
            background: linear-gradient(
                110deg,
                #071D16,
                #102B1D
            );

            border: 1px solid #008F59;
            border-radius: 15px;

            padding: 28px;
            margin-bottom: 22px;
        }

        /* ==========================================
           BUTTONS
        ========================================== */

        .stButton > button {
            background: linear-gradient(
                90deg,
                #008F59,
                #00C879
            );

            color: #FFFFFF;
            border: none;
            border-radius: 8px;

            font-weight: 700;
            padding: 9px 18px;

            transition: 0.2s ease;
        }

        .stButton > button:hover {
            background: #E6B94A;
            color: #06110F;
            border: none;
        }

        /* ==========================================
           INPUT FIELDS
        ========================================== */

        input, textarea {
            background-color: #0D1916 !important;
            color: #FFFFFF !important;
            border: 1px solid #245443 !important;
            border-radius: 7px !important;
        }

        div[data-baseweb="select"] > div {
            background-color: #0D1916;
            border-color: #245443;
            color: #FFFFFF;
        }

        /* ==========================================
           DATA TABLES
        ========================================== */

        div[data-testid="stDataFrame"] {
            border: 1px solid #164B3C;
            border-radius: 10px;
            overflow: hidden;
        }

        /* ==========================================
           CHARTS
        ========================================== */

        div[data-testid="stVegaLiteChart"],
        div[data-testid="stArrowVegaLiteChart"],
        div[data-testid="stPlotlyChart"] {
            background: #071310;
            border: 1px solid #164B3C;
            border-radius: 12px;
            padding: 8px;
        }

        /* ==========================================
           DIVIDERS
        ========================================== */

        hr {
            border-color: #164B3C !important;
        }

        /* ==========================================
           FOOTER
        ========================================== */

        .site-footer {
            background: #071310;
            border: 1px solid #164B3C;
            border-top: 3px solid #D4AF37;

            border-radius: 10px;

            margin-top: 35px;
            padding: 22px;

            text-align: center;
            color: #91A49B;
            font-size: 13px;
        }

        /* ==========================================
           RESPONSIVE DESIGN
        ========================================== */

        @media (max-width: 768px) {

            .block-container {
                padding: 1rem;
            }

            h1 {
                font-size: 26px !important;
            }

            h2 {
                font-size: 21px !important;
            }

            .custom-card {
                padding: 15px;
            }

            .price-card {
                padding: 18px;
            }
        }

        </style>
        """,
        unsafe_allow_html=True
    )