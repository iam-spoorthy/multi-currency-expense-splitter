import logging
import os
import time
import uuid
from decimal import Decimal
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import auth
from .engine import ExpenseInput, compute_balances, compute_settlements, split_expense
from .models import (
    Database, Expense, ExpenseCreate, Group, GroupCreate, LoginRequest, MemberCreate,
    RatesUpdate, Session, SignupRequest, User,
)
from .money import MoneyError, normalize_currency, to_major_str, to_minor
from .reference import COUNTRIES, REFERENCE_CURRENCY, SEED_RATES
from .storage import JsonStore

log = logging.getLogger("splitter")

STATIC_DIR = Path(__file__).parent / "static"
DEFAULT_DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "db.json"
SESSION_COOKIE = "splitter_session"


def _bad(msg: str) -> HTTPException:
    return HTTPException(status_code=400, detail=msg)


def _currency(code: str) -> str:
    try:
        return normalize_currency(code)
    except MoneyError as e:
        raise _bad(str(e))


def _clean_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise _bad("Member name cannot be empty")
    return name


def _add_member(group: Group, name: str) -> None:
    name = _clean_name(name)
    if any(m.lower() == name.lower() for m in group.members):
        raise _bad(f"Member {name!r} already exists")
    group.members.append(name)


def _get_group(db: Database, group_id: str, user: User) -> Group:
    group = db.groups.get(group_id)
    # Report "not found" for other users' groups so ids can't be probed.
    if group is None or (user.role != "admin" and group.owner_id != user.id):
        raise HTTPException(status_code=404, detail="Group not found")
    return group


def _public_user(user: User) -> dict:
    return {
        "id": user.id, "email": user.email, "role": user.role,
        "country": user.country, "base_currency": user.base_currency,
    }


def _to_input(e: Expense) -> ExpenseInput:
    return ExpenseInput(e.paid_by, e.amount, e.currency, e.split_among)


def _summary(group: Group, rates) -> dict:
    base = group.base_currency
    expenses = []
    for e in group.expenses:
        b = split_expense(_to_input(e), base, rates)
        expenses.append({
            **e.model_dump(mode="json"),
            "amount": to_major_str(to_minor(e.amount, e.currency), e.currency),
            "base_amount": to_major_str(b.base_amount, base),
            "share_per_person": to_major_str(b.share, base),
            "remainder_absorbed_by_payer": to_major_str(b.remainder, base),
        })
    balances = compute_balances(group.members, [_to_input(e) for e in group.expenses], base, rates)
    settlements = compute_settlements(balances)
    return {
        "base_currency": base,
        "expenses": expenses,
        "balances": [{"member": m, "balance": to_major_str(v, base)} for m, v in balances.items()],
        "settlements": [
            {"from": s.payer, "to": s.payee, "amount": to_major_str(s.amount, base)}
            for s in settlements
        ],
    }


def _currencies_in_use(db: Database) -> set:
    used = {u.base_currency for u in db.users.values()}
    for g in db.groups.values():
        used.add(g.base_currency)
        used.update(e.currency for e in g.expenses)
    return used


