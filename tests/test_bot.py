import asyncio
import json
import random
import re
import unittest
from io import BytesIO
from pathlib import Path

from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from openpyxl import load_workbook

from oweven.bot import group, private, run
from oweven.shares import Part
from oweven.store import Store
from oweven.words import LANGUAGES
from tests.telegram import BOT, TOKEN, Telegram, User

TEXTS = Path(__file__).parent.parent / "oweven" / "texts"


def clean(message: dict) -> str:
    return re.sub("[\u2068\u2069\u200f]", "", message["text"]).replace("\u00a0", " ")


class Conversations(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # every test starts the bot anew, and a router remembers the dispatcher it was given to
        group._parent_router = private._parent_router = None
        self.tg = Telegram()
        address = await self.tg.start()
        self.now = 1_800_000_000
        self.store = Store(clock=lambda: self.now)
        self.bot = Bot(TOKEN, session=AiohttpSession(api=TelegramAPIServer.from_base(address)))
        self.task = asyncio.create_task(run(self.bot, self.store))
        self.ann = User(self.tg, 1, "Ann", "ann_k")
        self.bo = User(self.tg, 2, "Bo")
        self.cy = User(self.tg, 3, "Cy", "cy_lon")
        await self.tg.settled()
        await self.member("left", "member", self.ann)

    async def asyncTearDown(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)
        await self.bot.session.close()
        await self.tg.stop()

    async def member(self, old: str, new: str, by: User):
        chat = {"id": by.chat, "type": "supergroup", "title": "Trip"}
        states = {"old_chat_member": {"status": old, "user": BOT}, "new_chat_member": {"status": new, "user": BOT}}
        for state in states.values():
            state |= {"until_date": 0} if state["status"] == "kicked" else {}
        await self.tg.send("my_chat_member", {"chat": chat, "from": by.json(), "date": 1, **states})

    async def everybody_in(self):
        greeting = self.tg.messages[0]
        for user in (self.ann, self.bo, self.cy):
            self.assertEqual(await user.press(greeting, "Count me in"), "You are in.")

    def balance(self, currency="USD"):
        names = {p.id: p.name for p in self.store.people(-500).values()}
        return {names[id]: value for id, value in self.store.balances(-500).get(currency, {}).items()}

    async def test_a_trip(self):
        self.assertIn("Currency: USD", clean(self.tg.say()))
        await self.everybody_in()
        await self.ann.write("/add 24.50 pizza")
        card = self.tg.say()
        self.assertEqual(clean(card), "pizza · $24.50\nPaid by Ann\n\nAnn $8.17\nBo $8.17\nCy $8.16")
        await self.bo.write("/add@oweven_test_bot 30 taxi @ann_k @cy_lon")
        self.assertEqual(self.balance(), {"Ann": 1633 - 1500, "Bo": 3000 - 817, "Cy": -816 - 1500})
        await self.cy.write("/balance")
        balance = self.tg.say()
        self.assertIn("Cy owes $23.16", clean(balance))
        await self.cy.press(balance, "Bo")
        self.assertEqual(clean(self.tg.say()), "Cy paid Bo $21.83")
        await self.cy.press(balance, "Ann")
        self.assertEqual(clean(balance), "Everybody is even.")
        self.assertEqual(self.balance(), {})

    async def test_buttons_of_a_card(self):
        await self.everybody_in()
        await self.ann.write("/add 30 tickets")
        card = self.tg.say()
        await self.bo.press(card, "Change")
        await self.bo.press(card, "Cy")
        self.assertEqual(self.balance(), {"Ann": 1500, "Bo": -1500})
        await self.bo.press(card, "Someone else")
        await self.bo.press(card, "Bo")
        self.assertEqual(self.balance(), {"Ann": -1500, "Bo": 1500})
        await self.bo.press(card, "Ann")
        self.assertEqual(await self.bo.press(card, "Bo"), "There has to be at least one person.")
        await self.bo.press(card, "Done")
        old = json.loads(json.dumps(card))
        await self.bo.press(card, "Change")
        await self.bo.press(card, "Delete")
        await self.bo.press(card, "Delete")
        self.assertEqual(clean(card), "Deleted by Bo: tickets, $30.00")
        self.assertEqual(await self.bo.press(old, "Change"), "This is no longer there.")

    async def test_corrected_message(self):
        await self.everybody_in()
        wrong = await self.ann.write("/add pizza 12")
        self.assertIn("Write the amount first", clean(self.tg.say()))
        await self.ann.edit(wrong, "/add 12 pizza")
        card = self.tg.say()
        self.assertEqual(self.balance(), {"Ann": 800, "Bo": -400, "Cy": -400})
        await self.ann.press(card, "Change")
        await self.ann.press(card, "Cy")
        count = len(self.tg.messages)
        await self.ann.edit(wrong, "/add 14 pizza")
        self.assertEqual(self.balance(), {"Ann": 700, "Bo": -700})
        self.assertEqual(len(self.tg.messages), count)
        self.assertIn("$14.00", clean(card))

    async def test_people(self):
        await self.ann.write("/add 30 lunch @cy_lon @Granny", None)
        self.assertEqual(self.balance(), {"Ann": 3000, "cy_lon": -1500, "Granny": -1500})
        # Cy arrives later and takes over what was noted
        await self.cy.write("/add 9 coffee Bo", self.bo)
        self.assertEqual(self.balance(), {"Ann": 3000, "Granny": -1500, "Cy": -600, "Bo": -900})
        await self.ann.write("/add 10 tea @granny x3 @Ann")
        self.assertEqual(self.balance()["Granny"], -1500 - 750)
        await self.ann.write("/people")
        await self.ann.press(self.tg.say(), "Granny")
        await self.ann.write("/add 9 soup")
        self.assertEqual(self.balance()["Granny"], -1500 - 750)

    async def test_payments(self):
        await self.everybody_in()
        for text in ("/paid 20 @cy_lon", "/paid @cy_lon 20", "/paid @Cy 20 cash"):
            await self.ann.write(text)
            self.assertEqual(clean(self.tg.say()), "Ann paid Cy $20.00")
        self.assertEqual(self.balance(), {"Ann": 6000, "Cy": -6000})
        for text in ("/paid 20", "/paid 20 @ann_k", "/paid 20 @cy_lon @Bo"):
            await self.ann.write(text)
            self.assertIn("Write whom you gave money", clean(self.tg.say()))
        await self.ann.write("/paid 5 Bo", self.bo)
        await self.bo.press(self.tg.say(), "Delete")
        await self.bo.press(self.tg.say(), "Delete")
        self.assertEqual(self.balance(), {"Ann": 6000, "Cy": -6000})

    async def test_currencies(self):
        await self.everybody_in()
        await self.ann.write("/add 3000 JPY ramen")
        self.assertIn("ramen · ¥3,000", clean(self.tg.say()))
        await self.ann.write("/add 3 water")
        await self.ann.write("/balance")
        self.assertIn("/rate", clean(self.tg.say()))
        await self.ann.write("/rate 100 JPY = 0.65 USD")
        self.assertIn("= $", clean(self.tg.say()))
        self.assertEqual(self.balance(), {"Ann": 200 + 1300, "Bo": -750, "Cy": -750})
        await self.ann.write("/rate 1 USD = 200 JPY")
        self.assertEqual(self.balance(), {"Ann": 200 + 1000, "Bo": -600, "Cy": -600})
        for text in ("/rate 100 JPY", "/rate 100 JPY = 5 EUR", "/rate"):
            await self.ann.write(text)
            self.assertIn("Set a rate like this", clean(self.tg.say()))
        await self.ann.write("/currency eur")
        self.assertEqual(clean(self.tg.say()), "Currency: EUR")
        await self.ann.write("/add 5 bread")
        self.assertIn("€5.00", clean(self.tg.say()))
        await self.ann.write("/currency nonsense")
        self.assertIn("Choose one", clean(self.tg.say()))

    async def test_two_people_press_at_once(self):
        await self.everybody_in()
        await self.ann.write("/add 30 dinner")
        await self.ann.write("/balance")
        balance = self.tg.say()
        old = json.loads(json.dumps(balance))
        await self.bo.press(balance, "Bo")
        answer = await self.bo.press(old, "Bo")
        self.assertIn("Something has changed", answer)
        self.assertEqual(self.balance(), {"Ann": 1000, "Cy": -1000})

    async def test_the_same_message_twice(self):
        await self.everybody_in()
        message = await self.ann.write("/add 30 dinner")
        await self.tg.send("message", message)
        self.assertEqual(len(self.store.entries(-500)), 1)
        self.assertEqual(sum("dinner" in m["text"] for m in self.tg.messages), 1)

    async def test_edits_without_a_new_word(self):
        await self.everybody_in()
        message = await self.ann.write("/add 30 dinner @Ann @Bo")
        card = self.tg.say()
        await self.bo.press(card, "Change")
        await self.bo.press(card, "Cy")
        await self.ann.edit(message, "/add 30 dinner @Ann @Bo")
        self.assertEqual(self.balance(), {"Ann": 2000, "Bo": -1000, "Cy": -1000})
        await self.bo.press(card, "Delete")
        await self.bo.press(card, "Delete")
        await self.ann.edit(message, "/add 30 dinner @Ann @Bo")
        await self.tg.send("message", message)
        self.assertEqual(self.store.entries(-500), [])
        await self.ann.edit(message, "/add 31 dinner @Ann @Bo")
        self.assertEqual(self.balance(), {"Ann": 1550, "Bo": -1550})

    async def test_payment_turned_into_an_expense(self):
        await self.everybody_in()
        message = await self.ann.write("/paid 30 @cy_lon")
        await self.ann.edit(message, "/add 30 dinner")
        self.assertEqual(self.balance(), {"Ann": 2000, "Bo": -1000, "Cy": -1000})
        self.assertIn("dinner · $30.00", clean(self.tg.say()))
        await self.ann.edit(message, "/paid 30 @cy_lon")
        self.assertEqual(clean(self.tg.say()), "Ann paid Cy $30.00")

    async def test_who_has_joined(self):
        await self.everybody_in()
        self.assertIn("✓ Ann · Bo · Cy", clean(self.tg.messages[0]))
        await self.ann.write("/people")
        card = self.tg.say()
        await self.ann.press(card, "Cy")
        self.assertNotIn("✓ Cy", str(card["reply_markup"]))
        await self.cy.press(card, "Count me in")
        self.assertIn("✓ Cy", str(card["reply_markup"]))

    async def test_altered_buttons(self):
        await self.everybody_in()
        await self.ann.write("/add 30 dinner")
        card, version = self.tg.say(), self.store.chat(-500).version
        entry = self.store.entries(-500)[0].id
        before = self.balance()
        for data in (
            "", "nonsense", "c:", "c:x", "c:999", f"t:{entry}:999", f"y:{entry}:999", f"s:{version}:1:999:5:USD",
            f"s:{version}:1:1:5:USD", f"s:{version}:1:2:-5:USD", f"s:{version}:1:2:5:XXX", "i:999", "g:xx", "u:XXXX",
            "l:-50", "l:9999999", f"c:{10**30}", f"l:{10**30}", f"s:{version}:1:2:{10**30}:USD",
        ):  # fmt: skip
            await self.ann.press_data(card, data or " ")
            self.assertEqual(self.balance(), before, data)

    async def test_strange_messages(self):
        await self.everybody_in()
        for text in ("/add", "/add 0 x", "/add -5 x", "/add 5 @", "/add 1e9 x", "/add 5+ x", "/add 5 USD + 3 EUR x"):
            count = len(self.tg.messages)
            await self.ann.write(text)
            self.assertGreater(len(self.tg.messages), count, text)
        await self.ann.write("/add 20 a @ann_k 15 @cy_lon 10")
        self.assertIn("do not add up", clean(self.tg.say()))
        await self.ann.write("/add 20 a @ann_k @Ann")
        self.assertIn("named twice", clean(self.tg.say()))
        await self.ann.write("/add 12+7.50 <b>&amp; 🍕🍕 " + "long " * 100)
        self.assertIn("$19.50", clean(self.tg.say()))
        await self.ann.write("/add 5 x", sender_chat={"id": -500, "type": "supergroup", "title": "Trip"})
        self.assertIn("in the name of the group", clean(self.tg.say()))
        await self.ann.write("/add 5 id @id:77:")
        self.tg.busy_once = True
        count = len(self.tg.messages)
        await self.ann.write("/balance")
        await asyncio.sleep(1.2)
        self.assertEqual(len(self.tg.messages), count + 1)

    async def test_forgetting(self):
        await self.everybody_in()
        await self.ann.write("/add 30 dinner")
        await self.bo.write("/forget")
        ask = self.tg.say()
        self.assertIn("administrator", await self.bo.press(ask, "Delete everything"))
        self.tg.admins.add(1)
        await self.ann.press(ask, "Delete everything")
        self.assertIsNone(self.store.chat(-500))
        self.assertEqual(self.store.db.execute("select count(*) from people").fetchone()[0], 0)
        self.assertEqual(self.store.db.execute("select count(*) from shares").fetchone()[0], 0)

    async def test_moving_and_leaving(self):
        await self.everybody_in()
        await self.ann.write("/add 30 dinner")
        await self.ann.write("", migrate_to_chat_id=-1000500)
        self.assertIsNone(self.store.chat(-500))
        self.assertEqual(len(self.store.entries(-1000500)), 1)
        self.ann.chat = -1000500
        await self.member("member", "kicked", self.ann)
        self.now += 29 * 86400
        self.assertEqual(self.store.forget_old(), 0)
        await self.member("left", "member", self.ann)
        self.now += 5 * 86400
        self.assertEqual(self.store.forget_old(), 0)
        await self.member("member", "left", self.ann)
        self.now += 31 * 86400
        self.assertEqual(self.store.forget_old(), 1)

    async def test_excel(self):
        await self.everybody_in()
        await self.ann.write("/add 24.50 =1+1")
        await self.bo.write("/add 3000 JPY ramen @Bo @Ann")
        await self.ann.write("/export")
        book = load_workbook(BytesIO(self.tg.files[-1]))
        rows = [list(row) for row in book["Expenses"].iter_rows(values_only=True)]
        self.assertEqual(rows[0], ["When (UTC)", "What", "Paid by", "Amount", "Currency", "Ann", "Bo", "Cy"])
        self.assertEqual(rows[1][1:], ["=1+1", "Ann", 24.5, "USD", 8.17, 8.17, 8.16])
        self.assertEqual(rows[2][1:], ["ramen", "Bo", 3000, "JPY", 1500, 1500, None])
        self.assertEqual(book["Expenses"]["B2"].data_type, "s")
        for language in LANGUAGES:
            self.store.set_language(-500, language)
            await self.ann.write("/export")
            load_workbook(BytesIO(self.tg.files[-1]))

    async def test_every_message_in_every_language(self):
        """The stand-in refuses texts, menus and buttons that are too long."""
        for i in range(37):
            self.store.person(-500, 100 + i, None, f"Bartholomäus-Maximilian {i} von Hohenstein")
        await self.everybody_in()
        dice = random.Random(3)
        people = list(self.store.people(-500))
        for i in range(60):
            parts = [Part(p) for p in dice.sample(people, 12)]
            amount = dice.randint(1, 10**9)
            self.store.add(
                -500, "expense", dice.choice(people), amount, dice.choice(["USD", "JPY", "KWD"]), "x" * 80, parts
            )
        for language in LANGUAGES:
            self.store.set_language(-500, language)
            for text in ("help", "add 5 x", "add", "add 5,x", "paid", "balance", "list", "people", "rate", "currency",
                         "language", "forget", "paid 5 @ann_k", "add 5 USD+5 EUR"):  # fmt: skip
                count = len(self.tg.messages)
                await self.ann.write(f"/{text}")
                self.assertEqual(len(self.tg.messages), count + 1, f"{language} {text}")
                self.assertNotIn("{", self.tg.say()["text"])
            await self.ann.write("/add 7 y")
            card, id = self.tg.say(), self.store.entries(-500)[0].id
            for code in "cwx":
                await self.ann.press_data(card, f"{code}:{id}")

    async def test_alone_with_the_bot(self):
        self.ann.chat = 1
        self.ann.language_code = "pt-BR"
        await self.ann.write("/start")
        self.assertIn("startgroup", self.tg.say()["reply_markup"]["inline_keyboard"][0][0]["url"])
        self.assertIn("grupo", self.tg.say()["text"])


class Texts(unittest.TestCase):
    def test_all_languages_say_the_same(self):
        def marks(text):
            return sorted(re.findall(r"\{\w+\}|/[a-z]+\b", text))

        english = json.loads((TEXTS / "en.json").read_text("utf-8"))
        for language in LANGUAGES:
            texts = json.loads((TEXTS / f"{language}.json").read_text("utf-8"))
            self.assertEqual(list(texts), list(english), language)
            for key, text in texts.items():
                self.assertTrue(text.strip(), f"{language} {key}")
                self.assertEqual(marks(text), marks(english[key]), f"{language} {key}")


if __name__ == "__main__":
    unittest.main()
