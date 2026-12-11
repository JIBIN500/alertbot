import os
import sys
import json
import time
import asyncio
import re

import requests
from playwright.async_api import async_playwright, TimeoutError as PWTimeout

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
DEBUG = os.environ.get("DEBUG", "false").lower() in ("1", "true", "yes")

PRODUCTS = [
    {
        "name": "Porsche 911 GT3 RS",
        "pid": "25045656",
        "keyword": "Porsche",
        "url": "https://www.firstcry.com/hot-wheels/hot-wheels-porsche-911-gt3-rs-die-cast-model-cyan/25045656/product-detail",
    },
    {
        "name": "McLaren F1",
        "pid": "25045642",
        "keyword": "McLaren",
        "url": "https://www.firstcry.com/hot-wheels/hot-wheels-mclaren-f1hw-fan-driven-series-die-cast-mode-royal-blue/25045642/product-detail",
    },
]

PINCODE = "680551"
STATE_FILE = "state.json"
SETTLE_TIMEOUT_MS = 25000
DOUBLE_CHECK_WAIT_MS = 20000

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


async def wait_for_settled(page):
    start = time.time()
    while (time.time() - start) * 1000 < SETTLE_TIMEOUT_MS:
        try:
            has_price = await page.locator("text=/₹/").first.is_visible(timeout=500)
        except Exception:
            has_price = False
        try:
            has_button = await page.locator("text=/ADD TO CART|NOTIFY ME/i").first.is_visible(timeout=500)
        except Exception:
            has_button = False
        if has_price and has_button:
            elapsed = (time.time() - start) * 1000
            diag(f"settled in {elapsed:.0f}ms")
            return True
        await page.wait_for_timeout(500)
    diag(f"did not settle within {SETTLE_TIMEOUT_MS}ms -> UNKNOWN")
    return False


async def read_identity(page, product):
    """Change 4: require span AND a second source (h1 or image alt)."""
    span_name = ""
    try:
        span_name = await page.inner_text("span.J14SB_42.cl_21")
    except Exception:
        pass

    h1_name = ""
    try:
        h1_name = await page.inner_text("h1")
    except Exception:
        pass

    alt_name = ""
    try:
        img = page.locator("img").filter(has_text=product["keyword"]).first
        if await img.count() > 0:
            alt_name = await img.get_attribute("alt") or ""
    except Exception:
        pass

    debug_log(f"identity span={span_name!r} h1={h1_name!r} alt={alt_name!r}")

    span_match = product["keyword"].lower() in span_name.lower() if span_name else False
    second_match = (product["keyword"].lower() in h1_name.lower() if h1_name else False) or \
                   (product["keyword"].lower() in alt_name.lower() if alt_name else False)

    return span_match and second_match


async def read_button_scoped(page, product):
    """Change 3: scope ADD TO CART / NOTIFY ME to the main buy box only."""
    # Scope to the buy box container near the price / product title
    try:
        buy_box = page.locator("div").filter(has_text=re.compile(r"ADD TO CART|NOTIFY ME", re.I)).first
    except Exception:
        buy_box = None

    if buy_box is None:
        return None

    try:
        if await buy_box.locator("text=ADD TO CART").first.is_visible(timeout=1000):
            return "ADD TO CART"
    except Exception:
        pass
    try:
        if await buy_box.locator("text=NOTIFY ME").first.is_visible(timeout=1000):
            return "NOTIFY ME"
    except Exception:
        pass
    return None


