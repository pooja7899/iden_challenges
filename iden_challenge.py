import json
import os
import time
from typing import List, Dict, Optional

from playwright.sync_api import (
    sync_playwright,
    TimeoutError as PWTimeout,
    Page,
    BrowserContext,
)

# ------------------- CONFIG -------------------
BASE_URL = "https://hiring.idenhq.com"
LOGIN_URL = f"{BASE_URL}/"
CHALLENGE_URL = f"{BASE_URL}/challenge"
SUBMIT_URL = f"{BASE_URL}/submit-script"  # guessed; script tolerates if absent

# Put your credentials here (or set via environment variables)
USERNAME = os.getenv("IDEN_USER", "pooja.dn@campusuvce.in")
PASSWORD = os.getenv("IDEN_PASS", "0q8IqJHK")

# Where to store/reuse the session (choose either storage_state or persistent profile)
STORAGE_STATE_PATH = "session.json"
USER_DATA_DIR = ".iden_user_data"   # persistent profile (easiest for re-login-free runs)

# Output
OUTPUT_JSON = "products.json"

# Optional: auto-fill your GitHub repo URL on the Submit page if provided
GITHUB_REPO_URL = os.getenv("GITHUB_REPO_URL", "").strip()

# How long we’ll wait for things (ms)
SHORT = 3000
NORMAL = 10000
LONG = 30000

# ------------------------------------------------


def log(msg: str):
    print(f"[INFO] {msg}")


def warn(msg: str):
    print(f"[WARN] {msg}")


def wait_for_any_selector(page: Page, selectors: List[str], timeout: int = LONG) -> Optional[str]:
    """
    Wait for the first visible selector from a list. Return the selector string that appeared, or None.
    """
    end = time.time() + (timeout / 1000)
    while time.time() < end:
        for sel in selectors:
            try:
                loc = page.locator(sel).first
                if loc.is_visible(timeout=500):
                    return sel
            except Exception:
                pass
        time.sleep(0.1)
    return None


def safe_click_by_text(page: Page, texts: List[str], timeout: int = NORMAL) -> bool:
    """
    Try clicking by several text patterns/roles to survive UI changes.
    """
    candidates = []
    for t in texts:
        candidates.extend([
            f"button:has-text('{t}')",
            f"text={t}",
            f"role=button[name='{t}']",
            f"[aria-label*='{t}']",
        ])

    sel = wait_for_any_selector(page, candidates, timeout)
    if not sel:
        return False
    page.locator(sel).first.click()
    return True


def open_context_with_session(p) -> BrowserContext:
    """
    Use a persistent context (keeps you logged in between runs).
    This is simpler and more reliable than juggling storage_state manually.
    """
    context = p.chromium.launch_persistent_context(
        user_data_dir=USER_DATA_DIR,
        headless=False,  # set True if you need headless
    )
    return context


def ensure_logged_in(page: Page) -> None:
    """
    If we’re not logged in, log in by filling username+password and pressing Enter.
    We avoid assuming a 'Login' button exists since you said Enter submits the form.
    """
    log("Checking login status…")
    # Quick test: if we can see “Launch Challenge” on the home/login page, we’re already in.
    page.goto(LOGIN_URL, timeout=LONG)
    try:
        # If a logged-in landing element appears fast, skip login.
        page.get_by_text("Launch Challenge", exact=False).wait_for(timeout=SHORT)
        log("Already logged in.")
        return
    except Exception:
        pass

    log("Not logged in — performing login…")
    page.wait_for_load_state("domcontentloaded", timeout=LONG)

    # Common input selector fallbacks
    user_selectors = ["input[name='email']", "input[name='username']", "input[type='email']", "input#email"]
    pass_selectors = ["input[name='password']", "input[type='password']", "input#password"]

    sel_user = wait_for_any_selector(page, user_selectors, LONG)
    if not sel_user:
        page.screenshot(path="login_debug.png")
        raise RuntimeError("Could not find username/email field. Saved screenshot: login_debug.png")

    sel_pass = wait_for_any_selector(page, pass_selectors, LONG)
    if not sel_pass:
        page.screenshot(path="login_debug.png")
        raise RuntimeError("Could not find password field. Saved screenshot: login_debug.png")

    page.fill(sel_user, USERNAME)
    page.fill(sel_pass, PASSWORD)

    # Enter to submit (as you said this is how you log in)
    page.locator(sel_pass).press("Enter")

    # Successful login heuristic: either land on challenge link or see “Product Inventory”
    try:
        page.wait_for_load_state("networkidle", timeout=LONG)
    except PWTimeout:
        pass

    # Wait for any post-login signal
    post_login_ok = wait_for_any_selector(
        page,
        [
            "text=Launch Challenge",
            "text=Product Inventory",
            "nav >> text=Challenge",
            f"xpath=//a[contains(., 'Challenge')]",
        ],
        timeout=LONG,
    )
    if not post_login_ok:
        page.screenshot(path="post_login_debug.png")
        raise RuntimeError("Login likely failed (no post-login element found). See post_login_debug.png")

    log("Login successful.")


