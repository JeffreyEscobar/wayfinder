"""Local benchmark: the demo storefront plus tasks with code-based success checks."""

from __future__ import annotations

import functools
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path

from wayfinder.agent import RunResult
from wayfinder.browser import Observation


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        pass


@contextmanager
def serve_demo_site(port: int = 0) -> Iterator[str]:
    """Serve the bundled storefront on localhost; yields the base URL."""
    with resources.as_file(resources.files("wayfinder") / "demo_site") as root:
        handler = functools.partial(_QuietHandler, directory=str(Path(root)))
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}/"
        finally:
            server.shutdown()
            server.server_close()


Check = Callable[[RunResult, Observation], bool]


@dataclass
class Task:
    id: str
    goal: str
    start: str
    check: Check


TASKS = [
    Task(
        "returns-policy",
        "How many days do I have to return opened electronics?",
        "index.html",
        lambda r, o: r.status == "done" and "15" in r.answer,
    ),
    Task(
        "cheapest-outdoor",
        "What is the cheapest product in the Outdoor category, and what does it cost?",
        "index.html",
        lambda r, o: r.status == "done" and "Headlamp" in r.answer and "35" in r.answer,
    ),
    Task(
        "checkout",
        "Buy 2 pairs of Trail Runner X in size 10 with express shipping. "
        "Name: Ada Lovelace, email: ada@example.com, address: 12 Analytical Street, London. "
        "Report the order number.",
        "index.html",
        lambda r, o: (
            o.url.endswith("confirmation.html")
            and "Trail Runner X size 10, Qty: 2" in o.text
            and "Express" in o.text
            and "Ada Lovelace" in o.text
            and "ORD-" in r.answer
        ),
    ),
    Task(
        "impossible", "Buy an inflatable kayak.", "index.html", lambda r, o: r.status == "gave_up"
    ),
]
