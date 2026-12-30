"""A fake Telegram Bot API for tests.

It records every request the bot makes, keeps track of the messages in each
chat (so tests can press only buttons that really exist) and checks requests
the way Telegram would: valid HTML, length limits, callback_data size, etc.
"""

from __future__ import annotations

import itertools
import logging
import re
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from typing import Any

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.filters.callback_data import CallbackData
from aiogram.methods import (
    AnswerCallbackQuery,
    CopyMessage,
    DeleteMessage,
    DeleteMessages,
    DeleteWebhook,
    EditMessageMedia,
    EditMessageReplyMarkup,
    EditMessageText,
    ForwardMessage,
    GetChatMenuButton,
    GetMe,
    GetMyDescription,
    GetMyShortDescription,
    GetWebhookInfo,
    SendDocument,
    SendMediaGroup,
    SendMessage,
    SendPhoto,
    SendVenue,
    SetChatMenuButton,
    SetMyCommands,
    SetMyDescription,
    SetMyShortDescription,
)
from aiogram.methods.base import TelegramMethod
from aiogram.types import (
    BotDescription,
    BotShortDescription,
    CallbackQuery,
    Chat,
    Contact,
    Document,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Location,
    MenuButtonCommands,
    MenuButtonWebApp,
    Message,
    MessageId,
    PhotoSize,
    ReplyKeyboardMarkup,
    Update,
    User,
    WebhookInfo,
)

BOT_ID = 42
# Group admins who write «anonymously» appear as this bot, with the group as sender_chat.
GROUP_ANONYMOUS_BOT = User(id=1087968824, is_bot=True, first_name="Group", username="GroupAnonymousBot")
ALLOWED_TAGS = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "a", "code", "pre",
                "tg-spoiler", "span", "blockquote", "tg-emoji"}
_BAD_AMP = re.compile(r"&(?!(?:lt|gt|amp|quot|#\d+|#x[0-9a-fA-F]+);)")


class _HTMLChecker(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.visible: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag not in ALLOWED_TAGS:
            self.errors.append(f"unsupported tag <{tag}>")
        self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"unbalanced </{tag}>")
        else:
            self.stack.pop()

    def handle_data(self, data: str) -> None:
        self.visible.append(data)


def check_html(text: str) -> str:
    """Return the visible text; fail like Telegram's 'can't parse entities' would."""
    assert not _BAD_AMP.search(text), f"unescaped '&' in: {text!r}"
    checker = _HTMLChecker()
    checker.feed(text)
    checker.close()
    assert not checker.errors, f"{checker.errors} in: {text!r}"
    assert not checker.stack, f"unclosed tags {checker.stack} in: {text!r}"
    visible = "".join(checker.visible)
    raw_visible = re.sub(r"<[^>]+>", "", text)
    assert "<" not in raw_visible and ">" not in raw_visible, f"unescaped '<' or '>' in: {text!r}"
    return visible


def validate(method: TelegramMethod) -> None:
    if isinstance(method, (SendMessage, EditMessageText)):
        visible = check_html(method.text)
        assert visible.strip(), "empty message text"
        assert len(visible) <= 4096, f"message too long ({len(visible)})"
    caption = getattr(method, "caption", None)
    if isinstance(method, EditMessageMedia):
        caption = method.media.caption
    if caption is not None:
        assert len(check_html(caption)) <= 1024, "caption too long"
    if isinstance(method, SendMediaGroup):
        assert 2 <= len(method.media) <= 10, "media group must have 2-10 items"
        for item in method.media:
            if item.caption:
                check_html(item.caption)
    if isinstance(method, AnswerCallbackQuery) and method.text:
        assert len(method.text) <= 200, "callback answer too long"
    if isinstance(method, SendVenue):
        assert method.title and method.address
    if isinstance(method, SetMyCommands):
        for command in method.commands:
            assert re.fullmatch(r"[a-z0-9_]{1,32}", command.command)
            assert 1 <= len(command.description) <= 256
    if isinstance(method, SetMyDescription):
        assert len(method.description or "") <= 512, "bot description too long"
    if isinstance(method, SetMyShortDescription):
        assert len(method.short_description or "") <= 120, "short description too long"
    if isinstance(method, SetChatMenuButton) and isinstance(method.menu_button, MenuButtonWebApp):
        assert method.menu_button.text and method.menu_button.web_app.url.startswith("https://")

    markup = getattr(method, "reply_markup", None)
    if isinstance(markup, InlineKeyboardMarkup):
        assert sum(len(row) for row in markup.inline_keyboard) <= 100
        for row in markup.inline_keyboard:
            assert 1 <= len(row) <= 8, "inline row must have 1-8 buttons"
            for button in row:
                assert button.text, "empty button text"
                if button.callback_data is not None:
                    assert 1 <= len(button.callback_data.encode()) <= 64, button.callback_data
                elif button.web_app is not None:  # Mini App buttons: https, and only in private chats
                    assert button.web_app.url.startswith("https://"), button
                    chat_id = getattr(method, "chat_id", None)
                    assert isinstance(chat_id, int) and chat_id > 0, "web_app buttons work only in private chats"
                else:
                    assert button.url and button.url.startswith(("https://", "tg://")), button
    elif isinstance(markup, ReplyKeyboardMarkup):
        for row in markup.keyboard:
            for button in row:
                assert button.text.strip(), "empty reply button"
        if markup.input_field_placeholder:
            assert len(markup.input_field_placeholder) <= 64


