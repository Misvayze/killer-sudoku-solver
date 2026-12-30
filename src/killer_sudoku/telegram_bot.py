"""Telegram Bot API adapter. Each message owns its input and output buffers."""

import json
import re
import sys
import time
from dataclasses import dataclass
from io import BytesIO

import requests
from PIL import Image, ImageDraw

from .errors import OcrUnavailable, PuzzleError
from .pipeline import Review, ReviewRequired, solve_image
from .vision import CELL

MAX_BYTES = 12 * 1024 * 1024
SUPPORTED = {"image/jpeg", "image/png", "image/webp"}
PROMPT = ("Пришли фото или файл с незаполненным Killer Sudoku 9×9. "
          "Для проверки группы добавь к фото подпись /check 1 2 (строка и столбец).")
REVIEW_TTL = 600
MAX_REVIEWS = 16


@dataclass
class PendingReview:
    review: Review
    index: int
    message_id: int
    expires: float


class TelegramError(RuntimeError):
    def __init__(self, message, *, code=None, retry_after=None):
        super().__init__(message)
        self.code = code
        self.retry_after = retry_after


class TelegramClient:
    def __init__(self, token, *, base_url="https://api.telegram.org"):
        self.session = requests.Session()
        self._api = f"{base_url}/bot{token}/"
        self._files = f"{base_url}/file/bot{token}/"
        self.pending: dict[tuple[int, int], PendingReview] = {}

    def expire_reviews(self):
        now = time.monotonic()
        for key, pending in list(self.pending.items()):
            if pending.expires <= now:
                del self.pending[key]

    def call(self, method, data=None, files=None):
        try:
            response = self.session.post(self._api + method, data=data, files=files, timeout=(10, 45))
            payload = response.json()
        except (requests.RequestException, ValueError):
            # A requests exception may print a URL containing the token.
            raise TelegramError("Сбой соединения с Telegram.", retry_after=2) from None
        if not payload.get("ok"):
            code = payload.get("error_code", response.status_code)
            delay = None
            if 500 <= code < 600 or code == 429:
                delay = max(1, int(payload.get("parameters", {}).get("retry_after", 2)))
            messages = {
                401: "Проверь токен Telegram.",
                409: "Конфликт получения сообщений. Проверь webhook и другие копии бота.",
            }
            raise TelegramError(messages.get(code, f"Telegram вернул ошибку {code}."),
                                code=code, retry_after=delay)
        return payload["result"]

    def image(self, file_id):
        info = self.call("getFile", {"file_id": file_id})
        if info.get("file_size", 0) > MAX_BYTES:
            raise PuzzleError("Пришли изображение размером до 12 МиБ.")
        try:
            with self.session.get(self._files + info["file_path"], stream=True, timeout=(10, 30)) as response:
                response.raise_for_status()
                buf = BytesIO()
                for chunk in response.iter_content(65536):
                    if buf.tell() + len(chunk) > MAX_BYTES:
                        raise PuzzleError("Пришли изображение размером до 12 МиБ.")
                    buf.write(chunk)
                buf.seek(0)
                return buf
        except requests.RequestException:
            raise TelegramError("Не удалось скачать изображение из Telegram.", retry_after=2) from None


def _send_png(client, chat_id, image, caption, *, prompt=False):
    png = BytesIO()
    image.save(png, "PNG")
    data = {"chat_id": chat_id, "caption": caption}
    if prompt:
        data["reply_markup"] = json.dumps({"force_reply": True, "input_field_placeholder": "Сумма"})
    filename = "clue.png" if prompt else "solution.png"
    return client.call("sendPhoto", data, files={"photo": (filename, png.getvalue(), "image/png")})


def _ask_for_sum(client, key, error):
    review, index = error.review, error.index
    clue = review.readings[index]
    row, col = divmod(review.groups[index][0], 9)
    left, top = col * CELL, row * CELL
    crop = review.grid.crop((left, top, left + CELL, top + CELL)).resize(
        (CELL * 4, CELL * 4), Image.Resampling.LANCZOS)
    ImageDraw.Draw(crop).rectangle((4, 4, 212, 148), outline="#d63020", width=4)
    lines = [str(error)]
    if clue.value is not None:
        score = "" if clue.confidence is None else f" (оценка OCR {clue.confidence:.0f}/100)"
        lines.append(f"Прочитано {clue.value}{score}.")
    if clue.alternatives:
        lines.append("Другие варианты — " + ", ".join(map(str, clue.alternatives)) + ".")
    lines.append("Ответь на это фото числом в течение 10 минут. Для отмены отправь /cancel.")
    sent = _send_png(client, key[0], crop, "\n".join(lines), prompt=True)
    if key not in client.pending and len(client.pending) >= MAX_REVIEWS:
        oldest = min(client.pending, key=lambda k: client.pending[k].expires)
        del client.pending[oldest]
    client.pending[key] = PendingReview(review, index, sent["message_id"], time.monotonic() + REVIEW_TTL)


