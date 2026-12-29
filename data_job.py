"""
data_job.py - collects, cleans and stores Spices Board small-cardamom auction data
for the PUBLIC app. It never touches the private trading database.

Usage (run from the Public_Cardamom_App folder):

    python data_job.py --inspect           # describe the existing database (read-only)
    python data_job.py                     # safe preview, database NOT modified
    python data_job.py --history [FILE.csv] # one-time load (default data/historical_auctions.csv)
    python data_job.py --verify            # data-quality report (read-only)
    python data_job.py --backup            # safety copy of the database
    python data_job.py --update            # fetch the latest auctions and store them
    python data_job.py --update --pages 5  # read more pages (10 rows per page)
    python data_job.py --freshness         # website vs records vs daily prices
    python data_job.py --rebuild-prices    # make daily prices match the records
    python data_job.py --fingerprint       # hash of the auction data (ignores logs)
"""

import argparse
import hashlib
import logging
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request

from contextlib import contextmanager
from datetime import date, datetime, timedelta
from io import StringIO
from pathlib import Path

import numpy as np
import pandas as pd


# =========================================================
# CONFIGURATION
# =========================================================

SOURCE_URL = (
    "https://www.indianspices.com/marketing/price/"
    "domestic/daily-price-small.html"
)

DB_PATH = (
    Path(__file__).resolve().parent
    / "database"
    / "cardamom_public.db"
)

DEFAULT_HISTORY_CSV = (
    Path(__file__).resolve().parent / "data" / "historical_auctions.csv"
)

# Label stored on every auction record, so history and live data stay apart.
LIVE_RECORD_SOURCE = "live_website"
HISTORICAL_RECORD_SOURCE = "historical_csv"

LIVE_SOURCE = "Spices Board live auction (daily weighted mean)"
HISTORICAL_SOURCE = "Historical auction dataset (daily weighted mean)"

# fetch_log status written when the historical CSV has been fully loaded.
# The public app treats a database as ready only when this record exists.
HISTORY_STATUS = "HISTORY_LOADED"

# Cross-process lock used while the first-time load runs. The file is only a
# handle for the operating-system lock; it stays on disk (do not commit it).
INIT_LOCK_PATH = DB_PATH.parent / ".init.lock"
INIT_LOCK_WAIT_SECONDS = 300      # how long a second visitor waits
INIT_LOCK_RETRY_SECONDS = 0.5     # pause between attempts to take the lock

MAX_PLAUSIBLE_PRICE = 20000
MIN_PLAUSIBLE_PRICE = 100

# A record is flagged (never deleted) when its average price differs from the
# median of the other auctions within +/- ANOMALY_WINDOW_DAYS by more than this.
ANOMALY_THRESHOLD_PERCENT = 40
ANOMALY_WINDOW_DAYS = 7
ANOMALY_MIN_NEIGHBOURS = 3

REQUEST_TIMEOUT = 30
MAX_RETRIES = 4
BACKOFF_SECONDS = 1.5
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}

COLUMN_KEYS = {
    "dateofauction": "Date of Auction",
    "auctioneer": "Auctioneer",
    "nooflots": "No.of Lots",
    "totalqtyarrivedkgs": "Total Qty Arrived (Kgs)",
    "qtysoldkgs": "Qty Sold (Kgs)",
    "maxpricerskg": "MaxPrice (Rs./Kg)",
    "minpricerskg": "MinPrice (Rs./Kg)",
    "avgpricerskg": "Avg.Price (Rs./Kg)",
}

NUMERIC_COLUMNS = [
    "No.of Lots",
    "Total Qty Arrived (Kgs)",
    "Qty Sold (Kgs)",
    "MaxPrice (Rs./Kg)",
    "MinPrice (Rs./Kg)",
    "Avg.Price (Rs./Kg)",
]

# Columns the job needs, with the type used when an OLDER table lacks them.
# (SQLite cannot add UNIQUE / NOT NULL columns later, so legacy additions are
# plain nullable columns; uniqueness is enforced by indexes and by the lookup
# in import_live_auctions.)
EXPECTED_COLUMNS = {
    "auction_records": {
        "auction_date": "TEXT", "auctioneer": "TEXT",
        "no_of_lots": "REAL", "qty_arrived_kg": "REAL",
        "qty_sold_kg": "REAL", "max_price": "REAL", "min_price": "REAL",
        "avg_price": "REAL",
        "suspicious": "INTEGER NOT NULL DEFAULT 0",
        "deviation_percent": "REAL", "record_hash": "TEXT",
        "source": "TEXT", "source_url": "TEXT", "imported_at": "TEXT", "updated_at": "TEXT",
    },
    "prices": {
        "price_date": "TEXT", "price_per_kg": "REAL",
        "source": "TEXT", "notes": "TEXT",
    },
    "collection_logs": {
        "started_at": "TEXT", "completed_at": "TEXT", "status": "TEXT",
        "pages_read": "INTEGER", "records_fetched": "INTEGER",
        "records_inserted": "INTEGER", "rejected_rows": "INTEGER",
        "duplicate_rows": "INTEGER", "error_message": "TEXT",
    },
    "fetch_log": {
        "run_at": "TEXT", "status": "TEXT", "pages_read": "INTEGER",
        "input_rows": "INTEGER", "valid_records": "INTEGER",
        "rejected_rows": "INTEGER", "missing_avg_rows": "INTEGER",
        "zero_avg_rows": "INTEGER", "merged_rows": "INTEGER",
        "suspicious_rows": "INTEGER", "inserted": "INTEGER",
        "updated": "INTEGER", "unchanged": "INTEGER",
        "kept_existing": "INTEGER", "daily_prices_added": "INTEGER",
        "daily_prices_updated": "INTEGER", "message": "TEXT",
    },
}

# Without these the table is not an auction/price table at all.
CORE_COLUMNS = {
    "auction_records": ("auction_date", "auctioneer", "avg_price"),
    "prices": ("price_date", "price_per_kg"),
    "collection_logs": (),
    "fetch_log": (),
}

log = logging.getLogger("cardamom.data_job")


# =========================================================
# TEXT NORMALISATION
# =========================================================

