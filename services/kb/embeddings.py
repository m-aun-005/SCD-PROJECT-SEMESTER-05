import hashlib
import math
import re
from typing import Any

import httpx

EMBED_DIM = 128
_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_+-]{1,}")


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def compute_embedding(text: str, dim: int = EMBED_DIM) -> list[float]:
    """Lightweight deterministic feature-hashed embedding (char n-grams + tokens, L2-normalized)."""
    vec = [0.0] * dim
    tokens = tokenize(text)
    if not tokens:
        return vec

    for tok in tokens:
        idx = (
            int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=4).digest(), "little")
            % dim
        )
        vec[idx] += 1.0
        if len(tok) >= 4:
            for i in range(len(tok) - 2):
                gram = tok[i : i + 3]
                digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=4).digest()
                gidx = int.from_bytes(digest, "little") % dim
                vec[gidx] += 0.35

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [round(v / norm, 6) for v in vec]
    return vec


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=True))


def chunk_vector_text(card_name: str, chunk_text: str) -> str:
    """The text a chunk is embedded from. Ingestion and search must use the same one."""
    return f"{card_name} {chunk_text}"


def point_id(evidence_id: str) -> int:
    return int.from_bytes(
        hashlib.blake2b(evidence_id.encode("utf-8"), digest_size=8).digest(), "little"
    )


def build_point(
    *, evidence_id: str, card_id: str, card_name: str, text: str, source: str
) -> dict[str, Any]:
    return {
        "id": point_id(evidence_id),
        "vector": compute_embedding(chunk_vector_text(card_name, text)),
        "payload": {"evidence_id": evidence_id, "card_id": card_id, "source": source},
    }


_UPSERT_BATCH = 256


class QdrantSyncClient:
    """Optional Qdrant REST wrapper; silently degrades when Qdrant is not running."""

    def __init__(
        self,
        base_url: str,
        collection: str = "evidence_chunks",
        http_client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.collection = collection
        self._client = http_client

    def _request(
        self, method: str, path: str, *, timeout: float, json: dict[str, Any] | None = None
    ) -> httpx.Response | None:
        try:
            if self._client is not None:
                return self._client.request(method, f"{self.base_url}{path}", json=json)
            with httpx.Client(timeout=timeout) as client:
                return client.request(method, f"{self.base_url}{path}", json=json)
        except httpx.HTTPError:
            return None

    def is_healthy(self) -> bool:
        resp = self._request("GET", "/readyz", timeout=1.0)
        return resp is not None and resp.status_code == 200

    def ensure_collection(self) -> bool:
        resp = self._request(
            "PUT",
            f"/collections/{self.collection}",
            timeout=5.0,
            json={"vectors": {"size": EMBED_DIM, "distance": "Cosine"}},
        )
        return resp is not None and resp.status_code in {200, 201, 409}

    def upsert_points(self, points: list[dict[str, Any]]) -> bool:
        if not points:
            return True
        if not self.ensure_collection():
            return False
        for start in range(0, len(points), _UPSERT_BATCH):
            resp = self._request(
                "PUT",
                f"/collections/{self.collection}/points?wait=true",
                timeout=30.0,
                json={"points": points[start : start + _UPSERT_BATCH]},
            )
            if resp is None or resp.status_code not in {200, 201}:
                return False
        return True

    def count(self) -> int | None:
        resp = self._request(
            "POST", f"/collections/{self.collection}/points/count", timeout=2.0,
            json={"exact": True},
        )
        if resp is None or resp.status_code != 200:
            return None
        return int(resp.json().get("result", {}).get("count", 0))

    def search(
        self, vector: list[float], *, limit: int, evidence_ids: list[str] | None = None
    ) -> dict[str, float] | None:
        """Nearest chunks as {evidence_id: cosine score}, or None when Qdrant can't answer."""
        body: dict[str, Any] = {"vector": vector, "limit": limit, "with_payload": ["evidence_id"]}
        if evidence_ids is not None:
            body["filter"] = {"must": [{"key": "evidence_id", "match": {"any": evidence_ids}}]}
        resp = self._request(
            "POST", f"/collections/{self.collection}/points/search", timeout=3.0, json=body
        )
        if resp is None or resp.status_code != 200:
            return None
        return {
            str(item["payload"]["evidence_id"]): float(item["score"])
            for item in resp.json().get("result", [])
        }
