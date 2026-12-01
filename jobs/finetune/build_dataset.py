"""Build >= 300 fine-tuning examples split strictly by idea (never by row)."""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import services.common.models  # noqa: F401
from services.common.database import get_session_factory
from services.common.llm.client import LLMClient
from services.common.models import Card
from services.common.schemas.verdict import ALL_DIMENSIONS, DimensionName
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

_RUBRIC_VERSION_MAP: dict[DimensionName, str] = {
    d: f"{d.value}@v1" for d in ALL_DIMENSIONS
}


def split_by_idea(
    examples: list[dict[str, Any]],
    *,
    train_ratio: float = 0.8,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministically partition examples by idea_id so train and test share zero ideas."""
    idea_ids = sorted({str(ex["idea_id"]) for ex in examples})
    train_ids: set[str] = set()
    test_ids: set[str] = set()

    for iid in idea_ids:
        digest = hashlib.blake2b(iid.encode("utf-8"), digest_size=2).digest()
        bucket = int.from_bytes(digest, "little")
        if (bucket / 65535.0) < train_ratio:
            train_ids.add(iid)
        else:
            test_ids.add(iid)

    # Guarantee non-empty test split when >= 2 ideas exist
    if not test_ids and len(idea_ids) >= 2:
        moved = idea_ids[-1]
        train_ids.discard(moved)
        test_ids.add(moved)

    train = [ex for ex in examples if str(ex["idea_id"]) in train_ids]
    test = [ex for ex in examples if str(ex["idea_id"]) in test_ids]
    return train, test


def _rubric_draft_label(
    card: Card,
    dim: DimensionName,
    chunk_ids: list[str],
    level_hint: float,
) -> dict[str, Any]:
    """Generate structured initial draft labels grounded in card metadata (for human review)."""
    cited = (
        chunk_ids[:2]
        if dim not in {DimensionName.FEASIBILITY, DimensionName.LEARNING}
        else ["profile#hours"]
    )
    if dim == DimensionName.LEARNING:
        cited = ["profile#goal"]

    score = round(min(5.0, max(0.0, level_hint)), 1)
    conf = 0.8 if len(chunk_ids) >= 2 else 0.55
    return {
        "score": score,
        "confidence": conf,
        "evidence_ids": cited,
        "reason": f"Draft {dim.value} assessment grounded in {cited[0]}.",
    }


def _llm_draft_label(
    llm: LLMClient,
    *,
    system_prompt: str,
    user_prompt: str,
) -> dict[str, Any] | None:
    try:
        resp = llm.chat(system_prompt=system_prompt, user_prompt=user_prompt, json_mode=True)
        parsed = resp.parsed_json
        if parsed and "score" in parsed and "confidence" in parsed and "evidence_ids" in parsed:
            return parsed
    except Exception:
        return None
    return None


def build_dataset_from_db(
    db: Session,
    *,
    target_examples: int = 360,
    exclude_idea_ids: set[str] | None = None,
    use_llm_draft: bool = False,
    llm_client: LLMClient | None = None,
) -> list[dict[str, Any]]:
    """Build chat-formatted JSONL rows across all 6 dimensions and score levels 0..5."""
    excluded = exclude_idea_ids or set()
    cards = list(
        db.scalars(select(Card).options(selectinload(Card.chunks)).order_by(Card.id)).all()
    )
    cards = [c for c in cards if c.id not in excluded and c.chunks]

    dims = ALL_DIMENSIONS
    examples: list[dict[str, Any]] = []
    llm = llm_client if use_llm_draft else None

    for idx, card in enumerate(cards):
        if len(examples) >= target_examples:
            break
        dim = dims[idx % len(dims)]
        # Cycle through score bands 0..5 so all levels are represented
        level_hint = float(idx % 6)
        chunk_ids = [ch.id for ch in card.chunks[:3]]
        ev_block = " ".join(f"[{ch.id}] {ch.text[:220]}" for ch in card.chunks[:3])

        rubric_ver = _RUBRIC_VERSION_MAP[dim]
        sys_msg = (
            f"Score the idea on {dim.value} using rubric {rubric_ver}. Reply with JSON only."
        )
        usr_msg = (
            f"IDEA: {card.name} — {card.summary}. Problem: {card.problem}\nEVIDENCE: {ev_block}"
        )

        draft = None
        if llm is not None:
            draft = _llm_draft_label(llm, system_prompt=sys_msg, user_prompt=usr_msg)
        if draft is None:
            draft = _rubric_draft_label(card, dim, chunk_ids, level_hint)

        examples.append(
            {
                "idea_id": card.id,
                "dimension": dim.value,
                "checked": False,
                "source": card.source,
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": usr_msg},
                    {"role": "assistant", "content": json.dumps(draft)},
                ],
            }
        )

    return examples


def write_jsonl(rows: list[dict[str, Any]], path: Path, *, messages_only: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            payload = {"messages": row["messages"]} if messages_only else row
            fh.write(json.dumps(payload) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build M10t fine-tuning dataset from KB cards.")
    parser.add_argument("--out-dir", default="jobs/finetune/data", help="Output directory")
    parser.add_argument("--target", type=int, default=360, help="Target number of examples (>=300)")
    parser.add_argument("--use-llm", action="store_true", help="Draft labels using hosted LLM")
    parser.add_argument(
        "--exclude-ids-file",
        default="",
        help="Optional JSON/TXT file of held-out idea/card IDs never to use in training",
    )
    args = parser.parse_args(argv)

    excluded: set[str] = set()
    if args.exclude_ids_file and Path(args.exclude_ids_file).exists():
        excluded = {
            line.strip()
            for line in Path(args.exclude_ids_file).read_text(encoding="utf-8").splitlines()
            if line.strip()
        }

    with get_session_factory()() as db:
        llm = LLMClient() if args.use_llm else None
        examples = build_dataset_from_db(
            db,
            target_examples=max(300, args.target),
            exclude_idea_ids=excluded,
            use_llm_draft=args.use_llm,
            llm_client=llm,
        )

    train, test = split_by_idea(examples, train_ratio=0.8)
    out = Path(args.out_dir)
    write_jsonl(examples, out / "all_examples.jsonl", messages_only=False)
    write_jsonl(train, out / "train.jsonl", messages_only=True)
    write_jsonl(test, out / "test.jsonl", messages_only=False)
    print(f"Built {len(examples)} examples -> train={len(train)}, test={len(test)} in {out}")
    print("Next manual step: inspect and fix >= 60 rows in test.jsonl and set \"checked\": true.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