def normalise(text):
    """Column-name key: lower case letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", str(text).lower())


def normalise_auctioneer(text):
    """Auctioneer key: trimmed, case-folded, single spaces."""
    return " ".join(str(text).strip().casefold().split())


# =========================================================
# WEBSITE CONNECTION (retry with backoff)
# =========================================================

def download_page(page=1, retries=MAX_RETRIES):
    """Download one results page; newest auctions are on page 1.

    Temporary problems (timeouts, connection errors, HTTP 429/5xx, empty
    pages) are retried with increasing waits. Permanent problems (403, 404)
    fail immediately.
    """

    if page < 1:
        raise ValueError("Page number must be positive.")

    url = SOURCE_URL if page == 1 else f"{SOURCE_URL}?page={page}"

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept": "text/html",
            # Ask for the live page, not a copy kept by a cache in between.
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
        },
    )

    last_error = None

    for attempt in range(retries):

        wait = BACKOFF_SECONDS * (2 ** attempt)

        try:
            with urllib.request.urlopen(
                request, timeout=REQUEST_TIMEOUT
            ) as response:
                body = response.read().decode("utf-8", errors="replace")

            if body.strip():
                return body

            last_error = "empty response"

        except urllib.error.HTTPError as error:

            if error.code not in RETRY_STATUS_CODES:
                raise ConnectionError(
                    f"Website refused page {page} (HTTP {error.code})."
                ) from error

            last_error = f"HTTP {error.code}"

            retry_after = (
                error.headers.get("Retry-After") if error.headers else None
            )

            if retry_after and str(retry_after).strip().isdigit():
                wait = min(float(retry_after), 60.0)

        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last_error = repr(error)

        if attempt < retries - 1:
            log.warning(
                "Page %s attempt %s/%s failed (%s). Retrying in %.1fs.",
                page, attempt + 1, retries, last_error, wait,
            )
            time.sleep(wait)

    raise ConnectionError(
        f"Could not download page {page} after {retries} attempts: "
        f"{last_error}"
    )


# =========================================================
# AUCTION TABLE EXTRACTION
# =========================================================

def extract_results_table(html):
    """Find the auction results table wherever it sits on the page."""

    try:
        tables = pd.read_html(StringIO(html), header=None)
    except ValueError as error:
        raise ValueError("No HTML tables were found.") from error

    for table in tables:

        column_keys = [
            normalise(column[-1] if isinstance(column, tuple) else column)
            for column in table.columns
        ]

        if "dateofauction" in column_keys and "avgpricerskg" in column_keys:
            data = table.copy()
            data.columns = column_keys
            return data.reset_index(drop=True)

        for row_number in range(min(3, len(table))):

            keys = [normalise(value) for value in table.iloc[row_number]]

            if "dateofauction" in keys and "avgpricerskg" in keys:
                data = table.iloc[row_number + 1:].copy()
                data.columns = keys
                return data.reset_index(drop=True)

    raise ValueError("Auction records table was not found.")


# =========================================================
# MERGE SAME-DAY AUCTION SESSIONS
# =========================================================

def merge_auction_sessions(data):
    """One row per (date, auctioneer); quantities add up, prices are
    weighted by quantity sold. Returns (merged_data, groups_merged)."""

    if data.empty:
        return data.copy(), 0

    working = data.copy()
    working["_auctioneer_key"] = working["Auctioneer"].apply(
        normalise_auctioneer
    )

    flagged = "Suspicious_Price" in working.columns

    keep_columns = list(COLUMN_KEYS.values()) + (
        ["Suspicious_Price", "Reference_Median", "Deviation_Percent"]
        if flagged else []
    )

    merged_rows = []
    merged_groups = 0

    for _, group in working.groupby(
        ["Date of Auction", "_auctioneer_key"], sort=False
    ):

        if len(group) == 1:
            merged_rows.append(group.iloc[0][keep_columns])
            continue

        merged_groups += 1

        weights = group["Qty Sold (Kgs)"].fillna(0).clip(lower=0)

        if weights.sum() > 0:
            weighted_avg = (
                group["Avg.Price (Rs./Kg)"] * weights
            ).sum() / weights.sum()
        else:
            weighted_avg = group["Avg.Price (Rs./Kg)"].mean()

        first = group.iloc[0]

        record = {
            "Date of Auction": first["Date of Auction"],
            "Auctioneer": first["Auctioneer"],
            "No.of Lots": group["No.of Lots"].sum(min_count=1),
            "Total Qty Arrived (Kgs)":
                group["Total Qty Arrived (Kgs)"].sum(min_count=1),
            "Qty Sold (Kgs)": group["Qty Sold (Kgs)"].sum(min_count=1),
            "MaxPrice (Rs./Kg)": group["MaxPrice (Rs./Kg)"].max(),
            "MinPrice (Rs./Kg)": group["MinPrice (Rs./Kg)"].min(),
            "Avg.Price (Rs./Kg)": weighted_avg,
        }

        if flagged:
            # a merged row stays flagged if ANY of its sessions was flagged
            record["Suspicious_Price"] = bool(group["Suspicious_Price"].any())
            record["Reference_Median"] = group["Reference_Median"].iloc[0]
            record["Deviation_Percent"] = group["Deviation_Percent"].max()

        merged_rows.append(pd.Series(record))

    result = pd.DataFrame(merged_rows).reset_index(drop=True)

    for column in NUMERIC_COLUMNS:
        result[column] = pd.to_numeric(result[column], errors="coerce")

    result["Date of Auction"] = pd.to_datetime(result["Date of Auction"])

    if flagged:
        result["Suspicious_Price"] = result["Suspicious_Price"].astype(bool)
        for column in ("Reference_Median", "Deviation_Percent"):
            result[column] = pd.to_numeric(result[column], errors="coerce")

    return result, merged_groups


# =========================================================
# SUSPICIOUS PRICE FLAGGING (flag only, never delete)
# =========================================================

def flag_suspicious(data):
    """Add Suspicious_Price, Reference_Median and Deviation_Percent.

    Each record is compared with the median of the auctions of OTHER
    auctioneers (or other days) within +/- ANOMALY_WINDOW_DAYS. With too few
    neighbours it is not flagged.
    """

    result = (
        data.sort_values("Date of Auction", kind="stable")
        .reset_index(drop=True)
    )

    count = len(result)

    if count == 0:
        result["Suspicious_Price"] = pd.Series(dtype=bool)
        result["Reference_Median"] = pd.Series(dtype=float)
        result["Deviation_Percent"] = pd.Series(dtype=float)
        return result

    days = (
        result["Date of Auction"].to_numpy().astype("datetime64[D]")
        .astype("int64")
    )

    prices = result["Avg.Price (Rs./Kg)"].to_numpy(dtype=float)

    # Two sessions of the SAME auctioneer on the SAME day are not independent
    # market evidence, so they are never used as each other's reference.
    keys = pd.factorize(
        result["Auctioneer"].apply(normalise_auctioneer)
    )[0]

    left = np.searchsorted(days, days - ANOMALY_WINDOW_DAYS, side="left")
    right = np.searchsorted(days, days + ANOMALY_WINDOW_DAYS, side="right")

    reference = np.full(count, np.nan)

    for i in range(count):

        window = slice(left[i], right[i])

        same_auction = (days[window] == days[i]) & (keys[window] == keys[i])

        neighbours = prices[window][~same_auction]

        if len(neighbours) >= ANOMALY_MIN_NEIGHBOURS:
            reference[i] = np.median(neighbours)

    with np.errstate(invalid="ignore", divide="ignore"):
        deviation = np.abs(prices - reference) / reference * 100

    result["Reference_Median"] = reference
    result["Deviation_Percent"] = deviation
    result["Suspicious_Price"] = np.nan_to_num(
        deviation, nan=0.0
    ) > ANOMALY_THRESHOLD_PERCENT

    return result


# =========================================================
# DATA CLEANING AND VALIDATION (live website AND historical CSV)
# =========================================================

def parse_dates(values):
    """Parse 10-Jul-2023, 2023-07-10 and day-first formats like 10/07/2023.
    ISO dates are parsed explicitly so 2023-07-10 never becomes 7 October."""

    text = values.astype(str).str.strip()

    parsed = pd.to_datetime(text, format="%d-%b-%Y", errors="coerce")

    iso_mask = text.str.fullmatch(r"\d{4}-\d{2}-\d{2}")

    if iso_mask.any():
        parsed.loc[iso_mask] = pd.to_datetime(
            text.loc[iso_mask], format="%Y-%m-%d", errors="coerce"
        )

    remaining = parsed.isna()

    if remaining.any():
        parsed.loc[remaining] = pd.to_datetime(
            text.loc[remaining], dayfirst=True, errors="coerce"
        )

    return parsed


def clean_auctions(raw):
    """Validate, merge same-day sessions and flag suspicious prices."""

    source_columns = {normalise(column): column for column in raw.columns}

    missing = [key for key in COLUMN_KEYS if key not in source_columns]

    if missing:
        raise ValueError(f"Missing required columns: {missing}")

    data = raw[[source_columns[key] for key in COLUMN_KEYS]].copy()
    data.columns = list(COLUMN_KEYS.values())

    input_rows = len(data)

    data["Date of Auction"] = parse_dates(data["Date of Auction"])

    for column in NUMERIC_COLUMNS:
        data[column] = pd.to_numeric(
            data[column].astype(str).str.replace(",", "", regex=False)
            .str.strip(),
            errors="coerce",
        )

    # pandas 3 keeps a missing value as NaN after astype(str) (older versions
    # turned it into the text "nan"), so blanks are made explicit here and
    # then rejected by the validity check below.
    data["Auctioneer"] = (
        data["Auctioneer"].fillna("").astype(str).str.strip()
    )

    avg = data["Avg.Price (Rs./Kg)"]
    low = data["MinPrice (Rs./Kg)"]
    high = data["MaxPrice (Rs./Kg)"]
    sold = data["Qty Sold (Kgs)"]
    arrived = data["Total Qty Arrived (Kgs)"]
    lots = data["No.of Lots"]

    tomorrow = pd.Timestamp(date.today() + timedelta(days=1))

    valid = (
        data["Date of Auction"].notna()
        & (data["Date of Auction"] <= tomorrow)
        & data["Auctioneer"].ne("")
        & data["Auctioneer"].str.lower().ne("nan")
        # missing, zero and implausible prices are rejected
        & avg.between(MIN_PLAUSIBLE_PRICE, MAX_PLAUSIBLE_PRICE)
        & (low.isna() | (avg >= low - 1))
        & (high.isna() | (avg <= high + 1))
        & (low.isna() | high.isna() | (low <= high))
        # minimum / maximum prices, when given, must be positive
        & (low.isna() | (low > 0))
        & (high.isna() | (high > 0))
        # quantities
        & (lots.isna() | (lots >= 0))
        & (sold.isna() | (sold >= 0))
        & (arrived.isna() | (arrived >= 0))
        & (sold.isna() | arrived.isna() | (sold <= arrived * 1.001))
    )

    rejected = int((~valid).sum())
    missing_avg_rows = int(avg.isna().sum())
    zero_avg_rows = int((avg == 0).sum())

    data = data[valid].copy()

    if data.empty:
        raise ValueError("No valid auction records were found.")

    valid_rows = len(data)

    # Flag BEFORE merging, so one bad session cannot hide inside an average.
    data = flag_suspicious(data)

    data, merged_groups = merge_auction_sessions(data)
    merged_rows = valid_rows - len(data)

    data = data.sort_values(
        "Date of Auction", ascending=False, kind="stable"
    ).reset_index(drop=True)

    data.attrs.update({
        "input_rows": input_rows,
        "rejected_rows": rejected,
        "missing_avg_rows": missing_avg_rows,
        "zero_avg_rows": zero_avg_rows,
        "merged_groups": merged_groups,
        "merged_rows": merged_rows,
        "suspicious_price_rows": int(data["Suspicious_Price"].sum()),
    })

    return data


# =========================================================
# UNIQUE KEY: auction date + normalised auctioneer
# =========================================================

def create_record_hash(row):

    auction_date = row["Date of Auction"].strftime("%Y-%m-%d")
    auctioneer = normalise_auctioneer(row["Auctioneer"])

    return hashlib.sha256(
        f"{auction_date}|{auctioneer}".encode("utf-8")
    ).hexdigest()


# =========================================================
# FETCH AUCTION RECORDS
# =========================================================

def fetch_live_auctions(max_pages=3):
    """Fetch, clean and merge recent auctions.

    A failure on page 1 raises. A failure on a later page keeps what was
    already read and records the problem in data.attrs["partial_error"].
    """

    if max_pages < 1:
        raise ValueError("max_pages must be at least 1.")

    frames = []
    totals = {
        "input_rows": 0, "rejected_rows": 0, "missing_avg_rows": 0,
        "zero_avg_rows": 0, "merged_groups": 0, "merged_rows": 0,
    }

    pages_read = 0
    partial_error = None
    reached_end = False

    for page in range(1, max_pages + 1):

        try:
            html = download_page(page)
            raw = extract_results_table(html)

            if raw.empty:
                reached_end = True
                log.info("No auction records on page %s. Archive ended.", page)
                break

            cleaned = clean_auctions(raw)

        except (ConnectionError, ValueError) as error:

            if page == 1:
                raise

            partial_error = f"page {page}: {error}"
            log.warning("Stopped early at %s", partial_error)
            break

        for key in totals:
            totals[key] += cleaned.attrs.get(key, 0)

        frames.append(cleaned)
        pages_read += 1

        if page < max_pages:
            time.sleep(0.5)

    if not frames:
        raise ValueError("No auction records were retrieved.")

    data = pd.concat(frames, ignore_index=True)

    # The same auctioneer/date may be split across two pages.
    before_merge = len(data)

    data, cross_page_groups = merge_auction_sessions(data)

    cross_page_rows = before_merge - len(data)

    data["_record_hash"] = data.apply(create_record_hash, axis=1)

    data = data.sort_values(
        "Date of Auction", ascending=False, kind="stable"
    ).reset_index(drop=True)

    data.attrs.update(totals)
    data.attrs["merged_groups"] += cross_page_groups
    data.attrs["merged_rows"] += cross_page_rows
    data.attrs["duplicate_rows"] = cross_page_rows
    data.attrs["pages_read"] = pages_read
    data.attrs["suspicious_price_rows"] = int(data["Suspicious_Price"].sum())
    data.attrs["partial_error"] = partial_error
    # False when the oldest date may be only partly visible.
    data.attrs["reached_end"] = reached_end

    return data


# =========================================================
# DAILY MARKET PRICE (weighted by quantity sold)
# =========================================================

def calculate_daily_averages(data):

    working = data.copy()

    weights = working["Qty Sold (Kgs)"].fillna(0).clip(lower=0)

    working["_weighted_price"] = working["Avg.Price (Rs./Kg)"] * weights
    working["_weight"] = weights

    daily = working.groupby("Date of Auction").agg(
        weighted_price=("_weighted_price", "sum"),
        total_weight=("_weight", "sum"),
        fallback_mean=("Avg.Price (Rs./Kg)", "mean"),
    ).reset_index()

    daily["price_per_kg"] = np.where(
        daily["total_weight"] > 0,
        daily["weighted_price"] / daily["total_weight"].where(
            daily["total_weight"] > 0, 1
        ),
        daily["fallback_mean"],
    )

    daily = daily.rename(columns={"Date of Auction": "price_date"})
    daily["price_date"] = daily["price_date"].dt.strftime("%Y-%m-%d")

    return daily[["price_date", "price_per_kg"]].sort_values(
        "price_date", ascending=False
    ).reset_index(drop=True)


# =========================================================
# DATABASE
# =========================================================

@contextmanager
def connect():
    """Commit on success, roll back on error, always close.
    The database folder is created if it does not exist."""

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row

    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _add_missing_columns(conn, table):
    """Add columns an older copy of `table` lacks. Raises a clear error if
    the table is missing the core columns the job cannot work without."""

    present = {
        row["name"] for row in conn.execute(f"PRAGMA table_info({table})")
    }

    core_missing = [
        column for column in CORE_COLUMNS[table] if column not in present
    ]

    if core_missing:
        raise RuntimeError(
            f"Table '{table}' in {DB_PATH.name} lacks required column(s) "
            f"{core_missing}. Run 'python data_job.py --inspect' and do not "
            "update this database."
        )

    for column, ddl in EXPECTED_COLUMNS[table].items():
        if column not in present:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
            log.info("Added missing column %s.%s", table, column)


def _check_core_columns(conn):
    """Refuse a foreign table BEFORE anything is created or altered."""

    for table, core in CORE_COLUMNS.items():

        present = {
            row["name"] for row in conn.execute(f"PRAGMA table_info({table})")
        }

        if present and [c for c in core if c not in present]:
            raise RuntimeError(
                f"Table '{table}' in {DB_PATH.name} lacks required "
                f"column(s) {[c for c in core if c not in present]}. "
                "Run 'python data_job.py --inspect' and do not update "
                "this database."
            )


def ensure_schema(conn):

    _check_core_columns(conn)

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS auction_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            auction_date TEXT NOT NULL,
            auctioneer TEXT NOT NULL,
            no_of_lots REAL,
            qty_arrived_kg REAL,
            qty_sold_kg REAL,
            max_price REAL,
            min_price REAL,
            avg_price REAL NOT NULL,
            suspicious INTEGER NOT NULL DEFAULT 0,
            deviation_percent REAL,
            record_hash TEXT NOT NULL UNIQUE,
            source TEXT,
            source_url TEXT,
            imported_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT
        )
        """
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS prices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            price_date TEXT NOT NULL UNIQUE,
            price_per_kg REAL NOT NULL CHECK(price_per_kg > 0),
            source TEXT NOT NULL,
            notes TEXT DEFAULT ''
        )
        """
    )

    # Written by run_collection.py.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS collection_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            status TEXT NOT NULL,
            pages_read INTEGER,
            records_fetched INTEGER,
            records_inserted INTEGER,
            rejected_rows INTEGER,
            duplicate_rows INTEGER,
            error_message TEXT
        )
        """
    )

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fetch_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT NOT NULL,
            status TEXT NOT NULL,
            pages_read INTEGER,
            input_rows INTEGER,
            valid_records INTEGER,
            rejected_rows INTEGER,
            missing_avg_rows INTEGER,
            zero_avg_rows INTEGER,
            merged_rows INTEGER,
            suspicious_rows INTEGER,
            inserted INTEGER,
            updated INTEGER,
            unchanged INTEGER,
            kept_existing INTEGER,
            daily_prices_added INTEGER,
            daily_prices_updated INTEGER,
            message TEXT
        )
        """
    )

    # Older databases: add any missing column, never touching existing data.
    for table in EXPECTED_COLUMNS:
        _add_missing_columns(conn, table)

    # Old databases may already hold two rows for one date/auctioneer. The
    # index is then skipped (nothing is deleted); the import still prevents
    # new duplicates by looking records up before inserting.
    try:
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_auction_date_auctioneer
            ON auction_records (auction_date, lower(trim(auctioneer)))
            """
        )
    except sqlite3.DatabaseError as error:
        log.warning(
            "Unique date/auctioneer index not created (%s). Existing rows "
            "were left untouched.", error,
        )


    try:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_auction_record_hash "
            "ON auction_records (record_hash)"
        )
    except sqlite3.DatabaseError as error:
        log.warning("record_hash index not created (%s).", error)


