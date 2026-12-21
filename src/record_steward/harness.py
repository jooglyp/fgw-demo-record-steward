"""Context harness: the versioned settings that decide what a model sees and how far it may go.

Every assisted decision stores the manifest it was made with, so it can be traced back to
the task schema, the context selection rules, the budgets, the tool registry, the note
policy, the prompts, the model adapter and the output contract.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import asdict, dataclass, field
from importlib import resources
from typing import Any

from .domain import CALL_CONTRACT_VERSION, CONTRACT_VERSION, TASK_SCHEMA_VERSION
from .errors import BudgetExceeded
from .matching import DIFF_POLICY_VERSION, RULES_VERSION
from .policy import POLICY_VERSION

HARNESS_VERSION = "harness/1"
TOOL_REGISTRY_VERSION = "tools/1"
SELECTION_RULES_VERSION = "match-context/1"

# Illustrative prices used only to turn token counts into a spend figure.
# They are assumptions, not quotes from any provider.
ASSUMED_PRICE_PER_1K_INPUT = 0.0005
ASSUMED_PRICE_PER_1K_OUTPUT = 0.0015
# Assumed minutes a reviewer spends on one record sent to review. Used for reporting only.
ASSUMED_REVIEW_MINUTES = 2.0


def load_prompt(name: str) -> str:
    return (
        resources.files("record_steward.prompts")
        .joinpath(f"{name}.txt")
        .read_text(encoding="utf-8")
    )


def prompt_id(name: str) -> str:
    return f"{name}:{hashlib.sha256(load_prompt(name).encode()).hexdigest()[:12]}"


@dataclass(frozen=True)
class Limits:
    """Caps for one ledger record. The first cap reached sends the record to review."""

    max_steps: int = 6
    max_model_calls: int = 4
    max_output_retries: int = 1
    max_transient_retries: int = 2
    max_tokens: int = 6000
    max_seconds: float = 150.0
    max_spend: float = 0.01
    max_context_chars: int = 2600
    max_note_chars: int = 240


@dataclass(frozen=True)
class HarnessConfig:
    limits: Limits = field(default_factory=Limits)
    match_prompt: str = "match_v1"
    second_prompt: str = "second_v1"
    # Most records one import may hand to a model. The rest go to review.
    max_assisted_records_per_run: int = 400

    def manifest(self, model_id: str, mode: str) -> dict[str, Any]:
        prompts: dict[str, str] = {}
        if mode in ("single", "second"):
            prompts["match"] = prompt_id(self.match_prompt)
        if mode == "second":
            prompts["second"] = prompt_id(self.second_prompt)
        return {
            "harness": HARNESS_VERSION,
            "record_contract": CONTRACT_VERSION,
            "matching_rules": RULES_VERSION,
            "diff_policy": DIFF_POLICY_VERSION,
            "match_mode": mode,
            "task_schema": TASK_SCHEMA_VERSION,
            "selection_rules": SELECTION_RULES_VERSION,
            "tool_registry": TOOL_REGISTRY_VERSION,
            "note_policy": POLICY_VERSION,
            "prompts": prompts,
            "model_adapter": model_id if mode != "rules" else None,
            "output_contract": CALL_CONTRACT_VERSION,
            "limits": asdict(self.limits),
        }


class RunBudget:
    """Counts what one record has used and stops at the first cap it reaches."""

    def __init__(self, limits: Limits) -> None:
        self.limits = limits
        self.usage: dict[str, Any] = {
            "steps": 0,
            "model_calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "spend": 0.0,
        }
        self._t0 = time.monotonic()

    def snapshot(self) -> dict[str, Any]:
        out = dict(self.usage)
        out["seconds"] = round(time.monotonic() - self._t0, 3)
        out["spend"] = round(out["spend"], 6)
        return out

    def _check(self) -> None:
        u, lim = self.snapshot(), self.limits
        if u["steps"] > lim.max_steps:
            raise BudgetExceeded(code="BUDGET_STEPS")
        if u["model_calls"] > lim.max_model_calls:
            raise BudgetExceeded(code="BUDGET_MODEL_CALLS")
        if u["input_tokens"] + u["output_tokens"] > lim.max_tokens:
            raise BudgetExceeded(code="BUDGET_TOKENS")
        if u["seconds"] > lim.max_seconds:
            raise BudgetExceeded(code="BUDGET_TIME")
        if u["spend"] > lim.max_spend:
            raise BudgetExceeded(code="BUDGET_SPEND")

    def step(self) -> None:
        self.usage["steps"] += 1
        self._check()

    def before_model_call(self) -> None:
        self.usage["model_calls"] += 1
        self._check()

    def after_model_call(self, input_tokens: int, output_tokens: int) -> None:
        self.usage["input_tokens"] += input_tokens
        self.usage["output_tokens"] += output_tokens
        self.usage["spend"] += (
            input_tokens / 1000 * ASSUMED_PRICE_PER_1K_INPUT
            + output_tokens / 1000 * ASSUMED_PRICE_PER_1K_OUTPUT
        )
        self._check()
