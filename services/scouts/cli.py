import argparse
import json
import os
import sys
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from services.common.database import get_session_factory
from services.scouts.connectors import (
    GitHubScout,
    HackerNewsScout,
    HttpM5Transport,
    LocalM5Transport,
    ProductHuntScout,
    RawScoutRecord,
    RedditScout,
    YCDirectoryScout,
)


def post_ingestion_report(db: Session, *, run_id: str) -> dict[str, Any]:
    """After each ingestion (Guide §7): refresh niches and trends (M7), then a drift report (M13).

    Printed as one JSON line, so it is kept in the CronJob's logs and in the job history.
    """
    from services.agentops.tracker import compute_drift_report
    from services.analyst.analyzer import analyze_niches

    niches = analyze_niches(db)
    drift = compute_drift_report(db)
    return {"event": "drift_report", "ingestion_run_id": run_id, "niches": niches, **drift}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="M4 Scout CLI (runs via M5 Tool Layer)")
    parser.add_argument(
        "--source",
        required=True,
        choices=["hn", "github", "reddit", "producthunt", "yc"],
        help="Target official API source",
    )
    parser.add_argument("--query", default="", help="Optional search query or subreddit")
    parser.add_argument("--limit", type=int, default=50, help="Records to fetch per page")
    parser.add_argument("--pages", type=int, default=1, help="Number of pages to fetch")
    parser.add_argument(
        "--via-http",
        action="store_true",
        help="Call M5 over HTTP instead of in-process ToolFetcher",
    )
    parser.add_argument(
        "--ingest",
        action="store_true",
        help="Persist fetched records into Knowledge Base via M6i pipeline",
    )
    args = parser.parse_args(argv)

    # One run id per scout run, so M5 can enforce the per-run page budget
    run_id = f"scout-{args.source}-{datetime.now(UTC):%Y%m%dT%H%M%S}"
    transport = (
        HttpM5Transport(run_id=run_id) if args.via_http else LocalM5Transport(run_id=run_id)
    )
    records: list[RawScoutRecord] = []

    if args.source == "hn":
        scout_hn = HackerNewsScout(transport)
        q = args.query or "Show HN"
        for p in range(args.pages):
            records.extend(scout_hn.collect(query=q, limit=args.limit, page=p))
    elif args.source == "github":
        scout_gh = GitHubScout(transport, token=os.getenv("GITHUB_TOKEN"))
        q = args.query or "stars:>50 pushed:>2025-01-01"
        for p in range(1, args.pages + 1):
            records.extend(scout_gh.collect(query=q, limit=args.limit, page=p))
    elif args.source == "reddit":
        scout_rd = RedditScout(transport, access_token=os.getenv("REDDIT_ACCESS_TOKEN"))
        sub = args.query or "SideProject"
        records.extend(scout_rd.collect(subreddit=sub, limit=args.limit))
    elif args.source == "producthunt":
        scout_ph = ProductHuntScout(transport, token=os.getenv("PRODUCTHUNT_TOKEN"))
        records.extend(scout_ph.collect(limit=args.limit))
    elif args.source == "yc":
        scout_yc = YCDirectoryScout(transport)
        records.extend(scout_yc.collect(limit=args.limit))

    print(f"Fetched {len(records)} records from {args.source}")

    if args.ingest and records:
        from jobs.ingestion.pipeline import ingest_records

        with get_session_factory()() as db:
            stats = ingest_records(db, source=args.source, records=records)
            print(
                f"Ingested run={stats['run_id']} added={stats['added']} dropped={stats['dropped']}"
            )
            if stats["added"]:
                print(json.dumps(post_ingestion_report(db, run_id=str(stats["run_id"]))))

    return 0


if __name__ == "__main__":
    sys.exit(main())