def ensure_auction_table():
    """Kept for older scripts (for example run_collection.py)."""

    with connect() as conn:
        ensure_schema(conn)


def _records_from_db(conn, dates):
    """Stored auction rows for the given dates, with standard column names."""

    dates = list(dates)

    columns = list(COLUMN_KEYS.values())

    rows = []

    # Older SQLite builds allow only 999 "?" per query, so ask in chunks.
    for start in range(0, len(dates), 500):

        chunk = dates[start:start + 500]
        marks = ",".join("?" for _ in chunk)

        rows += conn.execute(
            f"""
            SELECT auction_date, auctioneer, no_of_lots, qty_arrived_kg,
                   qty_sold_kg, max_price, min_price, avg_price
            FROM auction_records
            WHERE auction_date IN ({marks})
            """,
            chunk,
        ).fetchall()

    frame = pd.DataFrame([tuple(row) for row in rows], columns=columns)

    frame["Date of Auction"] = pd.to_datetime(frame["Date of Auction"])

    return frame


def _clean_float(value):
    return None if pd.isna(value) else float(value)


OWN_PRICE_SOURCES = (LIVE_SOURCE, HISTORICAL_SOURCE)

PRICE_TOLERANCE = 0.005          # rupees; smaller differences are rounding


def _store_daily_prices(conn, dates, daily_source, overwrite_foreign=False):
    """Make the daily price of every date in `dates` equal to the
    quantity-weighted mean of that day's STORED auction records.

    * a missing price is inserted;
    * a price this job wrote earlier is corrected when it differs (so a day
      first seen with only some auctioneers is replaced as more arrive);
    * a price written by something else is left alone unless
      `overwrite_foreign` is True (the explicit --rebuild-prices command),
      in which case the old value is kept in the notes column.
    Returns counts plus the list of changes as (date, old, new).
    """

    result = {
        "added": 0, "updated": 0, "unchanged": 0,
        "foreign_kept": 0, "foreign_conflicts": 0, "changes": [],
    }

    if not dates:
        return result

    daily = calculate_daily_averages(_records_from_db(conn, dates))

    for _, day in daily.iterrows():

        price = float(day["price_per_kg"])

        old = conn.execute(
            "SELECT id, source, price_per_kg FROM prices "
            "WHERE price_date = ?",
            (day["price_date"],),
        ).fetchone()

        if old is None:
            conn.execute(
                "INSERT INTO prices(price_date, price_per_kg, "
                "source, notes) VALUES (?, ?, ?, ?)",
                (
                    day["price_date"], price, daily_source,
                    "Daily quantity-weighted mean of auction records",
                ),
            )
            result["added"] += 1
            result["changes"].append((day["price_date"], None, price))
            continue

        own = old["source"] in OWN_PRICE_SOURCES
        difference = abs(old["price_per_kg"] - price)

        if difference <= (1e-6 if own else PRICE_TOLERANCE):
            result["unchanged"] += 1
            continue

        if own:
            conn.execute(
                "UPDATE prices SET price_per_kg = ? WHERE id = ?",
                (price, old["id"]),
            )

        elif overwrite_foreign:
            conn.execute(
                "UPDATE prices SET price_per_kg = ?, source = ?, notes = ? "
                "WHERE id = ?",
                (
                    price, daily_source,
                    f"Recomputed from auction records (was "
                    f"{old['price_per_kg']:.2f}, source: {old['source']})",
                    old["id"],
                ),
            )

        else:
            result["foreign_kept"] += 1
            result["foreign_conflicts"] += 1
            continue

        result["updated"] += 1
        result["changes"].append(
            (day["price_date"], float(old["price_per_kg"]), price)
        )

    return result


