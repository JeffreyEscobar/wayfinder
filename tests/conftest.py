import pytest


def _has_browser() -> bool:
    try:
        from wayfinder.browser import PlaywrightBrowser

        PlaywrightBrowser().close()
        return True
    except Exception:
        return False


HAS_BROWSER = _has_browser()


def pytest_collection_modifyitems(config, items):
    if HAS_BROWSER:
        return
    skip = pytest.mark.skip(reason="no Chromium/Chrome available for Playwright")
    for item in items:
        if "browser" in item.keywords:
            item.add_marker(skip)
