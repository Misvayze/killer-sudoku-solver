"""Telegram Bot API adapter. Each message owns its input and output buffers."""

import sys
import time
from io import BytesIO

import requests

from .errors import OcrUnavailable, PuzzleError
from .pipeline import solve_image

MAX_BYTES = 12 * 1024 * 1024
SUPPORTED = {"image/jpeg", "image/png", "image/webp"}
PROMPT = "Пришли фото или файл с незаполненным Killer Sudoku 9×9."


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


def handle_message(client, message):
    chat_id = message["chat"]["id"]
    photos = message.get("photo", [])
    document = message.get("document", {})
    if photos:
        attachment = max(photos, key=lambda f: f["width"] * f["height"])
    elif document.get("mime_type") in SUPPORTED:
        attachment = document
    else:
        client.call("sendMessage", {"chat_id": chat_id, "text": PROMPT})
        return

    try:
        if attachment.get("file_size", 0) > MAX_BYTES:
            raise PuzzleError("Пришли изображение размером до 12 МиБ.")
        try:
            source = client.image(attachment["file_id"])
        except TelegramError as exc:
            if exc.code != 400:
                raise
            raise PuzzleError("Telegram не смог выдать этот файл. Отправь изображение заново.") from exc
        result = solve_image(source)
    except PuzzleError as exc:
        client.call("sendMessage", {"chat_id": chat_id, "text": str(exc)})
        return
    except OcrUnavailable:
        client.call("sendMessage", {"chat_id": chat_id, "text": "На сервере недоступен OCR."})
        raise

    png = BytesIO()
    result.image.save(png, "PNG")
    client.call("sendPhoto", {"chat_id": chat_id, "caption": "Готово. Решение проверено."},
                files={"photo": ("solution.png", png.getvalue(), "image/png")})


def poll(client):
    offset = 0
    while True:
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
