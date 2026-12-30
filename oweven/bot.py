"""Commands and buttons."""

import asyncio
import logging
from weakref import WeakValueDictionary
from zlib import crc32

from aiogram import BaseMiddleware, Bot, Dispatcher, F, Router
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    BufferedInputFile,
    CallbackQuery,
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    User,
)

from .cards import Card, Cards
from .money import CURRENCIES, EXAMPLES, LARGEST, currency_of
from .read import Share, Unclear, read_expense, read_rate
from .shares import DoesNotAddUp, Part
from .sheet import workbook
from .store import Chat, Entry, Person, Store
from .words import LANGUAGES, TEXTS, USUAL_CURRENCY, Words, nearest

log = logging.getLogger("oweven")
MOST_PEOPLE = 40
GROUPS = {ChatType.GROUP, ChatType.SUPERGROUP}
COMMANDS = ["add", "paid", "balance", "list", "people", "export", "rate", "currency", "language", "forget", "help"]
IN = {ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.RESTRICTED}

group = Router()
private = Router()
group.message.filter(F.chat.type.in_(GROUPS))
group.edited_message.filter(F.chat.type.in_(GROUPS))
private.message.filter(F.chat.type == ChatType.PRIVATE)


class WaitWhenAsked(BaseRequestMiddleware):
    """Telegram answers "too many requests, try again in n seconds"."""

    async def __call__(self, make_request, bot, method):
        for _ in range(4):
            try:
                return await make_request(bot, method)
            except TelegramRetryAfter as error:
                if error.retry_after > 120:
                    raise
                log.warning("asked to wait %s s", error.retry_after)
                await asyncio.sleep(error.retry_after)
        return await make_request(bot, method)


class OneByOne(BaseMiddleware):
    """Serves each chat in order, so that a correction cannot overtake the message it corrects."""

    def __init__(self) -> None:
        self.locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()

    async def __call__(self, handler, event, data):
        chat = data.get("event_chat")
        if not chat:
            return await handler(event, data)
        lock = self.locks.setdefault(chat.id, asyncio.Lock())
        async with lock:
            return await handler(event, data)


def open_chat(store: Store, id: int, user: User | None) -> Chat:
    known = store.chat(id)
    if known:
        return known
    language = nearest(user.language_code if user else None)
    return store.open_chat(id, language, USUAL_CURRENCY.get(language, "EUR"))


def is_person(message: Message) -> bool:
    """Not a channel, and not an administrator who writes in the name of the group."""
    return bool(message.from_user and not message.from_user.is_bot and not message.sender_chat)


def register(store: Store, chat: Chat, user: User) -> Person:
    people = store.people(chat.id)
    if len(people) >= MOST_PEOPLE and not any(p.user == user.id for p in people.values()):
        raise Unclear("too_many")
    return store.person(chat.id, user.id, user.username, user.full_name)


def example_for(chat: Chat) -> str:
    return f"/add {EXAMPLES.get(chat.currency, 10) * 2} {Words(chat.language).texts['example_what']}"


def arguments(message: Message) -> tuple[str, dict[int, User]]:
    """What stands behind the command. People without a @name are marked by Telegram beside the text."""
    units = (message.text or message.caption or "").encode("utf-16-le")
    marked: dict[int, User] = {}
    for entity in reversed(message.entities or message.caption_entities or []):
        if entity.type == "text_mention" and entity.user and not entity.user.is_bot:
            start, end = entity.offset * 2, (entity.offset + entity.length) * 2
            units = units[:start] + f" @id:{entity.user.id}: ".encode("utf-16-le") + units[end:]
            marked[entity.user.id] = entity.user
    _, *rest = units.decode("utf-16-le").split(maxsplit=1)
    return (rest[0] if rest else ""), marked


def find_person(store: Store, chat: Chat, name: str, marked: dict[int, User]) -> Person:
    """The one who is meant by @name. Somebody who has not been seen yet is noted under it."""
    for id, user in marked.items():
        if name == f"id:{id}:":
            return register(store, chat, user)
    people = store.people(chat.id)
    wanted = name.lower()
    for person in people.values():
        if (person.username or "").lower() == wanted:
            return person
    same = [p for p in people.values() if wanted in (p.name.lower(), *p.name.lower().split()[:1])]
    if len(same) == 1:
        return same[0]
    if len(people) >= MOST_PEOPLE:
        raise Unclear("too_many")
    is_username = name.isascii() and name.replace("_", "").isalnum() and 4 <= len(name) <= 32
    return store.add_person(chat.id, name[:64], name if is_username else None)


