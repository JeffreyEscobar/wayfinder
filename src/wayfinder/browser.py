"""Browser control and page observation (Playwright).

The agent never sees raw HTML. Each step the page is reduced to:
  * URL and title
  * the visible text (trimmed)
  * a numbered list of visible interactive elements, e.g. ``[7] button "Add to cart"``

The numbers are written onto the DOM as ``data-wp-id`` so an action like
``click 7`` maps back to exactly one element, even after the model's reasoning.
"""

from __future__ import annotations

import contextlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

_OBSERVE_JS = r"""
(maxText) => {
  document.querySelectorAll('[data-wp-id]').forEach(e => e.removeAttribute('data-wp-id'));
  const sel = 'a[href], button, input, select, textarea, summary, [role=button], [role=link], [onclick]';
  const out = [];
  let n = 0;
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    if (r.width === 0 || r.height === 0 || st.visibility === 'hidden' || st.display === 'none') continue;
    if (el.type === 'hidden' || el.closest('[hidden]')) continue;
    n += 1;
    el.setAttribute('data-wp-id', String(n));
    const label = el.labels && el.labels[0] ? el.labels[0].innerText.trim() : '';
    out.push({
      id: n,
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || '',
      text: (el.innerText || el.value || '').trim().slice(0, 80),
      label: label.slice(0, 60),
      name: el.getAttribute('name') || '',
      placeholder: el.getAttribute('placeholder') || '',
      href: el.getAttribute('href') || '',
      value: el.tagName === 'SELECT' ? el.value : (el.value || ''),
      options: el.tagName === 'SELECT' ? [...el.options].map(o => o.text).slice(0, 15) : [],
      in_view: r.top < innerHeight && r.bottom > 0,
    });
  }
  return { elements: out, text: document.body.innerText.slice(0, maxText) };
}
"""


@dataclass
class Element:
    id: int
    tag: str
    type: str = ""
    text: str = ""
    label: str = ""
    name: str = ""
    placeholder: str = ""
    href: str = ""
    value: str = ""
    options: list[str] = field(default_factory=list)
    in_view: bool = True

    def describe(self) -> str:
        kind = f"{self.tag}[{self.type}]" if self.type else self.tag
        bits = [f"[{self.id}] {kind}"]
        for key in ("text", "label", "placeholder", "name"):
            val = getattr(self, key)
            if val and val not in " ".join(bits):
                bits.append(f'{key}="{val}"')
        if self.tag in {"input", "textarea", "select"} and self.value:
            bits.append(f'value="{self.value}"')
        if self.options:
            bits.append("options=" + "|".join(self.options))
        if self.href and self.tag == "a":
            bits.append(f"-> {self.href}")
        if not self.in_view:
            bits.append("(scroll to see)")
        return " ".join(bits)


@dataclass
class Observation:
    url: str
    title: str
    text: str
    elements: list[Element]

    def fingerprint(self) -> str:
        return f"{self.url}|{hash(self.text)}|{len(self.elements)}"

    def render(self, max_elements: int = 80) -> str:
        lines = [
            f"URL: {self.url}",
            f"Title: {self.title}",
            "",
            "Visible text:",
            self.text,
            "",
            "Interactive elements:",
        ]
        lines += [e.describe() for e in self.elements[:max_elements]]
        if len(self.elements) > max_elements:
            lines.append(f"... {len(self.elements) - max_elements} more (scroll to reveal)")
        return "\n".join(lines)


class ActionFailed(RuntimeError):
    pass


class Browser(Protocol):
    def goto(self, url: str) -> None: ...
    def observe(self) -> Observation: ...
    def click(self, element_id: int) -> None: ...
    def type(self, element_id: int, text: str, submit: bool) -> None: ...
    def select(self, element_id: int, option: str) -> None: ...
    def scroll(self, direction: str) -> None: ...
    def back(self) -> None: ...
    def screenshot(self, path: Path) -> None: ...
    def close(self) -> None: ...


class PlaywrightBrowser:
    """Synchronous Playwright wrapper.

    Uses Playwright's bundled Chromium; if that is not installed it falls back to
    a local Google Chrome (``WAYFINDER_CHANNEL=chrome`` forces that).
    """

    def __init__(
        self,
        headless: bool = True,
        max_text: int = 3000,
        viewport: tuple[int, int] = (1280, 900),
        action_timeout_ms: int = 5000,
    ) -> None:
        from playwright.sync_api import Error, sync_playwright

        self._pw = sync_playwright().start()
        channel = os.environ.get("WAYFINDER_CHANNEL")
        try:
            self._browser = self._pw.chromium.launch(headless=headless, channel=channel)
        except Error:
            if channel:
                raise
            self._browser = self._pw.chromium.launch(headless=headless, channel="chrome")
        self._ctx = self._browser.new_context(
            viewport={"width": viewport[0], "height": viewport[1]}
        )
        self.page = self._ctx.new_page()
        self.page.set_default_timeout(action_timeout_ms)
        self.max_text = max_text

    def _settle(self) -> None:
        with contextlib.suppress(Exception):
            self.page.wait_for_load_state("domcontentloaded", timeout=5000)

    def _el(self, element_id: int):
        loc = self.page.locator(f'[data-wp-id="{element_id}"]')
        if loc.count() == 0:
            raise ActionFailed(f"no element with id {element_id} on the current page")
        return loc.first

    def _guard(self, fn) -> None:
        from playwright.sync_api import Error

        try:
            fn()
        except Error as exc:
            msg = str(exc).splitlines()[0]
            if "intercepts pointer events" in str(exc):
                msg = "another element (an overlay or popup?) is covering it"
            raise ActionFailed(msg) from exc
        self._settle()

    def goto(self, url: str) -> None:
        self._guard(lambda: self.page.goto(url))

    def observe(self) -> Observation:
        data: dict[str, Any] = self.page.evaluate(_OBSERVE_JS, self.max_text)
        return Observation(
            self.page.url, self.page.title(), data["text"], [Element(**e) for e in data["elements"]]
        )

    def click(self, element_id: int) -> None:
        self._guard(lambda: self._el(element_id).click())

    def type(self, element_id: int, text: str, submit: bool) -> None:
        def run() -> None:
            el = self._el(element_id)
            el.fill(text)
            if submit:
                el.press("Enter")

        self._guard(run)

    def select(self, element_id: int, option: str) -> None:
        def run() -> None:
            el = self._el(element_id)
            labels: list[str] = el.evaluate("e => e.options ? [...e.options].map(o => o.text) : []")
            want = option.strip().lower()
            match = next((x for x in labels if x.strip().lower() == want), None) or next(
                (x for x in labels if want and want in x.lower()), None
            )
            if match is None:
                raise ActionFailed(f"no option matching {option!r}; options are {labels}")
            el.select_option(label=match)

        self._guard(run)

    def scroll(self, direction: str) -> None:
        dy = -700 if direction == "up" else 700
        self.page.mouse.wheel(0, dy)

    def back(self) -> None:
        self._guard(lambda: self.page.go_back())

    def screenshot(self, path: Path) -> None:
        self.page.screenshot(path=str(path))

    def close(self) -> None:
        self._ctx.close()
        self._browser.close()
        self._pw.stop()
