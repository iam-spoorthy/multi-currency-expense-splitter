"""Balance and settlement calculation. Pure functions, no I/O."""
import heapq
from dataclasses import dataclass
from decimal import Decimal
from typing import Dict, List, Mapping, Sequence

from .money import convert_to_base, to_minor


@dataclass(frozen=True)
class ExpenseInput:
    paid_by: str
    amount: Decimal
    currency: str
    split_among: Sequence[str]


@dataclass(frozen=True)
class ExpenseBreakdown:
    base_amount: int
    share: int
    remainder: int


@dataclass(frozen=True)
class Settlement:
    payer: str
    payee: str
    amount: int


def split_expense(
    expense: ExpenseInput, base_currency: str, rates: Mapping[str, Decimal]
) -> ExpenseBreakdown:
    """Equal split in base minor units. The payer absorbs any indivisible remainder."""
    if not expense.split_among:
        raise ValueError("An expense must be split among at least one participant")
    base_amount = convert_to_base(
        to_minor(expense.amount, expense.currency), expense.currency, base_currency, rates
    )
    share, remainder = divmod(base_amount, len(expense.split_among))
    return ExpenseBreakdown(base_amount=base_amount, share=share, remainder=remainder)


def compute_balances(
    members: Sequence[str],
    expenses: Sequence[ExpenseInput],
    base_currency: str,
    rates: Mapping[str, Decimal],
) -> Dict[str, int]:
    """Net balance per member in base minor units: positive = is owed, negative = owes."""
    balances = {m: 0 for m in members}
    for exp in expenses:
        b = split_expense(exp, base_currency, rates)
        # Payer is credited only what participants actually owe, so the
        # remainder stays with the payer and balances always sum to zero.
        balances[exp.paid_by] += b.share * len(exp.split_among)
        for person in exp.split_among:
            balances[person] -= b.share
    return balances


def compute_settlements(balances: Mapping[str, int]) -> List[Settlement]:
    """Greedy: repeatedly match the largest debtor with the largest creditor.

    Produces at most N-1 transfers. Not guaranteed to be the global minimum
    number of transfers (that problem is NP-hard).
    """
    if sum(balances.values()) != 0:
        raise ValueError("Balances do not sum to zero")
    creditors = [(-amt, name) for name, amt in balances.items() if amt > 0]
    debtors = [(amt, name) for name, amt in balances.items() if amt < 0]
    heapq.heapify(creditors)
    heapq.heapify(debtors)

    settlements: List[Settlement] = []
    while creditors and debtors:
        neg_credit, creditor = heapq.heappop(creditors)
        debt, debtor = heapq.heappop(debtors)
        amount = min(-neg_credit, -debt)
        settlements.append(Settlement(payer=debtor, payee=creditor, amount=amount))
        if -neg_credit > amount:
            heapq.heappush(creditors, (neg_credit + amount, creditor))
        if -debt > amount:
            heapq.heappush(debtors, (debt + amount, debtor))
    return settlements
