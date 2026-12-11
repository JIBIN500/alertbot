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
    try:
        body = await page.inner_text("body")
        diag(f"did not settle; body[:800]={body[:800]!r}")
    except Exception as e:
        diag(f"did not settle; could not read body: {e}")
    diag(f"did not settle within {SETTLE_TIMEOUT_MS}ms -> UNKNOWN")
    return False


async def read_identity(page, product):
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
        imgs = await page.locator("img").all()
        for img in imgs:
            alt = await img.get_attribute("alt") or ""
            if product["keyword"].lower() in alt.lower():
                alt_name = alt
                break
    except Exception:
        pass

    debug_log(f"identity span={span_name!r} h1={h1_name!r} alt={alt_name!r}")

    span_match = product["keyword"].lower() in span_name.lower() if span_name else False
    second_match = (product["keyword"].lower() in h1_name.lower() if h1_name else False) or \
                   (product["keyword"].lower() in alt_name.lower() if alt_name else False)

    return span_match and second_match


async def read_button_scoped(page, product):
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


async def do_pincode_ui(page):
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
                    for (const b
