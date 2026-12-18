# wayfinder

[![CI](https://github.com/JeffreyEscobar/wayfinder/actions/workflows/ci.yml/badge.svg)](https://github.com/JeffreyEscobar/wayfinder/actions/workflows/ci.yml)

A browser agent. Give it a goal in plain English and it clicks, types and navigates through web pages until the goal is met, or until it can show the goal can't be met.

![wayfinder buying shoes on the demo store](docs/demo.gif)

The recording is the full checkout task from the benchmark, run in a real Chrome. To keep it reproducible without an API key, a scripted policy stands in for Claude; the browser, the observation step, the action layer and the screenshots are the same code a live run uses.

```
loop (max 25 steps):
  observe  -> URL, visible text, numbered interactive elements ([7] button "Add to cart")
  decide   -> Claude returns one structured action: click | type | select | navigate | scroll | back | done | fail
  act      -> Playwright runs it; errors go back to the model as the next observation
```

## Quick start

```bash
git clone https://github.com/JeffreyEscobar/wayfinder.git && cd wayfinder
make install    # venv + package + Playwright Chromium (falls back to a local Google Chrome)
make test       # 10 tests, including two that drive a real browser; no API key
make serve      # click around the demo store yourself
```

Live runs call Claude (`claude-opus-5-5`). Sign in with `ant auth login` (or set `ANTHROPIC_API_KEY`), then:

```bash
wayfinder run "Find the return window for opened electronics" --headed
wayfinder bench
wayfinder run "..." --start-url https://example.com   # any site, not only the demo store
```

## How it works

Each step the page is reduced to text and a numbered list of interactive elements. The numbers are written into the DOM as `data-wp-id`, so "click 7" always maps to exactly one element, even after the page re-renders. The model answers with one action, validated against a Pydantic schema. A screenshot is saved for every step, and the whole run goes to `trace.json`.

**Guards.**

- A step budget (25 by default).
- Action errors go back to the model instead of crashing the run. "Another element is covering it" is how the agent learns to close the cookie banner.
- A loop detector warns the model when it repeats the same action on an unchanged page, and stops the run as `stuck` if it keeps doing it.
- Policy calls that fail are retried with backoff.

## Benchmark

`wayfinder bench` runs four tasks against a bundled storefront served on localhost, so results repeat run to run. Each task is scored by code that checks the final page and answer, not by the agent saying it succeeded.

| Task | Checked by code |
|---|---|
| Return window for opened electronics | answer contains "15" (the text sits inside a collapsed FAQ) |
| Cheapest Outdoor product and its price | answer names the headlamp and $35 |
| Full checkout: 2 pairs, size 10, express, shipping details | confirmation page shows the right item, quantity, shipping and name; answer has the order number |
| Buy a kayak (the store doesn't sell one) | agent must give up, not invent a purchase |

Live result with `claude-opus-5-5` (December 2026, `--max-steps 15`): 4 of 4 passed in 51 seconds, for about 31.6k input and 2.2k output tokens (roughly $0.17).

| Task | Status | Steps |
|---|---|---|
| returns-policy | done, verified | 4 |
| cheapest-outdoor | done, verified | 3 |
| checkout | done, verified | 14 |
| impossible | gave up, verified | 4 |

The store pushes back a little. A cookie overlay blocks every click until it is dismissed, size is required before add-to-cart works, quantity is capped at 5, and checkout validates the email.

## Layout

```
src/wayfinder/browser.py    Playwright wrapper: observe the page, number elements, run actions
src/wayfinder/agent.py      the observe/decide/act loop, loop detector, step budget, traces
src/wayfinder/bench.py      demo-store server and the four scored tasks
src/wayfinder/demo_site/    the storefront (plain HTML and JS)
src/wayfinder/llm.py        Claude client: structured output, refusal fallback, token counts
```

Set `WAYFINDER_CHANNEL=chrome` to force the installed Google Chrome instead of Playwright's Chromium.

Python 3.11+, Playwright, Anthropic SDK, Pydantic, Typer, Rich. MIT license.
