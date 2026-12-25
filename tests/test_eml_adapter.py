"""Synthetic cases only. Run from the repository root with unittest discover -s tests."""
import base64
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from scripts.check_corpus import check
from scripts.eml_adapter import calendar_text, read_headers, resolve_message_ids


def calendar(uid):
    return ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:" + uid +
            "\r\nSUMMARY:Demo\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")


def row(path, uid="demo"):
    return dict(
        fn=path, mid="<shared@example.org>", author="sender@example.org",
        date="20260101 12:00:00", topic="Demo", to=["test@example.org"],
        cc=[], bcc=[], refs=[], text="Body",
        parts=[dict(sha=hashlib.sha256(calendar(uid).encode()).hexdigest(),
                    mime="text/calendar", name="test.ics", inline=False, cid="")],
    )


class TestInput(unittest.TestCase):
    def test_header_continuation_and_body_boundary(self):
        for sep in (b"\n", b"\r\n"):
            with self.subTest(sep=sep):
                stream = io.BytesIO(sep.join([
                    b"Received: by example.org", b" \t ", b" continued",
                    b"From: a@example.org", b"Subject: Test", b"", b"From: body",
                ]))
                headers = read_headers(stream)
                self.assertEqual(str(headers["From"]), "a@example.org")
                self.assertEqual(headers["Subject"], "Test")
                self.assertEqual(stream.read(), b"From: body")

    def test_no_sender_in_headers(self):
        self.assertIsNone(read_headers(io.BytesIO(b"Subject: x\n\nFrom: body")).get("From"))

    def test_calendar_unfold_and_reversible_encoding(self):
        rendered, count = calendar_text(calendar("a\r\n \0b"))
        self.assertEqual(count, 1)
        self.assertIn("SUMMARY:Demo", rendered)
        self.assertNotIn("\0", rendered)
        payload = rendered.split("UID:x-nul-base64-")[1].splitlines()[0]
        self.assertEqual(base64.urlsafe_b64decode(payload), b"a\0b")
        self.assertNotEqual(rendered, calendar_text(calendar("ab\0"))[0])

    def test_normal_calendar_unchanged(self):
        self.assertEqual(calendar_text(calendar("abc")), (calendar("abc"), 0))

    def test_reject_unrelated_nuls(self):
        for bad in ("not a calendar\0", calendar("abc").replace("Demo", "D\0emo")):
            with self.assertRaises(ValueError):
                calendar_text(bad)

    def test_stable_collision_keys_and_duplicate_reporting(self):
        copies = [row("z.eml", "x"), row("a.eml", "x"), row("b.eml", "y")]
        records, removed, conflicts = resolve_message_ids(copies)
        self.assertEqual((records, removed, conflicts), resolve_message_ids(reversed(copies)))
        self.assertEqual(removed, [("z.eml", "a.eml")])
        self.assertEqual(len(records), 2)
        self.assertEqual(conflicts, {"<shared@example.org>"})
        self.assertNotIn(copies[0]["mid"], records)

    def test_keep_distinct_content_and_metadata(self):
        for field, value in (("text", "Edited"), ("topic", "Changed"),
                             ("to", []), ("author", "other@example.org")):
            with self.subTest(field=field):
                a, b = row("a"), row("b")
                b[field] = value
                self.assertEqual(len(resolve_message_ids([a, b])[0]), 2)

    def test_preserve_unambiguous_ids_and_paths(self):
        a, b = row("a"), row("b")
        a["text"] = "First\r\nSecond"
        b["text"] = "First\nSecond"
        records, removed, conflicts = resolve_message_ids([a, b])
        self.assertEqual(list(records), [a["mid"]])
        self.assertEqual(removed, [("b", "a")])
        self.assertFalse(conflicts)
        a["mid"] = b["mid"] = ""
        self.assertEqual(len(resolve_message_ids([a, b])[0]), 2)
        with self.assertRaises(ValueError):
            resolve_message_ids([a, a])


class TestAttachmentValidation(unittest.TestCase):
    def validate(self, body, items):
        ext = {"引用ID": "0", "邮件ID": "test", "多模态实体": items}
        record = {
            "ID": 1, "主题": "Test", "来源": "Example", "时间": "",
            "元数据": {"回复数": 1, "扩展字段": "{}"},
            "回复": [{"楼ID": "1", "回复": body, "扩展字段": json.dumps(ext)}],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.jsonl"
            path.write_text(json.dumps(record), encoding="utf-8")
            return check(path)

    def test_unresolved_links(self):
        body = "[event one.ics](event%20one.ics)\n[inline](inline)"
        for items in ([], [{"状态": "skipped"}]):
            self.assertTrue(self.validate(body, items)["bad_mm"])
        self.assertTrue(self.validate(body, [{"实体ID": "test#att1"}])["ok"])

    def test_normal_links_and_prose(self):
        for body in ("[link](https://example.org)", "Hello\n[file.xls](file.xls)",
                     "[example.org](https://example.org)", "![photo.jpg](cid:photo)"):
            self.assertTrue(self.validate(body, [])["ok"])
