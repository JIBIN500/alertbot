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

BLOCK_TITLES = re.compile(
    r"access denied|page unavailable|just a moment|attention required|"
    r"challenge|blocked|verify you are human",
    re.IGNORECASE
)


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


def diagnose_page(page, product):
    print(f"\n{'='*60}")
    print(f"DIAG: Starting diagnosis for {product['name']}")
    print(f"{'='*60}")

    try:
        final_url = page.url
        print(f"DIAG: Final URL = {final_url}")
        if final_url != product["url"]:
            print(f"DIAG: WARNING - URL changed! Original was {product['url']}")
    except Exception as e:
        print(f"DIAG: Could not get URL: {e}")

    try:
        title = page.title()
        print(f"DIAG: Page title = '{title}'")
        if BLOCK_TITLES.search(title):
            print(f"DIAG: BLOCK DETECTED - title matches Akamai block pattern")
        if product["keyword"].lower() not in title.lower():
            print(f"DIAG: PRODUCT REPLACED - keyword '{product['keyword']}' not in title")
    except Exception as e:
        print(f"DIAG: Could not get title: {e}")

    try:
        body = page.inner_text("body")
        print(f"DIAG: Body length = {len(body)} chars")
        print(f"DIAG: Body preview (first 800 chars):\n{body[:800]}")
        body_lower = body.lower()
        for marker in ["access denied", "not available", "out of stock", "sold out", "add to cart", "notify me"]:
            if marker in body_lower:
                print(f"DIAG: Body contains marker: '{marker}'")
    except Exception as e:
        print(f"DIAG: Could not get body text: {e}")

    # Try clicking the trigger to reveal pincode input
    print(f"\nDIAG: Trying to reveal pincode input...")
    trigger_selectors = [
        'text=Check Delivery Details',
        'text=CHECK DELIVERY DETAILS',
        'div:has-text("Check Delivery")',
        'span:has-text("Check Delivery")',
        'text=Enter Pincode',
        'text=Select Delivery Location',
    ]
    clicked = False
    for sel in trigger_selectors:
        try:
            loc = page.locator(sel).first
            if loc.is_visible(timeout=2000):
                print(f"DIAG: Clicking trigger '{sel}'")
                loc.click()
                page.wait_for_timeout(2000)
                clicked = True
                break
        except Exception:
            pass
    if not clicked:
        print("DIAG: No trigger found, proceeding to search input anyway")

    # Search for pincode input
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

    # Fill pincode with force=True to bypass visibility check
    print(f"\nDIAG: Filling pincode '{PINCODE}' (force=True)...")
    try:
        found_input.fill(PINCODE, force=True)
        print(f"DIAG: Fill succeeded")
    except Exception as e:
        print(f"DIAG: Fill failed: {e}")
        return None

    # Search for submit button (just to log which one is found)
    print(f"\nDIAG: Searching for submit button...")
    btn_selectors = [
        'button:has-text("CHECK")',
        'button:has-text("Apply")',
        'button:has-text("APPLY")',
        'span:has-text("APPLY")',
        'div:has-text("APPLY")',
        'button:has-text("Submit")',
    ]
    found_btn = None
    for sel in btn_selectors:
        try:
            loc = page.locator(sel).first
            count = page.locator(sel).count()
            visible = loc.is_visible() if count > 0 else False
            print(f"DIAG: Selector '{sel}' -> count={count}, visible={visible}")
            if found_btn is None and count > 0:
                found_btn = loc
        except Exception as e:
            print(f"DIAG: Selector '{sel}' error: {e}")

    if found_btn is None:
        print(f"DIAG: NO SUBMIT BUTTON FOUND")
        return None

    # Click submit using JavaScript to bypass visibility restrictions
    print(f"\nDIAG: Clicking submit button via JavaScript...")
    try:
        clicked = page.evaluate("""
            () => {
                const btn = document.querySelector('#pinSubmit');
                if (btn) {
                    btn.click();
                    return true;
                }
                return false;
            }
        """)
        print(f"DIAG: JS click returned: {clicked}")
        if not clicked:
            print(f"DIAG: #pinSubmit not found, trying other buttons...")
            clicked = page.evaluate("""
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
            print(f"DIAG: Fallback JS click returned: {clicked}")
        page.wait_for_timeout(5000)
        print(f"DIAG: Waited 5s after JS click")
    except Exception as e:
        print(f"DIAG: JS click failed: {e}")
        return None

    # Parse result
    print(f"\nDIAG: Parsing result after pincode submission...")
    try:
        result_text = page.inner_text("body").lower()
        print(f"DIAG: Result body length = {len(result_text)} chars")
        print(f"DIAG: Result body preview (first 1200 chars):\n{result_text[:1200]}")

        if any(m in result_text for m in ["not available", "out of stock", "not deliverable", "sold out", "currently unavailable"]):
            print(f"DIAG: RESULT = NOT DELIVERABLE")
            return None
        else:
            print(f"DIAG: RESULT = DELIVERABLE (no failure markers found)")
            return f"{product['name']}: OK (deliverable to {PINCODE})"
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
            print(f"DIAG: Navigation completed, waiting 4s for JS...")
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
