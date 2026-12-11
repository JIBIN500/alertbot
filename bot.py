import os
import re
import json
import requests
from curl_cffi import requests as cffi_requests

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
    try:
        session = cffi_requests.Session(impersonate="chrome")
        resp = session.get(product["url"], timeout=25)
        if resp.status_code != 200:
            print(f"[{product['name']}] HTTP {resp.status_code}")
            return None

        html = resp.text

        # --- Check page title for replacement ---
        title_match = re.search(r'<title>(.*?)</title>', html, re.IGNORECASE | re.DOTALL)
        if title_match:
            page_title = title_match.group(1).strip()
            print(f"[{product['name']}] Page title: {page_title}")
            if product["keyword"].lower() not in page_title.lower():
                print(f"[{product['name']}] Title mismatch, page replaced")
                return None
        else:
            print(f"[{product['name']}] Title tag not found")
            return None

        # --- Extract CurrentProductDetailJSON ---
        marker = "CurrentProductDetailJSON="
        idx = html.find(marker)
        if idx == -1:
            print(f"[{product['name']}] JSON marker not found")
            return None

        start = idx + len(marker)
        depth = 0
        in_string = False
        escape = False
        end = None
        for i in range(start, len(html)):
            ch = html[i]
            if escape:
                escape = False
                continue
            if ch == '\\':
                escape = True
                continue
            if ch == '"':
                in_string = not in_string
                continue
            if in_string:
                continue
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break

        if end is None:
            print(f"[{product['name']}] JSON end not found")
            return None

        json_str = html[start:end]
        data = json.loads(json_str)

        entry = data.get(product["pid"])
        if not entry:
            print(f"[{product['name']}] pid not in JSON (replaced by another product)")
            return None

        name = entry.get("pn", "")
        if product["keyword"].lower() not in name.lower():
            print(f"[{product['name']}] Name mismatch in JSON: {name}")
            return None

        cs = int(entry.get("CS", 0))
        has_cart = "add to cart" in html.lower()
        return cs, has_cart

    except Exception as e:
        print(f"[{product['name']}] Error: {e}")
        return None

def main():
    results = []
    for product in PRODUCTS:
        result = check_product(product)
        if result is None:
            continue
        cs, has_cart = result
        status = "CART=YES" if has_cart else "CART=NO"
        results.append(f"{product['name']}: CS={cs}, {status}")

    if results:
        message = "FirstCry Stock Check:\n" + "\n".join(results)
        send_telegram(message)
        print("Sent:", message)
    else:
        print("No results")

if __name__ == "__main__":
    main()
