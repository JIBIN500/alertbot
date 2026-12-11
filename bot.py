import os
import requests
from playwright.sync_api import sync_playwright

# playwright-stealth v2.0.3+ compatibility shim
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
        print("Missing Telegram credentials")
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        requests.post(url, data={"chat_id": CHAT_ID, "text": message}, timeout=10)
    except Exception as e:
        print(f"Telegram failed: {e}")


def check_product(product):
    with sync_playwright() as p:
        # Use headed real Chrome (requires xvfb on CI)
        browser = p.chromium.launch(
            headless=False,
            channel="chrome",
            args=["--disable-blink-features=AutomationControlled"]
        )
        page = browser.new_page()
        try:
            # Apply stealth patches
            _apply_stealth(page)

            page.goto(product["url"], wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(4000)

            # --- Plan B: Check if the product has been swapped ---
            title = page.title()
            print(f"[{product['name']}] Title: {title}")

            if product["keyword"].lower() not in title.lower():
                print(f"[{product['name']}] Replaced by another product")
                browser.close()
                return None

            # --- Plan C: Check delivery for pincode 680551 ---
            delivery_ok = False
            try:
                pin_input = page.locator(
                    'input[placeholder*="incode"], input[placeholder*="PIN"], input[name*="pincode"], input[id*="pincode"]'
                ).first

                if pin_input.is_visible(timeout=5000):
                    pin_input.fill(PINCODE)

                    submit_btn = page.locator(
                        'button:has-text("CHECK"), button:has-text("Apply"), span:has-text("APPLY"), div:has-text("APPLY")'
                    ).first

                    if submit_btn.is_visible(timeout=3000):
                        submit_btn.click()
                        page.wait_for_timeout(4000)

                        body_text = page.inner_text("body").lower()
                        if "not available" in body_text or "out of stock" in body_text or "not deliverable" in body_text:
                            print(f"[{product['name']}] Not deliverable to {PINCODE}")
                        else:
                            delivery_ok = True
                            print(f"[{product['name']}] Deliverable to {PINCODE}")
                    else:
                        print(f"[{product['name']}] Submit button not found")
                else:
                    print(f"[{product['name']}] Pincode input not found")
            except Exception as e:
                print(f"[{product['name']}] Pincode check error: {e}")

            browser.close()

            if delivery_ok:
                return f"{product['name']}: OK (deliverable to {PINCODE})"
            else:
                return None

        except Exception as e:
            print(f"[{product['name']}] Error: {e}")
            browser.close()
            return None


def main():
    results = []
    for product in PRODUCTS:
        result = check_product(product)
        if result is not None:
            results.append(result)

    if results:
        message = "FirstCry Stock Check:\n" + "\n".join(results)
        send_telegram(message)
        print("Sent:", message)
    else:
        print("No results")


if __name__ == "__main__":
    main()
