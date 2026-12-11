import os
import re
import json
import requests
from playwright.sync_api import sync_playwright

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

# Your delivery pincode
PINCODE = "600001"  # Change to your actual pincode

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
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        try:
            page.goto(product["url"], wait_until="domcontentloaded", timeout=30000)
            
            # --- 方案 B：检查页面标题是否被替换 ---
            page.wait_for_timeout(3000)  # Wait for JS to finish executing
            title = page.title()
            print(f"[{product['name']}] Title: {title}")
            
            if product["keyword"].lower() not in title.lower():
                print(f"[{product['name']}] Replaced by another product")
                browser.close()
                return None
            
            # --- 方案 C：尝试检查 pincode 配送 ---
            delivery_ok = False
            try:
                # 尝试找到 pincode 输入框（FirstCry 的"Check Delivery Details"）
                # 选择器可能随页面变化，需要根据实际情况调整
                pin_input = page.locator('input[placeholder*="Pincode"], input[placeholder*="pincode"], input[name*="pincode"]').first
                if pin_input.is_visible(timeout=5000):
                    pin_input.fill(PINCODE)
                    # 找提交按钮
                    submit_btn = page.locator('button:has-text("CHECK"), button:has-text("Apply"), span:has-text("APPLY")').first
                    if submit_btn.is_visible(timeout=3000):
                        submit_btn.click()
                        page.wait_for_timeout(3000)
                        # 检查结果文本
                        body_text = page.inner_text("body")
                        if "not available" in body_text.lower() or "out of stock" in body_text.lower():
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
