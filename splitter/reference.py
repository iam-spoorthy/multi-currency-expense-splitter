from decimal import Decimal

REFERENCE_CURRENCY = "INR"

# Value of 1 unit in INR. USD is fixed at 100 by requirement; the rest are
# market rates from exchangerate-api.com as of 2026-12-08 00:02 UTC.
SEED_RATES = {
    "INR": Decimal("1"),
    "USD": Decimal("100"),
    "EUR": Decimal("100.7455"),
    "GBP": Decimal("120.4674"),
    "JPY": Decimal("0.5782"),
    "AED": Decimal("25.2723"),
    "SGD": Decimal("71.7154"),
    "AUD": Decimal("61.1471"),
    "CAD": Decimal("65.1678"),
    "CHF": Decimal("108.8258"),
    "CNY": Decimal("13.9495"),
}

# ISO 3166 country code -> (name, ISO 4217 currency)
COUNTRIES = {
    "IN": ("India", "INR"),
    "US": ("United States", "USD"),
    "GB": ("United Kingdom", "GBP"),
    "JP": ("Japan", "JPY"),
    "AE": ("United Arab Emirates", "AED"),
    "SG": ("Singapore", "SGD"),
    "AU": ("Australia", "AUD"),
    "CA": ("Canada", "CAD"),
    "CH": ("Switzerland", "CHF"),
    "CN": ("China", "CNY"),
    "DE": ("Germany", "EUR"),
    "FR": ("France", "EUR"),
    "IT": ("Italy", "EUR"),
    "ES": ("Spain", "EUR"),
    "NL": ("Netherlands", "EUR"),
    "IE": ("Ireland", "EUR"),
    "BE": ("Belgium", "EUR"),
    "AT": ("Austria", "EUR"),
    "PT": ("Portugal", "EUR"),
    "FI": ("Finland", "EUR"),
    "GR": ("Greece", "EUR"),
}
