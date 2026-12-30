import json
import unittest
from email import policy
from email.parser import BytesParser
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests
from PIL import Image
from requests.adapters import BaseAdapter

from killer_sudoku.ocr import Reading
from killer_sudoku.telegram_bot import MAX_BYTES, TelegramClient, TelegramError, handle_message, poll

SAMPLE = (Path(__file__).resolve().parents[1] / "examples" / "screenshot.png").read_bytes()


class BotAPI(BaseAdapter):
    """Receive prepared HTTP requests in memory, including the multipart upload."""

    def __init__(self):
        self.calls = []
        self.picture = SAMPLE
        self.size = len(SAMPLE)
        self.polls = []
        self.updates = []

    def send(self, request, **kwargs):
        method = urlsplit(request.url).path.split("/")[-1]
        self.calls.append((method, request))
        response = requests.Response()
        response.status_code = 200
        response.request = request
        response._content_consumed = True
        if method == "fixture.png":
            response._content = self.picture
            return response
        if method == "getFile":
            result = {"file_path": "photos/fixture.png", "file_size": self.size}
        elif method == "getUpdates":
            self.polls.append(int(parse_qs(request.body)["offset"][0]))
            if not self.updates:
                raise KeyboardInterrupt
            result = self.updates.pop(0)
            if isinstance(result, int):
                response._content = json.dumps({"ok": False, "error_code": result,
                                                "parameters": {"retry_after": 3}}).encode()
                return response
        elif method == "sendPhoto":
            result = {"message_id": len(self.calls)}
        else:
            result = True
        response._content = json.dumps({"ok": True, "result": result}).encode()
        return response

    def close(self):
        pass


