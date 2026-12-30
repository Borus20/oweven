"""Amounts are whole numbers of the smallest unit: 2450 is 24.50 EUR, and 2450 is also 2450 JPY."""

import re
from decimal import Decimal, InvalidOperation

from babel import Locale
from babel.numbers import format_currency, get_currency_precision, get_territory_currencies

CURRENCIES = {code for place in Locale("en").territories for code in get_territory_currencies(place)}
# written small only these count, because "24 all you can eat" is not about Albania and "3 cup" not about Cuba
WELL_KNOWN = {
    "eur", "usd", "gbp", "jpy", "cny", "krw", "inr", "idr", "brl", "rub", "uah", "kzt", "chf", "pln", "czk", "huf",
    "sek", "nok", "dkk", "thb", "vnd", "php", "myr", "sgd", "hkd", "aud", "nzd", "mxn", "aed", "ils", "egp", "zar",
}  # fmt: skip
# nobody pays with these smallest units any more, although the tables still list them
WHOLE = {"IDR", "HUF", "COP", "UZS", "IRR", "LAK", "MMK", "KHR", "NGN"}
SIGNS = {
    "€": "EUR", "£": "GBP", "₽": "RUB", "₴": "UAH", "₸": "KZT", "₹": "INR", "₺": "TRY", "₩": "KRW",
    "₫": "VND", "₱": "PHP", "₪": "ILS", "฿": "THB", "₾": "GEL", "₼": "AZN", "₦": "NGN",
    "R$": "BRL", "ZŁ": "PLN", "KČ": "CZK", "RP": "IDR", "FT": "HUF", "元": "CNY", "円": "JPY", "원": "KRW",
    "EURO": "EUR", "ЕВРО": "EUR", "РУБ": "RUB", "РУБ.": "RUB", "Р": "RUB", "ГРН": "UAH",
}  # fmt: skip
DOLLARS = {"USD", "CAD", "AUD", "NZD", "SGD", "HKD", "MXN", "ARS", "CLP", "COP", "TWD"}
YEN = {"JPY", "CNY"}
LARGEST = 10**13
# about as much as ten dollars, only for the examples the bot shows
EXAMPLES = {
    "USD": 10, "EUR": 9, "GBP": 8, "BRL": 55, "RUB": 850, "TRY": 420, "CNY": 70, "JPY": 1500, "KRW": 14000,
    "INR": 880, "IDR": 165000, "AED": 37, "MXN": 185, "CAD": 14, "AUD": 15, "CHF": 8,
}  # fmt: skip

# a space joins two numbers only in front of exactly three digits: "1 200 dinner", but "24 2 beers"
NUMBER = r"\d+(?:[.,'’٫٬]\d+|[ \u00a0\u202f]\d{3}(?!\d))*"
SIGN = r"[A-Za-zÀ-žА-Яа-яЁё]{1,3}\$|[A-Za-zÀ-žА-Яа-яЁё]{1,4}\.?|[^\w\s@+.,]|元|円|원"
AMOUNT = re.compile(rf"(?P<before>{SIGN})?\s?(?P<number>{NUMBER})\s?(?P<after>{SIGN})?(?=\s|$|[+])")


def decimals(currency: str) -> int:
    return 0 if currency in WHOLE else get_currency_precision(currency)


def currency_of(sign: str, home: str) -> str | None:
    """`home` is the currency of the group: a dollar means its own dollar if it has one."""
    sign = sign.strip()
    if sign.islower() and len(sign) == 3 and sign.upper() in CURRENCIES and sign not in WELL_KNOWN:
        return None
    sign = sign.upper()
    if sign in CURRENCIES:
        return sign
    if sign == "$":
        return home if home in DOLLARS else "USD"
    if sign == "¥":
        return home if home in YEN else "JPY"
    return SIGNS.get(sign)


def to_units(number: str, currency: str) -> int | None:
    """Reads 1,200.50 and 1.200,50 and 1 200. Three digits after a single sign are thousands, not cents."""
    places = decimals(currency)
    plain = re.sub(r"[ '’\u00a0\u202f٬]", "", number).replace("٫", ".")
    plain = "".join(str(int(c)) if c.isdigit() else c for c in plain)
    signs = [c for c in plain if c in ".,"]
    if len(set(signs)) == 2:
        last = signs[-1]
        if signs.count(last) > 1:
            return None
        plain = plain.replace("." if last == "," else ",", "").replace(last, ".")
    elif signs:
        head, *groups = re.split("[.,]", plain)
        # in India the groups in front of the last one have two digits
        *before, last_group = groups
        same = len({len(g) for g in before}) <= 1 and all(len(g) in (2, 3) for g in before)
        thousands = len(last_group) == 3 and same and len(head) <= 3 and head != "0"
        if thousands and (len(groups) > 1 or places != 3):
            plain = head + "".join(groups)
        elif len(groups) > 1:
            return None
        else:
            plain = f"{head}.{groups[0]}"
    try:
        units = Decimal(plain).scaleb(places)
    except InvalidOperation:
        return None
    if units != units.to_integral_value() or not 0 < units <= LARGEST:
        return None
    return int(units)


LOCALES = {"zh": "zh_Hans_CN", "pt": "pt_BR"}


def locale_of(language: str) -> Locale:
    return Locale.parse(LOCALES.get(language, language))


def show(units: int, currency: str, language: str) -> str:
    places = decimals(currency)
    locale = locale_of(language)
    pattern = locale.currency_formats["standard"].pattern
    pattern = re.sub(r"0\.0+", "0" + ("." + "0" * places if places else ""), pattern)
    value = Decimal(units).scaleb(-places)
    text = format_currency(value, currency, pattern, locale=locale, currency_digits=False)
    return re.sub(r"(?<=[^\W\d_])(?=\d)", "\u00a0", text)