def create_app(
    data_file: Optional[Path] = None,
    admin_email: Optional[str] = None,
    admin_password: Optional[str] = None,
    secure_cookies: Optional[bool] = None,
) -> FastAPI:
    store = JsonStore(data_file or Path(os.environ.get("SPLITTER_DATA_FILE", DEFAULT_DATA_FILE)))
    admin_email = admin_email or os.environ.get("ADMIN_EMAIL")
    admin_password = admin_password or os.environ.get("ADMIN_PASSWORD")
    admin_country = os.environ.get("ADMIN_COUNTRY", "IN")
    if secure_cookies is None:
        secure_cookies = os.environ.get("COOKIE_SECURE", "0") == "1"

    with store.transaction() as db:
        if not db.rate_table.rates:
            db.rate_table.rates = dict(SEED_RATES)
            db.rate_table.updated_at = time.time()
            db.rate_table.updated_by = "seed"
        if admin_email and admin_password:
            email = auth.normalize_email(admin_email)
            auth.check_password_policy(admin_password)
            if admin_country not in COUNTRIES:
                raise ValueError(f"ADMIN_COUNTRY {admin_country!r} is not a supported country code")
            existing = next((u for u in db.users.values() if u.email == email), None)
            if existing and existing.role != "admin":
                log.warning("ADMIN_EMAIL %s belongs to a regular user; not promoting it", email)
            elif existing is None:
                uid = uuid.uuid4().hex[:12]
                db.users[uid] = User(
                    id=uid, email=email, password_hash=auth.hash_password(admin_password),
                    role="admin", country=admin_country, base_currency=COUNTRIES[admin_country][1],
                )
        elif not any(u.role == "admin" for u in db.users.values()):
            log.warning("No admin account exists; set ADMIN_EMAIL and ADMIN_PASSWORD to create one")

    app = FastAPI(title="Multi-currency expense splitter")

    def current_user(request: Request) -> User:
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            db = store.load()
            session = db.sessions.get(auth.hash_token(token))
            if session and session.expires_at > time.time():
                user = db.users.get(session.user_id)
                if user:
                    return user
        raise HTTPException(status_code=401, detail="Please sign in")

    def require_admin(user: User = Depends(current_user)) -> User:
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Only admins can do this")
        return user

    def start_session(db: Database, user: User, response: Response) -> None:
        now = time.time()
        db.sessions = {k: s for k, s in db.sessions.items() if s.expires_at > now}
        token = auth.new_session_token()
        db.sessions[auth.hash_token(token)] = Session(user_id=user.id, expires_at=now + auth.SESSION_TTL_SECONDS)
        response.set_cookie(
            SESSION_COOKIE, token, max_age=auth.SESSION_TTL_SECONDS,
            httponly=True, samesite="strict", secure=secure_cookies,
        )

    # ---- auth ----

    @app.get("/api/countries")
    def countries() -> List[dict]:
        return [{"code": c, "name": n, "currency": cur} for c, (n, cur) in COUNTRIES.items()]

    @app.post("/api/auth/signup", status_code=201)
    def signup(body: SignupRequest, response: Response) -> dict:
        try:
            email = auth.normalize_email(body.email)
            auth.check_password_policy(body.password)
        except ValueError as e:
            raise _bad(str(e))
        country = (body.country or "").strip().upper()
        if country not in COUNTRIES:
            raise _bad("Select a supported country")
        with store.transaction() as db:
            if any(u.email == email for u in db.users.values()):
                raise HTTPException(status_code=409, detail="An account with this email already exists")
            uid = uuid.uuid4().hex[:12]
            user = User(
                id=uid, email=email, password_hash=auth.hash_password(body.password),
                role="user", country=country, base_currency=COUNTRIES[country][1],
            )
            db.users[uid] = user
            start_session(db, user, response)
        return _public_user(user)

    @app.post("/api/auth/login")
    def login(body: LoginRequest, response: Response) -> dict:
        email = (body.email or "").strip().lower()
        with store.transaction() as db:
            user = next((u for u in db.users.values() if u.email == email), None)
            # Hash even for unknown emails so response time doesn't reveal which accounts exist.
            stored = user.password_hash if user else auth.DUMMY_HASH
            if not auth.verify_password(body.password or "", stored) or user is None:
                raise HTTPException(status_code=401, detail="Invalid email or password")
            start_session(db, user, response)
        return _public_user(user)

    @app.post("/api/auth/logout", status_code=204)
    def logout(request: Request, response: Response) -> None:
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            with store.transaction() as db:
                db.sessions.pop(auth.hash_token(token), None)
        response.delete_cookie(SESSION_COOKIE)

    @app.get("/api/auth/me")
    def me(user: User = Depends(current_user)) -> dict:
        return _public_user(user)

    # ---- exchange rates ----

    @app.get("/api/rates")
    def get_rates(user: User = Depends(current_user)) -> dict:
        table = store.load().rate_table
        return {"reference_currency": REFERENCE_CURRENCY, **table.model_dump(mode="json")}

    @app.put("/api/rates")
    def set_rates(body: RatesUpdate, admin: User = Depends(require_admin)) -> dict:
        rates = {}
        for code, rate in body.rates.items():
            code = _currency(code)
            if not rate.is_finite() or rate <= 0:
                raise _bad(f"Rate for {code} must be a positive number")
            rates[code] = rate
        if rates.get(REFERENCE_CURRENCY, Decimal(1)) != 1:
            raise _bad(f"{REFERENCE_CURRENCY} is the reference currency; its rate must be 1")
        rates[REFERENCE_CURRENCY] = Decimal(1)
        with store.transaction() as db:
            missing = sorted(_currencies_in_use(db) - rates.keys())
            if missing:
                raise _bad(f"Cannot remove currencies still in use: {', '.join(missing)}")
            db.rate_table.rates = rates
            db.rate_table.updated_at = time.time()
            db.rate_table.updated_by = admin.email
            table = db.rate_table
        return {"reference_currency": REFERENCE_CURRENCY, **table.model_dump(mode="json")}

    # ---- groups ----

    @app.get("/api/groups")
    def list_groups(user: User = Depends(current_user)) -> List[dict]:
        db = store.load()
        groups = []
        for g in db.groups.values():
            if user.role != "admin" and g.owner_id != user.id:
                continue
            item = {"id": g.id, "name": g.name, "base_currency": g.base_currency}
            if user.role == "admin":
                owner = db.users.get(g.owner_id) if g.owner_id else None
                item["owner_email"] = owner.email if owner else None
            groups.append(item)
        return groups

    @app.post("/api/groups", status_code=201)
    def create_group(body: GroupCreate, user: User = Depends(current_user)) -> Group:
        name = (body.name or "").strip()
        if not name:
            raise _bad("Group name cannot be empty")
        base = _currency(body.base_currency) if body.base_currency else user.base_currency
        with store.transaction() as db:
            if base not in db.rate_table.rates:
                raise _bad(f"{base} is not in the exchange rate table")
            group = Group(id=uuid.uuid4().hex[:12], name=name, base_currency=base, owner_id=user.id)
            for m in body.members:
                _add_member(group, m)
            db.groups[group.id] = group
        return group

    @app.get("/api/groups/{group_id}")
    def get_group(group_id: str, user: User = Depends(current_user)) -> Group:
        return _get_group(store.load(), group_id, user)

    @app.delete("/api/groups/{group_id}", status_code=204)
    def delete_group(group_id: str, user: User = Depends(current_user)) -> None:
        with store.transaction() as db:
            _get_group(db, group_id, user)
            del db.groups[group_id]

    @app.post("/api/groups/{group_id}/members", status_code=201)
    def add_member(group_id: str, body: MemberCreate, user: User = Depends(current_user)) -> Group:
        with store.transaction() as db:
            group = _get_group(db, group_id, user)
            _add_member(group, body.name)
        return group

    @app.delete("/api/groups/{group_id}/members/{name}")
    def remove_member(group_id: str, name: str, user: User = Depends(current_user)) -> Group:
        with store.transaction() as db:
            group = _get_group(db, group_id, user)
            if name not in group.members:
                raise HTTPException(status_code=404, detail="Member not found")
            if any(e.paid_by == name or name in e.split_among for e in group.expenses):
                raise _bad(f"{name} is part of existing expenses; delete those expenses first")
            group.members.remove(name)
        return group

    @app.post("/api/groups/{group_id}/expenses", status_code=201)
    def add_expense(group_id: str, body: ExpenseCreate, user: User = Depends(current_user)) -> Expense:
        with store.transaction() as db:
            group = _get_group(db, group_id, user)
            description = (body.description or "").strip()
            if not description:
                raise _bad("Description cannot be empty")
            if body.paid_by not in group.members:
                raise _bad(f"Payer {body.paid_by!r} is not a member of this group")
            participants = list(dict.fromkeys(body.split_among))
            if not participants:
                raise _bad("Select at least one participant")
            unknown = [p for p in participants if p not in group.members]
            if unknown:
                raise _bad(f"Not members of this group: {', '.join(unknown)}")
            currency = _currency(body.currency)
            if currency not in db.rate_table.rates:
                raise _bad(f"{currency} is not in the exchange rate table")
            try:
                minor = to_minor(body.amount, currency)
            except MoneyError as e:
                raise _bad(str(e))
            if minor <= 0:
                raise _bad("Amount must be greater than zero")
            expense = Expense(
                id=uuid.uuid4().hex[:12],
                description=description,
                paid_by=body.paid_by,
                amount=body.amount,
                currency=currency,
                split_among=participants,
            )
            group.expenses.append(expense)
        return expense

    @app.delete("/api/groups/{group_id}/expenses/{expense_id}", status_code=204)
    def delete_expense(group_id: str, expense_id: str, user: User = Depends(current_user)) -> None:
        with store.transaction() as db:
            group = _get_group(db, group_id, user)
            before = len(group.expenses)
            group.expenses = [e for e in group.expenses if e.id != expense_id]
            if len(group.expenses) == before:
                raise HTTPException(status_code=404, detail="Expense not found")

    @app.get("/api/groups/{group_id}/summary")
    def summary(group_id: str, user: User = Depends(current_user)) -> dict:
        db = store.load()
        return _summary(_get_group(db, group_id, user), db.rate_table.rates)

    # ---- pages ----

    def page(name: str) -> FileResponse:
        return FileResponse(STATIC_DIR / name, headers={"Cache-Control": "no-store"})

    def signed_in(request: Request) -> bool:
        try:
            current_user(request)
            return True
        except HTTPException:
            return False

    @app.get("/", response_model=None)
    def index(request: Request):
        if not signed_in(request):
            return RedirectResponse("/login", status_code=303)
        return page("index.html")

    @app.get("/login", response_model=None)
    def login_page(request: Request):
        return RedirectResponse("/", status_code=303) if signed_in(request) else page("login.html")

    @app.get("/signup", response_model=None)
    def signup_page(request: Request):
        return RedirectResponse("/", status_code=303) if signed_in(request) else page("signup.html")

    @app.middleware("http")
    async def no_cache_static(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