class TelegramTests(unittest.TestCase):
    def setUp(self):
        self.client = TelegramClient("offline-test")
        self.api = BotAPI()
        self.client.session.mount("https://", self.api)
        self.addCleanup(self.client.session.close)

    def send(self, **fields):
        handle_message(self.client, {"chat": {"id": 72}, **fields})

    def test_photo_to_real_multipart_png(self):
        self.send(photo=[{"file_id": "small", "width": 10, "height": 10},
                         {"file_id": "large", "width": 810, "height": 906}])
        methods = [method for method, _ in self.api.calls]
        self.assertEqual(methods, ["getFile", "fixture.png", "sendPhoto"])
        self.assertEqual(parse_qs(self.api.calls[0][1].body)["file_id"], ["large"])
        request = self.api.calls[-1][1]
        header = f"Content-Type: {request.headers['Content-Type']}\r\n\r\n".encode()
        multipart = BytesParser(policy=policy.default).parsebytes(header + request.body)
        parts = {p.get_param("name", header="content-disposition"): p for p in multipart.iter_parts()}
        self.assertEqual(parts["chat_id"].get_payload(decode=True), b"72")
        self.assertEqual(parts["photo"].get_filename(), "solution.png")
        with Image.open(BytesIO(parts["photo"].get_payload(decode=True))) as image:
            self.assertEqual(image.size, (1044, 1044))

    def test_document(self):
        self.send(document={"mime_type": "image/png", "file_id": "original"})
        self.assertEqual(self.api.calls[-1][0], "sendPhoto")

    def test_requested_check_uses_original_group_and_reply(self):
        self.send(document={"mime_type": "image/png", "file_id": "original"}, caption="/check 1 4")
        prompt = self.client.pending[72, 72]
        self.assertEqual(prompt.review.groups[prompt.index], (1, 2, 3))
        request = self.api.calls[-1][1]
        self.assertIn(b"clue.png", request.body)
        self.assertIn(b"force_reply", request.body)
        self.assertIn("Прочитано 12".encode(), request.body)
        self.assertIn("оценка OCR".encode(), request.body)
        self.send(text="12", reply_to_message={"message_id": prompt.message_id})
        self.assertIn(b"solution.png", self.api.calls[-1][1].body)
        self.assertFalse(self.client.pending)

    def test_two_missing_sums_and_wrong_replies(self):
        data = json.loads((Path(__file__).resolve().parents[1] / "examples/screenshot.json").read_text())
        clues = [Reading(c["sum"], 97) for c in data["cages"]]
        clues[0] = Reading(None)
        clues[1] = Reading(None)
        with patch("killer_sudoku.pipeline.read_clues", return_value=clues):
            self.send(photo=[{"file_id": "board", "width": 1080, "height": 1092}])
        prompt = self.client.pending[72, 72]
        self.assertEqual(prompt.index, 0)
        reply = {"message_id": prompt.message_id}
        self.send(text="9", reply_to_message=reply, **{"from": {"id": 11}})
        self.send(text="9", reply_to_message={"message_id": 999})
        self.send(text="12", reply_to_message=reply)
        self.assertIs(self.client.pending[72, 72], prompt)
        self.assertIn("от 1 до 9", parse_qs(self.api.calls[-1][1].body)["text"][0])
        self.send(text="9", reply_to_message=reply)
        second = self.client.pending[72, 72]
        self.assertEqual(second.index, 1)
        self.send(text="12", reply_to_message=reply)
        self.assertIs(self.client.pending[72, 72], second)
        self.send(text="12", reply_to_message={"message_id": second.message_id})
        self.assertIn(b"solution.png", self.api.calls[-1][1].body)
        self.assertFalse(self.client.pending)
        self.assertEqual(sum(m == "getFile" for m, _ in self.api.calls), 1)

    def test_cancel_and_expiry_discard_pending_photos(self):
        clues = [Reading(None)] + [Reading(9, 91)] * 31
        with patch("killer_sudoku.pipeline.read_clues", return_value=clues):
            for action in ("cancel", "expire"):
                with self.subTest(action=action):
                    self.send(document={"mime_type": "image/png", "file_id": "original"})
                    review = self.client.pending[72, 72]
                    if action == "cancel":
                        self.send(text="/cancel")
                    else:
                        review.expires = 0
                    self.send(text="9", reply_to_message={"message_id": review.message_id})
                    self.assertFalse(self.client.pending)
                    self.assertEqual(self.api.calls[-1][0], "sendMessage")

    def test_retry_failed_send_keeps_original_prompt(self):
        self.send(document={"mime_type": "image/png", "file_id": "original"}, caption="/check 1 1")
        prompt = self.client.pending[72, 72]
        reply = {"message_id": prompt.message_id}
        with patch.object(self.client, "call", side_effect=TelegramError("offline", retry_after=1)):
            with self.assertRaises(TelegramError):
                self.send(text="9", reply_to_message=reply)
        self.assertIs(self.client.pending[72, 72], prompt)
        self.send(text="9", reply_to_message=reply)
        self.assertFalse(self.client.pending)

    def test_bad_file(self):
        self.api.picture = b"bad file"
        self.send(document={"mime_type": "image/png", "file_id": "broken"})
        method, request = self.api.calls[-1]
        self.assertEqual(method, "sendMessage")
        self.assertIn("прочитать", parse_qs(request.body)["text"][0])

    def test_unsupported_document(self):
        self.send(document={"mime_type": "text/plain", "file_id": "text"})
        self.assertEqual([m for m, _ in self.api.calls], ["sendMessage"])

    def test_reject_large_document_before_download(self):
        self.api.size = MAX_BYTES + 1
        self.send(document={"mime_type": "image/png", "file_id": "large"})
        self.assertEqual([m for m, _ in self.api.calls], ["getFile", "sendMessage"])

    def test_message_metadata_blocks_oversize_before_getfile(self):
        self.send(document={"mime_type": "image/png", "file_id": "huge", "file_size": MAX_BYTES + 1})
        self.assertEqual([m for m, _ in self.api.calls], ["sendMessage"])

    def test_bad_getfile_receives_a_user_facing_reply(self):
        with patch.object(self.client, "image", side_effect=TelegramError("expired", code=400)):
            self.send(document={"mime_type": "image/png", "file_id": "expired"})
        method, request = self.api.calls[-1]
        self.assertEqual(method, "sendMessage")
        self.assertIn("заново", parse_qs(request.body)["text"][0])

    def test_enforce_size_while_streaming(self):
        with patch("killer_sudoku.telegram_bot.MAX_BYTES", 64):
            self.api.size = 0
            self.send(document={"mime_type": "image/png", "file_id": "large"})
        self.assertEqual(self.api.calls[-1][0], "sendMessage")

    def test_polling_handles_rate_limit_and_acknowledges_processed_update(self):
        self.api.updates = [429, [{"update_id": 42, "message": {"chat": {"id": 72}, "text": "/start"}}]]
        with patch("killer_sudoku.telegram_bot.time.sleep") as sleep, self.assertRaises(KeyboardInterrupt):
            poll(self.client)
        self.assertEqual(self.api.polls, [0, 0, 43])
        self.assertEqual(sum(m == "sendMessage" for m, _ in self.api.calls), 1)
        sleep.assert_called_once_with(3)

    def test_invalid_token_is_fatal_and_not_printed(self):
        self.api.updates = [401]
        with self.assertRaises(TelegramError) as error:
            poll(self.client)
        self.assertEqual(error.exception.code, 401)
        self.assertNotIn("offline-test", str(error.exception))
