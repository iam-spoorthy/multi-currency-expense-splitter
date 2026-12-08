# Multi-currency Expense Splitter

A web app for groups of people who share costs in more than one currency (trips, flatmates,
events). Members record who paid for what, in whatever currency it was paid; the app converts
everything into the group's base currency, splits each expense equally among the selected
participants, shows how much each person owes or is owed, and lists the payments needed to
settle everyone up.

## Features

- **Expenses paid by different members**, each with its own currency and its own set of participants.
- **Equal split** among the selected participants (the payer may or may not be one of them).
- **Multiple currencies**, converted through one common exchange-rate table.
- **Balances**: net amount each member owes or is owed, in the group's base currency.
- **Settlements**: the list of "X pays Y amount" transfers that clears all balances.
- **Sign up / sign in** with email and password.
- **Role-based access control (RBAC)**: `user` and `admin`. Only admins can change exchange rates.
- **Location-based base currency**: the country chosen at sign-up sets the user's default currency.
- **Persistence** in a JSON file, so data survives server restarts.

## Worked example

Group base currency INR; rates USD = ₹100, EUR = ₹100.7455.

| Expense | Paid by | Amount | Split among | In INR | Each pays |
|---|---|---|---|---|---|
| Hotel | Alice | USD 120 | Alice, Bob, Charlie | 12,000.00 | 4,000.00 |
| Dinner | Bob | INR 3,000 | Alice, Bob, Charlie | 3,000.00 | 1,000.00 |
| Taxi | Charlie | EUR 30 | Alice, Charlie | 3,022.37 | 1,511.18 (Charlie absorbs ₹0.01) |

Balances: Alice is owed ₹5,488.82, Bob owes ₹2,000.00, Charlie owes ₹3,488.82.
Settlements: Charlie pays Alice ₹3,488.82; Bob pays Alice ₹2,000.00.
This exact scenario is asserted in `tests/test_api.py` and `tests/test_ui_e2e.py`.

## Tech stack

| Layer | Technology |
|---|---|
| Language | Python 3.9+ |
| Web framework | FastAPI |
| Validation / models | Pydantic v2 |
| Server | Uvicorn (run with `--factory`) |
| Frontend | Plain HTML, CSS and vanilla JavaScript, served by FastAPI; no build step, no framework |
| Storage | One JSON file (`data/db.json`), written atomically under a lock |
| Password hashing | PBKDF2-HMAC-SHA256 from the standard library (`hashlib`) |
| Tests | pytest, FastAPI `TestClient` (httpx), Playwright driving local Google Chrome |

## Project layout

```
.
├── CLAUDE.md                 this file
├── requirements.txt          Python dependencies
├── .gitignore
├── data/                     runtime data (git-ignored): db.json
├── splitter/
│   ├── api.py                create_app(): routes, auth, RBAC, validation, page serving
│   ├── engine.py             pure calculation: split, balances, settlements
│   ├── money.py              currency codes, minor units, Decimal parsing, conversion
│   ├── reference.py          reference currency, seed rates, country -> currency map
│   ├── auth.py               password hashing/verification, session tokens, email/password rules
│   ├── models.py             Pydantic models for stored data and request bodies
│   ├── storage.py            JsonStore: load() and transaction()
│   └── static/
│       ├── index.html        main app (groups, members, expenses, balances, settlements, rates)
│       ├── login.html        sign-in page
│       ├── signup.html       sign-up page (country dropdown, pre-selected from the browser)
│       ├── app.js            main app logic
│       ├── common.js         shared helpers: api(), el(), toast(), money(), guarded()
│       ├── style.css         white + blue theme, black text
│       └── favicon.svg
└── tests/
    ├── test_engine.py        calculation, rounding, conversion, settlements
    ├── test_api.py           API, validation, auth, RBAC, persistence
    └── test_ui_e2e.py        real-browser flows for user and admin (skips without Chrome)
```

### How a request flows

```
Browser (index.html + app.js)
   │  fetch /api/...  (session cookie sent automatically)
   ▼
FastAPI route in api.py
   ├─ current_user / require_admin  → reads session from JsonStore
   ├─ validation (members, currency, amount, ownership)
   ├─ JsonStore.transaction()       → load db.json, mutate, atomic write
   └─ summary: engine.compute_balances + compute_settlements on stored expenses
```

Balances are never stored; they are recomputed from the expense list on every summary request,
so editing rates or deleting expenses can never leave stale totals.

## Setup and running

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install chrome   # optional, only if Google Chrome is not installed

ADMIN_EMAIL=admin@example.com ADMIN_PASSWORD='choose-a-strong-password' \
  .venv/bin/uvicorn splitter.api:create_app --factory --reload
