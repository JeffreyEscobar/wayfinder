"""The browser agent loop: observe, decide, act, repeat until the goal is met.

Guards that keep it from wandering:
  * a step budget (``max_steps``)
  * action errors go back to the model as observations, so it can recover
    (e.g. "another element is covering it" -> dismiss the cookie banner)
  * loop detection: the same action on an unchanged page three times triggers a
    warning in the prompt; if it keeps happening the run stops as ``stuck``
  * the model's own "done" is recorded separately from an external success
    check, so the benchmark measures what happened, not what the agent claims
"""

from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from wayfinder.browser import ActionFailed, Browser, Observation
from wayfinder.llm import LLM, LLMError

ActionKind = Literal["click", "type", "select", "navigate", "scroll", "back", "done", "fail"]


class Action(BaseModel):
    thought: str = Field(description="One or two sentences: what you see and why this action")
    action: ActionKind
    element_id: int = Field(description="Target element number, or -1 if not used")
    text: str = Field(
        description="Text to type, option to select, or scroll direction up/down; empty if not used"
    )
    url: str = Field(description="URL for navigate, else empty")
    submit: bool = Field(description="For type: press Enter afterwards")
    answer: str = Field(
        description="For done: the answer or a summary of what was achieved. "
        "For fail: why the goal cannot be met"
    )

    def signature(self) -> str:
        return f"{self.action}:{self.element_id}:{self.text}:{self.url}"


SYSTEM = """You are a web agent. You control a real browser to accomplish the user's goal.

Each turn you get the page (URL, visible text, numbered interactive elements) and your
recent history. Reply with exactly one action.

Rules:
- Only act on element numbers that appear in the current list.
- If an action failed, read the error and try something different. Popups, cookie
  banners and overlays must be dismissed before the page behind them can be used.
- Collapsed sections (summary elements) hide their text until you click them.
- When the goal is fully achieved, use action "done" with the answer or a summary
  that quotes the evidence on the page (e.g. the order number).
- Use "fail" only if the goal is impossible on this site; explain why.
- Never invent information that is not on the page."""


@dataclass
class StepRecord:
    step: int
    url: str
    thought: str
    action: str
    detail: dict
    result: str
    seconds: float


@dataclass
class RunResult:
    goal: str
    status: Literal["done", "gave_up", "stuck", "max_steps", "error"]
    answer: str
    steps: list[StepRecord] = field(default_factory=list)
    verified: bool | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)


class Policy(Protocol):
    def decide(
        self, goal: str, obs: Observation, history: list[StepRecord], warning: str
    ) -> Action: ...


class LLMPolicy:
    def __init__(self, llm: LLM, history_window: int = 10) -> None:
        self.llm = llm
        self.history_window = history_window

    def decide(
        self, goal: str, obs: Observation, history: list[StepRecord], warning: str
    ) -> Action:
        recent = history[-self.history_window :]
        hist = (
            "\n".join(f"{h.step}. {h.action} {json.dumps(h.detail)} -> {h.result}" for h in recent)
            or "(none yet)"
        )
        prompt = f"GOAL: {goal}\n\nHISTORY:\n{hist}\n\nCURRENT PAGE:\n{obs.render()}"
        if warning:
            prompt += f"\n\nWARNING: {warning}"
        return self.llm.structured(
            system=SYSTEM, prompt=prompt, schema=Action, effort="medium", max_tokens=8000
        )


class LoopDetector:
    def __init__(self, repeat_limit: int = 3, max_warnings: int = 2) -> None:
        self.counts: Counter[str] = Counter()
        self.repeat_limit = repeat_limit
        self.max_warnings = max_warnings
        self.warnings = 0

    def check(self, obs: Observation, action: Action) -> Literal["ok", "warn", "stuck"]:
        key = obs.fingerprint() + "|" + action.signature()
        self.counts[key] += 1
        if self.counts[key] >= self.repeat_limit:
            self.warnings += 1
            self.counts[key] = 0
            return "stuck" if self.warnings > self.max_warnings else "warn"
        return "ok"


def execute(browser: Browser, a: Action) -> str:
    match a.action:
        case "click":
            browser.click(a.element_id)
            return "clicked"
        case "type":
            browser.type(a.element_id, a.text, a.submit)
            return "typed" + (" and pressed Enter" if a.submit else "")
        case "select":
            browser.select(a.element_id, a.text)
            return f"selected {a.text!r}"
        case "navigate":
            if not a.url.startswith(("http://", "https://")):
                raise ActionFailed("navigate needs an absolute http(s) URL")
            browser.goto(a.url)
            return "navigated"
        case "scroll":
            browser.scroll(a.text or "down")
            return "scrolled"
        case "back":
            browser.back()
            return "went back"
    raise ActionFailed(f"unsupported action {a.action}")


class WebAgent:
    def __init__(
        self,
        browser: Browser,
        policy: Policy,
        max_steps: int = 25,
        run_dir: Path | None = None,
        on_step: Callable[[StepRecord], None] | None = None,
        llm_retries: int = 2,
    ) -> None:
        self.browser = browser
        self.policy = policy
        self.max_steps = max_steps
        self.run_dir = run_dir
        self.on_step = on_step
        self.llm_retries = llm_retries

    def _decide(
        self, goal: str, obs: Observation, history: list[StepRecord], warning: str
    ) -> Action:
        last: Exception | None = None
        for attempt in range(self.llm_retries + 1):
            try:
                return self.policy.decide(goal, obs, history, warning)
            except (LLMError, ValueError) as exc:
                last = exc
                time.sleep(min(4.0, 0.5 * 2**attempt))
        raise LLMError(f"policy failed {self.llm_retries + 1} times: {last}")

    def run(self, goal: str, start_url: str) -> RunResult:
        if self.run_dir:
            self.run_dir.mkdir(parents=True, exist_ok=True)
        self.browser.goto(start_url)
        loops = LoopDetector()
        result = RunResult(goal, "max_steps", "")
        warning = ""
        for step in range(1, self.max_steps + 1):
            started = time.perf_counter()
            obs = self.browser.observe()
            if self.run_dir:
                self.browser.screenshot(self.run_dir / f"step-{step:02d}.png")
            try:
                action = self._decide(goal, obs, result.steps, warning)
            except LLMError as exc:
                result.status, result.answer = "error", str(exc)
                break
            warning = ""
            verdict = loops.check(obs, action)
            if verdict == "stuck":
                result.status = "stuck"
                result.answer = f"repeated {action.action} on an unchanged page; stopped"
                break
            if verdict == "warn":
                warning = (
                    "You repeated the same action on an unchanged page. It is not "
                    "working. Choose a different approach."
                )

            detail = {
                k: v
                for k, v in action.model_dump().items()
                if k in {"element_id", "text", "url"} and v not in ("", -1)
            }
            if action.action in ("done", "fail"):
                outcome = "finished"
            else:
                try:
                    outcome = execute(self.browser, action)
                except ActionFailed as exc:
                    outcome = f"ERROR: {exc}"
            record = StepRecord(
                step,
                obs.url,
                action.thought,
                action.action,
                detail,
                outcome,
                round(time.perf_counter() - started, 2),
            )
            result.steps.append(record)
            if self.on_step:
                self.on_step(record)
            if action.action == "done":
                result.status, result.answer = "done", action.answer
                break
            if action.action == "fail":
                result.status, result.answer = "gave_up", action.answer
                break
        if self.run_dir:
            (self.run_dir / "trace.json").write_text(result.to_json(), encoding="utf-8")
        return result