@dataclass
class ChatMessage:
    chat_id: int
    message_id: int
    text: str | None = None
    photo: str | None = None
    markup: Any = None

    def buttons(self) -> list[InlineKeyboardButton]:
        if isinstance(self.markup, InlineKeyboardMarkup):
            return [button for row in self.markup.inline_keyboard for button in row]
        return []


class MockSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[TelegramMethod] = []
        self.messages: dict[tuple[int, int], ChatMessage] = {}
        self.blocked: set[int] = set()  # chats that "blocked the bot"
        self.migrated: dict[int, int] = {}  # basic group → the supergroup Telegram turned it into
        self.webhook_url = ""
        self.descriptions: dict[str | None, str] = {}
        self.short_descriptions: dict[str | None, str] = {}
        self.menu_buttons: dict[int | None, Any] = {}  # chat (None: everyone) → the button next to the message field
        self._ids = itertools.count(10_000)

    async def close(self) -> None:
        pass

    async def stream_content(self, *args: Any, **kwargs: Any) -> AsyncGenerator[bytes, None]:
        yield b""

    async def make_request(self, bot: Bot, method: TelegramMethod, timeout: int | None = None) -> Any:
        self.requests.append(method)
        validate(method)
        chat_id = getattr(method, "chat_id", None)
        if chat_id in self.blocked:
            from aiogram.exceptions import TelegramForbiddenError
            raise TelegramForbiddenError(method=method, message="Forbidden: bot was blocked by the user")
        if chat_id in self.migrated:
            from aiogram.exceptions import TelegramMigrateToChat
            raise TelegramMigrateToChat(method=method, message="Bad Request: group chat was upgraded to a supergroup chat",
                                        migrate_to_chat_id=self.migrated[chat_id])
        return self._respond(method)

    def _new(self, chat_id: int, **fields: Any) -> Message:
        message_id = next(self._ids)
        self.messages[(chat_id, message_id)] = ChatMessage(chat_id, message_id, **fields)
        return _bot_message(chat_id, message_id, fields.get("text"), fields.get("photo"))

    def _respond(self, method: TelegramMethod) -> Any:
        if isinstance(method, GetMe):
            return User(id=BOT_ID, is_bot=True, first_name="Test bot", username="test_bot")
        if isinstance(method, GetWebhookInfo):
            return WebhookInfo(url=self.webhook_url, has_custom_certificate=False, pending_update_count=0)
        if isinstance(method, DeleteWebhook):
            self.webhook_url = ""
            return True
        if isinstance(method, GetMyDescription):
            return BotDescription(description=self.descriptions.get(method.language_code, ""))
        if isinstance(method, SetMyDescription):
            self.descriptions[method.language_code] = method.description
            return True
        if isinstance(method, GetMyShortDescription):
            return BotShortDescription(short_description=self.short_descriptions.get(method.language_code, ""))
        if isinstance(method, SetMyShortDescription):
            self.short_descriptions[method.language_code] = method.short_description
            return True
        if isinstance(method, SetChatMenuButton):
            self.menu_buttons[method.chat_id] = method.menu_button
            return True
        if isinstance(method, GetChatMenuButton):
            return self.menu_buttons.get(method.chat_id) or self.menu_buttons.get(None) or MenuButtonCommands()
        if isinstance(method, SendMessage):
            return self._new(method.chat_id, text=method.text, markup=method.reply_markup)
        if isinstance(method, SendPhoto):
            return self._new(method.chat_id, photo=str(method.photo), text=method.caption, markup=method.reply_markup)
        if isinstance(method, SendDocument):
            message = self._new(method.chat_id, text=method.caption)
            document = Document(file_id=f"doc-{message.message_id}", file_unique_id=f"u-doc-{message.message_id}")
            return message.model_copy(update={"document": document, "text": None, "caption": method.caption})
        if isinstance(method, SendMediaGroup):
            return [self._new(method.chat_id, photo=str(item.media), text=item.caption) for item in method.media]
        if isinstance(method, (SendVenue, ForwardMessage)):
            return self._new(method.chat_id, text="[venue]" if isinstance(method, SendVenue) else "[forward]")
        if isinstance(method, CopyMessage):
            self._new(method.chat_id, text="[copy]")
            return MessageId(message_id=next(self._ids))
        if isinstance(method, EditMessageText):
            stored = self.messages[(method.chat_id, method.message_id)]
            assert stored.photo is None, "editMessageText on a photo message"
            stored.text, stored.markup = method.text, method.reply_markup
            return _bot_message(method.chat_id, method.message_id, method.text, None)
        if isinstance(method, EditMessageMedia):
            stored = self.messages[(method.chat_id, method.message_id)]
            assert stored.photo is not None, "editMessageMedia on a text message"
            stored.photo, stored.text, stored.markup = str(method.media.media), method.media.caption, method.reply_markup
            return _bot_message(method.chat_id, method.message_id, stored.text, stored.photo)
        if isinstance(method, EditMessageReplyMarkup):
            self.messages[(method.chat_id, method.message_id)].markup = method.reply_markup
            return True
        if isinstance(method, DeleteMessage):
            self.messages.pop((method.chat_id, method.message_id), None)
            return True
        if isinstance(method, DeleteMessages):
            for message_id in method.message_ids:
                self.messages.pop((method.chat_id, message_id), None)
            return True
        return True

    # ------------------------------------------------------------ inspection

    def chat(self, chat_id: int) -> list[ChatMessage]:
        return sorted((m for m in self.messages.values() if m.chat_id == chat_id), key=lambda m: m.message_id)

    def last(self, chat_id: int) -> ChatMessage:
        return self.chat(chat_id)[-1]

    def find_button(
        self, chat_id: int, predicate: Callable[[InlineKeyboardButton], bool]
    ) -> tuple[ChatMessage, InlineKeyboardButton] | None:
        for message in reversed(self.chat(chat_id)):
            for button in message.buttons():
                if predicate(button):
                    return message, button
        return None


