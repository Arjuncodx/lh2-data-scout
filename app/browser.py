"""Check 1: open a real website in Chromium and take a screenshot."""

import base64

import psutil
from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import async_playwright

from app.resources import MB, ResourceSampler

# Fixed choices, so the test endpoint can never be pointed at a private address.
SITES = {"simple": "https://example.com", "heavy": "https://stripe.com"}
SKIPPED = {"media", "font"}


async def _skip_heavy_files(route):
    if route.request.resource_type in SKIPPED:
        await route.abort()
    else:
        await route.continue_()


async def screenshot_site(site: str) -> dict:
    with ResourceSampler() as used:
        async with async_playwright() as playwright:
            # /dev/shm is tiny in most containers; without this flag big pages crash Chromium.
            browser = await playwright.chromium.launch(args=["--disable-dev-shm-usage"])
            try:
                page = await browser.new_page(viewport={"width": 1024, "height": 640})
                await page.route("**/*", _skip_heavy_files)
                response = await page.goto(
                    SITES[site], wait_until="domcontentloaded", timeout=45_000
                )
                try:
                    await page.wait_for_load_state("networkidle", timeout=5_000)
                except PlaywrightTimeout:
                    pass  # Busy sites never go quiet; the page is already usable.
                title = await page.title()
                image = await page.screenshot(type="jpeg", quality=50)
            finally:
                await browser.close()
    status = response.status if response else None
    return {
        "ok": status is not None and status < 400 and image.startswith(b"\xff\xd8"),
        "url": SITES[site],
        "http_status": status,
        "title": title,
        "peak_memory_mb": round(used.peak_memory_mb),
        "machine_memory_mb": round(psutil.virtual_memory().total / MB),
        "cpu_seconds": round(used.cpu_seconds, 2),
        "wall_seconds": round(used.wall_seconds, 2),
        "screenshot_bytes": len(image),
        "screenshot_base64": base64.b64encode(image).decode(),
    }
