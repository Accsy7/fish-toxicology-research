"""Exercise the hosted one-byte probe using synthetic responses and a virtual clock."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call, patch

import urllib3

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "desktop"), str(ROOT / "windows")]
from diagnostics import Fault
from metadata_header import check_header


class PublisherHeaders(unittest.TestCase):
    def setUp(self):
        self.web = Mock(urllib3=urllib3)
        self.retries = []
        self.stop = Mock()
        clock = patch("metadata_header.time")
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.clock.monotonic.return_value = 10

    def reply(self):
        response = Mock(status=206, headers={"Content-Range": "bytes 0-0/128", "ETag": '"stable"'})
        response.read.return_value = b"\x1f"
        return response

    def request(self):
        return check_header(self.web, "https://source.invalid/file", self.stop, 80, self.retries,
                            size=128, validator='"stable"', magic=b"\x1f")

    def test_metadata_timeout_retries_only_the_same_header(self):
        interrupted, final = self.reply(), self.reply()
        interrupted.read.side_effect = urllib3.exceptions.ReadTimeoutError(None, "/", "private")
        self.web.open.side_effect = [Fault("network_timeout"), interrupted, final]
        self.assertEqual(self.request(), 206)
        self.assertEqual(self.web.open.call_args_list, [
            call("https://source.invalid/file", {"Range": "bytes=0-0"}, self.stop)] * 3)
        self.assertEqual(self.web.close.call_args_list, [call(interrupted), call(final)])
        self.assertEqual(self.clock.sleep.call_args_list, [call(2), call(4)])
        self.assertEqual(self.retries, [{"code": "network_timeout", "wait_seconds": i} for i in (2, 4)])
        final.read.assert_called_once_with(1)

    def test_metadata_rejects_denial_tls_and_changed_inputs(self):
        for code in ("network_access", "tls", "source_changed", "source_invalid"):
            with self.subTest(code=code):
                self.web.open.reset_mock()
                self.web.open.side_effect = Fault(code)
                with self.assertRaises(Fault) as error:
                    self.request()
                self.assertEqual(error.exception.code, code)
                self.assertEqual(self.web.open.call_count, 1)
        changed = self.reply()
        changed.headers["ETag"] = '"different"'
        self.web.open.side_effect = [TimeoutError(), changed]
        with self.assertRaises(Fault) as error:
            self.request()
        self.assertEqual(error.exception.code, "source_changed")
        self.web.close.assert_called_once_with(changed)
        changed.read.assert_not_called()
        self.clock.sleep.assert_called_once_with(2)

    def test_metadata_retry_respects_limits_and_does_not_hide_failure(self):
        self.web.open.side_effect = Fault("rate_limited", retry_after=12)
        with self.assertRaises(Fault):
            self.request()
        self.assertEqual(self.web.open.call_count, 3)
        self.assertEqual(self.clock.sleep.call_args_list, [call(12), call(12)])
        for now, delay in ((10, 61), (76, 4)):
            with self.subTest(now=now, delay=delay):
                self.clock.monotonic.return_value = now
                self.clock.sleep.reset_mock()
                self.web.open.reset_mock()
                self.web.open.side_effect = Fault("temporarily_unavailable", retry_after=delay)
                with self.assertRaises(Fault):
                    self.request()
                self.web.open.assert_called_once()
                self.clock.sleep.assert_not_called()
