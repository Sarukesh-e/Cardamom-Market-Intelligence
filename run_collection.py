import sqlite3
import sys
from contextlib import closing
from datetime import datetime

import data_job


def run_collection(max_pages=3):
    """Fetch the latest auctions, store them, and log the run.

    Returns "SUCCESS", "PARTIAL" (some pages could not be read) or "FAILED".
    """

    started_at = datetime.now().astimezone().isoformat(
        timespec="seconds"
    )

    pages_read = 0
    records_fetched = 0
    records_inserted = 0
    records_updated = 0
    daily_prices_added = 0
    rejected_rows = 0
    duplicate_rows = 0
    merged_rows = 0
    suspicious_rows = 0

    data = None
    result = None

    try:
        data = data_job.fetch_live_auctions(
            max_pages=max_pages
        )

        pages_read = data.attrs.get("pages_read", 0)
        records_fetched = len(data)
        rejected_rows = data.attrs.get("rejected_rows", 0)
        duplicate_rows = data.attrs.get("duplicate_rows", 0)
        merged_rows = data.attrs.get("merged_rows", 0)
        suspicious_rows = data.attrs.get("suspicious_price_rows", 0)

        # Daily prices are stored here, so the public pages see them.
        result = data_job.import_live_auctions(
            data,
            add_daily_prices=True
        )

        records_inserted = result["auction_records_inserted"]
        records_updated = result["auction_records_updated"]
        daily_prices_added = result["daily_prices_inserted"]

        partial_error = data.attrs.get("partial_error")

        if partial_error:
            status = "PARTIAL"
            error_message = f"Stopped early: {partial_error}"
        else:
            status = "SUCCESS"
            error_message = None

    except Exception as error:

        status = "FAILED"
        error_message = str(error)

    completed_at = datetime.now().astimezone().isoformat(
        timespec="seconds"
    )

    try:
        # Makes sure the log tables exist, even on a brand-new database.
        data_job.ensure_auction_table()

        with closing(sqlite3.connect(data_job.DB_PATH)) as conn, conn:

            conn.execute("""
                INSERT INTO collection_logs (
                    started_at,
                    completed_at,
                    status,
                    pages_read,
                    records_fetched,
                    records_inserted,
                    rejected_rows,
                    duplicate_rows,
                    error_message
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                started_at,
                completed_at,
                status,
                pages_read,
                records_fetched,
                records_inserted,
                rejected_rows,
                duplicate_rows,
                error_message
            ))

        # Full statistics (missing/zero averages, merged, suspicious,
        # updated, unchanged) go to fetch_log as well.
        data_job.log_run(
            status,
            data,
            result,
            error_message or "Collection finished"
        )

    except Exception as log_error:
        print("Could not write the collection log:", log_error)

    print("CARDO-X COLLECTION REPORT")
    print("=" * 40)
    print("Status:", status)
    print("Records fetched:", records_fetched)
    print("Records inserted:", records_inserted)
    print("Records updated:", records_updated)
    print("Daily prices added:", daily_prices_added)
    print("Rejected rows:", rejected_rows)
    print("Duplicate rows:", duplicate_rows)
    print("Merged rows:", merged_rows)
    print("Suspicious prices (kept):", suspicious_rows)
    print("Completed:", completed_at)

    if error_message:
        print("Error:", error_message)

    return status


if __name__ == "__main__":
    # A non-zero exit code makes a scheduled job show as failed.
    sys.exit(0 if run_collection() != "FAILED" else 1)
