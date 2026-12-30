import random
import time
import unittest
from fractions import Fraction

from oweven.read import Unclear, read_expense, read_rate


def short(text, home="EUR"):
    e = read_expense(text, home)
    return e.amount, e.currency, e.what, [(s.name, s.weight, s.exact) for s in e.shares]


class Reading(unittest.TestCase):
    def test_amount_and_currency(self):
        for text, expected in [
            ("24.50 pizza", (2450, "EUR", "pizza")),
            ("24,50€ pizza", (2450, "EUR", "pizza")),
            ("€ 24 pizza", (2400, "EUR", "pizza")),
            ("$24 pizza", (2400, "USD", "pizza")),
            ("24 usd pizza", (2400, "USD", "pizza")),
            ("3200 JPY ramen", (3200, "JPY", "ramen")),
            ("120 zł obiad", (12000, "PLN", "obiad")),
            ("500 руб. такси", (50000, "RUB", "такси")),
            ("1 200,50 р такси", (120050, "RUB", "такси")),
            ("R$ 40 almoço", (4000, "BRL", "almoço")),
            ("3200円 ラーメン", (3200, "JPY", "ラーメン")),
            ("24 all you can eat", (2400, "EUR", "all you can eat")),
            ("3 cup cakes", (300, "EUR", "cup cakes")),
            ("24 dem Wirt", (2400, "EUR", "dem Wirt")),
            ("24 ALL bread", (24, "ALL", "bread")),
            ("24 2 beers", (2400, "EUR", "2 beers")),
            ("1 200 dinner", (120000, "EUR", "dinner")),
            ("12+7.50 breakfast", (1950, "EUR", "breakfast")),
            ("12 + 7.50 + 3 usd x", (2250, "USD", "x")),
            ("24", (2400, "EUR", "")),
            ("24.50 7up and 2 beers", (2450, "EUR", "7up and 2 beers")),
        ]:
            self.assertEqual(short(text)[:3], expected, text)

    def test_people(self):
        for text, what, shares in [
            ("24 pizza @ann @bo", "pizza", [("ann", 1, None), ("bo", 1, None)]),
            ("24 @ann @bo pizza", "pizza", [("ann", 1, None), ("bo", 1, None)]),
            ("24 pizza @ann, @bo.", "pizza", [("ann", 1, None), ("bo", 1, None)]),
            ("24 pizza @ann x2 @bo ×3", "pizza", [("ann", 2, None), ("bo", 3, None)]),
            ("24 pizza @ann 2x @bo", "pizza", [("ann", 2, None), ("bo", 1, None)]),
            ("24 pizza @ann 10 @bo 14€", "pizza", [("ann", 1, 1000), ("bo", 1, 1400)]),
            ("24 pizza  @id:7:  x2", "pizza", [("id:7:", 2, None)]),
            ("24 mail to me@example.org", "mail to me@example.org", []),
            ("24 обед @Аня @Боря", "обед", [("Аня", 1, None), ("Боря", 1, None)]),
        ]:
            self.assertEqual(short(text)[2:], (what, shares), text)

    def test_unclear(self):
        for text, code in [
            ("", "no_amount"),
            ("pizza 24", "no_amount"),
            ("-5 x", "no_amount"),
            ("24 usd + 3 eur", "two_currencies"),
            ("24 usd x @ann 3 eur", "two_currencies"),
            ("0 x", "bad_amount"),
            ("1.2.3 x", "bad_amount"),
            ("24 x @ann @ANN", "twice"),
            ("24 x @ann x0", "bad_amount"),
        ]:
            with self.assertRaises(Unclear, msg=text) as caught:
                read_expense(text, "EUR")
            self.assertEqual(caught.exception.code, code, text)

    def test_rates(self):
        self.assertEqual(read_rate("100 jpy = 0.61 eur", "EUR"), ("JPY", Fraction(61, 100)))
        self.assertEqual(read_rate("1 EUR = 160 JPY", "EUR"), ("JPY", Fraction(100, 160)))
        self.assertEqual(read_rate("$1 = 42 TRY", "TRY"), ("USD", Fraction(42)))

    def test_nonsense_never_breaks_it(self):
        dice = random.Random(9)
        pieces = [
            "24",
            ".",
            ",",
            " ",
            "@",
            "@ann",
            "x2",
            "+",
            "€",
            "usd",
            "=",
            "\n",
            "id:5:",
            "²",
            "٣",
            "🍕",
            "'",
            "a",
            "$",
        ]
        for _ in range(20000):
            text = "".join(dice.choices(pieces, k=dice.randint(0, 9)))
            for read in (read_expense, read_rate):
                try:
                    read(text, "EUR")
                except Unclear:
                    pass

    def test_long_messages_do_not_hold_it_up(self):
        start = time.perf_counter()
        for text in ("1" * 4000, "1," * 2000, "1 " * 2000, "1+" * 2000, "1 x" + " @a" * 1300, "1 " + "@" * 4000):
            try:
                read_expense(text, "EUR")
            except Unclear:
                pass
        self.assertLess(time.perf_counter() - start, 1)


if __name__ == "__main__":
    unittest.main()