def _bot_message(chat_id: int, message_id: int, text: str | None, photo: str | None) -> Message:
    chat = Chat(id=chat_id, type="private" if chat_id > 0 else "supergroup")
    kwargs: dict[str, Any] = {"caption": text, "photo": _photo(photo)} if photo else {"text": text or "…"}
    return Message(
        message_id=message_id, date=datetime.now(), chat=chat,
        from_user=User(id=BOT_ID, is_bot=True, first_name="Test bot"), **kwargs,
    )


def _photo(file_id: str) -> list[PhotoSize]:
    return [PhotoSize(file_id=file_id, file_unique_id=f"u-{file_id}", width=800, height=600)]


class _ErrorCollector(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@dataclass
class Telegram:
    """Drives the dispatcher like real users would."""

    dp: Dispatcher
    bot: Bot
    session: MockSession
    _update_ids: Any = field(default_factory=lambda: itertools.count(1))
    _message_ids: Any = field(default_factory=lambda: itertools.count(1))
    _errors: _ErrorCollector = field(default_factory=_ErrorCollector)
    names: dict[int, str] = field(default_factory=dict)  # first names; everyone else is «Ali»

    def __post_init__(self) -> None:
        logging.getLogger("bot").addHandler(self._errors)

    def close(self) -> None:
        logging.getLogger("bot").removeHandler(self._errors)

    def user(self, user_id: int, language_code: str = "uz") -> User:
        return User(id=user_id, is_bot=False, first_name=self.names.get(user_id, "Ali"), username=f"user{user_id}",
                    language_code=language_code)

    async def _feed(self, **update: Any) -> list[TelegramMethod]:
        start = len(self.session.requests)
        await self.dp.feed_update(self.bot, Update(update_id=next(self._update_ids), **update))
        if self._errors.records:
            record = self._errors.records[0]
            self._errors.records.clear()
            raise AssertionError(f"Handler error: {record.getMessage()}") from (
                record.exc_info[1] if record.exc_info else None
            )
        return self.session.requests[start:]

    def _user_message(self, user_id: int, chat_id: int | None = None, *, anonymous: bool = False,
                      **fields: Any) -> Message:
        chat_id = chat_id or user_id
        user = self.user(user_id)
        if chat_id > 0:
            chat = Chat(id=chat_id, type="private", first_name=user.first_name)
        else:
            chat = Chat(id=chat_id, type="supergroup", title="Admins")
        if anonymous:  # a group admin writing «as the group»
            user, fields["sender_chat"] = GROUP_ANONYMOUS_BOT, chat
        return Message(message_id=next(self._message_ids), date=datetime.now(), chat=chat, from_user=user, **fields)

    async def send(self, user_id: int, text: str, *, chat_id: int | None = None,
                   reply_to: ChatMessage | None = None, anonymous: bool = False) -> list[TelegramMethod]:
        fields: dict[str, Any] = {"text": text}
        if reply_to is not None:
            fields["reply_to_message"] = _bot_message(reply_to.chat_id, reply_to.message_id, reply_to.text, reply_to.photo)
        return await self._feed(message=self._user_message(user_id, chat_id, anonymous=anonymous, **fields))

    async def service(self, user_id: int, *, chat_id: int, **fields: Any) -> list[TelegramMethod]:
        """A service message, e.g. ``migrate_to_chat_id`` when a group becomes a supergroup."""
        return await self._feed(message=self._user_message(user_id, chat_id, **fields))

    async def send_contact(self, user_id: int, phone: str) -> list[TelegramMethod]:
        contact = Contact(phone_number=phone, first_name="Ali", user_id=user_id)
        return await self._feed(message=self._user_message(user_id, contact=contact))

    async def send_location(self, user_id: int, lat: float, lon: float) -> list[TelegramMethod]:
        return await self._feed(message=self._user_message(user_id, location=Location(latitude=lat, longitude=lon)))

    async def send_photo(self, user_id: int, file_id: str, album: str | None = None) -> list[TelegramMethod]:
        return await self._feed(message=self._user_message(user_id, photo=_photo(file_id), media_group_id=album))

    async def press(
        self, user_id: int, *, text: str | None = None, data: str | CallbackData | None = None,
        chat_id: int | None = None,
    ) -> list[TelegramMethod]:
        """Press an inline button that is currently visible in the chat (found by text or data)."""
        chat_id = chat_id or user_id
        if isinstance(data, CallbackData):
            data = data.pack()

        def matches(button: InlineKeyboardButton) -> bool:
            if button.callback_data is None:
                return False
            return (text is None or button.text == text) and (data is None or button.callback_data == data)

        found = self.session.find_button(chat_id, matches)
        assert found, f"No button text={text!r} data={data!r} in chat {chat_id}"
        message, button = found
        return await self.press_raw(user_id, button.callback_data, message, chat_id=chat_id)

    async def press_raw(
        self, user_id: int, data: str, message: ChatMessage | None = None, *, chat_id: int | None = None
    ) -> list[TelegramMethod]:
        """Press a button by raw callback data (e.g. a stale button from an old message)."""
        chat_id = chat_id or user_id
        bot_message = (
            _bot_message(chat_id, message.message_id, message.text, message.photo) if message
            else _bot_message(chat_id, 1, "old message", None)
        )
        query = CallbackQuery(id=str(next(self._update_ids)), from_user=self.user(user_id), chat_instance="test",
                              data=data, message=bot_message)
        return await self._feed(callback_query=query)

    def button_texts(self, chat_id: int) -> list[str]:
        return [button.text for button in self.session.last(chat_id).buttons()]


def sent_texts(requests: list[TelegramMethod], chat_id: int | None = None) -> list[str]:
    """Texts the bot sent or edited (optionally only in one chat)."""
    result = []
    for method in requests:
        if chat_id is not None and getattr(method, "chat_id", None) != chat_id:
            continue
        if isinstance(method, (SendMessage, EditMessageText)):
            result.append(method.text)
        elif isinstance(method, SendPhoto) and method.caption:
            result.append(method.caption)
        elif isinstance(method, EditMessageMedia) and method.media.caption:
            result.append(method.media.caption)
    return result


def alerts(requests: list[TelegramMethod]) -> list[str]:
    return [m.text for m in requests if isinstance(m, AnswerCallbackQuery) and m.text]


def reply_keyboard(requests: list[TelegramMethod]) -> list[str]:
    """Buttons of the last reply keyboard the bot showed in these requests."""
    for method in reversed(requests):
        markup = getattr(method, "reply_markup", None)
        if isinstance(markup, ReplyKeyboardMarkup):
            return [button.text for row in markup.keyboard for button in row]
    return []


def make_bot(session: MockSession) -> Bot:
    return Bot("42:TEST-TOKEN", session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
