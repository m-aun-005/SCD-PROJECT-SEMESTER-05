# ADR-0003: Deterministic Verdict Engine (M11) & Hosted LLM Fallback

- **Title**: Separate Deterministic Verdict Engine from Hosted/Fine-Tuned Scorers
- **Status**: Accepted
- **Context**: Asking an LLM to output final `GO / PIVOT / NO-GO` verdicts directly causes score drift, non-reproducibility, and unexplainable failures. Additionally, local 8 GB laptops cannot run LLMs via Ollama without OOM errors.
- **Options**:
  1. End-to-end LLM verdict generation using a local Ollama model.
  2. Deterministic Python Verdict Engine (`M11`) fed by evidence-cited rubric scorers (`M9` + `M10`), using hosted OpenAI-compatible APIs (Groq/Gemini) in dev and Kaggle GPU for LoRA fine-tuning.
- **Decision**: Option 2 — Deterministic `M11` rules engine + central hosted LLM abstraction with `M10` fallback.
- **Why**: Guarantees 100% repeatable verdicts, exact sensitivity/what-if math, zero local OOM risk, and full offline testability via `ReplayLLMClient`.
- **Cost**: Requires an API key for live hosted LLM calls in dev and a cloud GPU session on Kaggle for M10t fine-tuning.
- **AI use**: Drafted by AI and verified against `Project.pdf` Section 5.4 worked example.
