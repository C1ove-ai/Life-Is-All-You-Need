import io
import json
import unittest
from http.client import IncompleteRead
from unittest.mock import Mock
from urllib.error import HTTPError

from easybench.provider import ChatModel, ModelError, ResponseFormatError, TemporaryModelError


class ProviderRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.client = ChatModel("http://localhost:8000/v1", "fake")

    def response(self, content):
        return json.dumps({"choices": [{"message": {"content": content}}]}).encode()

    def test_damaged_or_ambiguous_responses_are_repairable(self):
        messages = [
            b'{"choices":',
            self.response('{"action":"ready","action":"ask"}'),
            self.response('{"workflow":[{"sources":[],"sources":["E1"]}]}'),
            self.response('{"title":"incomplete"'),
            b'{"choices":[],"choices":[{}]}',
            b'{"choices":[null]}',
            b'{"choices":[{},{}]}',
        ]
        for wire in messages:
            with self.subTest(wire=wire):
                self.client.opener.open = Mock(return_value=io.BytesIO(wire))
                with self.assertRaises(ResponseFormatError):
                    self.client("role", {})

    def test_interrupted_read_and_throttle_are_temporary(self):
        self.client.opener.open = Mock(side_effect=IncompleteRead(b"unfinished"))
        with self.assertRaises(TemporaryModelError):
            self.client("role", {})
        for status in (429, 503):
            failure = HTTPError(self.client.url, status, "busy", {"Retry-After": "60"}, io.BytesIO(b"busy"))
            self.client.opener.open = Mock(side_effect=failure)
            with self.assertRaises(TemporaryModelError) as caught:
                self.client("role", {})
            self.assertEqual(caught.exception.retry_after, 60)

    def test_quota_or_denied_credentials_require_action(self):
        for status, body in ((429, b'{"code":"insufficient_quota"}'), (403, b""), (401, b"")):
            failure = HTTPError(self.client.url, status, "denied", {}, io.BytesIO(body))
            self.client.opener.open = Mock(side_effect=failure)
            with self.assertRaises(ModelError) as caught:
                self.client("role", {})
            self.assertNotIsInstance(caught.exception, TemporaryModelError)
