"""End-to-end tests: the real CLI against a fake Jira served on localhost.

Run from the skill root:  python3 -m unittest discover -s tests
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from jira_cli.cli import main  # noqa: E402

EMAIL = "dev@example.com"
TOKEN = "s3cret"


def text(value: str, **mark) -> dict:
    node = {"type": "text", "text": value}
    if mark:
        node["marks"] = [mark]
    return node


def doc(*blocks: dict) -> dict:
    return {"type": "doc", "version": 1, "content": list(blocks)}


def paragraph(*inline: dict) -> dict:
    return {"type": "paragraph", "content": list(inline)}


def adf_comment(comment_id: str, author: str, body: str) -> dict:
    return {
        "id": comment_id,
        "author": {"displayName": author, "accountId": f"acc-{comment_id}"},
        "created": "2026-03-02T10:30:00.000+0000",
        "body": doc(paragraph(text(body))),
    }


ISSUE = {
    "key": "PROJ-123",
    "fields": {
        "summary": "Login fails after password reset",
        "issuetype": {"name": "Bug"},
        "status": {"name": "In Progress"},
        "assignee": None,
        "reporter": {"displayName": "Ada Lovelace"},
        "labels": ["auth", "regression"],
        "created": "2026-03-01T09:15:00.000+0000",
        "parent": {
            "key": "PROJ-100",
            "fields": {"summary": "Auth epic", "status": {"name": "Open"}},
        },
        "description": doc(
            {"type": "heading", "attrs": {"level": 1}, "content": [text("Steps")]},
            {
                "type": "orderedList",
                "content": [
                    {"type": "listItem", "content": [paragraph(text("Reset the password"))]},
                    {
                        "type": "listItem",
                        "content": [
                            paragraph(
                                text("Open "),
                                text("the login", type="link", attrs={"href": "https://x.test"}),
                            )
                        ],
                    },
                ],
            },
            {
                "type": "codeBlock",
                "attrs": {"language": "text"},
                "content": [text("HTTP 500")],
            },
        ),
        "customfield_10001": doc(paragraph(text("Body kept in a custom field"))),
        "subtasks": [
            {"key": "PROJ-124", "fields": {"summary": "Add test", "status": {"name": "Done"}}}
        ],
        "issuelinks": [
            {
                "type": {"outward": "blocks", "inward": "is blocked by"},
                "inwardIssue": {"key": "PROJ-90", "fields": {"summary": "Upgrade library"}},
            }
        ],
        "attachment": [{"filename": "trace.log", "mimeType": "text/plain", "size": 2048}],
        "comment": {
            "total": 2,
            "comments": [
                adf_comment("10041", "Ada Lovelace", "Reproduced on staging."),
                adf_comment("10042", "Grace Hopper", "Fix is in review."),
            ],
        },
    },
}

WIKI_COMMENT = {
    "id": "10042",
    "author": {"displayName": "Grace Hopper", "accountId": "acc-10042"},
    "body": "Fix is in review.\nWho can test it?",
}


class FakeJira(ThreadingHTTPServer):
    """Serves canned responses and records every request it receives."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.requests: list[dict] = []
        self.routes: dict[tuple[str, str], tuple[int, dict]] = {}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    def on(self, method: str, path: str, body: dict, status: int = 200, location: str = "") -> None:
        self.routes[method, path] = (status, body, location)

    def sent(self, method: str) -> list[dict]:
        return [request for request in self.requests if request["method"] == method]


class _Handler(BaseHTTPRequestHandler):
    def _handle(self) -> None:
        url = urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        self.server.requests.append(
            {
                "method": self.command,
                "path": url.path,
                "query": parse_qs(url.query),
                "authorization": self.headers.get("Authorization"),
                "json": json.loads(self.rfile.read(length)) if length else None,
            }
        )
        status, body, location = self.server.routes.get(
            (self.command, url.path), (404, {"errorMessages": ["Issue does not exist"]}, "")
        )
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        if location:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = do_PUT = _handle

    def log_message(self, *args) -> None:
        pass


class CliTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.jira = FakeJira()
        threading.Thread(target=self.jira.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.jira.server_close)
        self.addCleanup(self.jira.shutdown)

        self.env = {
            "JIRA_BASE_URL": self.jira.url,
            "JIRA_EMAIL": EMAIL,
            "JIRA_API_TOKEN": TOKEN,
            "JIRA_CONFIG": "/nonexistent/jira-skill.toml",
            "no_proxy": "*",
        }
        patcher = mock.patch.dict("os.environ", self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *argv: str, stdin: str = "") -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
            mock.patch("sys.stdin", io.StringIO(stdin)),
        ):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()


