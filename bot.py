import os
import re
import json
import requests
from playwright.sync_api import sync_playwright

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
        "url": "https://www.firstcry.com/hot-wheels/hot-wheels-porsche-911-gt3-rs-die-cast-model-cyan/25045656/product-detail"
    },
    {
        "name": "McLaren F1",
        "pid": "25045642",
        "keyword": "McLaren",
        "url": "https://www.firstcry.com/hot-wheels/hot-wheels-mclaren-f1hw-fan-driven-series-die-cast-mode-royal-blue/25045642/product-detail"
    }
]

PINCODE = "680551"


def send_telegram(message):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        print("DIAG: Missing Telegram credentials")
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        r = requests.post(url, data={"chat_id": CHAT_ID, "text": message}, timeout=10)
        print(f"DIAG: Telegram response status={r.status_code} body={r.text[:200]}")
    except Exception as e:
        print(f"DIAG: Telegram failed: {e}")


def get_visible_product_name(page):
    """Extract the visible product title that FirstCry swaps."""
    try:
        el = page.locator("span.J14SB_42.cl_21").first
        if el.is_visible(timeout=2000):
            text = el.inner_text().strip()
            return text
        return ""
    except Exception as e:
        print(f"DIAG: Could not read visible product name: {e}")
        return ""


def poll_product_name(page, product, label, rounds=6, interval=2):
    """
    Poll the visible product name multiple times.
    Returns the final stable name if all readings match the keyword.
    Returns None if any reading shows a swapped product or no name.
    """
    print(f"\nDIAG: Polling visible product name ({label})...")
    names = []
    for i in range(rounds):
        name = get_visible_product_name(page)
        names.append(name)
        print(f"DIAG: Poll {i+1}/{rounds} ({label}) -> '{name}'")
        if not name:
            print(f"DIAG: Empty name on poll {i+1}, treating as swapped/unavailable")
            return None
        if product["keyword"].lower() not in name.lower():
            print(f"DIAG: SWAP DETECTED on poll {i+1} ({label}) -> '{name}'")
            return None
        if i < rounds - 1:
            page.wait_for_timeout(interval * 1000)
    # All polls passed
    final = names[-1]
    print(f"DIAG: All {rounds} polls passed for {label}, final name = '{final}'")
    return final


def diagnose_page(page, product):
    print(f"\n{'='*60}")
    print(f"DIAG: Starting diagnosis for {product['name']}")
    print(f"{'='*60}")

    # 1. Check URL
    try:
        final_url = page.url
        print(f"DIAG: Final URL = {final_url}")
        if final_url != product["url"]:
            print(f"DIAG: WARNING - URL changed! Original was {product['url']}")
    except Exception as e:
        print(f"DIAG: Could not get URL: {e}")

    # 2. Initial wait + poll BEFORE pincode
    page.wait_for_timeout(6000)
    stable_name = poll_product_name(page, product, "before pincode")
    if stable_name is None:
        return None

    # 3. Body preview
    try:
        body = page.inner_text("body")
        print(f"DIAG: Body length = {len(body)} chars")
        body_lower = body.lower()
        for marker in ["access denied", "not available", "out of stock", "sold out", "add to cart", "notify me"]:
            if marker in body_lower:
                print(f"DIAG: Body contains marker: '{marker}'")
    except Exception as e:
        print(f"DIAG: Could not get body text: {e}")

    # 4. Reveal pincode input
    print(f"\nDIAG: Trying to reveal pincode input...")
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
                print(f"DIAG: Clicking trigger '{sel}'")
                loc.click()
                page.wait_for_timeout(2000)
                clicked_trigger = True
                break
        except Exception:
            pass
    if not clicked_trigger:
        print("DIAG: No trigger found, proceeding to search input anyway")

    # 5. Find pincode input
    print(f"\nDIAG: Searching for pincode input...")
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
            print(f"DIAG: Selector '{sel}' -> count={count}, visible={visible}")
            if found_input is None and count > 0:
                found_input = loc
        except Exception as e:
            print(f"DIAG: Selector '{sel}' error: {e}")

    if found_input is None:
        print(f"DIAG: NO PINCODE INPUT FOUND AT ALL")
        return None

    # 6. Fill pincode
    print(f"\nDIAG: Filling pincode '{PINCODE}' (force=True)...")
    try:
        found_input.fill(PINCODE, force=True)
        print(f"DIAG: Fill succeeded")
    except Exception as e:
        print(f"DIAG: Fill failed: {e}")
        return None

    # 7. Click submit via JavaScript
    print(f"\nDIAG: Clicking submit button via JavaScript...")
    try:
        js_clicked = page.evaluate("""
            () => {
                const btn = document.querySelector('#pinSubmit');
                if (btn) {
                    btn.click();
                    return true;
                }
                return false;
            }
        """)
        print(f"DIAG: JS click returned: {js_clicked}")
        if not js_clicked:
            print(f"DIAG: #pinSubmit not found, trying other buttons...")
            js_clicked = page.evaluate("""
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
            """)
            print(f"DIAG: Fallback JS click returned: {js_clicked}")
        page.wait_for_timeout(6000)
        print(f"DIAG: Waited 6s after JS click")
    except Exception as e:
        print(f"DIAG: JS click failed: {e}")
        return None

    # 8. Poll AGAIN after pincode
    stable_name_after = poll_product_name(page, product, "after pincode")
    if stable_name_after is None:
        return None

    # 9. Parse delivery result
    print(f"\nDIAG: Parsing delivery result...")
    try:
        result_text = page.inner_text("body").lower()
        print(f"DIAG: Result body length = {len(result_text)} chars")
        print(f"DIAG: Result body preview (first 1200 chars):\n{result_text[:1200]}")

        if any(m in result_text for m in ["not available", "out of stock", "not deliverable", "sold out", "currently unavailable"]):
            print(f"DIAG: RESULT = NOT DELIVERABLE")
            return None
        else:
            print(f"DIAG: RESULT = DELIVERABLE")
            return f"{product['name']}: OK (deliverable to {PINCODE}, stable product name)"
    except Exception as e:
        print(f"DIAG: Result parsing failed: {e}")
        return None


def check_product(product):
    with sync_playwright() as p:
        print(f"\nDIAG: Launching browser for {product['name']}...")
        browser = p.chromium.launch(
            headless=False,
            channel="chrome",
            args=["--disable-blink-features=AutomationControlled"]
        )
        page = browser.new_page()
        try:
            _apply_stealth(page)
            print(f"DIAG: Navigating to {product['url']}...")
            page.goto(product["url"], wait_until="domcontentloaded", timeout=30000)
            print(f"DIAG: Navigation completed, waiting for JS...")
            page.wait_for_timeout(4000)

            result = diagnose_page(page, product)
            browser.close()
            return result

        except Exception as e:
            print(f"DIAG: FATAL ERROR for {product['name']}: {e}")
            import traceback
            traceback.print_exc()
            browser.close()
            return None


def main():
    print("DIAG: Bot starting")
    results = []
    for product in PRODUCTS:
        result = check_product(product)
        if result is not None:
            results.append(result)
        else:
            print(f"DIAG: {product['name']} returned None, skipping")

    if results:
        message = "FirstCry Stock Check:\n" + "\n".join(results)
        send_telegram(message)
        print("DIAG: Sent:", message)
    else:
        print("DIAG: No results to send")


if __name__ == "__main__":
    main()
