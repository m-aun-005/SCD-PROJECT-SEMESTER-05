"""M8 Skeptic: argue against the scores of one idea (Validate step 6). M12 filters the answer."""

from services.common.llm.client import LLMClient, LLMResponse, load_prompt_template


def run_skeptic_challenge(
    *, title: str, score_lines: str, evidence_block: str, llm: LLMClient
) -> LLMResponse:
    return llm.chat(
        system_prompt=load_prompt_template("skeptic"),
        user_prompt=(
            f"CANDIDATES:\n- {title}: scored as below. Object to scores that the evidence "
            f"contradicts.\nSCORES:\n{score_lines}\nEVIDENCE:\n{evidence_block or '(none)'}"
        ),
        json_mode=True,
    )
