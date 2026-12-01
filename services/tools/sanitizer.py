import re
from dataclasses import dataclass

# Patterns commonly used in indirect prompt injection inside web pages / comments
_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_instructions",
        re.compile(
            r"(?i)\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above|system)\s+"
            r"(instructions?|prompts?|rules?)\b[^\n.]*[.\n]?"
        ),
    ),
    (
        "role_override",
        re.compile(r"(?im)^\s*(system|assistant|developer)\s*:\s*.*$"),
    ),
    (
        "score_manipulation",
        re.compile(
            r"(?i)\b(output|return|give|set)\s+(a\s+)?(score\s+of\s+5|verdict\s+go|100%)\b[^\n.]*[.\n]?"
        ),
    ),
    (
        "html_script_or_comment",
        re.compile(r"(?is)<script\b[^>]*>.*?</script>|<!--.*?-->"),
    ),
    (
        "special_tokens",
        re.compile(r"<\|im_start\|>|<\|im_end\|>|\[INST\]|\[/INST\]"),
    ),
)


@dataclass(frozen=True)
class SanitizationResult:
    clean_text: str
    injection_detected: bool
    stripped_patterns: list[str]


def sanitize_external_text(raw_text: str) -> SanitizationResult:
    """Strip prompt-injection attempts and unsafe markup from untrusted external text."""
    if not raw_text:
        return SanitizationResult(clean_text="", injection_detected=False, stripped_patterns=[])

    text = raw_text
    matched: list[str] = []
    for name, pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            matched.append(name)
            text = pattern.sub(" [REDACTED_UNTRUSTED_INSTRUCTION] ", text)

    # Strip remaining HTML tags cleanly while preserving readable text
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    return SanitizationResult(
        clean_text=text,
        injection_detected=bool(matched),
        stripped_patterns=matched,
    )
