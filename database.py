import sqlite3
from contextlib import contextmanager
from pathlib import Path


# --------------------------------------------------
# DATABASE CONFIGURATION
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent

DB_PATH = BASE_DIR / "database" / "cardamom_public.db"


# --------------------------------------------------
# READ-ONLY CONNECTION
# --------------------------------------------------

def get_connection():
    """Open the public database read-only (the caller must close it)."""

    if not DB_PATH.exists():
        raise FileNotFoundError(
            f"Public database not found: {DB_PATH}"
        )

    connection = sqlite3.connect(
        f"{DB_PATH.as_uri()}?mode=ro",
        uri=True,
        timeout=10
    )

    connection.row_factory = sqlite3.Row

    return connection


@contextmanager
def _connection():
    """Read-only connection that is always closed afterwards.

    (A plain `with sqlite3.connect(...)` only commits or rolls back; it
    never closes, so connections pile up across Streamlit reruns.)
    """

    conn = get_connection()

    try:
        yield conn
    finally:
        conn.close()


def _table_exists(conn, name):

    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (name,)
    ).fetchone()

    return row is not None


def _column_exists(conn, table, column):

    return any(
        row["name"] == column
        for row in conn.execute(f"PRAGMA table_info({table})")
    )


# --------------------------------------------------
# LATEST MARKET PRICE
# --------------------------------------------------

def get_latest_price():
    """Latest daily price, with the date and value from the SAME auction day.

    Normally this is the newest row of the prices table. If the auction
    records hold a newer day than the prices table (for example because a
    refresh stored records but no daily price), the price for that newest
    day is calculated from its records, so the date shown is never ahead of
    the value shown. Such a result has computed=True and source
    "Calculated from auction records".
    """

    with _connection() as conn:

        row = conn.execute("""
            SELECT price_date, price_per_kg, source
            FROM prices
            ORDER BY price_date DESC
            LIMIT 1
        """).fetchone()

        latest = dict(row) if row else None

        newest = conn.execute("""
            SELECT MAX(auction_date)
            FROM auction_records
        """).fetchone()[0]

        if newest and (latest is None or newest > latest["price_date"]):

            calc = conn.execute("""
                SELECT SUM(avg_price * qty_sold_kg) / SUM(qty_sold_kg)
                FROM auction_records
                WHERE auction_date = ? AND qty_sold_kg > 0
            """, (newest,)).fetchone()[0]

            if calc is not None:
                return {
                    "price_date": newest,
                    "price_per_kg": float(calc),
                    "source": "Calculated from auction records",
                    "computed": True,
                }

        if latest is not None:
            latest["computed"] = False

        return latest


# --------------------------------------------------
# HISTORICAL PRICE DATA
# --------------------------------------------------

def get_price_history(start_date=None, end_date=None):

    query = """
        SELECT price_date, price_per_kg, source
        FROM prices
        WHERE 1=1
    """

    params = []

    if start_date:
        query += " AND price_date >= ?"
        params.append(str(start_date))

    if end_date:
        query += " AND price_date <= ?"
        params.append(str(end_date))

    query += " ORDER BY price_date ASC"

    with _connection() as conn:

        rows = conn.execute(query, params).fetchall()

        return [dict(row) for row in rows]


# --------------------------------------------------
# RECENT AUCTION RECORDS
# --------------------------------------------------

def get_recent_auctions(limit=30):

    limit = max(1, min(int(limit), 1000))

    with _connection() as conn:

        rows = conn.execute("""
            SELECT
                auction_date,
                auctioneer,
                qty_arrived_kg,
                qty_sold_kg,
                max_price,
                min_price,
                avg_price
            FROM auction_records
            ORDER BY auction_date DESC, auctioneer ASC
            LIMIT ?
        """, (limit,)).fetchall()

        return [dict(row) for row in rows]


# --------------------------------------------------
# ALL AUCTION RECORDS (for the analysis pages)
# --------------------------------------------------

