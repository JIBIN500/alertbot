from playwright.sync_api import sync_playwright
import os, requests

def check_with_browser(product):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(product["url"], wait_until="domcontentloaded")
        
        # 关键：等待页面上的“购买按钮”或“售罄”文案出现
        # 具体选择器需要你在浏览器里 F12 确认
        try:
            page.wait_for_selector("button:has-text('Add to Cart')", timeout=15000)
            in_stock = True
        except:
            in_stock = False
        
        # 或者检查是否出现“Sold Out”/“Notify Me”
        if not in_stock:
            try:
                page.wait_for_selector("text=Sold Out", timeout=5000)
                in_stock = False
            except:
                pass  # 状态不明
        
        browser.close()
        return in_stock
