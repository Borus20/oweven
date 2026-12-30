"""Everything the bot remembers, in one SQLite file."""

import sqlite3
import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256

from .shares import Part, convert, split

SCHEMA = """
create table if not exists chats (
    id integer primary key, language text not null, currency text not null, version integer not null default 0,
    left integer
) strict;
create table if not exists people (
    id integer primary key, chat integer not null references chats on delete cascade on update cascade,
    user integer, username text, name text not null, joins integer not null default 1, unique (chat, user)
) strict;
create table if not exists entries (
    id integer primary key, chat integer not null references chats on delete cascade on update cascade,
    kind text not null, payer integer not null references people, amount integer not null, currency text not null,
    what text not null, turn integer not null, created integer not null, author integer, message integer,
    card integer, unique (chat, message)
) strict;
create table if not exists shares (
    entry integer not null references entries on delete cascade, person integer not null references people,
    weight integer not null, exact integer, primary key (entry, person)
) strict;
create table if not exists commands (
    chat integer not null references chats on delete cascade on update cascade, message integer not null,
    text blob not null, primary key (chat, message)
) strict;
create table if not exists rates (
    chat integer not null references chats on delete cascade on update cascade, currency text not null,
    top text not null, bottom text not null, primary key (chat, currency)
) strict;
"""


@dataclass(frozen=True)
class Chat:
    id: int
    language: str
    currency: str
    version: int


@dataclass(frozen=True)
class Person:
    id: int
    chat: int
    user: int | None
    username: str | None
    name: str
    joins: bool


@dataclass(frozen=True)
class Entry:
    id: int
    chat: int
    kind: str
    payer: int
    amount: int
    currency: str
    what: str
    turn: int
    created: int
    author: int | None
    message: int | None
    card: int | None
    parts: tuple[Part, ...]

    def shares(self) -> dict[int, int]:
        return split(self.amount, list(self.parts), self.turn) if self.parts else {}