async def check_product(browser, product):
    pid = product["pid"]
    context = await browser.new_context(
        viewport={"width": 1366, "height": 900},
        locale="en-IN",
        timezone_id="Asia/Kolkata",
    )
    page = await context.new_page()

    captured = {
        "servicable": None,
        "servicable_pid": None,
        "button": None,
        "deliverable_from_ui": None,
        "delivery_checked": False,
    }

    async def on_response(response):
        url = response.url
        # Change 1: match checkdeliveryinfo first
        is_delivery = "checkdeliveryinfo" in url.lower()
        if not is_delivery and not any(k in url.lower() for k in ("product", "deliver", "servic")):
            return
        debug_log(f"resp {url} status={response.status} is_delivery={is_delivery}")
        try:
            body = await response.text()
        except Exception:
            return
        debug_log(f"body[:500]={body[:500]}")
        try:
            data = json.loads(body)
        except Exception:
            return
        sv = _find_key(data, "IsServicable")
        if sv is not None:
            captured["servicable"] = sv
            m = re.search(r'"(?:ProductId|PId|pid)"\s*:\s*"?(\d+)"?', body)
            if m:
                captured["servicable_pid"] = m.group(1)
            debug_log(f"servicable={sv} pid={captured['servicable_pid']}")

    page.on("response", on_response)

    try:
        await page.goto(product["url"], wait_until="domcontentloaded", timeout=30000)
        settled = await wait_for_settled(page)
        if not settled:
            return UNKNOWN

        # Change 4: identity after settled gate
        if not await read_identity(page, product):
            diag("identity mismatch -> UNAVAILABLE")
            return UNAVAILABLE

        # Change 2: UI pincode entry as primary, no guessed cookies
        if not await do_pincode_ui(page):
            diag("pincode UI step failed -> UNKNOWN")
            return UNKNOWN

        # DEBUG: log cookies right after pincode submit
        if DEBUG:
            cookies = await context.cookies()
            debug_log(f"cookies after pincode: {cookies}")

        # Wait for signals
        start = time.time()
        while (time.time() - start) * 1000 < SETTLE_TIMEOUT_MS:
            if captured["button"] is None:
                captured["button"] = await read_button_scoped(page, product)
            if captured["servicable"] is not None and captured["button"] is not None:
                break
            await page.wait_for_timeout(500)

        # Change 1: if checkdeliveryinfo never fired, say so and fall back
        if captured["servicable"] is None:
            diag("checkdeliveryinfo never fired; falling back to UI delivery text")
            ui_text = await read_ui_delivery(page)
            if ui_text is not None:
                captured["deliverable_from_ui"] = ui_text
                diag(f"UI delivery fallback: {ui_text}")
            else:
                diag("UI delivery unreadable -> UNKNOWN")
                return UNKNOWN

        # PID mismatch
        if captured["servicable_pid"] and captured["servicable_pid"] != pid:
            diag(f"servicable pid {captured['servicable_pid']} != {pid} -> UNAVAILABLE")
            return UNAVAILABLE

        # Decision
        sv = captured["servicable"]
        btn = captured["button"]
        ui_ok = captured["deliverable_from_ui"]

        debug_log(f"signals: servicable={sv} button={btn} ui_ok={ui_ok}")

        if btn is None:
            diag("button unreadable -> UNKNOWN")
            return UNKNOWN

        if btn != "ADD TO CART":
            diag(f"button={btn} -> UNAVAILABLE")
            return UNAVAILABLE

        deliverable = (sv is not None and sv > 0) or ui_ok is True
        if not deliverable:
            diag(f"not deliverable (sv={sv}, ui={ui_ok}) -> UNAVAILABLE")
            return UNAVAILABLE

        # Change 5: 20s re-check identity, button AND deliverability
        diag("first pass OK, waiting 20s for double check")
        await page.wait_for_timeout(DOUBLE_CHECK_WAIT_MS)

        if not await read_identity(page, product):
            diag("double check: identity mismatch -> UNAVAILABLE")
            return UNAVAILABLE

        btn2 = await read_button_scoped(page, product)
        if btn2 != "ADD TO CART":
            diag(f"double check: button={btn2} -> UNAVAILABLE")
            return UNAVAILABLE

        # Re-check deliverability: if servicable captured, re-verify; else re-read UI
        if captured["servicable"] is not None:
            if captured["servicable"] <= 0:
                diag("double check: servicable <= 0 -> UNAVAILABLE")
                return UNAVAILABLE
        else:
            ui2 = await read_ui_delivery(page)
            if ui2 is not True:
                diag(f"double check: UI delivery={ui2} -> UNAVAILABLE")
                return UNAVAILABLE

        diag("double check passed -> AVAILABLE")
        return AVAILABLE

    except PWTimeout:
        diag("timeout -> UNKNOWN")
        return UNKNOWN
    except Exception as e:
        diag(f"error {e} -> UNKNOWN")
        return UNKNOWN
    finally:
        await context.close()


