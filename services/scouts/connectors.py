from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx

from services.common.config import get_settings
from services.common.exceptions import ExternalServiceError
from services.tools.fetcher import ToolFetcher


class M5Transport(Protocol):
    """Abstraction so scouts only talk to M5 (HTTP microservice or local ToolFetcher)."""

    def fetch_json(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any: ...


class LocalM5Transport:
    def __init__(self, fetcher: ToolFetcher | None = None, run_id: str | None = None) -> None:
        self.fetcher = fetcher or ToolFetcher()
        self.run_id = run_id  # M5 counts this run's pages against the page budget

    def fetch_json(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        res = self.fetcher.fetch(
            url,
            method=method,
            headers=headers,
            json_body=json_body,
            respect_robots=True,
            run_id=self.run_id,
        )
        return res.json_data


class HttpM5Transport:
    """Calls the M5 Tools container over internal cluster HTTP."""

    def __init__(
        self, base_url: str | None = None, timeout: float = 20.0, run_id: str | None = None
    ) -> None:
        self.base_url = (base_url or get_settings().tools_service_url).rstrip("/")
        self.timeout = timeout
        self.run_id = run_id  # M5 counts this run's pages against the page budget

    def fetch_json(
        self,
        url: str,
        *,
        method: str = "GET",
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                f"{self.base_url}/fetch",
                json={
                    "url": url,
                    "method": method,
                    "headers": headers or {},
                    "json_body": json_body,
                    "run_id": self.run_id,
                },
            )
            if resp.status_code >= 400:
                raise ExternalServiceError(f"M5 HTTP error {resp.status_code}: {resp.text}")
            return resp.json().get("json_data")


@dataclass
class RawScoutRecord:
    name: str
    summary: str
    problem: str
    customer: str
    niche_tags: list[str]
    stage: str
    source: str
    url: str
    published_at: date | None
    text: str
    funding_usd: float | None = None
    extra_tags: list[str] = field(default_factory=list)


def _infer_niche_tags(text: str, default_tag: str = "software") -> list[str]:
    lower = text.lower()
    keywords = {
        "devtools": ("ci", "cli", "git", "debug", "docker", "kubernetes", "api", "sdk", "code"),
        "ai-agents": ("llm", "agent", "rag", "prompt", "embedding", "model", "ai "),
        "edtech": ("student", "course", "university", "study", "homework", "flashcard", "learn"),
        "productivity": ("notes", "calendar", "task", "workflow", "automation", "todo", "email"),
        "fintech": ("invoice", "budget", "expense", "payment", "tax", "accounting"),
        "healthtech": ("health", "fitness", "sleep", "medical", "workout"),
        "saas": ("saas", "b2b", "dashboard", "analytics", "crm", "subscription"),
    }
    found = [tag for tag, terms in keywords.items() if any(t in lower for t in terms)]
    return found or [default_tag]


class HackerNewsScout:
    """Collects Show HN, Ask HN, and startup pain discussions via official HN APIs."""

    source_name = "hackernews"

    def __init__(self, transport: M5Transport) -> None:
        self.transport = transport

    def collect(
        self, *, query: str = "Show HN", limit: int = 50, page: int = 0, by_date: bool = True
    ) -> list[RawScoutRecord]:
        """Newest stories first (scheduled runs) or most relevant first (by_date=False)."""
        params = urlencode(
            {
                "query": query,
                "tags": "story",
                "hitsPerPage": min(limit, 100),
                "page": page,
            }
        )
        endpoint = "search_by_date" if by_date else "search"
        url = f"https://hn.algolia.com/api/v1/{endpoint}?{params}"
        data = self.transport.fetch_json(url)
        if not isinstance(data, dict):
            return []

        records: list[RawScoutRecord] = []
        for hit in data.get("hits", []):
            title = str(hit.get("title") or "").strip()
            story_text = str(hit.get("story_text") or "").strip()
            object_id = str(hit.get("objectID") or "").strip()
            item_url = str(
                hit.get("url") or f"https://news.ycombinator.com/item?id={object_id}"
            ).strip()
            if not title or not item_url:
                continue

            pub_date: date | None = None
            created_at = hit.get("created_at")
            if isinstance(created_at, str) and len(created_at) >= 10:
                try:
                    pub_date = date.fromisoformat(created_at[:10])
                except ValueError:
                    pub_date = None

            combined = f"{title}. {story_text}".strip()
            records.append(
                RawScoutRecord(
                    name=title[:250],
                    summary=title[:400],
                    problem=story_text[:600] if story_text else title,
                    customer="developers / early adopters",
                    niche_tags=_infer_niche_tags(combined, "devtools"),
                    stage="launched" if "show hn" in title.lower() else "idea",
                    source=self.source_name,
                    url=item_url,
                    published_at=pub_date,
                    text=combined,
                )
            )
        return records

    def collect_top_firebase_ids(self, limit: int = 30) -> list[int]:
        ids = self.transport.fetch_json("https://hacker-news.firebaseio.com/v0/showstories.json")
        if not isinstance(ids, list):
            return []
        return [int(x) for x in ids[:limit]]


class GitHubScout:
    """Collects open-source projects & tools via official GitHub REST API."""

    source_name = "github"

    def __init__(self, transport: M5Transport, token: str | None = None) -> None:
        self.transport = transport
        self.token = token

    def collect(
        self,
        *,
        query: str = "stars:>20 pushed:>2025-01-01",
        limit: int = 50,
        page: int = 1,
    ) -> list[RawScoutRecord]:
        params = urlencode(
            {
                "q": query,
                "sort": "stars",
                "order": "desc",
                "per_page": min(limit, 100),
                "page": page,
            }
        )
        url = f"https://api.github.com/search/repositories?{params}"
        headers = {"Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        data = self.transport.fetch_json(url, headers=headers)
        if not isinstance(data, dict):
            return []

        records: list[RawScoutRecord] = []
        for repo in data.get("items", []):
            name = str(repo.get("full_name") or repo.get("name") or "").strip()
            desc = str(repo.get("description") or "").strip()
            html_url = str(repo.get("html_url") or "").strip()
            if not name or not html_url:
                continue

            topics = [str(t).lower() for t in (repo.get("topics") or []) if t]
            pub_date: date | None = None
            created_at = repo.get("created_at")
            if isinstance(created_at, str) and len(created_at) >= 10:
                try:
                    pub_date = date.fromisoformat(created_at[:10])
                except ValueError:
                    pub_date = None

            lang = str(repo.get("language") or "")
            stars = repo.get("stargazers_count", 0)
            combined = (
                f"{name}: {desc}. Language: {lang}. Stars: {stars}. "
                f"Topics: {', '.join(topics)}."
            )
            tags = topics[:4] if topics else _infer_niche_tags(combined, "devtools")
            records.append(
                RawScoutRecord(
                    name=name[:250],
                    summary=(desc or name)[:400],
                    problem=desc[:600] or f"Open-source project {name}",
                    customer="developers",
                    niche_tags=tags,
                    stage="open_source",
                    source=self.source_name,
                    url=html_url,
                    published_at=pub_date,
                    text=combined,
                )
            )
        return records


class RedditScout:
    """Collects public startup/idea posts via Reddit JSON/OAuth API."""

    source_name = "reddit"

    def __init__(self, transport: M5Transport, access_token: str | None = None) -> None:
        self.transport = transport
        self.access_token = access_token

    def collect(self, *, subreddit: str = "SideProject", limit: int = 50) -> list[RawScoutRecord]:
        host = "https://oauth.reddit.com" if self.access_token else "https://www.reddit.com"
        url = f"{host}/r/{subreddit}/new.json?limit={min(limit, 100)}"
        headers: dict[str, str] = {}
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"

        data = self.transport.fetch_json(url, headers=headers)
        if not isinstance(data, dict):
            return []

        children = data.get("data", {}).get("children", [])
        records: list[RawScoutRecord] = []
        for child in children:
            post = child.get("data", {})
            title = str(post.get("title") or "").strip()
            selftext = str(post.get("selftext") or "").strip()
            permalink = str(post.get("permalink") or "").strip()
            post_url = (
                f"https://www.reddit.com{permalink}"
                if permalink
                else str(post.get("url") or "")
            )
            if not title or not post_url:
                continue

            pub_date: date | None = None
            created_utc = post.get("created_utc")
            if isinstance(created_utc, int | float):
                pub_date = datetime.fromtimestamp(float(created_utc), tz=UTC).date()

            combined = f"{title}. {selftext}".strip()
            records.append(
                RawScoutRecord(
                    name=title[:250],
                    summary=title[:400],
                    problem=selftext[:600] if selftext else title,
                    customer=f"r/{subreddit} users",
                    niche_tags=_infer_niche_tags(combined, "saas"),
                    stage="early",
                    source=self.source_name,
                    url=post_url,
                    published_at=pub_date,
                    text=combined,
                )
            )
        return records


class ProductHuntScout:
    """Collects launches via Product Hunt official GraphQL API v2 (requires PRODUCTHUNT_TOKEN)."""

    source_name = "producthunt"

    def __init__(self, transport: M5Transport, token: str | None = None) -> None:
        self.transport = transport
        self.token = token

    def collect(self, *, limit: int = 30) -> list[RawScoutRecord]:
        if not self.token:
            raise ExternalServiceError(
                "PRODUCTHUNT_TOKEN is not configured; cannot query Product Hunt API without key."
            )

        query = """
        query($first: Int!) {
          posts(first: $first) {
            edges {
              node {
                name
                tagline
                description
                url
                createdAt
                topics(first: 3) { edges { node { name } } }
              }
            }
          }
        }
        """
        data = self.transport.fetch_json(
            "https://api.producthunt.com/v2/api/graphql",
            method="POST",
            headers={"Authorization": f"Bearer {self.token}"},
            json_body={"query": query, "variables": {"first": min(limit, 50)}},
        )
        if not isinstance(data, dict):
            return []

        edges = data.get("data", {}).get("posts", {}).get("edges", [])
        records: list[RawScoutRecord] = []
        for edge in edges:
            node = edge.get("node", {})
            name = str(node.get("name") or "").strip()
            tagline = str(node.get("tagline") or "").strip()
            desc = str(node.get("description") or "").strip()
            url = str(node.get("url") or "").strip()
            if not name or not url:
                continue

            pub_date: date | None = None
            created_at = node.get("createdAt")
            if isinstance(created_at, str) and len(created_at) >= 10:
                try:
                    pub_date = date.fromisoformat(created_at[:10])
                except ValueError:
                    pub_date = None

            topic_edges = node.get("topics", {}).get("edges", [])
            tags = [
                str(te.get("node", {}).get("name", "")).lower().replace(" ", "-")
                for te in topic_edges
                if te.get("node", {}).get("name")
            ]
            combined = f"{name} — {tagline}. {desc}".strip()
            records.append(
                RawScoutRecord(
                    name=name[:250],
                    summary=tagline[:400] or name,
                    problem=desc[:600] or tagline,
                    customer="tech early adopters",
                    niche_tags=tags or _infer_niche_tags(combined, "saas"),
                    stage="launched",
                    source=self.source_name,
                    url=url,
                    published_at=pub_date,
                    text=combined,
                )
            )
        return records


class YCDirectoryScout:
    """Collects publicly launched startups from the open-source YC Directory JSON API."""

    source_name = "yc_directory"

    def __init__(self, transport: M5Transport) -> None:
        self.transport = transport

    def collect(self, *, limit: int = 800, offset: int = 0) -> list[RawScoutRecord]:
        data = self.transport.fetch_json("https://yc-oss.github.io/api/companies/all.json")
        if not isinstance(data, list):
            return []

        slice_items = data[offset : offset + limit]
        records: list[RawScoutRecord] = []
        for item in slice_items:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            one_liner = str(item.get("one_liner") or "").strip()
            long_desc = str(item.get("long_description") or "").strip()
            url = str(item.get("url") or item.get("website") or "").strip()
            if not name or not url:
                continue

            raw_tags = item.get("tags") or item.get("industries") or []
            tags = [str(t).lower().replace(" ", "-") for t in raw_tags[:4] if t]
            pub_date: date | None = None
            launched_at = item.get("launched_at")
            if isinstance(launched_at, int | float) and launched_at > 0:
                pub_date = datetime.fromtimestamp(float(launched_at), tz=UTC).date()

            batch = str(item.get("batch") or "")
            combined = f"{name} ({batch}): {one_liner}. {long_desc}".strip()
            records.append(
                RawScoutRecord(
                    name=name[:250],
                    summary=(one_liner or name)[:400],
                    problem=(long_desc or one_liner)[:600],
                    customer=str(item.get("subindustry") or "startup customers")[:200],
                    niche_tags=tags or _infer_niche_tags(combined, "saas"),
                    stage=str(item.get("stage") or "launched").lower(),
                    source=self.source_name,
                    url=url,
                    published_at=pub_date,
                    text=combined,
                )
            )
        return records