def _requested_cell(caption):
    if not caption.startswith("/check"):
        return None
    match = re.fullmatch(r"/check(?:@\w+)?\s+([1-9])\s+([1-9])", caption.strip())
    if not match:
        raise PuzzleError("Пример подписи к фото — /check 1 2. Номера строки и столбца от 1 до 9.")
    row, col = map(int, match.groups())
    return (row - 1) * 9 + col - 1


def _read_attachment(client, attachment, caption):
    cell = _requested_cell(caption)
    if attachment.get("file_size", 0) > MAX_BYTES:
        raise PuzzleError("Пришли изображение размером до 12 МиБ.")
    try:
        source = client.image(attachment["file_id"])
    except TelegramError as exc:
        if exc.code != 400:
            raise
        raise PuzzleError("Telegram не смог выдать этот файл. Отправь изображение заново.") from exc
    return solve_image(source, review_cell=cell)


def handle_message(client, message):
    chat_id = message["chat"]["id"]
    key = (chat_id, message.get("from", {}).get("id", chat_id))
    client.expire_reviews()
    text = message.get("text", "").strip()
    if text == "/cancel":
        client.pending.pop(key, None)
        client.call("sendMessage", {"chat_id": chat_id, "text": "Проверка отменена."})
        return
    photos = message.get("photo", [])
    document = message.get("document", {})
    attachment = None
    if photos:
        attachment = max(photos, key=lambda f: f["width"] * f["height"])
    elif document.get("mime_type") in SUPPORTED:
        attachment = document

    try:
        if attachment is not None:
            result = _read_attachment(client, attachment, message.get("caption", ""))
        elif text and (key in client.pending or "reply_to_message" in message):
            pending = client.pending.get(key)
            reply_id = message.get("reply_to_message", {}).get("message_id")
            if pending is None:
                raise PuzzleError("Проверка уже закрыта. Пришли поле заново.")
            if pending.message_id != reply_id or not re.fullmatch(r"[1-9][0-9]?", text):
                raise PuzzleError("Ответь числом на последнее фото с выделенной суммой.")
            result = pending.review.correct(pending.index, int(text))
        else:
            client.call("sendMessage", {"chat_id": chat_id, "text": PROMPT})
            return
    except ReviewRequired as exc:
        _ask_for_sum(client, key, exc)
        return
    except PuzzleError as exc:
        client.call("sendMessage", {"chat_id": chat_id, "text": str(exc)})
        return
    except OcrUnavailable:
        client.call("sendMessage", {"chat_id": chat_id, "text": "На сервере недоступен OCR."})
        raise

    _send_png(client, chat_id, result.image, "Готово. Решение проверено.")
    client.pending.pop(key, None)


def poll(client):
    offset = 0
    while True:
        client.expire_reviews()
        try:
            updates = client.call("getUpdates", {"offset": offset, "timeout": 25,
                                                 "allowed_updates": '["message"]'})
            for update in updates:
                if "message" in update:
                    try:
                        handle_message(client, update["message"])
                    except TelegramError as exc:
                        # A blocked chat cannot receive a reply. Continue with later updates.
                        if exc.code not in {400, 403}:
                            raise
                        print(str(exc), file=sys.stderr)
                offset = update["update_id"] + 1
        except TelegramError as exc:
            if exc.retry_after is None:
                raise
            print(f"{exc} Повтор через {exc.retry_after} с.", file=sys.stderr)
            time.sleep(exc.retry_after)


def run_bot(token):
    client = TelegramClient(token)
    try:
        user = client.call("getMe")
        if client.call("getWebhookInfo").get("url"):
            raise TelegramError("У бота активен webhook. Для long polling используй отдельного бота.")
        print(f"@{user['username']} принимает скриншоты.", flush=True)
        poll(client)
    finally:
        client.session.close()
