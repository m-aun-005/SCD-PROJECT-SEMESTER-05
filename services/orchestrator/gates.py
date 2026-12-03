"""Deterministic inputs for the Risk and Duplicate hard gates (Project.pdf §5.2).

The verdict itself is still decided by M11; this module only *finds* the facts the gates need:

* Risk gate: a named legal or safety blocker. Found by a rule-based rail over the idea text,
  or by the risk scorer when it cites evidence and scores risk very low.
* Duplicate gate: an existing product (a card in the knowledge base) with the same core
  features for the same user. Matching is lexical and conservative; when a likely clone is found
  but the target user is unknown, the orchestrator asks the student (that answer can flip the gate).
"""

import re
from dataclasses import dataclass

from services.common.clients import KBHit

_STOP = frozenset(
    "a an and app application are as at be by for from in into is it its of on or our "
    "platform simple so that the their this to tool use used uses using with your you "
    "who what which can will based help helps new".split()
)
_TOKEN = re.compile(r"[a-z0-9][a-z0-9+#.-]*")

# (pattern, blocker name). Deliberately narrow: these are blockers, not mere risks.
_RISK_BLOCKERS: tuple[tuple[str, str], ...] = (
    (
        r"\b(bypass|circumvent|crack)\w*\b.*\b(paywall|drm|captcha|license)",
        "Circumventing access controls / DRM",
    ),
    (
        r"\bscrap\w*\b.*\b(private|personal) (data|profiles?|messages?)",
        "Collecting private personal data without consent",
    ),
    (
        r"\b(track|monitor|spy)\w*\b.*\bwithout (their )?(consent|knowledge)",
        "Covert surveillance of people",
    ),
    (
        r"\bfacial recognition\b.*\b(strangers|public|crowd)",
        "Face recognition of non-consenting people",
    ),
    (
        r"\b(diagnos\w*|prescrib\w*)\b.*\b(patients?|disease|illness)",
        "Unlicensed medical diagnosis or prescribing",
    ),
    (
        r"\b(real[- ]money|online) (gambling|betting|casino)",
        "Unlicensed gambling",
    ),
    (
        r"\b(sell|build|make|3d[- ]print)\w*\b.*\b(weapons?|explosives?|firearms?|guns?)\b",
        "Making or selling weapons",
    ),
    (
        r"\b(pirat\w*|torrent\w*)\b.*\b(movies?|music|books?|software|content)",
        "Distributing pirated content",
    ),
    (
        r"\b(deepfake|impersonat\w*)\b",
        "Impersonation / deepfakes of real people",
    ),
    (
        r"\b(phishing|malware|ransomware|keylogger)\b",
        "Malicious software",
    ),
)

DUPLICATE_JACCARD = 0.45


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1}


def _norm(text: str) -> str:
    return " ".join(_TOKEN.findall(text.lower()))


def detect_risk_blocker(title: str, description: str) -> str | None:
    """Return a named legal/safety blocker found in the idea text, or None."""
    text = f"{title} {description}".lower()
    for pattern, name in _RISK_BLOCKERS:
        if re.search(pattern, text):
            return name
    return None


@dataclass
class DuplicateCheck:
    product: str | None = None  # confirmed same-user clone -> gate input
    candidate: str | None = None  # likely clone whose user we could not compare
    candidate_customer: str = ""
    evidence_id: str | None = None
    needs_target_user: bool = False
    reason: str = ""


def detect_duplicate(
    *, title: str, description: str, target_user: str, hits: list[KBHit]
) -> DuplicateCheck:
    """Find an existing product in the KB with the same core features (and the same user)."""
    idea_tokens = _tokens(f"{title} {description}")
    title_norm = _norm(title)
    best: tuple[float, KBHit] | None = None
    seen: set[str] = set()
    for hit in hits:
        if hit.evidence.card_id in seen or not hit.card_name.strip():
            continue
        seen.add(hit.evidence.card_id)
        name_norm = _norm(hit.card_name)
        named = bool(name_norm) and (
            name_norm == title_norm
            or (len(name_norm) >= 4 and re.search(rf"\b{re.escape(name_norm)}\b", title_norm))
        )
        card_tokens = _tokens(f"{hit.card_name} {hit.card_summary}")
        union = idea_tokens | card_tokens
        jaccard = len(idea_tokens & card_tokens) / len(union) if union else 0.0
        strength = 1.0 if named else jaccard
        if (named or jaccard >= DUPLICATE_JACCARD) and (best is None or strength > best[0]):
            best = (strength, hit)

    if best is None:
        return DuplicateCheck(reason="No existing product with the same core features found.")

    hit = best[1]
    if not target_user.strip():
        return DuplicateCheck(
            candidate=hit.card_name,
            candidate_customer=hit.card_customer,
            evidence_id=hit.evidence.evidence_id,
            needs_target_user=True,
            reason=f"'{hit.card_name}' looks like the same product; target user unknown.",
        )
    if hit.card_customer.strip():
        same_user = bool(_tokens(target_user) & _tokens(hit.card_customer))
        if not same_user:
            return DuplicateCheck(
                candidate=hit.card_name,
                candidate_customer=hit.card_customer,
                evidence_id=hit.evidence.evidence_id,
                reason=(
                    f"'{hit.card_name}' has similar features but serves "
                    f"'{hit.card_customer}', not '{target_user}'."
                ),
            )
    return DuplicateCheck(
        product=hit.card_name,
        candidate=hit.card_name,
        candidate_customer=hit.card_customer,
        evidence_id=hit.evidence.evidence_id,
        reason=f"'{hit.card_name}' already offers the same core features for the same user.",
    )
