"""Local-only queue for authorized pilot operators; no public admin endpoint."""
import argparse
import json
import os
import time
from pathlib import Path
from server.app import connect, ROOT

def main():
    parser=argparse.ArgumentParser(description="Review synthetic Wkadre pilot reports from local SQLite")
    parser.add_argument("--db",default=os.environ.get("WKADRE_DB",str(ROOT / ".pilot-data" / "wkadre.sqlite3")))
    commands=parser.add_subparsers(dest="command",required=True)
    listing=commands.add_parser("list")
    listing.add_argument("--status",choices=("open","reviewed","dismissed"),default="open")
    resolve=commands.add_parser("resolve")
    resolve.add_argument("id",type=int)
    resolve.add_argument("status",choices=("reviewed","dismissed"))
    resolve.add_argument("--reason",required=True)
    args=parser.parse_args()
    path=Path(args.db).resolve()
    if not path.is_file():
        parser.error("Database does not exist. Start the pilot first.")
    with connect(path) as db:
        if args.command=="list":
            rows=db.execute("SELECT id,reporter,target,reason,description,created_at,status FROM reports WHERE status=? ORDER BY id LIMIT 100",(args.status,)).fetchall()
            print(json.dumps([dict(r) for r in rows],ensure_ascii=False,indent=2))
        else:
            reason=args.reason.strip()
            if not 1<=len(reason)<=1000:
                parser.error("Reason must contain 1–1000 characters.")
            cursor=db.execute("UPDATE reports SET status=?,resolution=?,reviewed_at=? WHERE id=? AND status='open'",(args.status,reason,int(time.time()),args.id))
            if cursor.rowcount!=1:
                parser.error("Report not found or already resolved.")
            db.commit()
            print("Report status updated. Accounts and content were not changed.")

if __name__=="__main__":
    main()
