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
    review_listing=commands.add_parser("review-list")
    review_listing.add_argument("--status",choices=("open","reviewed","dismissed"),default="open")
    review_resolve=commands.add_parser("review-resolve")
    review_resolve.add_argument("id",type=int)
    review_resolve.add_argument("decision",choices=("hide","dismiss"))
    review_resolve.add_argument("--reason",required=True)
    args=parser.parse_args()
    path=Path(args.db).resolve()
    if not path.is_file():
        parser.error("Database does not exist. Start the pilot first.")
    with connect(path) as db:
        if args.command=="list":
            rows=db.execute("SELECT id,reporter,target,reason,description,created_at,status FROM reports WHERE status=? ORDER BY id LIMIT 100",(args.status,)).fetchall()
            print(json.dumps([dict(r) for r in rows],ensure_ascii=False,indent=2))
        elif args.command=="review-list":
            rows=db.execute("""SELECT rr.id,rr.review_id,rr.reporter,rr.reason,rr.detail,rr.created_at,rr.status,
                r.body review_text,r.rating,r.status review_status FROM review_reports rr
                JOIN shoot_reviews r ON r.id=rr.review_id WHERE rr.status=? ORDER BY rr.id LIMIT 100""",(args.status,)).fetchall()
            print(json.dumps([dict(r) for r in rows],ensure_ascii=False,indent=2))
        elif args.command=="review-resolve":
            reason=args.reason.strip()
            if not 1<=len(reason)<=1000:
                parser.error("Reason must contain 1-1000 characters.")
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT review_id FROM review_reports WHERE id=? AND status='open'",(args.id,)).fetchone()
            if not row:
                parser.error("Review report not found or already resolved.")
            if args.decision=="hide":
                db.execute("UPDATE shoot_reviews SET status='hidden' WHERE id=? AND status='visible'",(row["review_id"],))
            status="reviewed" if args.decision=="hide" else "dismissed"
            db.execute("UPDATE review_reports SET status=?,resolution=?,reviewed_at=? WHERE id=?",(status,reason,int(time.time()),args.id))
            db.commit()
            print("Review report resolved. Hidden reviews no longer contribute to public summaries.")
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
