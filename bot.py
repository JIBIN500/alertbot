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
        "url": "https://www.firstcry.com/hot-wheels/hot-wheels-porsche-911-gt3-rs-die-cast-model-cyan/25045656/product-detail"
    },
    {
        "name": "McLaren F1",
        "pid": "25045642",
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

entry = data.get(product["pid"])
if not entry:
    # pid not in JSON, means the target product has been replaced
    print(f"[{product['name']}] Replaced by another product")
    return None  # unavailable

name = entry.get("pn", "")
if "Porsche" not in name and "McLaren" not in name:
    # name mismatch, also means it's been replaced
    print(f"[{product['name']}] Name mismatch: {name}")
    return None

cs = int(entry.get("CS", 0))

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
