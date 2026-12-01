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


class QdrantSyncClient:
    """Optional Qdrant REST wrapper; silently degrades when Qdrant is not running locally."""

    def __init__(self, base_url: str, collection: str = "evidence_chunks") -> None:
        self.base_url = base_url.rstrip("/")
        self.collection = collection

    def is_healthy(self) -> bool:
        try:
            with httpx.Client(timeout=1.0) as client:
                resp = client.get(f"{self.base_url}/readyz")
                return resp.status_code == 200
        except Exception:
            return False

    def ensure_collection(self) -> bool:
        try:
            with httpx.Client(timeout=2.0) as client:
                resp = client.put(
                    f"{self.base_url}/collections/{self.collection}",
                    json={"vectors": {"size": EMBED_DIM, "distance": "Cosine"}},
                )
                return resp.status_code in {200, 201, 409}
        except Exception:
            return False

    def upsert_points(self, points: list[dict[str, Any]]) -> bool:
        if not points:
            return True
        if not self.ensure_collection():
            return False
        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.put(
                    f"{self.base_url}/collections/{self.collection}/points",
                    json={"points": points},
                )
                return resp.status_code in {200, 201}
        except Exception:
            return False
