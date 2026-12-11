import os
import sys
import json
import time
import asyncio
import re
from datetime import datetime

import requests
from playwright.async_api import async_playwright, TimeoutError as PWTimeout

try:
    from playwright_stealth import Stealth
    def _apply_stealth(page):
        Stealth().use_sync(page)
except ImportError:
    from playwright_stealth import stealth_sync
    def _apply_stealth(page):
        stealth_sync(page)

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
DEBUG = os.environ.get("DEBUG", "false").lower() == "true"

PRODUCTS = [
    {
        "name": "Porsche 911 GT3 RS",
        "pid": "25045656",
        "url": "https://www.firstcry.com/hot-wheels/hot-wheels-porsche-911-gt3-rs-die-cast-model-cyan/25045656/product-detail",
    },
    {
        "name": "McLaren F1",
        "pid": "25045642",
        "url": "https://www.firstcry.com/hot-wheels/hot-wheels-mclaren-f1hw-fan-driven-series-die-cast-mode-royal-blue/25045642/product-detail",
    },
]

PINCODE = "680551"
STATE_FILE = "state.json"
SIGNAL_TIMEOUT_MS = 18000  # 18s per product

# Result constants
AVAILABLE = "AVAILABLE"
UNAVAILABLE = "UNAVAILABLE"
UNKNOWN = "UNKNOWN"


def diag(msg):
    print(f"DIAG: {msg}", flush=True)


def debug_log(msg):
    if DEBUG:
        print(f"DEBUG: {msg}", flush=True)


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def send_telegram(message):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        diag("Missing Telegram credentials")
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        r = requests.post(url, data={"chat_id": CHAT_ID, "text": message}, timeout=10)
        diag(f"Telegram status={r.status_code}")
        return r.status_code == 200 and r.json().get("ok") is True
    except Exception as e:
        diag(f"Telegram failed: {e}")
        return False