async def do_pincode_ui(page):
    """Change 2: UI pincode entry as primary."""
    trigger_selectors = [
        'text=Check Delivery Details',
        'text=CHECK DELIVERY DETAILS',
        'div:has-text("Check Delivery")',
        'span:has-text("Check Delivery")',
        'text=Enter Pincode',
        'text=Select Delivery Location',
    ]
    for sel in trigger_selectors:
        try:
            loc = page.locator(sel).first
            if await loc.is_visible(timeout=2000):
                diag(f"clicking trigger {sel!r}")
                await loc.click()
                await page.wait_for_timeout(2000)
                break
        except Exception:
            pass

    selectors = [
        'input[placeholder*="incode"]',
        'input[placeholder*="PIN"]',
        'input[name*="pincode"]',
        'input[id*="pincode"]',
        'input[placeholder*="delivery"]',
    ]
    found_input = None
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if await loc.count() > 0:
                found_input = loc
                break
        except Exception:
            pass

    if found_input is None:
        diag("pincode input NOT found")
        return False

    try:
        await found_input.fill(PINCODE, force=True)
        diag(f"pincode {PINCODE} filled")
    except Exception as e:
        diag(f"pincode fill failed: {e}")
        return False

    # JS click fallback if hidden
    try:
        clicked = await page.evaluate(
            "() => { const b = document.querySelector('#pinSubmit'); if (!b) return false; b.click(); return true; }"
        )
        diag(f"#pinSubmit JS click -> {clicked}")
        if not clicked:
            clicked = await page.evaluate(
                """
                () => {
                    const btns = document.querySelectorAll('button');
                    for (const b of btns) {
                        if (b.textContent.includes('CHECK') || b.textContent.includes('APPLY')) {
                            b.click();
                            return true;
                        }
                    }
                    return false;
                }
                """
            )
            diag(f"fallback JS click -> {clicked}")
    except Exception as e:
        diag(f"JS click failed: {e}")
        return False

    await page.wait_for_timeout(5000)
    return True


async def read_ui_delivery(page):
    """Fallback: read visible delivery text. Returns True (ok), False (not ok), None (unreadable)."""
    try:
        body = (await page.inner_text("body")).lower()
    except Exception:
        return None
    if "not deliverable" in body or "not available for delivery" in body:
        return False
    if "delivery by" in body or "deliverable" in body or "get it by" in body:
        return True
    return None


def _find_key(obj, key):
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            r = _find_key(v, key)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_key(v, key)
            if r is not None:
                return r
    return None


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

    for prod in PRODUCTS:
        pid = prod["pid"]
        res = results.get(pid, UNKNOWN)
        prev = state.get(pid)
        if res == UNKNOWN:
            diag(f"{prod['name']}: UNKNOWN -> state unchanged")
            continue
        if res == AVAILABLE:
            if prev == "available":
                diag(f"{prod['name']}: already available -> no alert")
            else:
                ok = send_telegram(f"IN STOCK: {prod['name']}\n{prod['url']}")
                if ok:
                    state[pid] = "available"
                    diag(f"{prod['name']}: alerted")
                else:
                    diag(f"{prod['name']}: telegram failed, state unchanged")
        else:
            state[pid] = "unavailable"
            diag(f"{prod['name']}: state=unavailable")

    save_state(state)
    diag(f"saved state: {state}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main_async()))