def import_live_auctions(
    data,
    add_daily_prices=True,
    daily_source=LIVE_SOURCE,
    record_source=LIVE_RECORD_SOURCE,
    source_url=SOURCE_URL,
):
    """Store auction records and (optionally) the daily prices.

    * a new (date, auctioneer) is inserted;
    * an existing one is updated only if the website now shows MORE quantity
      sold (so a partly loaded page can never overwrite a complete record);
    * nothing is ever deleted.
    The oldest date of a truncated fetch is left out of the daily prices,
    because only part of that day may be visible.
    """

    data = data.copy()

    if "_record_hash" not in data.columns:
        data["_record_hash"] = data.apply(create_record_hash, axis=1)

    inserted = updated = unchanged = kept = 0
    prices_added = prices_updated = prices_skipped = price_conflicts = 0

    with connect() as conn:

        conn.execute("BEGIN IMMEDIATE")

        ensure_schema(conn)

        for _, row in data.iterrows():

            values = {
                "auction_date": row["Date of Auction"].strftime("%Y-%m-%d"),
                "auctioneer": row["Auctioneer"],
                "no_of_lots": _clean_float(row["No.of Lots"]),
                "qty_arrived_kg": _clean_float(row["Total Qty Arrived (Kgs)"]),
                "qty_sold_kg": _clean_float(row["Qty Sold (Kgs)"]),
                "max_price": _clean_float(row["MaxPrice (Rs./Kg)"]),
                "min_price": _clean_float(row["MinPrice (Rs./Kg)"]),
                "avg_price": float(row["Avg.Price (Rs./Kg)"]),
                "suspicious": int(bool(row.get("Suspicious_Price", False))),
                "deviation_percent": _clean_float(
                    row.get("Deviation_Percent", np.nan)
                ),
                "record_hash": row["_record_hash"],
                "source": record_source,
                "source_url": source_url,
            }

            # Match on the hash OR on date + auctioneer: rows saved by an
            # older version of the job may carry a different hash.
            old = conn.execute(
                """
                SELECT * FROM auction_records
                WHERE record_hash = ?
                   OR (auction_date = ?
                       AND lower(trim(auctioneer)) = lower(trim(?)))
                ORDER BY id LIMIT 1
                """,
                (
                    values["record_hash"],
                    values["auction_date"],
                    values["auctioneer"],
                ),
            ).fetchone()

            if old is None:

                conn.execute(
                    """
                    INSERT INTO auction_records (
                        auction_date, auctioneer, no_of_lots,
                        qty_arrived_kg, qty_sold_kg, max_price, min_price,
                        avg_price, suspicious, deviation_percent,
                        record_hash, source, source_url, imported_at
                    ) VALUES (
                        :auction_date, :auctioneer, :no_of_lots,
                        :qty_arrived_kg, :qty_sold_kg, :max_price,
                        :min_price, :avg_price, :suspicious,
                        :deviation_percent, :record_hash, :source,
                        :source_url, CURRENT_TIMESTAMP
                    )
                    """,
                    values,
                )
                inserted += 1
                continue

            same = all(
                (old[key] is None and values[key] is None)
                or (
                    old[key] is not None
                    and values[key] is not None
                    and abs(float(old[key]) - float(values[key])) < 1e-6
                )
                for key in (
                    "no_of_lots", "qty_arrived_kg", "qty_sold_kg",
                    "max_price", "min_price", "avg_price",
                )
            )

            if same:
                unchanged += 1
                continue

            old_sold = old["qty_sold_kg"] or 0.0
            new_sold = values["qty_sold_kg"] or 0.0

            if new_sold < old_sold - 1e-6:
                kept += 1
                log.info(
                    "Kept stored record for %s / %s (website shows less "
                    "quantity than stored).",
                    values["auction_date"], values["auctioneer"],
                )
                continue

            conn.execute(
                """
                UPDATE auction_records SET
                    no_of_lots = :no_of_lots,
                    qty_arrived_kg = :qty_arrived_kg,
                    qty_sold_kg = :qty_sold_kg,
                    max_price = :max_price,
                    min_price = :min_price,
                    avg_price = :avg_price,
                    suspicious = :suspicious,
                    deviation_percent = :deviation_percent,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :id
                """,
                {**values, "id": old["id"]},
            )
            updated += 1

        # -------------------------------------------------
        # Daily prices, recomputed from the stored records
        # -------------------------------------------------
        if add_daily_prices:

            dates = sorted(
                data["Date of Auction"].dt.strftime("%Y-%m-%d").unique()
            )

            # The oldest date of a truncated fetch may be only partly
            # visible on the website, so it is left out this time.
            partial_date = None

            if not data.attrs.get("reached_end", True) and dates:
                partial_date = dates[0]
                dates = dates[1:]

            # Heal: any stored auction date that never received a daily
            # price (for example saved earlier with add_daily_prices=False)
            # gets one now, so prices can never fall behind the records.
            missing = [
                row[0] for row in conn.execute(
                    "SELECT DISTINCT auction_date FROM auction_records "
                    "WHERE auction_date NOT IN (SELECT price_date FROM prices)"
                )
                if row[0] != partial_date
            ]

            stats = _store_daily_prices(
                conn, sorted(set(dates) | set(missing)), daily_source
            )

            prices_added = stats["added"]
            prices_updated = stats["updated"]
            prices_skipped = stats["unchanged"] + stats["foreign_kept"]
            price_conflicts = stats["foreign_conflicts"]

            if price_conflicts:
                log.warning(
                    "%s daily price(s) written by another source differ from "
                    "the stored auction records and were kept. Run "
                    "'python data_job.py --rebuild-prices' to correct them.",
                    price_conflicts,
                )

    return {
        "auction_records_inserted": inserted,
        "auction_records_updated": updated,
        "auction_records_unchanged": unchanged,
        "auction_records_kept": kept,
        "daily_prices_inserted": prices_added,
        "daily_prices_updated": prices_updated,
        "existing_price_dates_skipped": prices_skipped,
        "price_conflicts": price_conflicts,
    }


