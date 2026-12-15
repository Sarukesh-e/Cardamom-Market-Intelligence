import sqlite3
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


# --------------------------------------------------
# LATEST MARKET PRICE
# --------------------------------------------------

def get_latest_price():

    with get_connection() as conn:

        row = conn.execute("""
            SELECT price_date, price_per_kg, source
            FROM prices
            ORDER BY price_date DESC
            LIMIT 1
        """).fetchone()

        return dict(row) if row else None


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
        params.append(start_date)

    if end_date:
        query += " AND price_date <= ?"
        params.append(end_date)

    query += " ORDER BY price_date ASC"

    with get_connection() as conn:

        rows = conn.execute(query, params).fetchall()

        return [dict(row) for row in rows]


# --------------------------------------------------
# RECENT AUCTION RECORDS
# --------------------------------------------------

def get_recent_auctions(limit=30):

    limit = max(1, min(int(limit), 1000))

    with get_connection() as conn:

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
# AUCTIONEER STATISTICS
# --------------------------------------------------

def get_auctioneer_stats():

    with get_connection() as conn:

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

    with get_connection() as conn:

        row = conn.execute("""
            SELECT
                MIN(price_date) AS first_date,
                MAX(price_date) AS latest_date,
                COUNT(*) AS total_price_days
            FROM prices
        """).fetchone()

        return dict(row) if row else None


# --------------------------------------------------
# DATABASE FRESHNESS
# --------------------------------------------------

def get_data_freshness():

    with get_connection() as conn:

        latest_price = conn.execute("""
            SELECT MAX(price_date)
            FROM prices
        """).fetchone()[0]

        latest_auction = conn.execute("""
            SELECT MAX(auction_date)
            FROM auction_records
        """).fetchone()[0]

        latest_collection = conn.execute("""
            SELECT MAX(completed_at)
            FROM collection_logs
            WHERE status = 'SUCCESS'
        """).fetchone()[0]

        return {
            "latest_price_date": latest_price,
            "latest_auction_date": latest_auction,
            "last_successful_collection": latest_collection
        }


# --------------------------------------------------
# DATABASE SUMMARY
# --------------------------------------------------

def get_database_summary():

    with get_connection() as conn:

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
