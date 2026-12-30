"""Local Playwright Chromium RPA Bridge (browsers stored in d:\\Aru\\browsers)."""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from aru.config import BROWSERS_DIR, EXPORTS_DIR


class BrowserBridge:
    """Headless/headed local Chromium automation without cloud browser APIs."""

    def __init__(self, browsers_dir: Path = BROWSERS_DIR) -> None:
        self.browsers_dir = Path(browsers_dir)
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(self.browsers_dir)

    def status(self) -> dict[str, Any]:
        installed = self.browsers_dir.exists() and any(self.browsers_dir.iterdir())
        return {
            "browsers_dir": str(self.browsers_dir),
            "chromium_installed": installed,
        }

    def inspect_page(self, url: str, capture_screenshot: bool = True) -> dict[str, Any]:
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        try:
            from playwright.sync_api import sync_playwright

            EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
            shot = EXPORTS_DIR / f"browser_{int(time.time())}.png"
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": 1366, "height": 840})
                page.goto(url, wait_until="domcontentloaded", timeout=25000)
                title = page.title()
                text = page.inner_text("body")[:4000]
                if capture_screenshot:
                    page.screenshot(path=str(shot), full_page=False)
                browser.close()
            return {
                "ok": True,
                "url": url,
                "title": title,
                "text": text,
                "screenshot_path": str(shot) if capture_screenshot else None,
            }
        except Exception as exc:
            return {"ok": False, "url": url, "error": str(exc)}
