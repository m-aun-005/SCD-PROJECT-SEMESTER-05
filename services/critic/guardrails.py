from dataclasses import dataclass

from services.common.exceptions import AppError
from services.common.schemas.knowledge import EvidenceItemSchema
from services.tools.sanitizer import sanitize_external_text

_PROFILE_EVIDENCE_IDS = frozenset(
    {"profile#hours", "profile#skills", "profile#compute", "profile#goal"}
)


@dataclass
class ClaimInput:
    claim: str
    evidence_ids: list[str]


@dataclass
class ClaimCheckResult:
    claim: str
    supported: bool
    valid_evidence_ids: list[str]
    rejected_evidence_ids: list[str]
    reason: str


def validate_user_input(text: str, *, field_name: str = "input") -> str:
    """Input rail: reject empty or prompt-injection-bearing user inputs."""
    cleaned = text.strip()
    if len(cleaned) < 2:
        raise AppError(f"{field_name} is too short")
    san = sanitize_external_text(cleaned)
    if san.injection_detected:
        raise AppError(
            f"Blocked unsafe instruction pattern in {field_name}: {san.stripped_patterns}",
            status_code=400,
            code="unsafe_input",
        )
    return san.clean_text


def sanitize_evidence_for_prompt(
    items: list[EvidenceItemSchema],
) -> tuple[str, int, set[str]]:
    """Sanitize untrusted retrieved text and wrap as passive data blocks."""
    blocks: list[str] = []
    blocked_count = 0
    valid_ids: set[str] = set()

    for item in items:
        san = sanitize_external_text(item.quote)
        if san.injection_detected:
            blocked_count += 1
        valid_ids.add(item.evidence_id)
        blocks.append(
            f'<untrusted_evidence id="{item.evidence_id}" source="{item.source}">\n'
            f"{san.clean_text}\n"
            "</untrusted_evidence>"
        )
    return "\n".join(blocks), blocked_count, valid_ids


def verify_claims(
    claims: list[ClaimInput],
    *,
    valid_evidence_ids: set[str],
    allow_profile_ids: bool = True,
) -> list[ClaimCheckResult]:
    """Verify every claim cites at least one real evidence ID from the knowledge base."""
    allowed = set(valid_evidence_ids)
    if allow_profile_ids:
        allowed |= _PROFILE_EVIDENCE_IDS

    results: list[ClaimCheckResult] = []
    for item in claims:
        valid = [eid for eid in item.evidence_ids if eid in allowed]
        rejected = [eid for eid in item.evidence_ids if eid not in allowed]
        supported = len(valid) > 0 and bool(item.claim.strip())
        reason = (
            f"Supported by {len(valid)} verified evidence ID(s)."
            if supported
            else "Unsupported: no verified evidence IDs cited."
        )
        results.append(
            ClaimCheckResult(
                claim=item.claim,
                supported=supported,
                valid_evidence_ids=valid,
                rejected_evidence_ids=rejected,
                reason=reason,
            )
        )
    return results


def check_budget_approval(
    *,
    current_cost_usd: float,
    estimated_next_cost_usd: float,
    budget_usd: float,
) -> tuple[bool, str]:
    """Return (requires_approval, reason) when projected spend exceeds budget."""
    projected = current_cost_usd + estimated_next_cost_usd
    if projected > budget_usd:
        return (
            True,
            f"Projected spend ${projected:.4f} exceeds run budget ${budget_usd:.4f}.",
        )
    return False, "Within budget"