class Store:
    def __init__(self, path: str = ":memory:", clock=time.time):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("pragma journal_mode = wal; pragma foreign_keys = on; pragma secure_delete = on;")
        self.db.executescript(SCHEMA)
        self.clock = clock

    @contextmanager
    def all_or_nothing(self):
        if self.db.in_transaction:
            yield
            return
        self.db.execute("begin immediate")
        try:
            yield
        except BaseException:
            self.db.execute("rollback")
            raise
        self.db.execute("commit")

    # chats

    def chat(self, id: int) -> Chat | None:
        row = self.db.execute("select id, language, currency, version from chats where id = ?", [id]).fetchone()
        return Chat(**row) if row else None

    def open_chat(self, id: int, language: str, currency: str) -> Chat:
        self.db.execute(
            "insert into chats (id, language, currency) values (?, ?, ?) on conflict do update set left = null",
            [id, language, currency],
        )
        return self.chat(id)

    def set_language(self, chat: int, language: str) -> None:
        self.db.execute("update chats set language = ? where id = ?", [language, chat])

    def set_currency(self, chat: int, currency: str) -> None:
        with self.all_or_nothing():
            # the rates were given for the old one
            self.db.execute("delete from rates where chat = ?", [chat])
            self.db.execute("update chats set currency = ? where id = ?", [currency, chat])
            self._changed(chat)

    def move_chat(self, old: int, new: int) -> None:
        """Telegram gives a group another number when it grows into a supergroup."""
        if self.chat(old):
            with self.all_or_nothing():
                self.db.execute("delete from chats where id = ?", [new])
                self.db.execute("update chats set id = ? where id = ?", [new, old])

    def left_chat(self, chat: int) -> None:
        self.db.execute("update chats set left = ? where id = ?", [int(self.clock()), chat])

    def forget_chat(self, chat: int) -> None:
        with self.all_or_nothing():
            self.db.execute("delete from entries where chat = ?", [chat])
            self.db.execute("delete from chats where id = ?", [chat])

    def forget_old(self, days: int = 30) -> int:
        before = int(self.clock()) - days * 86400
        old = [row["id"] for row in self.db.execute("select id from chats where left < ?", [before])]
        for chat in old:
            self.forget_chat(chat)
        return len(old)

    def _changed(self, chat: int) -> None:
        self.db.execute("update chats set version = version + 1 where id = ?", [chat])

    # people

    def people(self, chat: int) -> dict[int, Person]:
        rows = self.db.execute("select * from people where chat = ? order by id", [chat])
        return {row["id"]: Person(**row) for row in rows}

    def person(self, chat: int, user: int, username: str | None, name: str) -> Person:
        """The one who is writing. Takes over what was noted under the @name before the bot had seen them."""
        with self.all_or_nothing():
            self.db.execute(
                "insert into people (chat, user, username, name) values (?, ?, ?, ?) "
                "on conflict (chat, user) do update set username = excluded.username, name = excluded.name",
                [chat, user, username, name],
            )
            me = self.db.execute("select * from people where chat = ? and user = ?", [chat, user]).fetchone()
            if username:
                noted = self.db.execute(
                    "select id from people where chat = ? and user is null and lower(username) = lower(?)",
                    [chat, username],
                ).fetchall()
                for row in noted:
                    self._merge(row["id"], me["id"])
        return Person(**me)

    def _merge(self, old: int, new: int) -> None:
        self.db.execute("update entries set payer = ? where payer = ?", [new, old])
        self.db.execute(
            "insert into shares select entry, ?, weight, exact from shares where person = ? "
            "on conflict do update set weight = shares.weight + excluded.weight, "
            "exact = case when shares.exact is null and excluded.exact is null then null "
            "else coalesce(shares.exact, 0) + coalesce(excluded.exact, 0) end",
            [new, old],
        )
        self.db.execute("delete from shares where person = ?", [old])
        self.db.execute("delete from people where id = ?", [old])

    def add_person(self, chat: int, name: str, username: str | None = None) -> Person:
        id = self.db.execute(
            "insert into people (chat, name, username) values (?, ?, ?)", [chat, name, username]
        ).lastrowid
        return self.people(chat)[id]

    def set_joins(self, person: int, joins: bool) -> None:
        self.db.execute("update people set joins = ? where id = ?", [int(joins), person])

    # expenses and payments

    def add(
        self, chat: int, kind: str, payer: int, amount: int, currency: str, what: str, parts: list[Part],
        author: int | None = None, message: int | None = None,
    ) -> Entry | None:  # fmt: skip
        """Returns nothing if this message has been noted before."""
        split(amount, parts)
        with self.all_or_nothing():
            if message and self.by_message(chat, message):
                return None
            turn = self.db.execute("select count(*) from entries where chat = ?", [chat]).fetchone()[0]
            id = self.db.execute(
                "insert into entries (chat, kind, payer, amount, currency, what, turn, created, author, message) "
                "values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [chat, kind, payer, amount, currency, what, turn, int(self.clock()), author, message],
            ).lastrowid
            self._set_parts(id, parts)
            self._changed(chat)
        return self.entry(chat, id)

    def change(
        self, entry: Entry, amount: int, currency: str, what: str, parts: list[Part], kind: str | None = None
    ) -> Entry:
        split(amount, parts)
        with self.all_or_nothing():
            self.db.execute(
                "update entries set kind = ?, amount = ?, currency = ?, what = ? where id = ?",
                [kind or entry.kind, amount, currency, what, entry.id],
            )
            self.db.execute("delete from shares where entry = ?", [entry.id])
            self._set_parts(entry.id, parts)
            self._changed(entry.chat)
        return self.entry(entry.chat, entry.id)

    def is_new_text(self, chat: int, message: int, text: str) -> bool:
        """
        Telegram repeats messages after a crash and reports edits in which no word has changed. Such a repetition must
        not bring back a deleted expense or undo what was chosen with the buttons. Only a fingerprint is kept.
        """
        print_ = sha256(text.encode()).digest()
        same = self.db.execute(
            "select 1 from commands where chat = ? and message = ? and text = ?", [chat, message, print_]
        ).fetchone()
        self.db.execute("insert or replace into commands values (?, ?, ?)", [chat, message, print_])
        return not same

    def set_payer(self, entry: Entry, payer: int) -> Entry:
        with self.all_or_nothing():
            self.db.execute("update entries set payer = ? where id = ?", [payer, entry.id])
            self._changed(entry.chat)
        return self.entry(entry.chat, entry.id)

    def _set_parts(self, entry: int, parts: list[Part]) -> None:
        self.db.executemany(
            "insert into shares values (?, ?, ?, ?)", [(entry, p.person, p.weight, p.exact) for p in parts]
        )

    def set_card(self, entry: int, card: int) -> None:
        self.db.execute("update entries set card = ? where id = ?", [card, entry])

    def delete(self, entry: Entry) -> None:
        with self.all_or_nothing():
            self.db.execute("delete from entries where id = ?", [entry.id])
            self._changed(entry.chat)

    def entries(self, chat: int, last: int | None = None) -> list[Entry]:
        """The newest first."""
        return self._entries("chat = ? order by id desc limit ?", [chat, -1 if last is None else last])

    def entry(self, chat: int, id: int) -> Entry | None:
        return next(iter(self._entries("chat = ? and id = ?", [chat, id])), None)

    def by_message(self, chat: int, message: int) -> Entry | None:
        return next(iter(self._entries("chat = ? and message = ?", [chat, message])), None)

    def _entries(self, where: str, values: list[int]) -> list[Entry]:
        rows = self.db.execute(f"select * from entries where {where}", values).fetchall()
        found = []
        for row in rows:
            parts = self.db.execute(
                "select person, weight, exact from shares where entry = ? order by person", [row["id"]]
            )
            found.append(Entry(**row, parts=tuple(Part(**part) for part in parts)))
        return found

    # balances

    def set_rate(self, chat: int, currency: str, rate: Fraction) -> None:
        with self.all_or_nothing():
            self.db.execute(
                "insert or replace into rates values (?, ?, ?, ?)",
                [chat, currency, str(rate.numerator), str(rate.denominator)],
            )
            self._changed(chat)

    def rates(self, chat: int) -> dict[str, Fraction]:
        """How many units of the group's currency one unit of another is worth."""
        rows = self.db.execute("select * from rates where chat = ? order by currency", [chat])
        return {row["currency"]: Fraction(int(row["top"]), int(row["bottom"])) for row in rows}

    def balances(self, chat: int) -> dict[str, dict[int, int]]:
        """For each currency what everybody gets back, or owes if it is negative."""
        totals: dict[str, dict[int, int]] = defaultdict(lambda: defaultdict(int))
        for entry in self.entries(chat):
            balance = totals[entry.currency]
            balance[entry.payer] += entry.amount
            for person, share in entry.shares().items():
                balance[person] -= share
        home = self.chat(chat).currency
        for currency, rate in self.rates(chat).items():
            if currency in totals:
                for person, value in convert(totals.pop(currency), rate).items():
                    totals[home][person] += value
        open_ = {c: {p: v for p, v in balance.items() if v} for c, balance in totals.items()}
        return {c: balance for c, balance in sorted(open_.items(), key=lambda x: (x[0] != home, x[0])) if balance}
