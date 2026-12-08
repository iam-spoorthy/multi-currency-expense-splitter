import pytest
from fastapi.testclient import TestClient

from splitter.api import create_app

ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "admin-pass-123"
EVERYONE = ["Alice", "Bob", "Charlie"]


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path / "db.json", admin_email=ADMIN_EMAIL, admin_password=ADMIN_PASSWORD)


@pytest.fixture
def admin(app):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}).status_code == 200
    return c


def signup(app, email, country="IN", password="user-pass-123"):
    c = TestClient(app)
    r = c.post("/api/auth/signup", json={"email": email, "password": password, "country": country})
    assert r.status_code == 201, r.text
    return c


@pytest.fixture
def user(app):
    return signup(app, "alice@example.com")


@pytest.fixture
def group(user):
    g = user.post("/api/groups", json={"name": "Trip", "members": EVERYONE})
    assert g.status_code == 201
    return g.json()


def add(client, gid, **kw):
    return client.post(f"/api/groups/{gid}/expenses", json=kw)


def add_example(client, gid):
    assert add(client, gid, description="Hotel", paid_by="Alice", amount="120", currency="USD", split_among=EVERYONE).status_code == 201
    assert add(client, gid, description="Dinner", paid_by="Bob", amount="3000", currency="INR", split_among=EVERYONE).status_code == 201
    assert add(client, gid, description="Taxi", paid_by="Charlie", amount="30", currency="EUR", split_among=["Alice", "Charlie"]).status_code == 201


# ---- auth & RBAC ----

def test_pages_redirect_based_on_session(app, user):
    anon = TestClient(app)
    r = anon.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert "Sign in" in anon.get("/login").text
    assert "Create account" in anon.get("/signup").text

    assert "Expense Splitter" in user.get("/").text
    assert user.get("/login", follow_redirects=False).headers["location"] == "/"
    assert user.get("/signup", follow_redirects=False).headers["location"] == "/"


def test_api_requires_login(app):
    c = TestClient(app)
    for path in ["/api/auth/me", "/api/groups", "/api/rates"]:
        assert c.get(path).status_code == 401


def test_signup_sets_role_user_and_country_currency(app):
    c = signup(app, "bob@example.com", country="US")
    me = c.get("/api/auth/me").json()
    assert me["role"] == "user" and me["base_currency"] == "USD"
    assert "password_hash" not in me


def test_signup_cannot_choose_admin_role(app):
    c = TestClient(app)
    r = c.post("/api/auth/signup", json={
        "email": "sneaky@example.com", "password": "user-pass-123", "country": "IN", "role": "admin",
    })
    assert r.status_code == 201
    assert c.get("/api/auth/me").json()["role"] == "user"


@pytest.mark.parametrize("body, status", [
    ({"email": "not-an-email", "password": "user-pass-123", "country": "IN"}, 400),
    ({"email": "x@example.com", "password": "short", "country": "IN"}, 400),
    ({"email": "x@example.com", "password": "user-pass-123", "country": "ZZ"}, 400),
    ({"email": ADMIN_EMAIL.upper(), "password": "user-pass-123", "country": "IN"}, 409),
])
def test_signup_validation(app, body, status):
    assert TestClient(app).post("/api/auth/signup", json=body).status_code == status


def test_login_failures_and_logout(app, user):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"email": "alice@example.com", "password": "wrong-pass"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": "nobody@example.com", "password": "whatever1"}).status_code == 401
    assert user.post("/api/auth/logout").status_code == 204
    assert user.get("/api/auth/me").status_code == 401


def test_admin_seeded_once(tmp_path):
    path = tmp_path / "db.json"
    create_app(path, admin_email=ADMIN_EMAIL, admin_password=ADMIN_PASSWORD)
    app = create_app(path, admin_email=ADMIN_EMAIL, admin_password=ADMIN_PASSWORD)
    c = TestClient(app)
    c.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert c.get("/api/auth/me").json()["role"] == "admin"
    import json
    users = json.loads(path.read_text())["users"]
    assert len(users) == 1


# ---- exchange rates ----