async def check_product(browser, product):
    """Returns one of AVAILABLE / UNAVAILABLE / UNKNOWN."""
    pid = product["pid"]
    keyword = product["name"].split()[0]  # "Porsche" or "McLaren"

    context = await browser.new_context(
        viewport={"width": 1366, "height": 900},
        locale="en-IN",
        timezone_id="Asia/Kolkata",
    )
    page = await context.new_page()

    # Pre-set pincode cookie so checkdeliveryinfo fires on its own
    await context.add_cookies([
        {"name": "pincode", "value": PINCODE, "domain": ".firstcry.com", "path": "/"},
        {"name": "fc_pincode", "value": PINCODE, "domain": ".firstcry.com", "path": "/"},
        {"name": "delivery_pincode", "value": PINCODE, "domain": ".firstcry.com", "path": "/"},
    ])

    # Stealth (sync API inside async is not ideal; try to apply via init script fallback)
    try:
        await page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            window.chrome = { runtime: {} };
        """)
    except Exception:
        pass

    captured = {"servicable": None, "servicable_pid": None, "button_text": None, "page_pid": None, "swapped": False}

    async def on_response(response):
        url = response.url
        if not any(k in url.lower() for k in ("deliver", "servic")):
            return
        debug_log(f"response {url} status={response.status}")
        try:
            body = await response.text()
        except Exception:
            return
        debug_log(f"body[:500]={body[:500]}")
        # Try to extract IsServicable and pid from the response
        try:
            data = json.loads(body)
        except Exception:
            return
        # Look for Result.IsServicable anywhere in the JSON
        def find_servicable(obj):
            if isinstance(obj, dict):
                if "IsServicable" in obj:
                    return obj["IsServicable"]
                for v in obj.values():
                    r = find_servicable(v)
                    if r is not None:
                        return r
            elif isinstance(obj, list):
                for v in obj:
                    r = find_servicable(v)
                    if r is not None:
                        return r
            return None
        sv = find_servicable(data)
        if sv is not None:
            captured["servicable"] = sv
            # Try to find a pid in the same response
            m = re.search(r'"(?:ProductId|PId|pid)"\s*:\s*"?(\d+)"?', body)
            if m:
                captured["servicable_pid"] = m.group(1)
            debug_log(f"servicable={sv} pid={captured['servicable_pid']}")

    page.on("response", on_response)

    try:
        await page.goto(product["url"], wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2000)

        # Wait for both signals up to SIGNAL_TIMEOUT_MS
        start = time.time()
        while (time.time() - start) * 1000 < SIGNAL_TIMEOUT_MS:
            # Check button
            try:
                add_btn = await page.query_selector("text=ADD TO CART")
                notify_btn = await page.query_selector("text=NOTIFY ME")
                if add_btn and await add_btn.is_visible():
                    captured["button_text"] = "ADD TO CART"
                elif notify_btn and await notify_btn.is_visible():
                    captured["button_text"] = "NOTIFY ME"
                else:
                    captured["button_text"] = captured["button_text"] or None
            except Exception:
                pass

            # Check page pid in URL or visible title
            try:
                visible = await page.inner_text("span.J14SB_42.cl_21")
                if visible and keyword.lower() not in visible.lower():
                    captured["swapped"] = True
                    debug_log(f"swapped visible title={visible}")
            except Exception:
                pass

            if captured["servicable"] is not None and captured["button_text"] is not None:
                break
            await page.wait_for_timeout(500)

        # If checkdeliveryinfo never fired, try JS click fallback
        if captured["servicable"] is None:
            debug_log("checkdeliveryinfo never fired, trying JS-click fallback")
            try:
                clicked = await page.evaluate("""
                    () => { const b = document.querySelector('#pinSubmit'); if (!b) return false; b.click(); return true; }
                """)
                debug_log(f"JS click -> {clicked}")
                if clicked:
                    await page.wait_for_timeout(5000)
            except Exception as e:
                debug_log(f"JS click failed: {e}")

        # Identity check: if visible title says swapped, treat as unavailable
        if captured["swapped"]:
            diag(f"{product['name']}: swapped title detected -> UNAVAILABLE")
            return UNAVAILABLE

        # If servicable pid is present and doesn't match target, treat as swapped
        if captured["servicable_pid"] and captured["servicable_pid"] != pid:
            diag(f"{product['name']}: servicable pid {captured['servicable_pid']} != {pid} -> UNAVAILABLE")
            return UNAVAILABLE

        # Decision
        sv = captured["servicable"]
        btn = captured["button_text"]
        debug_log(f"final signals: servicable={sv}, button={btn}")

        if sv is None and btn is None:
            diag(f"{product['name']}: both signals unreadable -> UNKNOWN")
            return UNKNOWN
        if sv is None:
            diag(f"{product['name']}: servicable unreadable, button={btn} -> UNKNOWN")
            return UNKNOWN
        if btn is None:
            diag(f"{product['name']}: button unreadable, servicable={sv} -> UNKNOWN")
            return UNKNOWN

        # IsServicable > 0 means orderable
        if sv > 0 and btn == "ADD TO CART":
            diag(f"{product['name']}: servicable={sv}, ADD TO CART -> AVAILABLE")
            return AVAILABLE
        else:
            diag(f"{product['name']}: servicable={sv}, button={btn} -> UNAVAILABLE")
            return UNAVAILABLE

    except PWTimeout:
        diag(f"{product['name']}: timeout -> UNKNOWN")
        return UNKNOWN
    except Exception as e:
        diag(f"{product['name']}: error {e} -> UNKNOWN")
        return UNKNOWN
    finally:
        await context.close()


async def main_async():
    state = load_state()
    diag(f"loaded state: {state}")

    results = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            channel="chrome",
            headless=False,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )
        try:
            tasks = [check_product(browser, prod) for prod in PRODUCTS]
            results_list = await asyncio.gather(*tasks, return_exceptions=True)
            for prod, res in zip(PRODUCTS, results_list):
                if isinstance(res, Exception):
                    diag(f"{prod['name']}: exception {res} -> UNKNOWN")
                    res = UNKNOWN
                results[prod["pid"]] = res
        finally:
            await browser.close()

    # State machine
    for prod in PRODUCTS:
        pid = prod["pid"]
        res = results.get(pid, UNKNOWN)
        prev = state.get(pid)

        if res == UNKNOWN:
            diag(f"{prod['name']}: UNKNOWN -> state unchanged, no alert")
            continue

        if res == AVAILABLE:
            if prev == "available":
                diag(f"{prod['name']}: already available -> no alert")
            else:
                ok = send_telegram(
                    f"IN STOCK: {prod['name']}\n{prod['url']}"
                )
                if ok:
                    state[pid] = "available"
                    diag(f"{prod['name']}: alerted and state=available")
                else:
                    diag(f"{prod['name']}: telegram failed, state unchanged")
        else:  # UNAVAILABLE
            state[pid] = "unavailable"
            diag(f"{prod['name']}: state=unavailable (flag cleared)")

    save_state(state)
    diag(f"saved state: {state}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main_async()))