class ShowTicketTest(CliTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.jira.on("GET", "/rest/api/3/issue/PROJ-123", ISSUE)

    def test_ticket_is_rendered_as_markdown(self) -> None:
        code, out, _ = self.run_cli("PROJ-123")

        self.assertEqual(code, 0)
        self.assertEqual(
            out,
            f"""\
# PROJ-123 — Login fails after password reset
{self.jira.url}/browse/PROJ-123

- Type: Bug
- Parent: PROJ-100 (Open) — Auth epic
- Status: In Progress
- Assignee: Unassigned
- Reporter: Ada Lovelace
- Labels: auth, regression
- Created: 2026-03-01 09:15

## Description
### Steps

1. Reset the password
2. Open [the login](https://x.test)

```text
HTTP 500
```

## Subtasks
- PROJ-124 (Done) — Add test

## Links
- is blocked by PROJ-90 — Upgrade library

## Attachments
- trace.log (text/plain, 2 KB)

## Comments (2)

### Ada Lovelace · 2026-03-02 10:30 · #10041
Reproduced on staging.

### Grace Hopper · 2026-03-02 10:30 · #10042
Fix is in review.
""",
        )

    def test_request_is_authenticated_with_email_and_token(self) -> None:
        self.run_cli("show", "PROJ-123")

        expected = "Basic " + base64.b64encode(f"{EMAIL}:{TOKEN}".encode()).decode()
        self.assertEqual(self.jira.requests[0]["authorization"], expected)

    def test_key_is_taken_from_a_browse_url(self) -> None:
        code, out, _ = self.run_cli("https://example.atlassian.net/browse/proj-123?x=1")

        self.assertEqual(code, 0)
        self.assertIn("# PROJ-123 —", out)

    def test_description_fields_are_configurable(self) -> None:
        self.env["JIRA_DESCRIPTION_FIELDS"] = "customfield_10001,description"
        with mock.patch.dict("os.environ", self.env):
            _, out, _ = self.run_cli("PROJ-123", "--comments", "-1")

        self.assertIn("## Description\nBody kept in a custom field\n", out)
        self.assertNotIn("Reset the password", out)
        self.assertNotIn("## Comments", out)

    def test_older_comments_are_paged_in_when_not_embedded(self) -> None:
        issue = json.loads(json.dumps(ISSUE))
        issue["fields"]["comment"] = {"total": 5, "comments": []}
        self.jira.on("GET", "/rest/api/3/issue/PROJ-123", issue)
        self.jira.on(
            "GET",
            "/rest/api/3/issue/PROJ-123/comment",
            {"comments": [adf_comment("10045", "Ada Lovelace", "Newest one.")]},
        )

        _, out, _ = self.run_cli("PROJ-123", "--comments", "1")

        self.assertIn("## Comments (5 — showing newest 1, use --comments 0 for all)", out)
        self.assertIn("#10045\nNewest one.", out)
        self.assertEqual(self.jira.requests[-1]["query"]["startAt"], ["4"])

    def test_unknown_ticket_reports_jiras_message_and_fails(self) -> None:
        code, out, err = self.run_cli("PROJ-999")

        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertEqual(err, "error: Jira responded 404: Issue does not exist\n")

    def test_missing_settings_are_named(self) -> None:
        with mock.patch.dict("os.environ", {"JIRA_CONFIG": "/nonexistent.toml"}, clear=True):
            code, _, err = self.run_cli("PROJ-123")

        self.assertEqual(code, 1)
        self.assertIn("JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN", err)
        self.assertEqual(self.jira.requests, [])


class PostCommentTest(CliTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.jira.on("POST", "/rest/api/2/issue/PROJ-123/comment", {"id": "10050"}, status=201)

    def test_comment_is_posted_as_wiki_markup(self) -> None:
        code, out, _ = self.run_cli("comment", "PROJ-123", "--text", "Deployed to *staging*.")

        self.assertEqual(code, 0)
        self.assertEqual(
            out, f"Comment posted: {self.jira.url}/browse/PROJ-123?focusedCommentId=10050\n"
        )
        [request] = self.jira.sent("POST")
        self.assertEqual(request["json"], {"body": "Deployed to *staging*."})

    def test_body_can_come_from_stdin(self) -> None:
        self.run_cli("comment", "PROJ-123", "--file", "-", stdin="h2. Result\nAll green.\n")

        [request] = self.jira.sent("POST")
        self.assertEqual(request["json"], {"body": "h2. Result\nAll green.\n"})

    def test_dry_run_prints_the_body_and_sends_nothing(self) -> None:
        code, out, _ = self.run_cli("comment", "PROJ-123", "--text", "Not yet.", "--dry-run")

        self.assertEqual(code, 0)
        self.assertIn("dry run — would comment on", out)
        self.assertIn("Not yet.", out)
        self.assertEqual(self.jira.requests, [])

    def test_redirect_is_reported_instead_of_followed(self) -> None:
        moved = "http://127.0.0.1:1/rest/api/2/issue/PROJ-123/comment"
        self.jira.on("POST", "/rest/api/2/issue/PROJ-123/comment", {}, status=302, location=moved)

        code, out, err = self.run_cli("comment", "PROJ-123", "--text", "Hello.")

        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("redirects to http://127.0.0.1:1; nothing was sent there", err)
        self.assertEqual(len(self.jira.requests), 1)

    def test_empty_comment_is_refused(self) -> None:
        code, _, err = self.run_cli("comment", "PROJ-123", "--text", "  \n")

        self.assertEqual(code, 1)
        self.assertIn("refusing to post an empty comment", err)
        self.assertEqual(self.jira.requests, [])

    def test_edit_replaces_an_existing_comment(self) -> None:
        self.jira.on("PUT", "/rest/api/2/issue/PROJ-123/comment/10042", {"id": "10042"})

        _, out, _ = self.run_cli("comment", "PROJ-123", "--edit", "10042", "--text", "Fixed.")

        self.assertIn("Comment updated:", out)
        [request] = self.jira.sent("PUT")
        self.assertEqual(request["json"], {"body": "Fixed."})
        self.assertEqual(self.jira.sent("POST"), [])


QUOTED_REPLY = (
    "[~accountid:acc-10042]\n"
    "{quote}Fix is in review. Who can test it?{quote}\n"
    "I can test it."
)


class ReplyToCommentTest(CliTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.jira.on(
            "POST",
            "/rest/api/2/issue/PROJ-123/comment",
            {"id": "10051", "parentId": 10042},
            status=201,
        )
        self.jira.on("GET", "/rest/api/2/issue/PROJ-123/comment/10042", WIKI_COMMENT)

    def test_reply_is_posted_as_child_of_the_comment(self) -> None:
        code, out, _ = self.run_cli("reply", "PROJ-123", "10042", "--text", "I can test it.")

        self.assertEqual(code, 0)
        self.assertEqual(
            out, f"Reply posted: {self.jira.url}/browse/PROJ-123?focusedCommentId=10051\n"
        )
        [request] = self.jira.sent("POST")
        self.assertEqual(request["json"], {"body": "I can test it.", "parentId": "10042"})

    def test_comment_id_is_taken_from_a_focused_comment_url(self) -> None:
        url = "https://example.atlassian.net/browse/PROJ-123?focusedCommentId=10042"

        self.run_cli("reply", url, "--text", "I can test it.")

        [request] = self.jira.sent("POST")
        self.assertEqual(request["json"], {"body": "I can test it.", "parentId": "10042"})

    def test_reply_without_a_comment_id_is_refused(self) -> None:
        code, _, err = self.run_cli("reply", "PROJ-123", "--text", "To whom?")

        self.assertEqual(code, 1)
        self.assertIn("which comment?", err)
        self.assertEqual(self.jira.requests, [])

    def test_quote_posts_a_regular_comment_addressing_the_author(self) -> None:
        self.run_cli("reply", "PROJ-123", "10042", "--quote", "--text", "I can test it.")

        [request] = self.jira.sent("POST")
        self.assertEqual(request["json"], {"body": QUOTED_REPLY})

    def test_reply_that_jira_did_not_attach_is_reported_as_such(self) -> None:
        self.jira.on("POST", "/rest/api/2/issue/PROJ-123/comment", {"id": "10051"}, status=201)

        code, out, _ = self.run_cli("reply", "PROJ-123", "10042", "--text", "I can test it.")

        self.assertEqual(code, 0)
        self.assertIn("note: this Jira did not attach it to the comment", out)

    def test_quoting_an_unknown_comment_posts_nothing(self) -> None:
        code, _, err = self.run_cli("reply", "PROJ-123", "99999", "--quote", "--text", "Hello?")

        self.assertEqual(code, 1)
        self.assertIn("Jira responded 404", err)
        self.assertEqual(self.jira.sent("POST"), [])

    def test_answer_without_a_comment_is_not_reported_as_posted(self) -> None:
        self.jira.on("POST", "/rest/api/2/issue/PROJ-123/comment", {}, status=200)

        code, out, err = self.run_cli("reply", "PROJ-123", "10042", "--text", "I can test it.")

        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("Jira answered 200 but returned no comment", err)

    def test_quote_dry_run_shows_the_quoted_body_and_posts_nothing(self) -> None:
        _, out, _ = self.run_cli(
            "reply", "PROJ-123", "10042", "--quote", "--text", "I can test it.", "--dry-run"
        )

        self.assertIn("would reply to comment 10042 on", out)
        self.assertIn(QUOTED_REPLY, out)
        self.assertEqual(self.jira.sent("POST"), [])


class SearchTest(CliTestCase):
    def test_matches_are_listed_one_per_line(self) -> None:
        self.jira.on(
            "GET",
            "/rest/api/3/search/jql",
            {
                "issues": [
                    {
                        "key": "PROJ-123",
                        "fields": {
                            "summary": "Login fails",
                            "status": {"name": "In Progress"},
                            "issuetype": {"name": "Bug"},
                            "updated": "2026-03-02T10:30:00.000+0000",
                        },
                    }
                ]
            },
        )

        _, out, _ = self.run_cli("search", "project = PROJ", "--limit", "5")

        self.assertEqual(
            out,
            "# 1 issue(s) — project = PROJ\n\n"
            "- PROJ-123 · In Progress · Bug · Unassigned · 2026-03-02 10:30 — Login fails\n",
        )
        self.assertEqual(self.jira.requests[0]["query"]["maxResults"], ["5"])


if __name__ == "__main__":
    unittest.main()