def test_seed_rates(user):
    r = user.get("/api/rates").json()
    assert r["reference_currency"] == "INR"
    assert r["rates"]["INR"] == "1"
    assert r["rates"]["USD"] == "100"
    assert {"EUR", "GBP", "JPY", "AED", "SGD", "AUD", "CAD", "CHF", "CNY"} <= r["rates"].keys()


def test_only_admin_can_change_rates(user, admin):
    rates = user.get("/api/rates").json()["rates"]
    assert user.put("/api/rates", json={"rates": {**rates, "USD": "90"}}).status_code == 403
    r = admin.put("/api/rates", json={"rates": {**rates, "USD": "90"}})
    assert r.status_code == 200
    assert r.json()["updated_by"] == ADMIN_EMAIL
    assert user.get("/api/rates").json()["rates"]["USD"] == "90"


@pytest.mark.parametrize("change", [{"USD": "0"}, {"USD": "-1"}, {"INR": "2"}, {"US": "83"}])
def test_invalid_rates(admin, change):
    rates = admin.get("/api/rates").json()["rates"]
    assert admin.put("/api/rates", json={"rates": {**rates, **change}}).status_code == 400


def test_cannot_remove_currency_in_use(admin, user, group):
    add_example(user, group["id"])
    rates = admin.get("/api/rates").json()["rates"]
    rates.pop("EUR")
    r = admin.put("/api/rates", json={"rates": rates})
    assert r.status_code == 400 and "EUR" in r.json()["detail"]


def test_admin_can_add_currency(admin, user, group):
    rates = admin.get("/api/rates").json()["rates"]
    assert admin.put("/api/rates", json={"rates": {**rates, "NZD": "55"}}).status_code == 200
    assert add(user, group["id"], description="Ice cream", paid_by="Bob", amount="10", currency="NZD", split_among=EVERYONE).status_code == 201


# ---- groups & expenses ----

def test_example_summary_with_common_rates(user, group):
    # Common table: USD = 100 INR (fixed), EUR = 100.7455 INR (seed)
    add_example(user, group["id"])
    s = user.get(f"/api/groups/{group['id']}/summary").json()
    assert s["base_currency"] == "INR"
    assert [(e["description"], e["base_amount"], e["share_per_person"], e["remainder_absorbed_by_payer"]) for e in s["expenses"]] == [
        ("Hotel", "12000.00", "4000.00", "0.00"),
        ("Dinner", "3000.00", "1000.00", "0.00"),
        ("Taxi", "3022.37", "1511.18", "0.01"),
    ]
    # Alice   = 12000 - 4000 - 1000 - 1511.18 =  5488.82
    # Bob     = 3000 - 4000 - 1000            = -2000.00
    # Charlie = 3022.36 - 4000 - 1000 - 1511.18 = -3488.82 (payer keeps the 0.01 remainder)
    assert s["balances"] == [
        {"member": "Alice", "balance": "5488.82"},
        {"member": "Bob", "balance": "-2000.00"},
        {"member": "Charlie", "balance": "-3488.82"},
    ]
    assert s["settlements"] == [
        {"from": "Charlie", "to": "Alice", "amount": "3488.82"},
        {"from": "Bob", "to": "Alice", "amount": "2000.00"},
    ]


def test_group_base_defaults_to_user_country_and_can_be_overridden(app):
    c = signup(app, "us@example.com", country="US")
    assert c.post("/api/groups", json={"name": "A"}).json()["base_currency"] == "USD"
    assert c.post("/api/groups", json={"name": "B", "base_currency": "EUR"}).json()["base_currency"] == "EUR"
    assert c.post("/api/groups", json={"name": "C", "base_currency": "XYZ"}).status_code == 400


def test_usd_group_converts_inr_expense(app):
    c = signup(app, "us2@example.com", country="US")
    g = c.post("/api/groups", json={"name": "US trip", "members": ["A", "B"]}).json()
    add(c, g["id"], description="Chai", paid_by="A", amount="1000", currency="INR", split_among=["A", "B"])
    s = c.get(f"/api/groups/{g['id']}/summary").json()
    assert s["expenses"][0]["base_amount"] == "10.00"
    assert s["settlements"] == [{"from": "B", "to": "A", "amount": "5.00"}]