```

Open http://localhost:8000. You are redirected to `/login`; create a normal account at `/signup`
or sign in with the admin credentials from the environment.

`create_app` is a factory and there is no module-level `app`, so importing `splitter.api`
(for example from tests) never reads or writes the real data file.

### Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `ADMIN_EMAIL` | none | Admin account created on startup if no user has this email |
| `ADMIN_PASSWORD` | none | Password for that admin (min 8 characters) |
| `ADMIN_COUNTRY` | `IN` | Admin's country code, sets their base currency |
| `SPLITTER_DATA_FILE` | `data/db.json` | Path of the JSON data file |
| `COOKIE_SECURE` | `0` | Set to `1` to mark the session cookie `Secure` (required behind HTTPS) |

If an existing *regular* user already has `ADMIN_EMAIL`, they are not promoted; a warning is logged.

## Data model (`data/db.json`)

```
Database
├── users:      {id: User}        id, email, password_hash, role, country, base_currency
├── sessions:   {sha256(token): Session}   user_id, expires_at
├── rate_table: RateTable         rates {currency: Decimal}, updated_at, updated_by
└── groups:     {id: Group}       id, name, base_currency, owner_id, members [names], expenses
                 └── Expense      id, description, paid_by, amount, currency, split_among [names]
```

- Group **members are names**, not user accounts; one account manages the whole group.
- `amount` is stored exactly as entered (`Decimal`), in the expense's own currency.
- Groups created before accounts existed have `owner_id: null`; only admins can see them.

## Calculation rules

### Money representation

- All arithmetic happens on **integer minor units** (paise, cents). Floats are never used for money.
- Inputs are parsed as `Decimal`. An amount with more decimals than its currency allows is rejected
  (`money.to_minor`). Minor units follow ISO 4217: JPY/KRW and similar have 0, KWD/BHD/OMR and
  similar have 3, everything else 2.
- Amounts must be greater than zero.

### Currency conversion

- One common rate table for the whole app. `rates[c]` = value of 1 unit of `c` in the reference
  currency **INR**, which is always exactly 1.
- Any currency converts to any other via the cross rate:
  `base_amount = amount × rates[expense_currency] / rates[group_base]`,
  rounded **half-up** to the base currency's minor units.
- Seed rates (`reference.py`): USD fixed at 100 by requirement; EUR, GBP, JPY, AED, SGD, AUD, CAD,
  CHF, CNY from exchangerate-api.com market rates on 2026-12-08. Admins can change them.
- Rates are applied when the summary is calculated, not stored per expense. Changing a rate
  re-prices every existing expense in that currency.

### Equal split and rounding

For an expense converted to `base_amount` (minor units) split among `n` participants:

```
share, remainder = divmod(base_amount, n)
each participant owes  share
payer is credited      share × n       (= base_amount − remainder)
```

The payer absorbs the indivisible remainder, so balances always sum to exactly zero.
Example: ₹100 among 3 → ₹33.33 each, payer absorbs ₹0.01.

### Balances

`balance = total credited as payer − total owed as participant`, per member, in base minor units.
Positive means the member is owed money; negative means they owe.

### Settlements

Greedy algorithm (`engine.compute_settlements`) using two heaps:

1. Put creditors (balance > 0) in a max-heap and debtors (balance < 0) in a max-heap by amount owed.
2. Pop the largest debtor and largest creditor; the debtor pays `min(debt, credit)`.
3. Push back whichever side still has a remainder; repeat until both heaps are empty.

This produces at most N−1 transfers in O(N log N). It is not guaranteed to be the global minimum
number of transfers (that problem is NP-hard), which is an accepted trade-off.

## Authentication and RBAC

- **Sign-up** (`/signup`): email, password (min 8 chars) and country. Always creates role `user`;
  any `role` field in the request is ignored. The country dropdown is pre-selected from the
  browser's language region, then timezone, falling back to India.
- **Passwords**: PBKDF2-HMAC-SHA256, 200,000 iterations, random 16-byte salt per user.
  Login hashes a dummy password for unknown emails so response time doesn't reveal which accounts exist.
- **Sessions**: a random token in an `HttpOnly`, `SameSite=Strict` cookie named `splitter_session`,
  valid 7 days. Only the SHA-256 of the token is stored. Expired sessions are pruned on login.
- **Roles**

| Action | user | admin |
|---|---|---|
| Create groups, members, expenses | own groups | any group |
| View groups and summaries | own groups | all groups (with owner email) |
| View exchange rates | yes | yes |
| Change, add or remove exchange rates | no (403) | yes |

- Accessing another user's group returns **404, not 403**, so group ids can't be probed.
- RBAC is enforced on the server. The UI also hides admin controls, but that is only cosmetic.

## API reference

All endpoints are JSON. Amounts in responses are decimal strings in major units (e.g. `"12000.00"`).
Errors return `{"detail": "message"}` with status 400 (validation), 401 (not signed in),
403 (not admin), 404 (not found or not yours), 409 (email taken) or 422 (malformed body).

| Method | Path | Access | Body / notes |
|---|---|---|---|
| GET | `/api/countries` | public | supported countries with currency |
| POST | `/api/auth/signup` | public | `{email, password, country}` → sets cookie |
| POST | `/api/auth/login` | public | `{email, password}` → sets cookie |
| POST | `/api/auth/logout` | any | clears session |
| GET | `/api/auth/me` | signed in | current user |
| GET | `/api/rates` | signed in | `{reference_currency, rates, updated_at, updated_by}` |
| PUT | `/api/rates` | admin | `{rates: {"USD": "100", ...}}` full replacement |
| GET | `/api/groups` | signed in | groups visible to you |
| POST | `/api/groups` | signed in | `{name, base_currency?, members?}`; base defaults to your currency |
| GET | `/api/groups/{id}` | owner/admin | group with members and raw expenses |
| DELETE | `/api/groups/{id}` | owner/admin | |
| POST | `/api/groups/{id}/members` | owner/admin | `{name}`; names are unique case-insensitively |
| DELETE | `/api/groups/{id}/members/{name}` | owner/admin | rejected if the member is in any expense |
| POST | `/api/groups/{id}/expenses` | owner/admin | `{description, paid_by, amount, currency, split_among}` |
| DELETE | `/api/groups/{id}/expenses/{expense_id}` | owner/admin | |
| GET | `/api/groups/{id}/summary` | owner/admin | converted expenses, balances, settlements |

Example summary response:

```json
{
  "base_currency": "INR",
  "expenses": [{"description": "Hotel", "paid_by": "Alice", "amount": "120.00", "currency": "USD",
                "split_among": ["Alice", "Bob", "Charlie"], "base_amount": "12000.00",
                "share_per_person": "4000.00", "remainder_absorbed_by_payer": "0.00"}],
  "balances": [{"member": "Alice", "balance": "8000.00"}, {"member": "Bob", "balance": "-4000.00"},
               {"member": "Charlie", "balance": "-4000.00"}],
  "settlements": [{"from": "Bob", "to": "Alice", "amount": "4000.00"},
                  {"from": "Charlie", "to": "Alice", "amount": "4000.00"}]
}
```

Pages: `/` (app, redirects to `/login` when signed out), `/login`, `/signup`
(both redirect to `/` when already signed in). HTML is served `no-store` and static files `no-cache`,
so browsers always pick up new code.

## Validation and edge cases handled

- Payer and every participant must be members of the group; at least one participant is required.
- Duplicate participants are de-duplicated; the payer need not be a participant.
- Currency must be a 3-letter code present in the rate table.
- INR must stay at exactly 1. Rates must be positive and finite.
- A currency cannot be removed while any expense, group base currency or user uses it.
- A member cannot be removed while they appear in an expense.
- Duplicate member names (case-insensitive) and duplicate account emails are rejected.

## UI

- **Theme**: white cards on a light-blue background, blue header and buttons, black text.
  Colours are CSS variables at the top of `static/style.css`.
- **Layout**: left column with groups, a new-group form and exchange rates; right column with the
  selected group's members, add-expense form, expenses table, balances and settlements.
  Collapses to one column below 900px.
- **Amounts** are formatted with `money(amount, currency)` (`Intl.NumberFormat`): `₹12,000.00`, `$120.00`.
- **Empty states** for no group selected, no groups, no members, no expenses and nothing to settle.
  The add-expense form is hidden until the group has at least one member.
- **Rates**: users see a read-only table; admins get editable rows, "+ Add currency" and "Save rates".
  After a rejected save the editor reloads the server's rates.
- Errors and confirmations appear as a toast in the bottom-right corner.

### Frontend conventions

- Every `<form>` needs a JS `onsubmit` handler that calls `ev.preventDefault()`; otherwise the browser
  does a GET to `/` and the data is silently lost.
- Build DOM with `el()` and `textContent`, never `innerHTML`, to avoid XSS.
- Hide elements with the `hidden` attribute; `[hidden]` is forced to `display: none !important`.
- Never do money arithmetic in the browser; display what the API returns.

## Testing

```bash
.venv/bin/python -m pytest -q
```

- `test_engine.py`: the worked example, remainder handling, payer not in split, cross-rate conversion,
  zero- and three-decimal currencies, settlement correctness and the N−1 bound.
- `test_api.py`: sign-up/login/logout, role enforcement, group isolation between users, rate
  validation and in-use protection, expense validation, persistence across restarts, page redirects.
- `test_ui_e2e.py`: starts a real server on a random port with a temporary data file and drives Chrome
  through the complete user and admin flows, failing on any JavaScript error. Run after any UI change.

Tests always use temporary data files; they never touch `data/db.json`.

## Known limitations

- **Single process only**: the JSON store uses an in-process lock. Running several Uvicorn workers
  or servers on the same file would lose updates; switch to SQLite/Postgres for that.
- **Whole-file reads and writes** on every request; fine for small groups, slow for large data.
- No login rate limiting, password reset, password change or user-management screen.
- Expenses cannot be edited (delete and re-add) and only equal splits are supported.
- Repayments are not recorded; settlements are suggestions computed from current expenses.
- Rates are manual (admin-maintained); there is no live rate feed or per-expense rate snapshot.

## Contributor notes

- Keep `engine.py` and `money.py` pure (no I/O, no FastAPI) so they stay easy to test.
- New endpoints go inside `create_app` and must use `current_user` or `require_admin`.
- Mutations must happen inside `store.transaction()`; raising inside it aborts the write.
- Never commit `data/` or `.env`; they contain password hashes, session tokens and secrets.
