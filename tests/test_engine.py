from decimal import Decimal

import pytest

from splitter.engine import ExpenseInput, compute_balances, compute_settlements, split_expense
from splitter.money import MoneyError, convert_to_base, to_major_str, to_minor

# Sample rates for tests only; not real market rates.
SAMPLE_RATES = {"INR": Decimal("1"), "USD": Decimal("83"), "EUR": Decimal("90")}
FRIENDS = ["Alice", "Bob", "Charlie"]


def example_expenses():
    return [
        ExpenseInput("Alice", Decimal("120"), "USD", FRIENDS),               # Hotel
        ExpenseInput("Bob", Decimal("3000"), "INR", FRIENDS),                # Dinner
        ExpenseInput("Charlie", Decimal("30"), "EUR", ["Alice", "Charlie"]),  # Taxi
    ]


def test_example_balances():
    # Hotel 120*83 = 9960 -> 3320 each; Dinner 3000 -> 1000 each; Taxi 30*90 = 2700 -> 1350 each (A, C)
    # Alice   = 9960 - 3320 - 1000 - 1350 =  4290
    # Bob     = 3000 - 3320 - 1000        = -1320
    # Charlie = 2700 - 3320 - 1000 - 1350 = -2970
    balances = compute_balances(FRIENDS, example_expenses(), "INR", SAMPLE_RATES)
    assert balances == {"Alice": 429000, "Bob": -132000, "Charlie": -297000}
    assert sum(balances.values()) == 0


def test_example_settlements():
    balances = compute_balances(FRIENDS, example_expenses(), "INR", SAMPLE_RATES)
    result = [(s.payer, s.payee, s.amount) for s in compute_settlements(balances)]
    assert result == [("Charlie", "Alice", 297000), ("Bob", "Alice", 132000)]


def test_payer_absorbs_remainder():
    exp = ExpenseInput("A", Decimal("100"), "INR", ["A", "B", "C"])
    b = split_expense(exp, "INR", {})
    assert (b.base_amount, b.share, b.remainder) == (10000, 3333, 1)
    balances = compute_balances(["A", "B", "C"], [exp], "INR", {})
    assert balances == {"A": 6666, "B": -3333, "C": -3333}


def test_payer_not_in_split():
    exp = ExpenseInput("A", Decimal("100"), "INR", ["B", "C"])
    assert compute_balances(["A", "B", "C"], [exp], "INR", {}) == {"A": 10000, "B": -5000, "C": -5000}


def test_payer_only_participant_nets_zero():
    exp = ExpenseInput("A", Decimal("50"), "INR", ["A"])
    assert compute_balances(["A", "B"], [exp], "INR", {}) == {"A": 0, "B": 0}
    assert compute_settlements({"A": 0, "B": 0}) == []


def test_conversion_rounds_half_up_to_base_minor_units():
    # 0.01 USD * 83.455 = 0.83455 INR -> 83 paise
    assert convert_to_base(1, "USD", "INR", {"INR": Decimal(1), "USD": Decimal("83.455")}) == 83
    # 0.03 USD * 83.5 = 2.505 INR -> 251 paise
    assert convert_to_base(3, "USD", "INR", {"INR": Decimal(1), "USD": Decimal("83.5")}) == 251


def test_cross_rate_conversion_via_reference():
    rates = {"INR": Decimal(1), "USD": Decimal(100), "EUR": Decimal("100.7455")}
    # 1000 INR -> USD at 1 USD = 100 INR
    assert convert_to_base(100000, "INR", "USD", rates) == 1000
    # 30 EUR -> USD = 30 * 100.7455 / 100 = 30.223365 -> 30.22
    assert convert_to_base(3000, "EUR", "USD", rates) == 3022


def test_zero_decimal_and_three_decimal_currencies():
    assert to_minor("500", "JPY") == 500
    assert to_minor("1.250", "KWD") == 1250
    assert to_major_str(1250, "KWD") == "1.250"
    # 500 JPY * 0.56 = 280.00 INR
    assert convert_to_base(500, "JPY", "INR", {"INR": Decimal(1), "JPY": Decimal("0.56")}) == 28000
    with pytest.raises(MoneyError):
        to_minor("10.5", "JPY")
    with pytest.raises(MoneyError):
        to_minor("10.555", "USD")


def test_missing_rate_raises():
    with pytest.raises(MoneyError):
        convert_to_base(100, "GBP", "INR", SAMPLE_RATES)


def test_empty_split_rejected():
    with pytest.raises(ValueError):
        split_expense(ExpenseInput("A", Decimal("10"), "INR", []), "INR", {})


def test_settlements_clear_all_balances_with_at_most_n_minus_1_transfers():
    balances = {"A": 5000, "B": -2000, "C": -2500, "D": 1500, "E": -2000}
    settlements = compute_settlements(balances)
    assert len(settlements) <= len(balances) - 1
    remaining = dict(balances)
    for s in settlements:
        assert s.amount > 0
        remaining[s.payer] += s.amount
        remaining[s.payee] -= s.amount
    assert all(v == 0 for v in remaining.values())


def test_unbalanced_input_rejected():
    with pytest.raises(ValueError):
        compute_settlements({"A": 100, "B": -50})