def parts_of(store: Store, chat: Chat, shares: list[Share], marked: dict[int, User]) -> list[Part]:
    if not shares:
        return [Part(p.id) for p in store.people(chat.id).values() if p.joins]
    parts: dict[int, Part] = {}
    for share in shares:
        person = find_person(store, chat, share.name, marked)
        if person.id in parts:
            raise Unclear("twice", name=share.name if not share.name.startswith("id:") else person.name)
        parts[person.id] = Part(person.id, share.weight, share.exact)
    return list(parts.values())


# sending


async def send(message: Message, card: Card) -> Message:
    return await message.answer(**card.message(), disable_notification=True)


async def send_entry(message: Message, store: Store, chat: Chat, entry: Entry) -> None:
    store.set_card(entry.id, (await send(message, Cards(store, chat).entry(entry))).message_id)


async def redraw(message: Message, card: Card) -> None:
    try:
        await message.edit_text(**card.message())
    except TelegramBadRequest as error:
        if "not modified" not in error.message:
            log.info("could not change a message: %s", error.message)


async def explain(message: Message, store: Store, chat: Chat, error: Unclear) -> None:
    say = Words(chat.language)
    values = {"example": example_for(chat)} if error.code == "no_amount" else {}
    if error.code == "rate_how":
        await send(message, Cards(store, chat).rates())
        return
    await message.reply(say(error.code, **(error.values | values)))


# joining and leaving


@group.my_chat_member(F.chat.type.in_(GROUPS))
async def membership(event: ChatMemberUpdated, bot: Bot, store: Store) -> None:
    now_in = event.new_chat_member.status in IN
    if now_in and event.old_chat_member.status not in IN:
        chat = open_chat(store, event.chat.id, event.from_user)
        store.open_chat(chat.id, chat.language, chat.currency)
        await bot.send_message(event.chat.id, **Cards(store, chat).greeting(example_for(chat)).message())
    elif not now_in:
        store.left_chat(event.chat.id)


@group.message(F.migrate_to_chat_id)
async def moved(message: Message, store: Store) -> None:
    store.move_chat(message.chat.id, message.migrate_to_chat_id)


@group.message(F.new_chat_members | F.left_chat_member | F.migrate_from_chat_id)
async def service_message() -> None:
    return


# commands


@group.message(Command("start", "help"))
async def help_(message: Message, store: Store) -> None:
    chat = open_chat(store, message.chat.id, message.from_user)
    if not store.people(chat.id):
        await send(message, Cards(store, chat).greeting(example_for(chat)))
    else:
        await send(message, Cards(store, chat).help())


@group.message(Command("add", "paid"))
@group.edited_message(Command("add", "paid"))
async def note(message: Message, command: CommandObject, bot: Bot, store: Store) -> None:
    chat = open_chat(store, message.chat.id, message.from_user)
    if not is_person(message):
        await message.reply(Words(chat.language)("anonymous"))
        return
    text, marked = arguments(message)
    kind = "payment" if command.command == "paid" else "expense"
    known = store.by_message(chat.id, message.message_id)
    if not store.is_new_text(chat.id, message.message_id, message.text or message.caption or ""):
        if known and not known.card:
            await send_entry(message, store, chat, known)
        return
    try:
        with store.all_or_nothing():
            author = register(store, chat, message.from_user)
            read = read_payment if command.command == "paid" else read_expense
            expense = read(text, chat.currency)
            parts = parts_of(store, chat, expense.shares, marked)
            if not parts:
                raise Unclear("nobody")
            if command.command == "paid" and parts[0].person == author.id:
                raise Unclear("paid_how")
            if known:
                if not expense.shares and known.kind == kind:
                    # an edit that only corrects the amount keeps the people chosen with the buttons
                    parts = list(known.parts)
                entry = store.change(known, expense.amount, expense.currency, expense.what, parts, kind)
            else:
                entry = store.add(
                    chat.id, kind, author.id, expense.amount, expense.currency, expense.what, parts,
                    author.user, message.message_id,
                )  # fmt: skip
    except Unclear as error:
        await explain(message, store, chat, error)
        return
    except DoesNotAddUp:
        await message.reply(Words(chat.language)("does_not_add_up"))
        return
    card = Cards(store, chat).entry(entry)
    if entry.card:
        try:
            await bot.edit_message_text(chat_id=chat.id, message_id=entry.card, **card.message())
            return
        except TelegramBadRequest as error:
            if "not modified" in error.message:
                return
    await send_entry(message, store, chat, entry)


def read_payment(text: str, home: str):
    """Both "20 @ann" and "@ann 20" are clear enough."""
    words = text.split()
    if words and words[0].startswith("@"):
        text = " ".join([*words[1:], words[0]])
    payment = read_expense(text, home)
    if len(payment.shares) != 1 or payment.shares[0].exact:
        raise Unclear("paid_how")
    payment.shares[0].weight = 1
    return payment


