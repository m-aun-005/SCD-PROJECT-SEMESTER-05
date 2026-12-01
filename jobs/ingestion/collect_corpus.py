"""Collect >= 1,500 real idea cards across >= 3 sources via M4 Scouts + M5 Tool Layer."""

import argparse
import os
import sys
import time

import services.common.models  # noqa: F401
from dotenv import load_dotenv
from services.analyst.analyzer import analyze_niches
from services.common.database import Base, get_engine, get_session_factory
from services.kb.search import get_kb_coverage
from services.scouts.connectors import (
    GitHubScout,
    HackerNewsScout,
    LocalM5Transport,
    ProductHuntScout,
    RedditScout,
    YCDirectoryScout,
)
from services.tools.fetcher import ToolFetcher

from jobs.ingestion.pipeline import ingest_records

_HN_QUERIES = (
    "Show HN",
    "Ask HN",
    "Launch HN",
    "SaaS",
    "devtools",
    "AI agent",
    "open source",
    "side project",
)

_GITHUB_QUERIES = (
    "stars:>100 pushed:>2025-06-01",
    "topic:devtools stars:>50",
    "topic:ai-agents stars:>50",
    "topic:saas stars:>30",
    "topic:productivity stars:>40",
    "topic:education stars:>30",
)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description=(
            "Collect real idea cards across YC Directory, Hacker News, GitHub, "
            "and optional Reddit/Product Hunt."
        )
    )
    parser.add_argument("--yc-limit", type=int, default=700, help="YC directory cards to collect")
    parser.add_argument("--hn-pages", type=int, default=1, help="Pages per HN query (100/page)")
    parser.add_argument("--gh-pages", type=int, default=1, help="Pages per GitHub query (100/page)")
    parser.add_argument(
        "--include-reddit", action="store_true", help="Also fetch public Reddit posts"
    )
    args = parser.parse_args(argv)

    # Ensure tables exist (supports lightweight SQLite or migrated Postgres)
    Base.metadata.create_all(bind=get_engine())

    transport = LocalM5Transport(ToolFetcher(requests_per_minute_per_domain=25))
    session_factory = get_session_factory()

    with session_factory() as db:
        # 1. YC Directory (keyless, single request)
        try:
            yc_recs = YCDirectoryScout(transport).collect(limit=args.yc_limit)
            res = ingest_records(db, source="yc_directory", records=yc_recs)
            print(
                f"[yc_directory] fetched={len(yc_recs)} "
                f"added={res['added']} dropped={res['dropped']}"
            )
        except Exception as exc:
            print(f"[yc_directory] skipped/failed: {exc}")

        # 2. Hacker News (keyless official Algolia API)
        hn_scout = HackerNewsScout(transport)
        hn_total = []
        for q in _HN_QUERIES:
            for p in range(args.hn_pages):
                try:
                    hn_total.extend(hn_scout.collect(query=q, limit=100, page=p))
                except Exception as exc:
                    print(f"[hackernews:{q}] error: {exc}")
        res = ingest_records(db, source="hackernews", records=hn_total)
        print(f"[hackernews] fetched={len(hn_total)} added={res['added']} dropped={res['dropped']}")

        # 3. GitHub REST API (works keyless at 10/min or 30/min with GITHUB_TOKEN)
        gh_token = os.getenv("GITHUB_TOKEN") or None
        gh_scout = GitHubScout(transport, token=gh_token)
        gh_total = []
        for idx, q in enumerate(_GITHUB_QUERIES):
            for p in range(1, args.gh_pages + 1):
                try:
                    gh_total.extend(gh_scout.collect(query=q, limit=100, page=p))
                except Exception as exc:
                    print(f"[github:{q}] error: {exc}")
                if not gh_token and idx < len(_GITHUB_QUERIES) - 1:
                    time.sleep(6.5)  # stay safely under unauthenticated 10 req/min search cap
        res = ingest_records(db, source="github", records=gh_total)
        print(f"[github] fetched={len(gh_total)} added={res['added']} dropped={res['dropped']}")

        # 4. Optional Product Hunt (when PRODUCTHUNT_TOKEN is set)
        ph_token = os.getenv("PRODUCTHUNT_TOKEN") or None
        if ph_token:
            try:
                ph_recs = ProductHuntScout(transport, token=ph_token).collect(limit=50)
                res = ingest_records(db, source="producthunt", records=ph_recs)
                print(
                    f"[producthunt] fetched={len(ph_recs)} "
                    f"added={res['added']} dropped={res['dropped']}"
                )
            except Exception as exc:
                print(f"[producthunt] error: {exc}")

        # 5. Optional Reddit
        if args.include_reddit or os.getenv("REDDIT_ACCESS_TOKEN"):
            rd_scout = RedditScout(transport, access_token=os.getenv("REDDIT_ACCESS_TOKEN") or None)
            rd_total = []
            for sub in ("SideProject", "startups", "SaaS"):
                try:
                    rd_total.extend(rd_scout.collect(subreddit=sub, limit=100))
                except Exception as exc:
                    print(f"[reddit:{sub}] error: {exc}")
            res = ingest_records(db, source="reddit", records=rd_total)
            print(f"[reddit] fetched={len(rd_total)} added={res['added']} dropped={res['dropped']}")

        # Run M7 Niche & Trend analysis on collected cards
        niche_summary = analyze_niches(db)
        cov = get_kb_coverage(db)
        print("\n=== Knowledge Base Coverage Summary ===")
        print(f"Total cards:  {cov['total_cards']}")
        print(f"Total chunks: {cov['total_chunks']}")
        print(f"By source:    {cov['sources']}")
        print(f"Niches/Gaps:  {niche_summary}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
