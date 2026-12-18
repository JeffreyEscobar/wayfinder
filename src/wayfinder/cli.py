from __future__ import annotations

import time
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from wayfinder.agent import LLMPolicy, StepRecord, WebAgent
from wayfinder.bench import TASKS, serve_demo_site
from wayfinder.browser import PlaywrightBrowser

app = typer.Typer(
    help="wayfinder: give it a goal, it browses until the goal is met.", no_args_is_help=True
)
console = Console()


def _print_step(s: StepRecord) -> None:
    color = "red" if s.result.startswith("ERROR") else "cyan"
    console.print(f"[bold]{s.step:>2}[/] [{color}]{s.action}[/] {s.detail or ''} -> {s.result}")
    console.print(f"   [dim]{s.thought}[/]")


@app.command()
def run(
    goal: str,
    start_url: str = typer.Option(None, help="Defaults to the bundled demo store"),
    headed: bool = typer.Option(False, help="Show the browser window"),
    max_steps: int = typer.Option(25),
    out_dir: Path = typer.Option(Path("runs")),
) -> None:
    """Pursue a goal in a real browser (needs Claude credentials)."""
    from wayfinder.llm import ClaudeLLM

    llm = ClaudeLLM()
    run_dir = out_dir / time.strftime("pilot-%Y%m%d-%H%M%S")
    with serve_demo_site() as base:
        browser = PlaywrightBrowser(headless=not headed)
        try:
            agent = WebAgent(browser, LLMPolicy(llm), max_steps, run_dir, _print_step)
            result = agent.run(goal, start_url or base + "index.html")
        finally:
            browser.close()
    console.print(f"\n[bold]{result.status}[/]: {result.answer}")
    console.print(
        f"[dim]{len(result.steps)} steps, {llm.usage.calls} model calls, "
        f"screenshots and trace in {run_dir}[/]"
    )


@app.command()
def bench(
    headed: bool = typer.Option(False),
    max_steps: int = typer.Option(25),
    only: str = typer.Option("", help="Comma-separated task ids"),
    out_dir: Path = typer.Option(Path("runs")),
) -> None:
    """Run every demo-store task and score it with code, not with the agent's opinion."""
    from wayfinder.llm import ClaudeLLM

    tasks = [t for t in TASKS if not only or t.id in only.split(",")]
    table = Table(title="wayfinder benchmark")
    for col in ("task", "agent status", "verified", "steps", "answer"):
        table.add_column(col)
    passed = 0
    stamp = time.strftime("bench-%Y%m%d-%H%M%S")
    with serve_demo_site() as base:
        for task in tasks:
            llm = ClaudeLLM()
            browser = PlaywrightBrowser(headless=not headed)
            try:
                console.rule(task.id)
                agent = WebAgent(
                    browser, LLMPolicy(llm), max_steps, out_dir / stamp / task.id, _print_step
                )
                result = agent.run(task.goal, base + task.start)
                result.verified = task.check(result, browser.observe())
            finally:
                browser.close()
            passed += bool(result.verified)
            table.add_row(
                task.id,
                result.status,
                "PASS" if result.verified else "FAIL",
                str(len(result.steps)),
                result.answer[:70],
            )
    console.print(table)
    console.print(f"[bold]{passed}/{len(tasks)} tasks verified[/]")


@app.command("serve")
def serve(port: int = typer.Option(8765)) -> None:
    """Serve the demo store so you can click around it yourself."""
    with serve_demo_site(port) as base:
        console.print(f"demo store at {base}index.html (Ctrl+C to stop)")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    app()
