import os
import sys
import json
import time

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

try:
    from playwright_stealth import Stealth
    _apply_stealth = lambda page: Stealth().use_sync(page)
except ImportError:
    from playwright_stealth import stealth_sync
    _apply_stealth = lambda page: stealth_sync(page)

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")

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
TITLE_SELECTOR = "span.J14SB_42.cl_21"
STATE_FILE = "state.json"

SETTLE_SECONDS = 15
POLL_ROUNDS = 20
POLL_INTERVAL = 3


def diag(msg):
    print(f"DIAG: {msg}", flush=True)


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
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        r = requests.post(url, data={"chat_id": CHAT_ID, "text": message}, timeout=10)
        diag(f"Telegram response status={r.status_code} body={r.text[:200]}")
    except Exception as e:
        diag(f"Telegram failed: {e}")


def get_visible_product_name(page):
    try:
        el = page.locator(TITLE_SELECTOR).first
        if el.is_visible(timeout=2000):
            return el.inner_text().strip()
        return ""
    except Exception as e:
        diag(f"Could not read visible product name: {e}")
        return ""


def poll_stable(page, keyword, label):
    for i in range(1, POLL_ROUNDS + 1):
        name = get_visible_product_name(page)
        diag(f"[{label}] poll {i}/{POLL_ROUNDS}: name={name!r}")
        if not name:
            diag(f"[{label}] title missing/not visible -> ABORT")
            return False
        if keyword.lower() not in name.lower():
            diag(f"[{label}] name lacks {keyword!r} (page swapped) -> ABORT")
            return False
        if i < POLL_ROUNDS:
            time.sleep(POLL_INTERVAL)
    diag(f"[{label}] all {POLL_ROUNDS} polls stable and correct")
    return True


def do_pincode(page):
    """Your actual working pincode logic: reveal trigger, force-fill, JS click #pinSubmit."""
    trigger_selectors = [
        'text=Check Delivery Details',
        'text=CHECK DELIVERY DETAILS',
        'div:has-text("Check Delivery")',
        'span:has-text("Check Delivery")',
        'text=Enter Pincode',
        'text=Select Delivery Location',
    ]
    clicked_trigger = False
    for sel in trigger_selectors:
        try:
            loc = page.locator(sel).first
            if loc.is_visible(timeout=2000):
                diag(f"clicking trigger {sel!r}")
                loc.click()
                page.wait_for_timeout(2000)
                clicked_trigger = True
                break
        except Exception:
            pass
    if not clicked_trigger:
        diag("no trigger found, proceeding to search input anyway")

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
            count = page.locator(sel).count()
            visible = loc.is_visible() if count > 0 else False
            diag(f"selector {sel!r} -> count={count}, visible={visible}")
            if found_input is None and count > 0:
                found_input = loc
        except Exception as e:
            diag(f"selector {sel!r} error: {e}")

    if found_input is None:
        diag("pincode input NOT found")
        return False

    try:
        found_input.fill(PINCODE, force=True)
        diag(f"pincode {PINCODE} filled (force=True)")
    except Exception as e:
        diag(f"pincode fill failed: {e}")
        return False

    try:
        js_clicked = page.evaluate(
            "() => { const b = document.querySelector('#pinSubmit'); if (!b) return false; b.click(); return true; }"
        )
        diag(f"#pinSubmit JS click -> {js_clicked}")
        if not js_clicked:
            diag("#pinSubmit not found, trying fallback buttons...")
            js_clicked = page.evaluate(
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
            diag(f"fallback JS click -> {js_clicked}")
    except Exception as e:
        diag(f"JS click failed: {e}")
        return False

    page.wait_for_timeout(6000)
    diag("waited 6s after JS click")
    return True


def check_product(browser, product):
    """True = stable & in stock, False = stable but 'not deliverable', None = unreliable (no alert)."""
    keyword, url = product["keyword"], product["url"]
    diag(f"===== Checking {product['name']} (pid {product['pid']}) =====")

    context = browser.new_context(
        viewport={"width": 1366, "height": 900},
        locale="en-IN",
        timezone_id="Asia/Kolkata",
    )
    page = context.new_page()
    _apply_stealth(page)

    try:
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            diag("page loaded")
        except Exception as e:
            diag(f"page failed to load: {e}")
            return None

        diag(f"settling {SETTLE_SECONDS}s")
        time.sleep(SETTLE_SECONDS)

        try:
            page.wait_for_selector(TITLE_SELECTOR, timeout=20000)
        except PWTimeout:
            diag("title element not found -> None")
            return None

        if not poll_stable(page, keyword, "pre-pincode"):
            return None

        if not do_pincode(page):
            diag("pincode step failed -> None")
            return None

        if not poll_stable(page, keyword, "post-pincode"):
            return None

        try:
            body = page.inner_text("body", timeout=10000).lower()
        except Exception as e:
            diag(f"could not read body: {e}")
            return None

        if "not deliverable" in body:
            diag("'not deliverable' found -> not deliverable")
            return False

        diag("stable in both phases, no 'not deliverable' -> IN STOCK")
        return True
    except Exception as e:
        diag(f"unexpected error: {e}")
        return None
    finally:
        try:
            context.close()
        except Exception:
            pass


def main():
    state = load_state()
    diag(f"loaded state: {state}")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="chrome",
            headless=False,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
        )
        try:
            for product in PRODUCTS:
                pid = product["pid"]
                result = check_product(browser, product)
                diag(f"RESULT {product['name']}: {result}")

                if result is None:
                    diag("unreliable -> state unchanged, no alert")
                elif result is True:
                    if state.get(pid) == "in_stock":
                        diag("already alerted for this stock period -> no alert")
                    else:
                        send_telegram(
                            f"IN STOCK: {product['name']}\n"
                            f"(title stayed correct for 2 x 60s)\n{product['url']}"
                        )
                        state[pid] = "in_stock"
                else:
                    state[pid] = "out_of_stock"
                    diag("not deliverable -> state set to out_of_stock")
        finally:
            browser.close()

    save_state(state)
    diag(f"saved state: {state}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