@group.message(Command("balance"))
async def balance(message: Message, store: Store) -> None:
    await send(message, Cards(store, open_chat(store, message.chat.id, message.from_user)).balance())


@group.message(Command("list"))
async def list_(message: Message, store: Store) -> None:
    await send(message, Cards(store, open_chat(store, message.chat.id, message.from_user)).list())


@group.message(Command("people"))
async def people(message: Message, store: Store) -> None:
    await send(message, Cards(store, open_chat(store, message.chat.id, message.from_user)).everybody())


@group.message(Command("rate"))
async def rate(message: Message, command: CommandObject, store: Store) -> None:
    chat = open_chat(store, message.chat.id, message.from_user)
    if command.args:
        try:
            other, worth = read_rate(command.args, chat.currency)
        except Unclear as error:
            await explain(message, store, chat, error)
            return
        store.set_rate(chat.id, other, worth)
    await send(message, Cards(store, chat).rates())


@group.message(Command("currency"))
async def currency(message: Message, command: CommandObject, store: Store) -> None:
    chat = open_chat(store, message.chat.id, message.from_user)
    code = currency_of(command.args.upper(), chat.currency) if command.args else None
    if code:
        store.set_currency(chat.id, code)
        await message.answer(Words(chat.language)("currency_now", currency=code))
    else:
        await send(message, Cards(store, chat).currencies())


@group.message(Command("language"))
async def language(message: Message, store: Store) -> None:
    await send(message, Cards(store, open_chat(store, message.chat.id, message.from_user)).languages())


@group.message(Command("export"))
async def export(message: Message, store: Store) -> None:
    chat = open_chat(store, message.chat.id, message.from_user)
    cards = Cards(store, chat)
    if not store.entries(chat.id, 1):
        await message.answer(cards.say("nothing_yet"))
        return
    await message.answer_document(BufferedInputFile(workbook(cards), "expenses.xlsx"))


async def is_admin(bot: Bot, chat: int, user: int) -> bool:
    member = await bot.get_chat_member(chat, user)
    return member.status in (ChatMemberStatus.CREATOR, ChatMemberStatus.ADMINISTRATOR)


@group.message(Command("forget"))
async def forget(message: Message, bot: Bot, store: Store) -> None:
    await send(message, Cards(store, open_chat(store, message.chat.id, message.from_user)).forget())


# buttons


@group.callback_query(F.message.chat.type.in_(GROUPS))
async def press(query: CallbackQuery, bot: Bot, store: Store) -> None:
    chat = open_chat(store, query.message.chat.id, query.from_user)
    say = Words(chat.language)
    code, *values = (query.data or "").split(":")
    try:
        answer = await PRESSES[code](query, bot, store, chat, values)
    except Unclear as error:
        answer = say(error.code, **error.values)
    except DoesNotAddUp:
        answer = say("does_not_add_up")
    except (KeyError, ValueError, IndexError, OverflowError):
        # a button of an older version, or of an expense that somebody has deleted
        answer = say("gone")
    try:
        await query.answer(answer[:200] if answer else None)
    except TelegramBadRequest:
        # pressed while the bot was switched off; Telegram no longer waits for an answer
        pass


def entry_of(store: Store, chat: Chat, id: str) -> Entry:
    entry = store.entry(chat.id, int(id))
    if not entry:
        raise Unclear("gone")
    return entry


def shows(mode: str):
    async def draw(query, bot, store, chat, values):
        await redraw(query.message, Cards(store, chat).entry(entry_of(store, chat, values[0]), mode))

    return draw


async def press_join(query, bot, store, chat, values):
    person = register(store, chat, query.from_user)
    store.set_joins(person.id, True)
    cards = Cards(store, chat)
    await redraw(query.message, cards.everybody() if values else cards.greeting(example_for(chat)))
    return Words(chat.language)("joined")


async def press_toggle(query, bot, store, chat, values):
    entry, person = entry_of(store, chat, values[0]), int(values[1])
    if person not in store.people(chat.id):
        raise Unclear("gone")
    parts = [p for p in entry.parts if p.person != person]
    if len(parts) == len(entry.parts):
        parts.append(Part(person))
    if not parts:
        raise Unclear("nobody")
    entry = store.change(entry, entry.amount, entry.currency, entry.what, parts)
    await redraw(query.message, Cards(store, chat).entry(entry, "open"))


async def press_payer(query, bot, store, chat, values):
    entry, person = entry_of(store, chat, values[0]), int(values[1])
    if person not in store.people(chat.id):
        raise Unclear("gone")
    await redraw(query.message, Cards(store, chat).entry(store.set_payer(entry, person), "open"))