def read_history_csv(csv_path):
    """Read the historical CSV reliably: tries UTF-8 (with or without a
    byte-order mark, as saved by Excel), then Windows-1252, and fails with a
    clear message if the file is missing, empty or lacks columns."""

    path = Path(csv_path)

    if not path.exists():
        raise FileNotFoundError(f"Historical CSV not found: {path}")

    if path.stat().st_size == 0:
        raise ValueError(f"Historical CSV is empty: {path.name}")

    frame = None

    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            frame = pd.read_csv(path, encoding=encoding)
            log.info("Read %s as %s", path.name, encoding)
            break
        except UnicodeDecodeError:
            continue
        except pd.errors.EmptyDataError:
            raise ValueError(f"Historical CSV has no data: {path.name}")
        except pd.errors.ParserError as error:
            raise ValueError(
                f"{path.name} could not be read as a comma-separated "
                f"file: {error}"
            ) from error

    if frame is None or frame.empty:
        raise ValueError(f"Historical CSV has no rows: {path.name}")

    found = {normalise(column) for column in frame.columns}

    missing = [
        label for key, label in COLUMN_KEYS.items() if key not in found
    ]

    if missing:
        raise ValueError(
            f"{path.name} is missing required column(s): {missing}. "
            f"Columns found: {list(frame.columns)}"
        )

    return frame


def import_historical_csv(csv_path):
    """One-time load of the historical dataset (same cleaning rules).
    The CSV file itself is only read, never modified."""

    raw = read_history_csv(csv_path)

    data = clean_auctions(raw)

    data["_record_hash"] = data.apply(create_record_hash, axis=1)

    data.attrs["reached_end"] = True      # complete days only

    result = import_live_auctions(
        data,
        add_daily_prices=True,
        daily_source=HISTORICAL_SOURCE,
        record_source=HISTORICAL_RECORD_SOURCE,
        source_url=Path(csv_path).name,
    )

    log_run(
        status=HISTORY_STATUS,
        data=data,
        result=result,
        message=f"Loaded {Path(csv_path).name}",
    )

    return data, result


# =========================================================
# REBUILD DAILY PRICES FROM THE STORED AUCTION RECORDS
# =========================================================

def rebuild_daily_prices(days=None):
    """Recompute daily prices from the stored auction records so that every
    day's price matches that day's records (quantity-weighted).

    Unlike a normal update this also corrects prices written by another
    source; the old value is kept in the notes column. Auction records are
    never changed or deleted. `days` limits the work to the most recent
    N days; None rebuilds every date.
    Returns {"dates": n, "added": n, "updated": n, "unchanged": n,
             "changes": [(date, old, new), ...]}.
    """

    with connect() as conn:

        conn.execute("BEGIN IMMEDIATE")

        ensure_schema(conn)

        latest = conn.execute(
            "SELECT MAX(auction_date) FROM auction_records"
        ).fetchone()[0]

        if latest is None:
            raise ValueError("There are no auction records to rebuild "
                             "prices from.")

        query = (
            "SELECT auction_date, "
            "MAX(CASE WHEN source = ? THEN 0 ELSE 1 END) AS has_live "
            "FROM auction_records"
        )

        params = [HISTORICAL_RECORD_SOURCE]

        if days:
            cutoff = (
                date.fromisoformat(latest) - timedelta(days=int(days))
            ).isoformat()
            query += " WHERE auction_date >= ?"
            params.append(cutoff)

        query += " GROUP BY auction_date"

        rows = conn.execute(query, params).fetchall()

        # Days made only of historical records keep the historical label.
        historical = [r[0] for r in rows if r[1] == 0]
        live = [r[0] for r in rows if r[1] == 1]

        total = {"added": 0, "updated": 0, "unchanged": 0, "changes": []}

        for group, label in ((historical, HISTORICAL_SOURCE),
                             (live, LIVE_SOURCE)):

            stats = _store_daily_prices(conn, sorted(group), label,
                                        overwrite_foreign=True)

            for key in ("added", "updated", "unchanged"):
                total[key] += stats[key]

            total["changes"] += stats["changes"]

    total["dates"] = len(rows)
    total["changes"].sort(reverse=True)

    return total


# =========================================================
# FIRST-TIME INITIALISATION (used by the public app)
# =========================================================

def database_status():
    """Is the public database ready to serve the website?

    Returns (state, detail) where state is one of
      'ready'       tables exist, auction records and daily prices are
                    stored, and a HISTORY_LOADED record proves the
                    historical load finished;
      'missing'     there is no database file;
      'incomplete'  the file exists but the load never finished (empty file,
                    missing tables, no completion record, or another
                    process is still writing);
      'unreadable'  the file is not a usable SQLite database.
    Read-only: nothing is created or changed.
    """

    if not DB_PATH.exists():
        return "missing", "no database file"

    try:
        conn = sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True,
                               timeout=10)
    except sqlite3.Error as error:
        return "unreadable", str(error)

    try:
        tables = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }

        needed = {"auction_records", "prices", "fetch_log"}

        if not needed <= tables:
            return "incomplete", f"missing tables {sorted(needed - tables)}"

        records = conn.execute(
            "SELECT COUNT(*) FROM auction_records").fetchone()[0]
        prices = conn.execute("SELECT COUNT(*) FROM prices").fetchone()[0]

        if records == 0 or prices == 0:
            return "incomplete", "no auction records or daily prices yet"

        done = conn.execute(
            "SELECT COUNT(*) FROM fetch_log WHERE status = ? "
            "AND COALESCE(valid_records, 0) > 0",
            (HISTORY_STATUS,),
        ).fetchone()[0]

        if done == 0:
            return "incomplete", "no completed historical load recorded"

        return "ready", f"{records:,} records, {prices:,} daily prices"

    except sqlite3.OperationalError as error:
        # locked by a writer, or a legacy table without the log columns
        return "incomplete", str(error)

    except sqlite3.DatabaseError as error:
        return "unreadable", str(error)

    finally:
        conn.close()


def _try_lock(lock_file):
    """Try once to take an exclusive operating-system lock on the open file.
    Returns True when the lock was taken, False when another process holds
    it. Any other problem (for example a filesystem without lock support)
    is raised instead of being mistaken for "busy"."""

    if os.name == "nt":

        import msvcrt

        lock_file.seek(0)

        try:
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False

        return True

    import fcntl

    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False

    return True


def _unlock(lock_file):
    """Release the lock taken by _try_lock (closing the file would also
    release it, so a failure here is only logged)."""

    try:
        if os.name == "nt":

            import msvcrt

            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)

        else:

            import fcntl

            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    except OSError as error:
        log.warning("Could not release the initialisation lock: %s", error)


