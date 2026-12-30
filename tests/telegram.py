"""A small stand-in for Telegram on this computer. It refuses what the real one refuses."""

import asyncio
import json
import re
from dataclasses import dataclass, field

from aiohttp import web

BOT = {"id": 99, "is_bot": True, "first_name": "Oweven", "username": "oweven_test_bot"}
ABILITIES = [
    "can_join_groups", "can_read_all_group_messages", "supports_guest_queries", "supports_inline_queries",
    "needs_inline_query_location", "can_connect_to_business", "has_main_web_app", "has_topics_enabled",
    "allows_users_to_create_topics", "has_topic_sidebar", "can_manage_bots", "supports_join_request_queries",
]  # fmt: skip
TOKEN = "99:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"


class Refused(Exception):
    pass


def length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def need(condition: object, reason: str) -> None:
    if not condition:
        raise Refused(f"Bad Request: {reason}")


@dataclass
class User:
    tg: "Telegram"
    id: int
    first_name: str
    username: str | None = None
    language_code: str = "en"
    chat: int = -500

    def json(self) -> dict:
        user = {"id": self.id, "is_bot": False, "first_name": self.first_name, "language_code": self.language_code}
        return user | ({"username": self.username} if self.username else {})

    async def write(self, text: str, about: "User | None" = None, **extra) -> dict:
        """`about` is mentioned by first name, the way Telegram does it for people without a @name."""
        entities = []
        if text.startswith("/"):
            entities.append({"type": "bot_command", "offset": 0, "length": length(text.split()[0])})
        if about:
            at = text.index(about.first_name)
            place = {"offset": length(text[:at]), "length": length(about.first_name)}
            entities.append({"type": "text_mention", "user": about.json(), **place})
        message = self.tg.message(self.chat, self.json(), text, entities) | extra
        await self.tg.send("message", message)
        return message

    async def edit(self, message: dict, text: str) -> None:
        await self.tg.send("edited_message", message | {"text": text, "edit_date": message["date"] + 5})

    async def press(self, message: dict, label: str) -> str | None:
        buttons = [b for row in message["reply_markup"]["inline_keyboard"] for b in row]
        found = [b for b in buttons if label in b["text"]]
        assert len(found) == 1, f"{label!r} is not one of {[b['text'] for b in buttons]}"
        return await self.press_data(message, found[0]["callback_data"])

    async def press_data(self, message: dict, data: str) -> str | None:
        self.tg.answers.clear()
        query = {"id": str(self.tg.number()), "from": self.json(), "message": message, "chat_instance": "1"}
        await self.tg.send("callback_query", query | {"data": data})
        assert len(self.tg.answers) == 1, "a pressed button has to be answered once"
        return self.tg.answers[0]


