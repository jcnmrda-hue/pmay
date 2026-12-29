from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE_DB = ROOT / "data" / "pmay_integrated.db"
SOURCE_KEY = ROOT / "data" / "security" / "pmay_pii.key"
SOURCE_TALUKA_REGISTER = ROOT / "data" / "taluka_village_beneficiary_register.db"
SOURCE_MEDIA = ROOT / "media" / "geo_photos"


def main() -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = ROOT / "backups" / f"pmay_full_backup_{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=False)

    if SOURCE_DB.exists():
        destination_db = backup_dir / "pmay_integrated.db"
        # sqlite3.Connection.__exit__ commits/rolls back but does not close the
        # handle. Explicit closing is required so Windows can safely replace,
        # zip or restore the backup immediately after this block.
        with closing(sqlite3.connect(SOURCE_DB, timeout=30)) as source:
            with closing(sqlite3.connect(destination_db, timeout=30)) as destination:
                source.backup(destination)
    if SOURCE_KEY.exists():
        (backup_dir / "pmay_pii.key").write_bytes(SOURCE_KEY.read_bytes())
    if SOURCE_TALUKA_REGISTER.exists():
        destination_register = backup_dir / "taluka_village_beneficiary_register.db"
        # This sidecar stores only Application Number + source Taluka/Village/GP,
        # not names, mobile numbers or addresses. Use SQLite backup for a consistent
        # snapshot even if the dashboard is running during backup.
        with closing(sqlite3.connect(SOURCE_TALUKA_REGISTER, timeout=30)) as source:
            with closing(sqlite3.connect(destination_register, timeout=30)) as destination:
                source.backup(destination)
    if SOURCE_MEDIA.exists():
        shutil.copytree(SOURCE_MEDIA, backup_dir / "geo_photos")

    archive = shutil.make_archive(str(backup_dir), "zip", root_dir=backup_dir)
    print(f"Backup created: {archive}")
    print("Keep the database and pmay_pii.key together. The Taluka/Village source register is also included when present. Restrict access to this archive.")
    return Path(archive)


if __name__ == "__main__":
    main()