@contextmanager
def initialisation_lock(wait=INIT_LOCK_WAIT_SECONDS):
    """Cross-process lock for the first-time load: only one process loads,
    the others wait here.

    Uses an operating-system file lock (msvcrt on Windows, fcntl elsewhere).
    The system releases it automatically if the holder crashes or is
    killed, so a dead process can never leave the site stuck, and no
    "stale lock" timer is needed. Raises TimeoutError if the lock is still
    held when `wait` seconds have passed.
    (The import itself is idempotent and SQLite serialises its writes, so
    even without this lock no data could be duplicated; the lock only
    avoids repeating the work.)
    """

    INIT_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)

    deadline = time.monotonic() + wait

    with open(INIT_LOCK_PATH, "a+b") as lock_file:

        if os.name == "nt":
            # Windows locks a byte range, so the file needs at least 1 byte.
            lock_file.seek(0, os.SEEK_END)

            if lock_file.tell() == 0:
                lock_file.write(b"\0")
                lock_file.flush()

        while not _try_lock(lock_file):

            if time.monotonic() >= deadline:
                raise TimeoutError(
                    "Another session is preparing the database."
                )

            time.sleep(INIT_LOCK_RETRY_SECONDS)

        try:
            yield
        finally:
            _unlock(lock_file)


def _refuse_unreadable(state, detail):
    """Never touch a file that is not a usable SQLite database."""

    if state == "unreadable":
        raise RuntimeError(f"Database file is not usable: {detail}")


def initialise_database(csv_path=DEFAULT_HISTORY_CSV,
                        lock_wait=INIT_LOCK_WAIT_SECONDS):
    """Make sure the public database is ready, loading the historical CSV
    only when that is actually needed.

    Returns {"action": "none" | "waited" | "imported", ...}:
      none      the database was already ready;
      waited    another session finished the load while this one waited;
      imported  this call loaded the CSV.
    Existing records are never deleted: an unfinished database is completed
    by the same safe import, which skips what is already stored.
    Raises RuntimeError (unusable database), FileNotFoundError (no CSV),
    TimeoutError (lock not released in time) or the import's own error.
    """

    state, detail = database_status()

    if state == "ready":
        return {"action": "none"}

    _refuse_unreadable(state, detail)

    csv_path = Path(csv_path)

    if not csv_path.exists():
        raise FileNotFoundError(f"Historical CSV not found: {csv_path.name}")

    with initialisation_lock(lock_wait):

        # Another session may have finished while this one was waiting.
        state, detail = database_status()

        if state == "ready":
            return {"action": "waited"}

        _refuse_unreadable(state, detail)

        log.info("Initialising database (%s: %s)", state, detail)

        try:
            _, result = import_historical_csv(csv_path)
        except Exception as error:
            log_run("INIT_ERROR",
                    message=f"{type(error).__name__}: {error}")
            raise

        state, detail = database_status()

        if state != "ready":
            raise RuntimeError(
                f"The load finished but the database is not ready: {detail}"
            )

        return {"action": "imported", **result}


# =========================================================
# LOGGING OF EACH RUN
# =========================================================