@dataclass
class Telegram:
    messages: list[dict] = field(default_factory=list)
    answers: list[str | None] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    files: list[bytes] = field(default_factory=list)
    admins: set[int] = field(default_factory=set)
    updates: list[dict] = field(default_factory=list)
    busy_once: bool = False
    last: int = 0

    async def start(self) -> str:
        app = web.Application(client_max_size=10**8)
        app.router.add_post("/bot{token}/{method}", self.serve)
        self.runner = web.AppRunner(app, shutdown_timeout=0.1)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        return f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"

    async def stop(self) -> None:
        await self.runner.cleanup()

    def number(self) -> int:
        self.last += 1
        return self.last

    def message(self, chat: int, sender: dict, text: str, entities: list[dict]) -> dict:
        place = {"id": chat, "type": "private"} if chat > 0 else {"id": chat, "type": "supergroup", "title": "Trip"}
        head = {"message_id": self.number(), "date": 1780000000 + self.last * 60, "chat": place, "from": sender}
        return head | {"text": text, "entities": entities}

    async def send(self, kind: str, content: dict) -> None:
        self.updates.append({"update_id": self.number(), kind: content})
        await self.settled()

    async def settled(self) -> None:
        """
        Waits until the bot has fetched everything and has been silent for a moment. The moment is counted in turns
        of the loop, not in seconds: on a slow computer the bot may still be thinking when the time is up.
        """
        silent, calls = 0, -1
        async with asyncio.timeout(20):
            while silent < 6:
                await asyncio.sleep(0.01)
                silent = 0 if self.updates or len(self.calls) != calls else silent + 1
                calls = len(self.calls)

    def say(self) -> dict:
        return self.messages[-1]

    async def serve(self, request: web.Request) -> web.Response:
        method = request.match_info["method"]
        form = await request.post()
        values = {}
        for name, value in form.items():
            if isinstance(value, web.FileField):
                self.files.append(value.file.read())
                continue
            try:
                values[name] = json.loads(value)
            except ValueError:
                values[name] = value
        if "text" in form:
            values["text"] = form["text"]
        if method == "getUpdates":
            return web.json_response({"ok": True, "result": await self.new_updates(values.get("offset", 0))})
        self.calls.append(method)
        if self.busy_once and method == "sendMessage":
            self.busy_once = False
            slow = {
                "ok": False,
                "error_code": 429,
                "description": "Too Many Requests",
                "parameters": {"retry_after": 1},
            }
            return web.json_response(slow, status=429)
        try:
            return web.json_response({"ok": True, "result": getattr(self, method)(values)})
        except Refused as error:
            return web.json_response({"ok": False, "error_code": 400, "description": str(error)}, status=400)

    async def new_updates(self, offset: int) -> list[dict]:
        for _ in range(50):
            # they are kept until the bot asks for later ones, so nothing is lost while it is switched off
            self.updates = [u for u in self.updates if u["update_id"] >= offset]
            if self.updates:
                return self.updates
            await asyncio.sleep(0.01)
        return []

    def check(self, values: dict) -> None:
        text = values["text"]
        need(text.strip(), "message text is empty")
        need(length(text) <= 4096, "message is too long")
        for entity in values.get("entities") or []:
            need(0 <= entity["offset"] and entity["length"] > 0, "wrong entity")
            need(entity["offset"] + entity["length"] <= length(text), "entity beyond the end of the text")
        rows = (values.get("reply_markup") or {}).get("inline_keyboard", [])
        need(sum(map(len, rows)) <= 100 and all(0 < len(row) <= 8 for row in rows), "wrong keyboard")
        for button in (b for row in rows for b in row):
            need(button["text"].strip(), "button without a text")
            if "callback_data" in button:
                need(1 <= len(button["callback_data"].encode()) <= 64, "BUTTON_DATA_INVALID")

    # methods of the Bot API

    def getMe(self, values):
        return BOT | {name: name == "can_join_groups" for name in ABILITIES}

    def deleteWebhook(self, values):
        return True

    def setMyCommands(self, values):
        for command in values["commands"]:
            need(re.fullmatch("[a-z0-9_]{1,32}", command["command"]), "BOT_COMMAND_INVALID")
            need(1 <= len(command["description"]) <= 256, "BOT_COMMAND_DESCRIPTION_INVALID")
        return True

    def setMyShortDescription(self, values):
        need(len(values["short_description"]) <= 120, "short description is too long")
        return True

    def setMyDescription(self, values):
        need(len(values["description"]) <= 512, "description is too long")
        return True

    def sendMessage(self, values):
        self.check(values)
        message = self.message(values["chat_id"], BOT, values["text"], values.get("entities") or [])
        if values.get("reply_markup"):
            message["reply_markup"] = values["reply_markup"]
        self.messages.append(message)
        return message

    def editMessageText(self, values):
        self.check(values)
        message = next((m for m in self.messages if m["message_id"] == values["message_id"]), None)
        need(message, "message to edit not found")
        new = values["text"], values.get("reply_markup")
        need((message["text"], message.get("reply_markup")) != new, "message is not modified: nothing is different")
        message["text"], message["entities"] = values["text"], values.get("entities") or []
        message.pop("reply_markup", None)
        if new[1]:
            message["reply_markup"] = new[1]
        return message

    def deleteMessage(self, values):
        self.messages = [m for m in self.messages if m["message_id"] != values["message_id"]]
        return True

    def answerCallbackQuery(self, values):
        text = values.get("text")
        need(not text or len(text) <= 200, "MESSAGE_TOO_LONG")
        self.answers.append(text)
        return True

    def getChatMember(self, values):
        admin = values["user_id"] in self.admins
        user = {"id": values["user_id"], "is_bot": False, "first_name": "x"}
        return (
            {"status": "creator", "user": user, "is_anonymous": False} if admin else {"status": "member", "user": user}
        )

    def sendDocument(self, values):
        return self.message(values["chat_id"], BOT, "", [])
