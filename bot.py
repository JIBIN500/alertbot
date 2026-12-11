import os
import sys
import json
import time
import urllib.parse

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


def do_pincode(page):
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
    """True = correct product id seen in prodcompare and no 'not deliverable',
       False = correct product but 'not deliverable',
       None = swapped / unreliable (no alert)."""
    keyword, url, target_pid = product["keyword"], product["url"], product["pid"]
    diag(f"===== Checking {product['name']} (pid {target_pid}) =====")

    context = browser.new_context(
        viewport={"width": 1366, "height": 900},
        locale="en-IN",
        timezone_id="Asia/Kolkata",
    )
    page = context.new_page()
    _apply_stealth(page)

    # Capture prodcompare productid BEFORE navigation
    captured_pids = []

    def on_request(request):
        try:
            if "prodcompare" in request.url:
                parsed = urllib.parse.urlparse(request.url)
                params = urllib.parse.parse_qs(parsed.query)
                pid = params.get("productid", [""])[0]
                if pid:
                    captured_pids.append(pid)
                    diag(f"Network prodcompare productid = {pid}")
        except Exception as e:
            diag(f"request handler error: {e}")

    page.on("request", on_request)

    try:
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            diag("page loaded")
        except Exception as e:
            diag(f"page failed to load: {e}")
            return None

        # Wait for prodcompare to fire (usually within a few seconds)
        waited = 0
        while waited < 15 and not captured_pids:
            page.wait_for_timeout(1000)
            waited += 1
        diag(f"prodcompare capture window ended; captured={captured_pids}")

        if not captured_pids:
            diag("No prodcompare request captured -> unreliable")
            return None

        if target_pid not in captured_pids:
            diag(f"SWAP DETECTED: prodcompare requested {captured_pids}, expected {target_pid}")
            return None

        diag(f"prodcompare requested correct pid {target_pid} -> proceed")

        # Optional visual confirmation (one quick check, not 60s polling)
        try:
            name = page.locator(TITLE_SELECTOR).first.inner_text().strip()
            diag(f"visible title = {name!r}")
            if keyword.lower() not in name.lower():
                diag(f"visible title lacks {keyword!r} -> abort")
                return None
        except Exception as e:
            diag(f"could not read title: {e}")
            return None

        # Pincode check
        if not do_pincode(page):
            diag("pincode step failed -> None")
            return None

        # Body text check for not deliverable
        try:
            body = page.inner_text("body", timeout=10000).lower()
        except Exception as e:
            diag(f"could not read body: {e}")
            return None

        if "not deliverable" in body:
            diag("'not deliverable' found -> False")
            return False

        diag("correct pid, correct visible title, no 'not deliverable' -> IN STOCK")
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
                    diag("unreliable/swapped -> state unchanged, no alert")
                elif result is True:
                    if state.get(pid) == "in_stock":
                        diag("already alerted for this stock period -> no alert")
                    else:
                        send_telegram(
                            f"IN STOCK: {product['name']}\n"
                            f"(prodcompare confirmed pid {pid})\n{product['url']}"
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