def test_users_only_see_own_groups_admin_sees_all(app, user, admin, group):
    other = signup(app, "eve@example.com")
    assert other.get("/api/groups").json() == []
    assert other.get(f"/api/groups/{group['id']}").status_code == 404
    assert other.get(f"/api/groups/{group['id']}/summary").status_code == 404
    assert add(other, group["id"], description="x", paid_by="Alice", amount="1", currency="INR", split_among=["Alice"]).status_code == 404
    assert other.delete(f"/api/groups/{group['id']}").status_code == 404
    assert admin.get("/api/groups").json() == [
        {"id": group["id"], "name": "Trip", "base_currency": "INR", "owner_email": "alice@example.com"}
    ]
    assert "owner_email" not in user.get("/api/groups").json()[0]
    assert admin.get(f"/api/groups/{group['id']}/summary").status_code == 200


def test_data_persists_across_restarts(tmp_path):
    path = tmp_path / "db.json"
    c = TestClient(create_app(path))
    c.post("/api/auth/signup", json={"email": "p@example.com", "password": "user-pass-123", "country": "IN"})
    g = c.post("/api/groups", json={"name": "T", "members": EVERYONE}).json()
    add_example(c, g["id"])
    fresh = TestClient(create_app(path))
    fresh.post("/api/auth/login", json={"email": "p@example.com", "password": "user-pass-123"})
    assert len(fresh.get(f"/api/groups/{g['id']}/summary").json()["expenses"]) == 3


@pytest.mark.parametrize("payload, message", [
    ({"paid_by": "Zed"}, "not a member"),
    ({"split_among": []}, "at least one participant"),
    ({"split_among": ["Alice", "Zed"]}, "Not members"),
    ({"currency": "XYZ"}, "not in the exchange rate table"),
    ({"amount": "0"}, "greater than zero"),
    ({"amount": "-5"}, "greater than zero"),
    ({"amount": "10.123"}, "decimal places"),
    ({"description": "  "}, "Description"),
])
def test_expense_validation(user, group, payload, message):
    body = {"description": "X", "paid_by": "Alice", "amount": "10", "currency": "INR", "split_among": ["Alice", "Bob"]}
    body.update(payload)
    r = add(user, group["id"], **body)
    assert r.status_code == 400
    assert message in r.json()["detail"]


def test_rounding_remainder_two_decimals(user, group):
    add(user, group["id"], description="Snacks", paid_by="Alice", amount="100", currency="INR", split_among=EVERYONE)
    s = user.get(f"/api/groups/{group['id']}/summary").json()
    assert s["expenses"][0]["share_per_person"] == "33.33"
    assert s["expenses"][0]["remainder_absorbed_by_payer"] == "0.01"
    assert [b["balance"] for b in s["balances"]] == ["66.66", "-33.33", "-33.33"]


def test_duplicate_member_rejected(user, group):
    assert user.post(f"/api/groups/{group['id']}/members", json={"name": "alice"}).status_code == 400


def test_cannot_remove_member_with_expenses(user, group):
    add_example(user, group["id"])
    assert user.delete(f"/api/groups/{group['id']}/members/Bob").status_code == 400
    user.post(f"/api/groups/{group['id']}/members", json={"name": "Dave"})
    assert user.delete(f"/api/groups/{group['id']}/members/Dave").status_code == 200


def test_rate_change_recomputes_balances(user, admin, group):
    add_example(user, group["id"])
    rates = admin.get("/api/rates").json()["rates"]
    admin.put("/api/rates", json={"rates": {**rates, "USD": "90"}})
    s = user.get(f"/api/groups/{group['id']}/summary").json()
    assert s["expenses"][0]["base_amount"] == "10800.00"


def test_delete_expense_updates_settlements(user, group):
    add_example(user, group["id"])
    for e in user.get(f"/api/groups/{group['id']}/summary").json()["expenses"]:
        assert user.delete(f"/api/groups/{group['id']}/expenses/{e['id']}").status_code == 204
    assert user.get(f"/api/groups/{group['id']}/summary").json()["settlements"] == []
