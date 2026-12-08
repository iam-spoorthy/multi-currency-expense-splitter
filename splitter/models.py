from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

Role = Literal["user", "admin"]


class Expense(BaseModel):
    id: str
    description: str
    paid_by: str
    amount: Decimal
    currency: str
    split_among: List[str]


class Group(BaseModel):
    id: str
    name: str
    base_currency: str
    # None for groups created before accounts existed; only admins can see those.
    owner_id: Optional[str] = None
    members: List[str] = Field(default_factory=list)
    expenses: List[Expense] = Field(default_factory=list)


class User(BaseModel):
    id: str
    email: str
    password_hash: str
    role: Role = "user"
    country: str
    base_currency: str


class Session(BaseModel):
    user_id: str
    expires_at: float


class RateTable(BaseModel):
    # rates[c] = value of 1 unit of currency c in the reference currency
    rates: Dict[str, Decimal] = Field(default_factory=dict)
    updated_at: Optional[float] = None
    updated_by: Optional[str] = None


class Database(BaseModel):
    groups: Dict[str, Group] = Field(default_factory=dict)
    users: Dict[str, User] = Field(default_factory=dict)
    # keyed by sha256 of the session token
    sessions: Dict[str, Session] = Field(default_factory=dict)
    rate_table: RateTable = Field(default_factory=RateTable)


class SignupRequest(BaseModel):
    email: str
    password: str
    country: str


class LoginRequest(BaseModel):
    email: str
    password: str


class GroupCreate(BaseModel):
    name: str
    base_currency: Optional[str] = None
    members: List[str] = Field(default_factory=list)


class MemberCreate(BaseModel):
    name: str


class RatesUpdate(BaseModel):
    rates: Dict[str, Decimal]


class ExpenseCreate(BaseModel):
    description: str
    paid_by: str
    amount: Decimal
    currency: str
    split_among: List[str]
