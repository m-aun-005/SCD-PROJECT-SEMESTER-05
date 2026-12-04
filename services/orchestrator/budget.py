"""Per-run budgets enforced by the M3 orchestrator (Guide §7: tokens, pages, steps, cost)."""

from dataclasses import dataclass, field

from services.common.config import get_settings


@dataclass
class RunBudget:
    max_cost_usd: float
    max_tokens: int
    max_steps: int
    max_pages: int
    cost_usd: float = 0.0
    tokens: int = 0
    steps: int = 0
    pages: int = 0
    approved_actions: set[str] = field(default_factory=set)

    @classmethod
    def from_settings(
        cls, budget_usd: float, approved_actions: set[str] | None = None
    ) -> "RunBudget":
        s = get_settings()
        return cls(
            max_cost_usd=budget_usd,
            max_tokens=s.max_tokens_per_run,
            max_steps=s.max_steps_per_run,
            max_pages=s.max_pages_per_run,
            approved_actions=set(approved_actions or set()),
        )

    def charge(
        self, *, cost_usd: float = 0.0, tokens: int = 0, steps: int = 0, pages: int = 0
    ) -> None:
        self.cost_usd = round(self.cost_usd + cost_usd, 6)
        self.tokens += tokens
        self.steps += steps
        self.pages += pages

    def check(
        self,
        *,
        action: str,
        est_cost_usd: float = 0.0,
        est_tokens: int = 0,
        est_steps: int = 0,
        est_pages: int = 0,
    ) -> str | None:
        """Return a reason string when the next action would exceed a cap and is not approved."""
        if action in self.approved_actions:
            return None
        problems: list[str] = []
        if self.cost_usd + est_cost_usd > self.max_cost_usd:
            problems.append(
                f"cost ${self.cost_usd + est_cost_usd:.4f} > budget ${self.max_cost_usd:.4f}"
            )
        if self.tokens + est_tokens > self.max_tokens:
            problems.append(f"tokens {self.tokens + est_tokens} > cap {self.max_tokens}")
        if self.steps + est_steps > self.max_steps:
            problems.append(f"steps {self.steps + est_steps} > cap {self.max_steps}")
        if self.pages + est_pages > self.max_pages:
            problems.append(f"pages {self.pages + est_pages} > cap {self.max_pages}")
        if not problems:
            return None
        return f"Action '{action}' needs approval: " + "; ".join(problems)

    def snapshot(self) -> dict[str, float | int]:
        return {
            "cost_usd": self.cost_usd,
            "max_cost_usd": self.max_cost_usd,
            "tokens": self.tokens,
            "max_tokens": self.max_tokens,
            "steps": self.steps,
            "max_steps": self.max_steps,
            "pages": self.pages,
            "max_pages": self.max_pages,
        }
