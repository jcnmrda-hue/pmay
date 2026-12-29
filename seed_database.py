from pathlib import Path
import sys

from pmay_engine import init_db, import_file

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "pmay_integrated.db"
SOURCE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/mnt/data")

init_db(DB)
files = sorted(SOURCE.glob("*.xls")) + sorted(SOURCE.glob("*.xlsx"))
results = []
for path in files:
    results.extend(import_file(DB, path.name, path.read_bytes()))

print(f"Database: {DB}")
for r in results:
    print(f"{r['file_name']}: {r['source_type']} total={r['total']} new={r['inserted']} updated={r['updated']} unchanged={r['unchanged']} errors={r['errors']} status={r['status']}")
print(f"Imported file reports: {len(results)}")
