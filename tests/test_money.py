import random
import unittest
from fractions import Fraction
from itertools import permutations

from oweven.money import currency_of, show, to_units
from oweven.shares import DoesNotAddUp, Part, convert, settle, split


class Amounts(unittest.TestCase):
    def test_numbers_as_people_write_them(self):
        for text, currency, units in [
            ("24", "EUR", 2400),
            ("24.5", "EUR", 2450),
            ("24,50", "EUR", 2450),
            ("1.200,50", "EUR", 120050),
            ("1,200.50", "USD", 120050),
            ("1.200", "EUR", 120000),
            ("1 200", "RUB", 120000),
            ("1'200.50", "CHF", 120050),
            ("1.234.567", "IDR", 1234567),
            ("1,29,999", "INR", 12999900),
            ("1.200", "KWD", 1200),
            ("0.125", "KWD", 125),
            ("0.5", "EUR", 50),
            ("2500", "JPY", 2500),
            ("2.500", "JPY", 2500),
            ("24.5", "JPY", None),
            ("24.555", "EUR", 2455500),
            ("0.555", "EUR", None),
            ("0", "EUR", None),
            ("٢٤٫٥", "EGP", 2450),
            ("99999999999999999", "EUR", None),
        ]:
            self.assertEqual(to_units(text, currency), units, f"{text} {currency}")

    def test_signs(self):
        self.assertEqual(currency_of("$", "CAD"), "CAD")
        self.assertEqual(currency_of("$", "EUR"), "USD")
        self.assertEqual(currency_of("¥", "CNY"), "CNY")
        self.assertEqual(currency_of("zł", "EUR"), "PLN")
        self.assertEqual(currency_of("jpy", "EUR"), "JPY")
        self.assertIsNone(currency_of("km", "EUR"))

    def test_shown_in_the_way_of_the_language(self):
        self.assertEqual(show(120050, "EUR", "en"), "€1,200.50")
        self.assertEqual(show(120050, "EUR", "de"), "1.200,50\u00a0€")
        self.assertEqual(show(1200, "JPY", "ja"), "￥1,200")
        self.assertEqual(show(1500, "KWD", "en"), "KWD\u00a01.500")
        self.assertEqual(show(50000, "IDR", "id"), "Rp\u00a050.000")
        self.assertIn("1,200.50", show(120050, "EGP", "ar"))


class Splitting(unittest.TestCase):
    def test_nothing_is_lost(self):
        dice = random.Random(5)
        for _ in range(3000):
            total = dice.randint(1, 5000)
            parts = [Part(i, dice.randint(1, 4)) for i in range(dice.randint(1, 9))]
            shares = split(total, parts, dice.randint(0, 50))
            self.assertEqual(sum(shares.values()), total)
            weights = sum(p.weight for p in parts)
            for part in parts:
                self.assertLess(abs(shares[part.person] - Fraction(total * part.weight, weights)), 1)

    def test_odd_cents_go_around(self):
        three = [Part(1), Part(2), Part(3)]
        extra = [max(split(1000, three, turn), key=split(1000, three, turn).get) for turn in range(3)]
        self.assertEqual(sorted(extra), [1, 2, 3])

    def test_exact_amounts(self):
        self.assertEqual(split(3000, [Part(1, exact=1000), Part(2), Part(3)]), {1: 1000, 2: 1000, 3: 1000})
        self.assertEqual(split(3000, [Part(1, exact=1000), Part(2, exact=2000)]), {1: 1000, 2: 2000})
        for parts in ([Part(1, exact=4000), Part(2)], [Part(1, exact=1000)]):
            with self.assertRaises(DoesNotAddUp):
                split(3000, parts)

    def test_conversion_still_adds_up(self):
        dice = random.Random(6)
        for _ in range(2000):
            values = [dice.randint(-9000, 9000) for _ in range(dice.randint(1, 8))]
            balance = dict(enumerate([*values, -sum(values)]))
            rate = Fraction(dice.randint(1, 999), dice.randint(1, 999))
            changed = convert(balance, rate)
            self.assertEqual(sum(changed.values()), 0)
            for person, value in balance.items():
                self.assertLess(abs(changed[person] - value * rate), 1)


class Settling(unittest.TestCase):
    def check(self, balance):
        payments = settle(balance)
        after = dict(balance)
        for p in payments:
            self.assertGreater(p.amount, 0)
            after[p.giver] += p.amount
            after[p.taker] -= p.amount
        self.assertFalse(any(after.values()))
        return payments

    def test_fewest_payments(self):
        # the largest debts first would need four payments here
        self.assertEqual(len(self.check({1: 700, 2: 500, 3: -400, 4: -300, 5: -500})), 3)
        self.assertEqual(self.check({}), [])
        self.assertEqual(self.check({1: 0, 2: 0}), [])

    def test_against_trying_everything(self):
        dice = random.Random(7)
        for _ in range(150):
            values = [dice.randint(-4, 4) for _ in range(dice.randint(1, 5))]
            balance = dict(enumerate([*values, -sum(values)]))
            people = [person for person, value in balance.items() if value]
            circles = 0
            for order in permutations(people):
                total = count = 0
                for person in order:
                    total += balance[person]
                    count += total == 0
                circles = max(circles, count)
            self.assertEqual(len(self.check(balance)), len(people) - circles)

    def test_large_groups(self):
        dice = random.Random(8)
        for size in (14, 40):
            values = [dice.randint(-9000, 9000) for _ in range(size - 1)]
            self.assertLess(len(self.check(dict(enumerate([*values, -sum(values)])))), size)


if __name__ == "__main__":
    unittest.main()