def log_run(status, data=None, result=None, message=""):
    """Write one summary row to fetch_log. Never raises."""

    attrs = data.attrs if data is not None else {}
    result = result or {}

    try:
        with connect() as conn:

            ensure_schema(conn)

            conn.execute(
                """
                INSERT INTO fetch_log (
                    run_at, status, pages_read, input_rows, valid_records,
                    rejected_rows, missing_avg_rows, zero_avg_rows,
                    merged_rows, suspicious_rows, inserted, updated,
                    unchanged, kept_existing, daily_prices_added,
                    daily_prices_updated, message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now().isoformat(timespec="seconds"),
                    status,
                    attrs.get("pages_read"),
                    attrs.get("input_rows"),
                    len(data) if data is not None else None,
                    attrs.get("rejected_rows"),
                    attrs.get("missing_avg_rows"),
                    attrs.get("zero_avg_rows"),
                    attrs.get("merged_rows"),
                    attrs.get("suspicious_price_rows"),
                    result.get("auction_records_inserted"),
                    result.get("auction_records_updated"),
                    result.get("auction_records_unchanged"),
                    result.get("auction_records_kept"),
                    result.get("daily_prices_inserted"),
                    result.get("daily_prices_updated"),
                    message[:500],
                ),
            )

            # Keep the newest 500 rows, but never trim the record that
            # proves the historical load finished.
            conn.execute(
                "DELETE FROM fetch_log WHERE status <> ? AND id NOT IN "
                "(SELECT id FROM fetch_log ORDER BY id DESC LIMIT 500)",
                (HISTORY_STATUS,),
            )

    except Exception as error:                      # logging must not crash
        log.error("Could not write fetch_log: %s", error)


# =========================================================
# ONE UPDATE RUN (what the scheduled job calls)
# =========================================================

def run_update(max_pages=3):
    """Fetch, store and log. On failure the stored data is left untouched.
    Returns a dict with status 'OK', 'PARTIAL' or 'ERROR'."""

    try:
        data = fetch_live_auctions(max_pages=max_pages)

        result = import_live_auctions(data, add_daily_prices=True)

        partial = data.attrs.get("partial_error")

        status = "PARTIAL" if partial else "OK"

        message = (
            f"{result['auction_records_inserted']} new, "
            f"{result['auction_records_updated']} updated, "
            f"{result['daily_prices_inserted']} daily prices added"
            + (f"; stopped early: {partial}" if partial else "")
        )

        log_run(status, data, result, message)

        log.info("Update %s: %s", status, message)

        return {"status": status, "message": message, **result}

    except Exception as error:

        message = f"{type(error).__name__}: {error}"

        log_run("ERROR", message=message)

        log.error("Update failed, stored data unchanged: %s", message)

        return {"status": "ERROR", "message": message}


# =========================================================
# READ-ONLY PREVIEW
# =========================================================

def preview_live_auctions(max_pages=3):

    data = fetch_live_auctions(max_pages=max_pages)
    daily = calculate_daily_averages(data)
    attrs = data.attrs

    print("\nLIVE AUCTION DATA PREVIEW")
    print("=" * 45)
    print("Pages successfully read:", attrs["pages_read"])
    print("Input rows:", attrs["input_rows"])
    print("Valid auction records:", len(data))
    print("Rejected rows:", attrs["rejected_rows"])
    print("  missing average prices:", attrs["missing_avg_rows"])
    print("  zero average prices:", attrs["zero_avg_rows"])
    print("Merged session groups:", attrs["merged_groups"])
    print("Merged rows:", attrs["merged_rows"])
    print("Suspicious price records:", attrs["suspicious_price_rows"])
    print("Unique auction dates:", data["Date of Auction"].nunique())
    print(
        "Latest auction date:",
        data["Date of Auction"].max().strftime("%d-%b-%Y"),
    )

    if attrs.get("partial_error"):
        print("WARNING - stopped early:", attrs["partial_error"])

    flagged = data[data["Suspicious_Price"]]

    if flagged.empty:
        print("\nNo suspicious prices detected.")
    else:
        print("\nSUSPICIOUS PRICE REPORT (kept, but flagged)")
        print("-" * 45)
        print(
            flagged[[
                "Date of Auction", "Auctioneer", "Avg.Price (Rs./Kg)",
                "Reference_Median", "Deviation_Percent",
            ]].to_string(index=False)
        )

    print("\nDAILY MARKET PRICE (weighted by quantity sold)")
    print("-" * 45)
    print(daily.head(10).to_string(index=False))

    print("\nDatabase was NOT modified.")

    return data, daily


# =========================================================
# READ-ONLY DATABASE INSPECTION
# =========================================================

def inspect_database():
    """Describe an existing database WITHOUT changing it. Run this before
    the first update on a database that already exists."""

    if not DB_PATH.exists():
        print(f"No database at {DB_PATH}. The first run will create it.")
        return 0

    conn = sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)

    try:
        tables = [
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]

        print(f"Database: {DB_PATH}")
        print("Tables:", ", ".join(tables) or "(none)")

        problems = 0

        for table in tables:

            columns = [
                row[1] for row in conn.execute(f"PRAGMA table_info({table})")
            ]

            rows = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

            print(f"\n[{table}] {rows:,} rows")
            print("  columns:", ", ".join(columns))

            if table in EXPECTED_COLUMNS:

                core = [c for c in CORE_COLUMNS[table] if c not in columns]
                extra = [
                    c for c in EXPECTED_COLUMNS[table]
                    if c not in columns and c not in core
                ]

                if core:
                    problems += 1
                    print("  PROBLEM - required columns missing:", core,
                          "(do NOT update this database)")

                if extra:
                    print("  will be added automatically:", extra)

        if "auction_records" in tables:

            columns = {
                row[1] for row in conn.execute(
                    "PRAGMA table_info(auction_records)"
                )
            }

            if {"auction_date", "auctioneer"} <= columns:

                low, high = conn.execute(
                    "SELECT MIN(auction_date), MAX(auction_date) "
                    "FROM auction_records"
                ).fetchone()

                dups = conn.execute(
                    "SELECT COUNT(*) FROM (SELECT 1 FROM auction_records "
                    "GROUP BY auction_date, lower(trim(auctioneer)) "
                    "HAVING COUNT(*) > 1)"
                ).fetchone()[0]

                print("\nauction_records dates:", low, "to", high)
                print("duplicate date/auctioneer groups:", dups,
                      "(they will be kept, never deleted)" if dups else "")

            if "record_hash" in columns:

                nulls = conn.execute(
                    "SELECT COUNT(*) FROM auction_records "
                    "WHERE record_hash IS NULL OR record_hash = ''"
                ).fetchone()[0]

                print("rows without record_hash:", nulls,
                      "(matched by date + auctioneer instead)" if nulls
                      else "")

        print("\nNothing was changed.")

        return 1 if problems else 0

    finally:
        conn.close()


# =========================================================
# BACKUP
# =========================================================

def backup_database():
    """Safety copy of the database (SQLite online backup, safe while open).
    Returns the backup path, or None if there is no database yet."""

    if not DB_PATH.exists():
        return None

    folder = DB_PATH.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)

    target = folder / (
        f"{DB_PATH.stem}_{datetime.now():%Y%m%d_%H%M%S}.db"
    )

    source = sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)
    copy = sqlite3.connect(target)

    try:
        source.backup(copy)
    finally:
        copy.close()
        source.close()

    return target


# =========================================================
# VERIFY THE WHOLE DATABASE (read-only)
# =========================================================

def verify_database():
    """Data-quality report. Returns 0 when every hard check passes."""

    if not DB_PATH.exists():
        print(f"No database at {DB_PATH}.")
        return 1

    conn = sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)

    def one(sql):
        return conn.execute(sql).fetchone()[0]

    failed = 0

    def check(label, value, ok=True):
        nonlocal failed
        failed += 0 if ok else 1
        print(f"  [{'PASS' if ok else 'CHECK'}] {label}: {value}")

    try:
        total = one("SELECT COUNT(*) FROM auction_records")
        first, last = conn.execute(
            "SELECT MIN(auction_date), MAX(auction_date) FROM auction_records"
        ).fetchone()

        print(f"Database: {DB_PATH}")
        print("\nRECORDS")
        check("auction records", f"{total:,}", total > 0)
        check("date range", f"{first} to {last}")
        check("distinct auction dates", f"{one('SELECT COUNT(DISTINCT auction_date) FROM auction_records'):,}")
        check("distinct auctioneers", one(
            "SELECT COUNT(DISTINCT lower(trim(auctioneer))) FROM auction_records"))

        dups = one(
            "SELECT COUNT(*) FROM (SELECT 1 FROM auction_records "
            "GROUP BY auction_date, lower(trim(auctioneer)) HAVING COUNT(*)>1)")
        check("duplicate date/auctioneer groups", dups, dups == 0)

        print("\nRECORDS BY SOURCE")
        for source, count in conn.execute(
            "SELECT COALESCE(source, 'unknown (saved by an older version)'), "
            "COUNT(*) FROM auction_records GROUP BY 1 ORDER BY 2 DESC"
        ):
            print(f"  {count:>6,}  {source}")

        print("\nDATA QUALITY")
        bad_price = one(
            f"SELECT COUNT(*) FROM auction_records WHERE avg_price IS NULL "
            f"OR avg_price < {MIN_PLAUSIBLE_PRICE} "
            f"OR avg_price > {MAX_PLAUSIBLE_PRICE}")
        check("average price missing or implausible", bad_price, bad_price == 0)

        bad_range = one(
            "SELECT COUNT(*) FROM auction_records WHERE "
            "(min_price IS NOT NULL AND (min_price <= 0 OR avg_price < min_price - 1)) "
            "OR (max_price IS NOT NULL AND (max_price <= 0 OR avg_price > max_price + 1)) "
            "OR (min_price IS NOT NULL AND max_price IS NOT NULL AND min_price > max_price)")
        check("min/max price inconsistent with average", bad_range, bad_range == 0)

        bad_qty = one(
            "SELECT COUNT(*) FROM auction_records WHERE "
            "qty_sold_kg < 0 OR qty_arrived_kg < 0 OR no_of_lots < 0 "
            "OR (qty_sold_kg IS NOT NULL AND qty_arrived_kg IS NOT NULL "
            "AND qty_sold_kg > qty_arrived_kg * 1.001)")
        check("negative quantities or sold above arrived", bad_qty, bad_qty == 0)

        check("records flagged suspicious (kept)", one(
            "SELECT COUNT(*) FROM auction_records WHERE suspicious = 1"))

        no_qty = one(
            "SELECT COUNT(*) FROM auction_records WHERE qty_sold_kg IS NULL")
        check("records without quantity sold", no_qty)

        print("\nDAILY PRICES")
        price_days = one("SELECT COUNT(*) FROM prices")
        check("daily price rows", f"{price_days:,}", price_days > 0)

        missing_prices = one(
            "SELECT COUNT(DISTINCT auction_date) FROM auction_records "
            "WHERE auction_date NOT IN (SELECT price_date FROM prices)")
        check("auction dates without a daily price", missing_prices,
              missing_prices == 0)

        stale = conn.execute(
            "SELECT p.price_date, p.price_per_kg, r.weighted, p.source "
            "FROM prices p JOIN ("
            "  SELECT auction_date AS day, "
            "         SUM(avg_price * qty_sold_kg) / SUM(qty_sold_kg) "
            "         AS weighted "
            "  FROM auction_records WHERE qty_sold_kg > 0 "
            "  GROUP BY auction_date"
            ") r ON r.day = p.price_date "
            "WHERE ABS(p.price_per_kg - r.weighted) > 0.01 "
            "ORDER BY p.price_date DESC"
        ).fetchall()

        check("daily prices that differ from that day's stored records",
              len(stale), not stale)

        for day, stored, expected, source in stale[:5]:
            print(f"           {day}: stored {stored:,.2f}, records give "
                  f"{expected:,.2f} ({source})")

        if stale:
            print("           -> run: python data_job.py --rebuild-prices")

        orphan_prices = one(
            "SELECT COUNT(*) FROM prices WHERE price_date NOT IN "
            "(SELECT auction_date FROM auction_records)")
        check("daily prices without auction records", orphan_prices)

        dup_days = one(
            "SELECT COUNT(*) FROM (SELECT 1 FROM prices GROUP BY price_date "
            "HAVING COUNT(*)>1)")
        check("dates with more than one daily price", dup_days, dup_days == 0)

        print("\nSOURCES OF DAILY PRICES")
        for source, count in conn.execute(
            "SELECT source, COUNT(*) FROM prices GROUP BY source"
        ):
            print(f"  {count:>6,}  {source}")

        print("\nRECORDS PER YEAR")
        for year, count, days in conn.execute(
            "SELECT substr(auction_date,1,4), COUNT(*), "
            "COUNT(DISTINCT auction_date) FROM auction_records "
            "GROUP BY 1 ORDER BY 1"
        ):
            print(f"  {year}: {count:>5,} records on {days:>3} auction days")

        dates = [
            row[0] for row in conn.execute(
                "SELECT DISTINCT auction_date FROM auction_records "
                "ORDER BY auction_date")
        ]

        gaps = [
            (a, b, (date.fromisoformat(b) - date.fromisoformat(a)).days)
            for a, b in zip(dates, dates[1:])
            if (date.fromisoformat(b) - date.fromisoformat(a)).days > 30
        ]

        print("\nGAPS LONGER THAN 30 DAYS BETWEEN AUCTIONS")
        if gaps:
            for a, b, days in gaps:
                print(f"  {a} -> {b}: {days} days")
        else:
            print("  none")

        print("\nLATEST COLLECTION RUNS")
        try:
            for row in conn.execute(
                "SELECT run_at, status, message FROM fetch_log "
                "ORDER BY id DESC LIMIT 3"
            ):
                print(f"  {row[0]}  {row[1]:<14} {row[2]}")
        except sqlite3.DatabaseError:
            print("  (no log yet)")

        print("\n" + (
            "All hard checks passed." if not failed
            else f"{failed} check(s) need attention."
        ))

        return 1 if failed else 0

    finally:
        conn.close()


# =========================================================
# DATA FINGERPRINT (did the auction data really change?)
# =========================================================

def data_fingerprint():
    """Short hash of the auction records and daily prices only.

    Every collection run writes a log row, so the database FILE changes on
    every run even when no new auction was published. This hash ignores the
    log tables, so a scheduled job can commit only when the data changed.
    Read-only. Returns "empty" when there is no database.
    """

    if not DB_PATH.exists():
        return "empty"

    conn = sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)

    digest = hashlib.sha256()

    try:
        for sql in (
            "SELECT auction_date, lower(trim(auctioneer)), no_of_lots, "
            "qty_arrived_kg, qty_sold_kg, max_price, min_price, avg_price "
            "FROM auction_records ORDER BY auction_date, "
            "lower(trim(auctioneer))",
            "SELECT price_date, price_per_kg FROM prices ORDER BY price_date",
        ):
            for row in conn.execute(sql):
                digest.update(repr(row).encode("utf-8"))

            digest.update(b"|")

    finally:
        conn.close()

    return digest.hexdigest()[:16]


# =========================================================
# FRESHNESS CHECK: website vs auction records vs daily prices
# =========================================================

def freshness_report(check_website=True):
    """Say whether the dashboard can show today's auction values.

    Compares three things: the newest auction on the Spices Board page,
    the newest stored auction record, and the newest stored daily price,
    and lists the last 10 stored auction dates with their price status.
    Read-only. Returns 0 when everything is in step, otherwise 1.
    A website that cannot be checked counts as a problem, because the
    comparison with the official source cannot be completed.
    """

    website_latest = None
    website_error = None

    if check_website:
        try:
            raw = extract_results_table(download_page(1))
            website_latest = parse_dates(raw["dateofauction"]).max()
            website_latest = (
                website_latest.strftime("%Y-%m-%d")
                if pd.notna(website_latest) else None
            )
        except Exception as error:
            website_error = f"{type(error).__name__}: {error}"

    if not DB_PATH.exists():
        print(f"No database at {DB_PATH}.")
        return 1

    conn = sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    try:
        records_latest = conn.execute(
            "SELECT MAX(auction_date) FROM auction_records").fetchone()[0]
        prices_latest = conn.execute(
            "SELECT MAX(price_date) FROM prices").fetchone()[0]

        dates = [
            row[0] for row in conn.execute(
                "SELECT DISTINCT auction_date FROM auction_records "
                "ORDER BY auction_date DESC LIMIT 10"
            )
        ]

        expected = calculate_daily_averages(
            _records_from_db(conn, dates)
        ).set_index("price_date")["price_per_kg"]

        stored = {
            row["price_date"]: (row["price_per_kg"], row["source"])
            for row in conn.execute(
                f"SELECT price_date, price_per_kg, source FROM prices "
                f"WHERE price_date IN ({','.join('?' for _ in dates) or 'NULL'})",
                dates,
            )
        }

        counts = {
            row[0]: row[1] for row in conn.execute(
                "SELECT auction_date, COUNT(*) FROM auction_records "
                "GROUP BY auction_date"
            )
        }

        problems = []
        price_problems = []

        print("\nFRESHNESS CHECK")
        print("=" * 60)
        print("Newest auction on the Spices Board page :",
              website_latest or f"not checked ({website_error or 'offline'})")
        print("Newest stored auction record            :", records_latest)
        print("Newest stored daily price               :", prices_latest)

        print("\n  date        sessions  stored price   records say   status")

        for day in dates:

            want = float(expected.get(day, float("nan")))
            have = stored.get(day)

            if have is None:
                status = "MISSING DAILY PRICE"
                price_problems.append(f"{day}: no daily price stored")
                shown = "-"
            elif abs(have[0] - want) > 0.01:
                status = f"STALE ({have[1][:24]})"
                price_problems.append(
                    f"{day}: stored {have[0]:,.2f}, records give {want:,.2f}"
                )
                shown = f"{have[0]:,.2f}"
            else:
                status = "ok"
                shown = f"{have[0]:,.2f}"

            print(f"  {day}  {counts.get(day, 0):>8}  {shown:>12}  "
                  f"{want:>12,.2f}   {status}")

        print()

        behind_website = bool(
            website_latest and records_latest
            and website_latest > records_latest
        )

        problems += price_problems

        if behind_website:
            problems.append(
                f"database stops at {records_latest} but the website has "
                f"{website_latest}"
            )
            print(f"CAUSE 1 - NOT UPDATED: the website has auctions up to "
                  f"{website_latest}, your database stops at "
                  f"{records_latest}.\n         Run: python run_collection.py "
                  f"(and schedule it daily).")

        if prices_latest != records_latest or price_problems:
            print("CAUSE 2 - PRICES BEHIND RECORDS: auction records and daily "
                  "prices disagree, so the date and the\n         price on a "
                  "dashboard can come from different days.\n         Run: "
                  "python data_job.py --rebuild-prices")

        if website_error:
            problems.append(
                f"Official Spices Board website could not be checked: "
                f"{website_error}"
            )
            print("ERROR: Official website verification failed.")
            print(website_error)

        if not problems:
            print("In step: the newest auction on the website is stored and "
                  "its daily price matches its records.")

        return 1 if problems else 0

    finally:
        conn.close()


# =========================================================
# MAIN
# =========================================================

def main(argv=None):

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--inspect", action="store_true",
                        help="describe the existing database (read-only)")
    parser.add_argument("--update", action="store_true",
                        help="fetch the latest auctions and store them")
    parser.add_argument("--history", metavar="CSV", nargs="?",
                        const=str(DEFAULT_HISTORY_CSV),
                        help="one-time load of the historical CSV "
                             "(default: data/historical_auctions.csv)")
    parser.add_argument("--verify", action="store_true",
                        help="data-quality report on the whole database")
    parser.add_argument("--backup", action="store_true",
                        help="make a safety copy of the database")
    parser.add_argument("--pages", type=int, default=3,
                        help="website pages to read (10 rows each)")
    parser.add_argument("--freshness", action="store_true",
                        help="check website vs stored records vs daily "
                             "prices (read-only)")
    parser.add_argument("--fingerprint", action="store_true",
                        help="print a short hash of the auction data "
                             "(ignores log rows)")
    parser.add_argument("--offline", action="store_true",
                        help="with --freshness: do not contact the website")
    parser.add_argument("--rebuild-prices", action="store_true",
                        help="recompute daily prices from the stored auction "
                             "records (safety backup first)")
    parser.add_argument("--days", type=int, default=None,
                        help="with --rebuild-prices: only the most recent "
                             "N days")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    try:

        if args.inspect:
            return inspect_database()

        if args.verify:
            return verify_database()

        if args.fingerprint:
            print(data_fingerprint())
            return 0

        if args.freshness:
            return freshness_report(check_website=not args.offline)

        if args.rebuild_prices:

            saved = backup_database()

            if saved:
                print("Safety backup:", saved)

            outcome = rebuild_daily_prices(days=args.days)

            print(f"Checked {outcome['dates']} auction dates: "
                  f"{outcome['added']} price(s) added, "
                  f"{outcome['updated']} corrected, "
                  f"{outcome['unchanged']} already correct.")

            for day, before, after in outcome["changes"][:15]:
                was = "none" if before is None else f"{before:,.2f}"
                print(f"  {day}: {was} -> {after:,.2f}")

            if len(outcome["changes"]) > 15:
                print(f"  ... and {len(outcome['changes']) - 15} more")

            return 0

        if args.backup:
            target = backup_database()
            print("Backup written to", target if target else
                  "nowhere: there is no database yet")
            return 0

        if args.history:

            saved = backup_database()      # safety copy before a big import

            if saved:
                print("Safety backup:", saved)

            data, result = import_historical_csv(args.history)
            print("Historical load finished:", result)
            print("Cleaning:", {
                key: data.attrs[key] for key in (
                    "input_rows", "rejected_rows", "merged_rows",
                    "suspicious_price_rows",
                )
            })
            return 0

        if args.update:
            outcome = run_update(max_pages=args.pages)
            print(outcome["status"], "-", outcome["message"])
            return 0 if outcome["status"] in ("OK", "PARTIAL") else 1

        preview_live_auctions(max_pages=args.pages)
        return 0

    except Exception as error:
        print(f"Failed: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
