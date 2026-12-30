"""What the messages look like: their text and the buttons under them."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.formatting import Bold, Text
from babel.dates import format_date

from .money import EXAMPLES, locale_of, show
from .shares import settle
from .store import Chat, Entry, Person, Store
from .words import LANGUAGES, Words, isolated

LONGEST = 3900
PAGE = 8
MOST_PAYMENTS = 40
COMMON = [
    "EUR",
    "USD",
    "GBP",
    "BRL",
    "RUB",
    "TRY",
    "CNY",
    "JPY",
    "KRW",
    "INR",
    "IDR",
    "AED",
    "MXN",
    "CAD",
    "AUD",
    "CHF",
]


@dataclass
class Card:
    lines: list[Text] = field(default_factory=list)
    buttons: list[list[InlineKeyboardButton]] = field(default_factory=list)

    def add(self, *parts: object) -> None:
        self.lines.append(Text(*parts))

    def button(self, label: str, data: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=label[:60], callback_data=data)

    def row(self, *buttons: InlineKeyboardButton, wide: int = 3) -> None:
        for start in range(0, len(buttons), wide):
            self.buttons.append(list(buttons[start : start + wide]))

    def message(self) -> dict:
        """Arguments for Telegram, which refuses messages of more than 4096 characters."""
        kept, length = [], 0
        for line in self.lines:
            size = len(line.render()[0].encode("utf-16-le")) // 2 + 1
            if length + size > LONGEST:
                kept.append(Text("…"))
                break
            kept.append(line)
            length += size
        body: list[object] = []
        for i, line in enumerate(kept):
            body += ["\n", line] if i else [line]
        markup = InlineKeyboardMarkup(inline_keyboard=self.buttons) if self.buttons else None
        return Text(*body).as_kwargs() | {"reply_markup": markup}


def short_names(people: dict[int, Person]) -> dict[int, str]:
    """First names, as long as they are enough to tell people apart."""

    def cut(name: str) -> str:
        return name if len(name) <= 24 else name[:23] + "…"

    first = {id: person.name.split()[0] if person.name.split() else "?" for id, person in people.items()}
    full = {id: " ".join(person.name.split()) or "?" for id, person in people.items()}
    same_first = Counter(name.lower() for name in first.values())
    same_full = Counter(name.lower() for name in full.values())
    names = {}
    for id, person in people.items():
        if same_first[first[id].lower()] == 1:
            names[id] = cut(first[id])
        elif same_full[full[id].lower()] == 1:
            names[id] = cut(full[id])
        else:
            names[id] = f"{cut(first[id])} ({person.username or id})"
    return names


class Cards:
    def __init__(self, store: Store, chat: Chat):
        self.store = store
        self.chat = chat
        self.say = Words(chat.language)
        self.people = store.people(chat.id)
        self.names = short_names(self.people)

    def money(self, units: int, currency: str) -> str:
        return show(units, currency, self.chat.language)

    def label(self, key: str, data: str, **values: object) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=self.say(key, **values)[:60], callback_data=data)

    def greeting(self, example: str) -> Card:
        card = Card()
        card.add(self.say("greeting", example=example))
        card.add()
        card.add(self.say("currency_now", currency=self.chat.currency))
        card.add(self.say("currency_change"))
        joined = [isolated(self.names[p.id]) for p in self.people.values() if p.joins]
        if joined:
            card.add()
            card.add(self.say.line("✓ " + " · ".join(joined)))
        card.row(self.label("join", "j"))
        return card

    def help(self) -> Card:
        card = Card()
        card.add(self.say("help"))
        return card

    # expenses

    def entry(self, entry: Entry, mode: str = "closed") -> Card:
        card = Card()
        payer = self.names[entry.payer]
        amount = self.money(entry.amount, entry.currency)
        if entry.kind == "payment":
            taker = self.names[entry.parts[0].person]
            card.add(self.say("payment", giver=payer, taker=taker, amount=amount))
        else:
            what = entry.what or self.say("expense")
            card.add(self.say.line(""), Bold(isolated(what)), " · ", Bold(isolated(amount)))
            card.add(self.say("paid_by", name=payer))
            card.add()
            for person, share in entry.shares().items():
                line = f"{isolated(self.names[person])} {isolated(self.money(share, entry.currency))}"
                card.add(self.say.line(line))
        if mode == "closed":
            data = f"x:{entry.id}" if entry.kind == "payment" else f"c:{entry.id}"
            card.row(self.label("delete" if entry.kind == "payment" else "change", data))
        elif mode == "open":
            shares = {part.person for part in entry.parts}
            shown = [p for p in self.people.values() if p.joins or p.id in shares]
            marks = [(p.id, "✓ " if p.id in shares else "") for p in shown]
            card.row(*[card.button(mark + self.names[id], f"t:{entry.id}:{id}") for id, mark in marks])
            card.row(self.label("other_payer", f"w:{entry.id}"), self.label("delete", f"x:{entry.id}"), wide=2)
            card.row(self.label("done", f"d:{entry.id}"))
        elif mode == "payer":
            card.add()
            card.add(self.say("who_paid"))
            card.row(*[card.button(name, f"y:{entry.id}:{id}") for id, name in self.names.items()])
            card.row(self.label("back", f"c:{entry.id}"))
        elif mode == "delete":
            card.add()
            card.add(self.say("delete_sure"))
            card.row(self.label("delete", f"X:{entry.id}"), self.label("back", f"d:{entry.id}"), wide=2)
        return card

    def deleted(self, entry: Entry, by: str) -> Card:
        card = Card()
        what = entry.what or self.say("payment_word" if entry.kind == "payment" else "expense")
        card.add(self.say("deleted", what=what, amount=self.money(entry.amount, entry.currency), name=by))
        return card

    def list(self, offset: int = 0) -> Card:
        card = Card()
        entries = self.store.entries(self.chat.id)
        if not entries:
            card.add(self.say("nothing_yet"))
            return card
        offset = max(0, min(offset, (len(entries) - 1) // PAGE * PAGE))
        page = entries[offset : offset + PAGE]
        for i, entry in enumerate(page, offset + 1):
            when = datetime.fromtimestamp(entry.created, timezone.utc).date()
            day = format_date(when, "medium", locale=locale_of(self.chat.language))
            amount = self.money(entry.amount, entry.currency)
            payer = self.names[entry.payer]
            if entry.kind == "payment":
                text = self.say("payment", giver=payer, taker=self.names[entry.parts[0].person], amount=amount)
            else:
                what = isolated(entry.what or self.say("expense"))
                text = f"{what} · {isolated(amount)} · {isolated(payer)}"
            card.add(self.say.line(f"{i}. {isolated(day)}"))
            card.add(self.say.line(text.lstrip("\u200f")))
        card.row(*[card.button(str(offset + i), f"o:{entry.id}") for i, entry in enumerate(page, 1)], wide=8)
        turn = []
        if offset:
            turn.append(card.button("‹", f"l:{offset - PAGE}"))
        if offset + PAGE < len(entries):
            turn.append(card.button("›", f"l:{offset + PAGE}"))
        card.row(*turn)
        return card

    # balances

    def balance(self) -> Card:
        card = Card()
        balances = self.store.balances(self.chat.id)
        if not balances:
            card.add(self.say("all_even" if self.store.entries(self.chat.id, 1) else "nothing_yet"))
            return card
        buttons = []
        for currency, balance in balances.items():
            if card.lines:
                card.add()
            for person, value in sorted(balance.items(), key=lambda x: (x[1] < 0, -abs(x[1]))):
                key = "gets_back" if value > 0 else "owes"
                card.add(self.say(key, name=self.names[person], amount=self.money(abs(value), currency)))
            card.add()
            card.add(Bold(self.say("to_settle")))
            for p in settle(balance):
                giver, taker = self.names[p.giver], self.names[p.taker]
                line = self.say("pays", giver=giver, taker=taker, amount=self.money(p.amount, currency))
                card.add(line)
                data = f"s:{self.chat.version}:{p.giver}:{p.taker}:{p.amount}:{currency}"
                buttons.append(card.button(line, data))
        card.add()
        card.add(self.say("press_when_paid"))
        if len(balances) > 1:
            card.add(self.say("rate_hint"))
        card.row(*buttons[:MOST_PAYMENTS], wide=1)
        return card

    # settings

    def everybody(self) -> Card:
        card = Card()
        card.add(self.say("people"))
        marks = [(p.id, "✓ " if p.joins else "") for p in self.people.values()]
        card.row(*[card.button(mark + self.names[id], f"i:{id}") for id, mark in marks])
        card.row(self.label("join", "j:people"))
        return card

    def rates(self) -> Card:
        card = Card()
        home = self.chat.currency
        for currency, rate in self.store.rates(self.chat.id).items():
            # enough of the other currency to make the figure readable
            units = 1
            while units * rate < 1000:
                units *= 10
            left, right = self.money(units, currency), self.money(round(units * rate), home)
            card.add(self.say.line(f"{isolated(left)} = {isolated(right)}"))
        if card.lines:
            card.add()
        other = next(iter(c for c in self.store.balances(self.chat.id) if c != home), "GBP" if home == "USD" else "USD")
        card.add(
            self.say("rate_how", example=f"/rate {EXAMPLES.get(other, 10)} {other} = {EXAMPLES.get(home, 10)} {home}")
        )
        return card

    def languages(self) -> Card:
        card = Card()
        card.add(self.say("language"))
        card.row(*[card.button(name, f"g:{code}") for code, name in LANGUAGES.items()])
        return card

    def currencies(self) -> Card:
        card = Card()
        card.add(self.say("currency_now", currency=self.chat.currency))
        card.add(self.say("currency_how", example="/currency SEK"))
        card.row(*[card.button(code, f"u:{code}") for code in COMMON], wide=4)
        return card

    def forget(self) -> Card:
        card = Card()
        card.add(self.say("forget_sure"))
        card.row(self.label("forget_yes", "F"), self.label("back", "k"), wide=1)
        return card