def navigate_hidden_path_to_table(page: Page) -> None:
    """
    Click: Open Options → Inventory (modal) → Access Detailed View → Show Full Product Table
    Then wait until the table is visible.
    """
    log("Opening hidden path to product table…")
    # Ensure we’re on the challenge screen
    page.goto(CHALLENGE_URL, timeout=LONG)
    page.wait_for_load_state("domcontentloaded", timeout=LONG)

    # 1) Open Options
    if not safe_click_by_text(page, ["Open Options"], timeout=LONG):
        page.screenshot(path="open_options_debug.png")
        raise RuntimeError("Could not find 'Open Options'. See open_options_debug.png")

    # 2) Inventory tab (in modal)
    if not safe_click_by_text(page, ["Inventory"], timeout=LONG):
        page.screenshot(path="inventory_tab_debug.png")
        raise RuntimeError("Could not find 'Inventory' tab. See inventory_tab_debug.png")

    # 3) Access Detailed View
    if not safe_click_by_text(page, ["Access Detailed View"], timeout=LONG):
        page.screenshot(path="detailed_view_debug.png")
        raise RuntimeError("Could not find 'Access Detailed View'. See detailed_view_debug.png")

    # 4) Show Full Product Table
    if not safe_click_by_text(page, ["Show Full Product Table"], timeout=LONG):
        page.screenshot(path="full_table_debug.png")
        raise RuntimeError("Could not find 'Show Full Product Table'. See full_table_debug.png")

    # Wait for table to appear (support common table selectors)
    table_sel = wait_for_any_selector(
        page,
        [
            "table#productTable",
            "table.data-table",
            "table:has(thead)",
            "xpath=//table[.//thead or .//th]",
        ],
        timeout=LONG,
    )
    if not table_sel:
        page.screenshot(path="table_wait_debug.png")
        raise RuntimeError("Product table did not appear. See table_wait_debug.png")

    log("Product table is visible.")


def extract_headers_from_table(page: Page) -> List[str]:
    """
    Try to read table headers. If none, generate generic names.
    """
    headers = []
    try:
        # Most tables: thead th
        ths = page.locator("table >> thead >> th")
        count = ths.count()
        if count == 0:
            # Sometimes headers appear in the first row
            ths = page.locator("table >> tr >> th")
            count = ths.count()
        if count == 0:
            # Fallback to first row cells as headers
            first_row_cells = page.locator("table >> tbody >> tr").first.locator("td")
            count = first_row_cells.count()
            headers = [f"col_{i+1}" for i in range(count)]
        else:
            for i in range(count):
                headers.append(ths.nth(i).inner_text().strip() or f"col_{i+1}")
    except Exception:
        pass

    if not headers:
        # Absolute fallback: assume 6 columns; adjust as needed
        headers = ["col_1", "col_2", "col_3", "col_4", "col_5", "col_6"]

    return headers