async def press_delete(query, bot, store, chat, values):
    entry = entry_of(store, chat, values[0])
    card = Cards(store, chat).deleted(entry, query.from_user.first_name)
    store.delete(entry)
    await redraw(query.message, card)


async def press_open(query, bot, store, chat, values):
    entry = entry_of(store, chat, values[0])
    await send_entry(query.message, store, chat, entry)


async def press_settled(query, bot, store, chat, values):
    version, giver, taker, amount = map(int, values[:4])
    if version != chat.version:
        await redraw(query.message, Cards(store, chat).balance())
        return Words(chat.language)("changed_meanwhile")
    # an altered Telegram app can send any numbers, whatever the button says
    known = store.people(chat.id)
    real = giver in known and taker in known and giver != taker
    if not real or not 0 < amount <= LARGEST or values[4] not in CURRENCIES:
        raise Unclear("gone")
    entry = store.add(chat.id, "payment", giver, amount, values[4], "", [Part(taker)], query.from_user.id)
    cards = Cards(store, store.chat(chat.id))
    await redraw(query.message, cards.balance())
    await send_entry(query.message, store, cards.chat, entry)


async def press_list(query, bot, store, chat, values):
    await redraw(query.message, Cards(store, chat).list(int(values[0])))


async def press_person(query, bot, store, chat, values):
    person = store.people(chat.id)[int(values[0])]
    store.set_joins(person.id, not person.joins)
    await redraw(query.message, Cards(store, chat).everybody())


async def press_language(query, bot, store, chat, values):
    if values[0] in LANGUAGES:
        store.set_language(chat.id, values[0])
        await redraw(query.message, Cards(store, store.chat(chat.id)).languages())


async def press_currency(query, bot, store, chat, values):
    if values[0] in CURRENCIES:
        store.set_currency(chat.id, values[0])
        await redraw(query.message, Cards(store, store.chat(chat.id)).currencies())


async def press_forget(query, bot, store, chat, values):
    if not await is_admin(bot, chat.id, query.from_user.id):
        return Words(chat.language)("only_admins")
    store.forget_chat(chat.id)
    card = Card()
    card.add(Words(chat.language)("forgotten"))
    await redraw(query.message, card)


async def press_keep(query, bot, store, chat, values):
    await query.message.delete()


PRESSES = {
    "j": press_join,
    "c": shows("open"),
    "d": shows("closed"),
    "w": shows("payer"),
    "x": shows("delete"),
    "X": press_delete,
    "t": press_toggle,
    "y": press_payer,
    "o": press_open,
    "s": press_settled,
    "l": press_list,
    "i": press_person,
    "g": press_language,
    "u": press_currency,
    "F": press_forget,
    "k": press_keep,
}


# a private chat with the bot


@private.message()
async def alone(message: Message, bot: Bot) -> None:
    say = Words(nearest(message.from_user.language_code if message.from_user else None))
    link = f"https://t.me/{(await bot.me()).username}?startgroup=true"
    button = InlineKeyboardButton(text=say("add_to_group"), url=link)
    await message.answer(say("private"), reply_markup=InlineKeyboardMarkup(inline_keyboard=[[button]]))


# running


async def describe(bot: Bot, store: Store) -> None:
    """
    The menu with the commands, in the language of everybody's Telegram. Telegram limits how often it may be set,
    so it is sent only after the texts have changed.
    """
    state = crc32(repr(TEXTS).encode()) >> 1
    if store.db.execute("pragma user_version").fetchone()[0] == state:
        return
    for code in [None, *LANGUAGES]:
        texts = Words(code or "en").texts
        commands = [BotCommand(command=name, description=texts[f"do_{name}"]) for name in COMMANDS]
        await bot.set_my_commands(commands, BotCommandScopeAllGroupChats(), code)
        await bot.set_my_commands(commands[-1:], BotCommandScopeAllPrivateChats(), code)
        await bot.set_my_short_description(texts["about"], code)
        await bot.set_my_description(texts["private"], code)
    store.db.execute(f"pragma user_version = {state}")


async def clean_up(store: Store) -> None:
    while True:
        store.forget_old()
        await asyncio.sleep(86400)


async def run(bot: Bot, store: Store) -> None:
    bot.session.middleware(WaitWhenAsked())
    dispatcher = Dispatcher(store=store)
    dispatcher.include_routers(group, private)
    dispatcher.update.middleware(OneByOne())
    try:
        await describe(bot, store)
    except TelegramAPIError as error:
        log.warning("the menu could not be set: %s", error)
    cleaner = asyncio.create_task(clean_up(store))
    try:
        updates = ["message", "edited_message", "callback_query", "my_chat_member"]
        await dispatcher.start_polling(bot, allowed_updates=updates)
    finally:
        cleaner.cancel()
