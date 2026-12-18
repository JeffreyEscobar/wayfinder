import re

import pytest

from wayfinder.agent import Action, LoopDetector, WebAgent
from wayfinder.bench import TASKS, serve_demo_site
from wayfinder.browser import ActionFailed, Element, Observation
from wayfinder.llm import LLMError


def act(kind, element_id=-1, text="", url="", submit=False, answer="", thought="t"):
    return Action(
        thought=thought,
        action=kind,
        element_id=element_id,
        text=text,
        url=url,
        submit=submit,
        answer=answer,
    )


class FakeBrowser:
    def __init__(self):
        self.url = "http://x/"
        self.fail_clicks = 0
        self.actions = []

    def goto(self, url):
        self.url = url

    def observe(self):
        return Observation(self.url, "t", "page", [Element(1, "button", text="Go")])

    def click(self, element_id):
        self.actions.append(("click", element_id))
        if self.fail_clicks:
            self.fail_clicks -= 1
            raise ActionFailed("another element is covering it")

    def type(self, *a):
        self.actions.append(("type", *a))

    def select(self, *a):
        self.actions.append(("select", *a))

    def scroll(self, d):
        pass

    def back(self):
        pass

    def screenshot(self, path):
        pass

    def close(self):
        pass


class ListPolicy:
    def __init__(self, actions):
        self.actions = list(actions)
        self.seen = []

    def decide(self, goal, obs, history, warning):
        self.seen.append((history[-1].result if history else None, warning))
        a = self.actions.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def test_action_errors_are_fed_back_to_the_policy():
    b = FakeBrowser()
    b.fail_clicks = 1
    policy = ListPolicy([act("click", 1), act("click", 1), act("done", answer="ok")])
    result = WebAgent(b, policy).run("g", "http://x/")
    assert result.status == "done"
    assert policy.seen[1][0].startswith("ERROR: another element")


def test_loop_detection_warns_then_stops():
    b = FakeBrowser()
    policy = ListPolicy([act("click", 1)] * 20)
    result = WebAgent(b, policy, max_steps=20).run("g", "http://x/")
    assert result.status == "stuck"
    assert any("repeated the same action" in w for _, w in policy.seen)


def test_step_budget_and_policy_errors():
    b = FakeBrowser()
    assert WebAgent(b, ListPolicy([act("scroll", text="down")] * 3), max_steps=2).run(
        "g", "http://x/"
    ).status in {"max_steps", "stuck"}
    errs = ListPolicy([LLMError("down")] * 3)
    agent = WebAgent(b, errs, llm_retries=2)
    assert agent.run("g", "http://x/").status == "error"


def test_loop_detector_resets_on_page_change():
    d = LoopDetector(repeat_limit=2)
    a = act("click", 1)
    o1 = Observation("u1", "t", "a", [])
    o2 = Observation("u2", "t", "b", [])
    assert d.check(o1, a) == "ok"
    assert d.check(o2, a) == "ok"
    assert d.check(o1, a) == "warn"


# --------------------------------------------------------------- real browser


class ScriptedShopper:
    """Finds elements by visible text the way a model would, for an end-to-end
    run of the checkout task without an API key."""

    def __init__(self):
        self.plan = [
            ("click", "Accept all"),
            ("click", "Footwear"),
            ("click", "Trail Runner X"),
            ("select", "Size", "10"),
            ("type", "Quantity", "2"),
            ("click", "Add to cart"),
            ("click", "View cart"),
            ("click", "Proceed to checkout"),
            ("type", "Full name", "Ada Lovelace"),
            ("type", "Email", "ada@example.com"),
            ("type", "Street address", "12 Analytical Street, London"),
            ("select", "Shipping", "Express"),
            ("click", "Place order"),
        ]

    def decide(self, goal, obs, history, warning):
        if not self.plan:
            number = re.search(r"ORD-\d+", obs.text)
            return act("done", answer=number.group(0) if number else "no order")
        kind, needle, *rest = self.plan.pop(0)
        el = next(e for e in obs.elements if needle in (e.text + e.label))
        return act(kind, el.id, text=rest[0] if rest else "")


@pytest.mark.browser
def test_checkout_end_to_end_in_real_browser(tmp_path):
    from wayfinder.browser import PlaywrightBrowser

    task = next(t for t in TASKS if t.id == "checkout")
    with serve_demo_site() as base:
        browser = PlaywrightBrowser()
        try:
            result = WebAgent(browser, ScriptedShopper(), run_dir=tmp_path).run(
                task.goal, base + "index.html"
            )
            assert result.status == "done", result.steps
            assert task.check(result, browser.observe())
        finally:
            browser.close()
    assert (tmp_path / "trace.json").exists()
    assert (tmp_path / "step-01.png").exists()


@pytest.mark.browser
def test_cookie_overlay_blocks_clicks_until_dismissed():
    from wayfinder.browser import PlaywrightBrowser

    with serve_demo_site() as base:
        browser = PlaywrightBrowser(action_timeout_ms=1500)
        try:
            browser.goto(base + "index.html")
            obs = browser.observe()
            link = next(e for e in obs.elements if e.text == "Help")
            with pytest.raises(ActionFailed, match="covering"):
                browser.click(link.id)
            accept = next(e for e in obs.elements if e.text == "Accept all")
            browser.click(accept.id)
            obs = browser.observe()
            browser.click(next(e for e in obs.elements if e.text == "Help").id)
            browser.click(
                next(e for e in browser.observe().elements if e.text == "Returns and refunds").id
            )
            assert "within 15 days" in browser.observe().text
        finally:
            browser.close()