def get_all_auctions(start_date=None, end_date=None):
    """Every auction record in a date range, oldest first.

    Includes the `suspicious` flag when the table has it.
    """

    with _connection() as conn:

        flag = (
            "COALESCE(suspicious, 0)"
            if _column_exists(conn, "auction_records", "suspicious")
            else "0"
        )

        query = f"""
            SELECT
                auction_date,
                auctioneer,
                no_of_lots,
                qty_arrived_kg,
                qty_sold_kg,
                max_price,
                min_price,
                avg_price,
                {flag} AS suspicious
            FROM auction_records
            WHERE 1=1
        """

        params = []

        if start_date:
            query += " AND auction_date >= ?"
            params.append(str(start_date))

        if end_date:
            query += " AND auction_date <= ?"
            params.append(str(end_date))

        query += " ORDER BY auction_date ASC, auctioneer ASC"

        return [dict(row) for row in conn.execute(query, params).fetchall()]


# --------------------------------------------------
# AUCTIONEER STATISTICS
# --------------------------------------------------

def get_auctioneer_stats():

    with _connection() as conn:

        rows = conn.execute("""
            SELECT
                auctioneer,
                COUNT(*) AS auction_sessions,
                AVG(avg_price) AS average_price,
                MAX(avg_price) AS highest_price,
                MIN(avg_price) AS lowest_price,
                SUM(qty_arrived_kg) AS total_arrived_kg,
                SUM(qty_sold_kg) AS total_sold_kg
            FROM auction_records
            GROUP BY auctioneer
            ORDER BY average_price DESC
        """).fetchall()

        return [dict(row) for row in rows]


# --------------------------------------------------
# AVAILABLE DATA DATE RANGE
# --------------------------------------------------

def get_date_range():

    with _connection() as conn:

        row = conn.execute("""
            SELECT
                MIN(price_date) AS first_date,
                MAX(price_date) AS latest_date,
                COUNT(*) AS total_price_days
            FROM prices
        """).fetchone()

        result = dict(row) if row else None

        # Keep this in step with get_latest_price(): a newer auction day in
        # the records counts, even if its daily price row is missing.
        newest = conn.execute(
            "SELECT MAX(auction_date) FROM auction_records"
        ).fetchone()[0]

        if result and newest and (
            result["latest_date"] is None or newest > result["latest_date"]
        ):
            result["latest_date"] = newest

        return result


# --------------------------------------------------
# DATABASE FRESHNESS
# --------------------------------------------------

def get_data_freshness():

    with _connection() as conn:

        latest_price = conn.execute("""
            SELECT MAX(price_date)
            FROM prices
        """).fetchone()[0]

        latest_auction = conn.execute("""
            SELECT MAX(auction_date)
            FROM auction_records
        """).fetchone()[0]

        latest_collection = None

        # collection_logs is the main log; fetch_log is the fallback.
        # Either table may be missing in an older database.
        if _table_exists(conn, "collection_logs"):

            latest_collection = conn.execute("""
                SELECT MAX(completed_at)
                FROM collection_logs
                WHERE status = 'SUCCESS'
            """).fetchone()[0]

        if not latest_collection and _table_exists(conn, "fetch_log"):

            columns = [
                row["name"]
                for row in conn.execute("PRAGMA table_info(fetch_log)")
            ]

            time_column = next(
                (c for c in ("run_at", "fetched_at", "completed_at",
                             "created_at", "timestamp")
                 if c in columns),
                None
            )

            status_filter = (
                "WHERE status IN ('SUCCESS', 'PARTIAL', 'OK')"
                if "status" in columns else ""
            )

            if time_column:
                latest_collection = conn.execute(
                    f"SELECT MAX({time_column}) FROM fetch_log "
                    f"{status_filter}"
                ).fetchone()[0]

        return {
            "latest_price_date": (
                max(latest_price, latest_auction)
                if latest_price and latest_auction
                else latest_price or latest_auction
            ),
            "latest_stored_price_date": latest_price,
            "latest_auction_date": latest_auction,
            "last_successful_collection": latest_collection,
            "prices_behind_records": bool(
                latest_auction and (
                    latest_price is None or latest_auction > latest_price
                )
            ),
        }


# --------------------------------------------------
# DATABASE SUMMARY
# --------------------------------------------------

def get_database_summary():

    with _connection() as conn:

        auction_count = conn.execute("""
            SELECT COUNT(*) FROM auction_records
        """).fetchone()[0]

        price_count = conn.execute("""
            SELECT COUNT(*) FROM prices
        """).fetchone()[0]

        auctioneer_count = conn.execute("""
            SELECT COUNT(DISTINCT auctioneer)
            FROM auction_records
        """).fetchone()[0]

        return {
            "auction_records": auction_count,
            "daily_prices": price_count,
            "auctioneers": auctioneer_count
        }
