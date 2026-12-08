"""Browser tests of the real UI. Skipped unless Playwright and Google Chrome are available."""
import socket
import threading
import time

import pytest
import uvicorn

from splitter.api import create_app

playwright_api = pytest.importorskip("playwright.sync_api")

ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "admin-pass-123"
USER_PASSWORD = "user-pass-123"


@pytest.fixture
def base_url(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = create_app(tmp_path / "db.json", admin_email=ADMIN_EMAIL, admin_password=ADMIN_PASSWORD)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture
def browser():
    with playwright_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome")
        except Exception as e:
            pytest.skip(f"Chrome not available: {e}")
        yield b
        b.close()


@pytest.fixture
def page(browser):
    pg = browser.new_page(viewport={"width": 1400, "height": 1000}, locale="en-US")
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("dialog", lambda d: d.accept())
    yield pg
    assert errors == [], f"JavaScript errors: {errors}"


def sign_up(page, base_url, email):
    page.goto(base_url + "/signup")
    page.fill("#signup-form [name=email]", email)
    page.fill("#signup-form [name=password]", USER_PASSWORD)
    page.fill("#signup-form [name=confirm]", USER_PASSWORD)
    page.select_option("#signup-form [name=country]", "IN")
    page.click("#signup-form button")
    page.wait_for_url(base_url + "/")


def sign_in(page, base_url, email, password):
    page.goto(base_url + "/login")
    page.fill("#login-form [name=email]", email)
    page.fill("#login-form [name=password]", password)
    page.click("#login-form button")
    page.wait_for_url(base_url + "/")


def add_expense(page, description, payer, amount, currency, participants=None):
    page.fill("#expense-form [name=description]", description)
    page.select_option("#expense-form [name=paid_by]", payer)
    page.fill("#expense-form [name=amount]", amount)
    page.select_option("#expense-form [name=currency]", currency)
    if participants is not None:
        for box in page.locator("#participants input").all():
            box.set_checked(box.get_attribute("value") in participants)
    count = page.locator("#expense-rows tr").count()
    page.click("#expense-form button")
    page.wait_for_function(f"document.querySelectorAll('#expense-rows tr').length > {count}")


def rate_row(page, code):
    index = page.evaluate(
        "code => [...document.querySelectorAll('.rate-row input.code')].findIndex(i => i.value === code)", code
    )
    assert index >= 0, f"no rate row for {code}"
    return page.locator(".rate-row").nth(index)


def rate_codes(page):
    return page.evaluate("() => [...document.querySelectorAll('.rate-row input.code')].map(i => i.value)")


def test_full_user_flow(base_url, page, tmp_path):
    page.goto(base_url + "/")
    page.wait_for_url("**/login")
    page.fill("#login-form [name=email]", "nobody@example.com")
    page.fill("#login-form [name=password]", "wrong-pass-1")
    page.click("#login-form button")
    page.wait_for_selector("#toast:not([hidden])")
    assert "Invalid email or password" in page.inner_text("#toast")

    sign_up(page, base_url, "alice@example.com")
    assert page.locator("#user-role").text_content() == "user"
    assert page.locator("#empty-view").is_visible()
    assert not page.locator(".admin-only").is_visible()
    assert page.locator(".user-only").is_visible()
    assert page.locator(".rate-table").is_visible()

    page.fill("#group-form [name=name]", "Trip")
    page.click("#group-form button")
    page.wait_for_selector("#group-view:not([hidden])")
    assert not page.locator("#empty-view").is_visible()
    assert page.locator("#expense-needs-members").is_visible()
    assert not page.locator("#expense-form").is_visible()

    for name in ["Alice", "Bob", "Charlie"]:
        page.fill("#member-form [name=name]", name)
        page.click("#member-form button")
        page.wait_for_selector(f"#member-list li:has-text('{name}')")
    assert page.locator("#expense-form").is_visible()

    add_expense(page, "Hotel", "Alice", "120", "USD")
    add_expense(page, "Dinner", "Bob", "3000", "INR")
    add_expense(page, "Taxi", "Charlie", "30", "EUR", participants=["Alice", "Charlie"])
    assert page.url == base_url + "/"

    rows = page.locator("#expense-rows tr")
    assert rows.count() == 3
    assert "$120.00" in rows.nth(0).inner_text() and "₹12,000.00" in rows.nth(0).inner_text()
    assert "₹3,022.37" in rows.nth(2).inner_text()

    balances = page.inner_text("#balance-rows")
    assert "Alice\tis owed\t₹5,488.82" in balances
    assert "Bob\towes\t₹2,000.00" in balances
    assert "Charlie\towes\t₹3,488.82" in balances
    settlements = page.locator("#settlement-list li").all_inner_texts()
    assert [" ".join(s.split()) for s in settlements] == [
        "Charlie pays Alice ₹3,488.82",
        "Bob pays Alice ₹2,000.00",
    ]

    page.reload()
    page.click("#group-list li")
    page.locator("#expense-rows tr").first.wait_for()
    assert page.locator("#expense-rows tr").count() == 3

    page.locator("#expense-rows tr", has_text="Taxi").locator("button").click()
    page.wait_for_function("document.querySelectorAll('#expense-rows tr').length === 2")

    page.fill("#member-form [name=name]", "Dave")
    page.click("#member-form button")
    page.wait_for_selector("#member-list li:has-text('Dave')")
    page.locator("#member-list li", has_text="Dave").locator("button").click()
    page.wait_for_function("![...document.querySelectorAll('#member-list li')].some(li => li.textContent.includes('Dave'))")

    overflow = page.evaluate("""() => [...document.querySelectorAll('.card')]
        .filter(c => c.scrollWidth > c.clientWidth + 1).map(c => c.querySelector('h2,h3')?.textContent)""")
    assert overflow == []
    page.screenshot(path=str(tmp_path / "user.png"), full_page=True)

    page.click("#logout")
    page.wait_for_url("**/login")
    page.goto(base_url + "/")
    page.wait_for_url("**/login")


def test_admin_edits_rates_and_sees_all_groups(base_url, browser, page, tmp_path):
    user_page = browser.new_page(locale="en-US")
    sign_up(user_page, base_url, "bob@example.com")
    user_page.fill("#group-form [name=name]", "Bob's trip")
    user_page.fill("#group-form [name=members]", "Bob, Eve")
    user_page.click("#group-form button")
    user_page.wait_for_selector("#expense-form:not([hidden])")
    add_expense(user_page, "Lunch", "Bob", "10", "USD")

    sign_in(page, base_url, ADMIN_EMAIL, ADMIN_PASSWORD)
    page.wait_for_selector("#rate-rows .rate-row")
    assert page.locator("#user-role").text_content() == "admin"
    assert page.locator(".admin-only").is_visible()
    assert not page.locator(".user-only").is_visible()
    assert "bob@example.com" in page.inner_text("#group-list")

    rate_row(page, "USD").locator("input.rate").fill("90")
    page.click("#add-rate")
    page.locator(".rate-row").last.locator("input.code").fill("NZD")
    page.locator(".rate-row").last.locator("input.rate").fill("55")
    page.click("#rates-form button:has-text('Save rates')")
    page.wait_for_selector("#toast:has-text('Exchange rates saved')")
    assert "NZD" in rate_codes(page)
    assert "admin@example.com" in page.inner_text("#rates-meta")

    rate_row(page, "EUR").locator("button").click()
    rate_row(page, "USD").locator("button").click()
    assert "USD" not in rate_codes(page)
    page.click("#rates-form button:has-text('Save rates')")
    page.wait_for_selector("#toast:has-text('Cannot remove currencies still in use: USD')")
    page.wait_for_function("[...document.querySelectorAll('.rate-row input.code')].some(i => i.value === 'USD')")
    assert "EUR" in rate_codes(page)

    page.click("#group-list li")
    page.locator("#expense-rows tr").first.wait_for()
    assert "₹900.00" in page.inner_text("#expense-rows")
    page.screenshot(path=str(tmp_path / "admin.png"), full_page=True)

    user_page.reload()
    user_page.wait_for_selector(".rate-table")
    assert "1 NZD" in user_page.inner_text(".rate-table")
    user_page.close()
