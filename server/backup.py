"""Local operator tool. Never overwrite an existing database or launch a server."""
from __future__ import annotations

import argparse
from contextlib import closing
import os
import sqlite3
from pathlib import Path

REQUIRED_TABLES={"users","sessions","login_attempts","shoots","history","messages","favorites",
                 "professional_details","services","portfolio_projects","portfolio_images",
                 "castings","casting_roles","casting_applications","casting_assessments","dialogs","dialog_messages",
                 "blocked_users","notifications","reports","teams","team_members","team_tasks",
                 "team_references","team_messages","appearance","recovery_codes","availability_slots","completion_attestations","shoot_reviews","review_reports","locations","location_favorites","shoot_location_options","inspiration_posts","language_preferences","social_links"}

def validate(db):
    if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
        raise ValueError("SQLite integrity check failed.")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("SQLite foreign key check failed.")
    names={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not REQUIRED_TABLES<=names:
        raise ValueError("Not a current Wkadre database. Start the updated local pilot once to migrate older files.")

def copy_database(source,destination):
    """SQLite's online backup API includes committed WAL data, not uncommitted changes."""
    source=Path(source).resolve(strict=True)
    target=Path(destination).absolute()
    if not source.is_file():
        raise ValueError("Source must be a database file.")
    # No replacement, including symlinks. Parent directory must already exist.
    sidecars=[Path(str(target)+suffix) for suffix in ("-wal","-shm","-journal")]
    if any(p.exists() or p.is_symlink() for p in sidecars):
        raise ValueError("Destination has existing SQLite sidecar files.")
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    os.close(fd)
    try:
        # Keep SQLite temp files and journals in the private destination directory.
        with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True,timeout=10)) as src:
            with closing(sqlite3.connect(target,timeout=10)) as dst:
                src.backup(dst,pages=128,sleep=0.1)
                validate(dst)
                dst.execute("PRAGMA secure_delete=ON")
                dst.execute("DELETE FROM sessions")
                dst.execute("DELETE FROM login_attempts")
                dst.execute("DELETE FROM recovery_codes")
                dst.commit()
                dst.execute("VACUUM")
                dst.execute("PRAGMA journal_mode=DELETE")
                validate(dst)
    except BaseException:
        target.unlink(missing_ok=True)
        for sidecar in sidecars:
            sidecar.unlink(missing_ok=True)
        raise
    return target

def main():
    parser=argparse.ArgumentParser(description="Wkadre local database snapshots; no overwrite")
    parser.add_argument("action",choices=("backup","restore"))
    parser.add_argument("source",type=Path)
    parser.add_argument("destination",type=Path)
    args=parser.parse_args()
    try:
        # Backups and restores are deliberately equivalent validated copies.
        copy_database(args.source,args.destination)
    except (OSError,ValueError,sqlite3.Error) as err:
        parser.exit(1,f"Failed: {err}\n")
    print("Verified copy created. Sessions and recovery codes were removed; original database unchanged.")

if __name__=="__main__":
    main()
