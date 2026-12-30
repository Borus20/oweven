"""Splitting an amount, and finding the fewest payments that make everybody even."""

from dataclasses import dataclass
from fractions import Fraction


@dataclass(frozen=True)
class Part:
    person: int
    weight: int = 1
    exact: int | None = None


class DoesNotAddUp(ValueError):
    """The amounts given for single people are more than the total, or less with nobody left to pay the rest."""


def split(total: int, parts: list[Part], turn: int = 0) -> dict[int, int]:
    """Divides without losing a cent. `turn` decides who gets the odd ones, so that it is not always the same person."""
    shares = {p.person: p.exact for p in parts if p.exact is not None}
    others = [p for p in parts if p.exact is None]
    rest = total - sum(shares.values())
    weights = sum(p.weight for p in others)
    if rest < 0 or (rest > 0 and not weights):
        raise DoesNotAddUp
    if others:
        turn %= len(others)
        others = others[turn:] + others[:turn]
        raw = {p.person: rest * p.weight for p in others}
        shares |= {person: value // weights for person, value in raw.items()}
        odd = rest - sum(value // weights for value in raw.values())
        # the sort keeps the order of people with equal remainders
        for person in sorted(raw, key=lambda person: -(raw[person] % weights))[:odd]:
            shares[person] += 1
    return {p.person: shares[p.person] for p in parts}


def convert(balance: dict[int, int], rate: Fraction) -> dict[int, int]:
    """Changes balances into another currency; they still add up to nothing afterwards."""
    exact = {person: value * rate for person, value in balance.items()}
    rounded = {person: value.numerator // value.denominator for person, value in exact.items()}
    missing = -sum(rounded.values())
    order = sorted(exact, key=lambda person: (rounded[person] - exact[person], person))
    for person in order[:missing]:
        rounded[person] += 1
    return rounded


@dataclass(frozen=True)
class Payment:
    giver: int
    taker: int
    amount: int


def settle(balance: dict[int, int]) -> list[Payment]:
    """`balance` is what each person gets back, or owes if it is negative."""
    open_ = {person: value for person, value in balance.items() if value}
    assert sum(open_.values()) == 0
    payments = []
    for group in _circles(open_):
        payments += _greedy({person: open_[person] for person in group})
    return sorted(payments, key=lambda p: (-p.amount, p.giver, p.taker))


def _circles(balance: dict[int, int]) -> list[list[int]]:
    """
    Every circle of people who are even among themselves saves one payment, so the most circles mean the fewest
    payments. Looks at all combinations, which takes too long for more than fourteen people.
    """
    people = sorted(balance)
    if not 0 < len(people) <= 14:
        return [people] if people else []
    full = (1 << len(people)) - 1
    total = [0] * (full + 1)
    best = [0] * (full + 1)
    previous = [0] * (full + 1)
    for mask in range(1, full + 1):
        low = mask & -mask
        total[mask] = total[mask ^ low] + balance[people[low.bit_length() - 1]]
        rest = mask
        best[mask] = -1
        while rest:
            bit = rest & -rest
            rest ^= bit
            if best[mask ^ bit] > best[mask]:
                best[mask] = best[mask ^ bit]
                previous[mask] = bit
        best[mask] += total[mask] == 0
    circles: list[list[int]] = []
    mask = full
    while mask:
        if total[mask] == 0:
            circles.append([])
        circles[-1].append(people[previous[mask].bit_length() - 1])
        mask ^= previous[mask]
    return circles


def _greedy(balance: dict[int, int]) -> list[Payment]:
    givers = sorted(((-v, p) for p, v in balance.items() if v < 0), reverse=True)
    takers = sorted(((v, p) for p, v in balance.items() if v > 0), reverse=True)
    payments = []
    while givers and takers:
        owed, giver = givers.pop(0)
        due, taker = takers.pop(0)
        amount = min(owed, due)
        payments.append(Payment(giver, taker, amount))
        if owed > amount:
            givers.append((owed - amount, giver))
            givers.sort(reverse=True)
        if due > amount:
            takers.append((due - amount, taker))
            takers.sort(reverse=True)
    return payments