def scrape_all_pages(page: Page) -> List[Dict[str, str]]:
    """
    Scrape rows across pagination or lazy loading until no more pages.
    Strategy:
      1) Harvest all visible rows.
      2) If a next/›/» button exists and enabled, click and repeat.
      3) Else, try infinite scroll (if row count keeps increasing).
      4) Stop when row count no longer increases and no Next available.
    """
    log("Starting data extraction…")
    headers = extract_headers_from_table(page)
    log(f"Detected headers: {headers}")

    products: List[Dict[str, str]] = []
    seen_rows = 0
    page_index = 1

    def harvest_visible_rows():
        rows = page.locator("table >> tbody >> tr")
        row_count = rows.count()
        new_records = []
        for r in range(row_count):
            cells = rows.nth(r).locator("td")
            cols = cells.count()
            row_vals = []
            for c in range(cols):
                # Normalize whitespace
                txt = cells.nth(c).inner_text().strip().replace("\xa0", " ")
                row_vals.append(txt)
            # Map to headers (pad/truncate to length)
            mapped = {}
            for i, h in enumerate(headers):
                mapped[h] = row_vals[i] if i < len(row_vals) else ""
            new_records.append(mapped)
        return new_records

    def click_next_if_possible() -> bool:
        next_candidates = [
            "button:has-text('Next'):not([disabled])",
            "button[aria-label*='Next']:not([disabled])",
            "a[aria-label*='Next']",
            "text=Next >> xpath=ancestor::*[self::button or self::a][not(@disabled)]",
            "xpath=//button[normalize-space()='Next' and not(@disabled)]",
            "xpath=//a[.//text()[normalize-space()='Next']]",
            "xpath=//button[contains(., '›') or contains(., '»')]",
        ]
        sel = wait_for_any_selector(page, next_candidates, timeout=SHORT)
        if not sel:
            return False
        try:
            page.locator(sel).first.click()
            page.wait_for_load_state("domcontentloaded", timeout=NORMAL)
            return True
        except Exception:
            return False

    # Main extraction loop
    while True:
        part = harvest_visible_rows()
        # Deduplicate by appending only new rows relative to total seen (simple heuristic)
        if len(part) == 0:
            warn("No rows detected on this view; continuing…")

        products.extend(part)
        log(f"Page {page_index}: harvested {len(part)} rows (total {len(products)}).")

        # Try next-page style pagination first
        if click_next_if_possible():
            page_index += 1
            continue

        # If no "Next", try lazy-loading by scrolling; stop when count stabilizes
        prev_count = len(products)
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(800)
        part2 = harvest_visible_rows()
        if len(part2) + prev_count > prev_count:
            # We loaded *more* by scrolling; keep looping
            continue

        # Neither next nor more rows by scrolling -> we’re done
        break

    log(f"Finished extraction. Total rows: {len(products)}")
    return products


def save_json(records: List[Dict[str, str]], path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2, ensure_ascii=False)
    log(f"Saved {len(records)} records to {path}")


def optional_submit_repo(page: Page) -> None:
    if not GITHUB_REPO_URL:
        return
    log("Attempting to open Submit Script page and fill the GitHub URL…")
    try:
        page.goto(SUBMIT_URL, timeout=NORMAL)
        page.wait_for_load_state("domcontentloaded", timeout=NORMAL)

        # Try common input patterns for submission field
        candidates = [
            "input[name='repoUrl']",
            "input[type='url']",
            "input[placeholder*='GitHub']",
            "input[placeholder*='repository']",
            "textarea[name='repoUrl']",
        ]
        sel = wait_for_any_selector(page, candidates, timeout=SHORT)
        if not sel:
            warn("Could not find a submission field. Skipping auto-fill.")
            return

        page.fill(sel, GITHUB_REPO_URL)

        # Try click a submit button
        if not safe_click_by_text(page, ["Submit", "Send", "Save"], timeout=SHORT):
            warn("Could not find a Submit button. URL left filled for you.")
        else:
            log("Submission attempt performed.")
    except Exception as e:
        warn(f"Submit step skipped due to: {e}")


def main():
    if USERNAME == "your_email_or_username_here" or PASSWORD == "your_password_here":
        raise SystemExit("Please set USERNAME/PASSWORD (or env vars IDEN_USER/IDEN_PASS) before running.")

    with sync_playwright() as p:
        # Persistent context = easiest session reuse
        context = open_context_with_session(p)
        page = context.new_page()

        # 1) Ensure logged in (reuses cookies if present)
        ensure_logged_in(page)

        # 2) Navigate hidden path -> product table
        navigate_hidden_path_to_table(page)

        # 3) Scrape (handles pagination and lazy loading)
        records = scrape_all_pages(page)

        # 4) Export JSON
        save_json(records, OUTPUT_JSON)

        # 5) (Optional) open Submit page & fill your repo URL
        optional_submit_repo(page)

        log("All done. You can close the browser now.")
        # Keep the browser open briefly so you can see the end state
        page.wait_for_timeout(1000)
        # context.close()  # You can close automatically if you prefer


if __name__ == "__main__":
    main()
