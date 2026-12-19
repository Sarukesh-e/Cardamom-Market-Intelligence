from pathlib import Path
import ast
import sqlite3
import hashlib
import joblib
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent

print("\n" + "=" * 55)
print(" CARDAMOM MARKET INTELLIGENCE")
print(" PRE-DEPLOYMENT DIAGNOSTICS")
print("=" * 55)

results = []

def check(name, passed, details=""):
    status = "PASS" if passed else "FAIL"
    results.append((name, passed))
    print(f"[{status}] {name} {details}")


# 1. PROJECT STRUCTURE
print("\n1. PROJECT STRUCTURE")

required = [
    "app.py",
    "database.py",
    "data_job.py",
    "styles.py",
    "requirements.txt",
    "data/historical_auctions.csv",
    "Models",
    "pages",
    "assets/cardamom.jpg",
]

for item in required:
    check(f"File: {item}", (ROOT / item).exists())


# 2. HISTORICAL DATA
print("\n2. HISTORICAL DATA")

csv_path = ROOT / "data/historical_auctions.csv"

try:
    df = pd.read_csv(csv_path)

    check("CSV readable", True)
    check("CSV not empty", not df.empty, f"({len(df)} rows)")
    check("CSV columns available", len(df.columns) >= 8)

    print(f"   Columns: {len(df.columns)}")
    print(f"   Rows: {len(df)}")

except Exception as error:
    check("CSV inspection", False, str(error))


# 3. MACHINE LEARNING MODELS
print("\n3. ML MODELS")

model_files = [
    "cardamom_alert_config.pkl",
    "cardamom_direction_7d.pkl",
    "cardamom_direction_14d.pkl",
    "cardamom_direction_30d.pkl",
    "cardamom_feature_config.pkl",
    "cardamom_uncertainty_config.pkl",
]

for filename in model_files:
    path = ROOT / "Models" / filename

    try:
        model = joblib.load(path)
        check(f"Model: {filename}", True)
        del model
    except Exception as error:
        check(f"Model: {filename}", False, str(error))


# 4. PYTHON SYNTAX
print("\n4. PYTHON SYNTAX")

python_files = [
    ROOT / "app.py",
    ROOT / "database.py",
    ROOT / "data_job.py",
    ROOT / "styles.py",
    *sorted((ROOT / "pages").glob("*.py")),
]

for path in python_files:
    try:
        ast.parse(path.read_text(encoding="utf-8-sig"))
        check(f"Syntax: {path.name}", True)
    except Exception as error:
        check(f"Syntax: {path.name}", False, str(error))


# 5. DATABASE INSPECTION (READ ONLY)
print("\n5. DATABASE")

db_path = ROOT / "database" / "cardamom_public.db"

if db_path.exists():
    try:
        connection = sqlite3.connect(
            db_path.as_uri() + "?mode=ro",
            uri=True
        )

        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }

        check("Database readable", True)
        check("auction_records table", "auction_records" in tables)
        check("prices table", "prices" in tables)

        if "auction_records" in tables:
            count = connection.execute(
                "SELECT COUNT(*) FROM auction_records"
            ).fetchone()[0]

            duplicate_hashes = connection.execute("""
                SELECT COUNT(*) FROM (
                    SELECT record_hash
                    FROM auction_records
                    GROUP BY record_hash
                    HAVING COUNT(*) > 1
                )
            """).fetchone()[0]

            print(f"   Auction records: {count}")
            print(f"   Duplicate hash groups: {duplicate_hashes}")

            check("Database duplicate hashes", duplicate_hashes == 0)

        connection.close()

    except Exception as error:
        check("Database inspection", False, str(error))
else:
    print("   Database not found. Cloud initialization will be checked separately.")


# 6. FINAL SUMMARY
print("\n" + "=" * 55)
passed = sum(status for _, status in results)
failed = len(results) - passed

print(f"PASSED: {passed}")
print(f"FAILED: {failed}")
print(f"TOTAL:  {len(results)}")

print("\nRESULT:",
      "INSPECTION PASSED" if failed == 0 else "ISSUES FOUND")

print("=" * 55)
