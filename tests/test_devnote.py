# -*- coding: utf-8 -*-
"""수집 멈춤 알림이 개발할 때만 나오는지. 실행: python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import devnote  # noqa: E402

NOW = datetime(2026, 12, 26, 14, 0)
PAGE = b"<html><body>x</body></html>"


class DevNote(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = d.name

    def put(self, name, text):
        with open(os.path.join(self.d, name), "w") as f:
            f.write(text)

    def page(self, dev, host="localhost:8010"):
        env = {k: v for k, v in os.environ.items() if k != "KAU_DEV"}
        if dev is not None:
            env["KAU_DEV"] = dev
        with mock.patch.dict(os.environ, env, clear=True):
            return devnote.add_banner(PAGE, host, NOW, self.d)

    def test_off_by_default_and_on_public_hosts(self):
        self.put("refresh.last", "2026-12-17T17:13:57")
        for dev, host in ((None, "localhost:8010"), ("0", "localhost:8010"), ("1", "kau.example.com"), ("1", "localhost.example.com"), ("1", "")):
            self.assertEqual(self.page(dev, host), PAGE, (dev, host))

    def test_stale(self):
        self.put("refresh.last", "2026-12-17T17:13:57")
        self.assertIn("12월 17일 17:13까지만", self.page("1").decode())
        self.assertIn("8일째", self.page("1", "127.0.0.1:8010").decode())

    def test_fresh(self):
        self.put("refresh.last", "2026-12-17T17:13:57")  # 첨부 단계만 계속 실패해도 새 글이 모이면 알리지 않는다
        self.put("refresh.collected", "2026-12-26T13:00:00")
        self.assertEqual(self.page("1"), PAGE)

    def test_no_record(self):
        self.assertIn("기록이 없어요", self.page("1").decode())
        self.put("refresh.last", "깨진 값")
        self.assertIn("기록이 없어요", self.page("1").decode())


if __name__ == "__main__":
    unittest.main()
