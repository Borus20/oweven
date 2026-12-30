"""Reads what people type after a command: "24.50 pizza @ann @bo x2 @cy 10"."""

import re
from dataclasses import dataclass, field
from fractions import Fraction

from .money import AMOUNT, currency_of, to_units

# a person who has no @name arrives from Telegram as a mark in the text; the bot turns it into this before reading
MARK = re.compile(r"@id:(\d+):")
NAME = re.compile(r"(?<!\S)@(id:\d+:|[^\s,;]+)")
WEIGHT = re.compile(r"^\s*[x×хX*]\s?(\d{1,2})(?=\s|$|,)|^\s*(\d{1,2})\s?[x×хX](?=\s|$|,)")


class Unclear(ValueError):
    """`code` is the name of a text that explains it."""

    def __init__(self, code: str, **values: str):
        super().__init__(code)
        self.code = code
        self.values = values


@dataclass
class Share:
    name: str
    weight: int = 1
    exact: int | None = None


@dataclass
class Expense:
    amount: int
    currency: str
    what: str
    shares: list[Share] = field(default_factory=list)


def leading_amount(text: str, home: str) -> tuple[int, str, str]:
    """The amount at the start, its currency, and the rest of the text. "12+7.50" is added up."""
    text = text.lstrip()
    total, currency = 0, None
    while True:
        found = AMOUNT.match(text)
        if not found:
            raise Unclear("no_amount")
        before, number, after = found["before"], found["number"], found["after"]
        end = found.end()
        sign = before and currency_of(before, home)
        if before and not sign:
            raise Unclear("no_amount")
        if after and not sign:
            sign = currency_of(after, home)
        if after and (not sign or (before and currency_of(after, home) != sign)):
            # the word behind the number belongs to the description
            end = found.end("number")
        if sign and currency and sign != currency:
            raise Unclear("two_currencies")
        currency = sign or currency
        units = to_units(number, currency or home)
        if units is None:
            raise Unclear("bad_amount", amount=text[: found.end("number")].strip())
        total += units
        rest = text[end:].lstrip()
        if not rest.startswith("+"):
            return total, currency or home, rest
        text = rest[1:].lstrip()


def read_expense(text: str, home: str) -> Expense:
    amount, currency, rest = leading_amount(text, home)
    names = list(NAME.finditer(rest))
    what = rest[: names[0].start()] if names else rest
    shares: list[Share] = []
    for i, found in enumerate(names):
        end = names[i + 1].start() if i + 1 < len(names) else len(rest)
        behind = rest[found.end() : end].strip(" ,;\n")
        share = Share(found[1].rstrip(".,;:") if not found[1].startswith("id:") else found[1])
        weight = WEIGHT.match(behind)
        if weight:
            share.weight = int(weight[1] or weight[2])
            behind = behind[weight.end() :]
            if not share.weight:
                raise Unclear("bad_amount", amount="0")
        elif AMOUNT.match(behind):
            share.exact, sign, behind = leading_amount(behind, currency)
            if sign != currency:
                raise Unclear("two_currencies")
        # "24 @ann @bo pizza": the description may also come last
        what = f"{what} {behind}".strip(" ,;")
        if any(share.name.lower() == other.name.lower() for other in shares):
            raise Unclear("twice", name=found[1])
        shares.append(share)
    what = re.sub(r"\s+", " ", what).strip(" ,;-–—:")
    return Expense(amount, currency, what[:80], shares)


def read_rate(text: str, home: str) -> tuple[str, Fraction]:
    """ "100 JPY = 0.61 EUR": the other currency, and how much home money its smallest unit is worth."""
    left, equals, right = text.upper().partition("=")
    if not equals:
        raise Unclear("rate_how")
    a, first, behind = leading_amount(left, home)
    b, second, more = leading_amount(right, home)
    if behind or more or first == second or home not in (first, second):
        raise Unclear("rate_how")
    return (second, Fraction(a, b)) if first == home else (first, Fraction(b, a))
