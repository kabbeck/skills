"""Command-line interface: argument parsing and one function per subcommand."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from . import render
from .client import JiraClient
from .config import load_settings
from .errors import JiraError

DEFAULT_COMMENTS = 20
QUOTE_LIMIT = 280
_KEY = r"[A-Z][A-Z0-9]{1,9}-\d+"
_KEY_IN_URL = re.compile(
    rf"(?:/browse/|/issues/|selectedIssue=|issueKey=)({_KEY})", re.IGNORECASE
)
_COMMENT_IN_URL = re.compile(r"focusedCommentId=(\d+)")


def parse_key(text: str) -> str:
    """Accept a bare key in any case, or any Jira URL containing one."""
    if match := _KEY_IN_URL.search(text):
        return match[1].upper()
    for flags in (0, re.IGNORECASE):  # exact case first, so "abc-1 PROJ-2" finds PROJ-2
        if match := re.search(rf"\b{_KEY}\b", text, flags):
            return match[0].upper()
    raise JiraError(f"could not find an issue key in {text!r}")


def _dump(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


def _body(args: argparse.Namespace) -> str:
    if args.file == "-":
        body = sys.stdin.read()
    elif args.file:
        try:
            body = Path(args.file).read_text(encoding="utf-8")
        except OSError as exc:
            raise JiraError(f"cannot read {args.file}: {exc}") from None
    else:
        body = args.text
    if not body.strip():
        raise JiraError("refusing to post an empty comment")
    return body


def _dry_run(action: str, url: str, body: str) -> str:
    return f"# dry run — would {action} {url}\n\n{body.rstrip()}"


def show(client: JiraClient, args: argparse.Namespace) -> str:
    data = client.issue(parse_key(args.ticket))
    if args.json:
        return _dump(data)

    key = data.get("key") or parse_key(args.ticket)
    comments, total = [], 0
    if args.comments >= 0:
        comments, total = client.latest_comments(
            key, (data.get("fields") or {}).get("comment"), args.comments or None
        )
    return render.issue(
        data,
        url=client.settings.browse_url(key),
        description_fields=client.settings.description_fields,
        extra_fields=args.field,
        comments=comments,
        comment_total=total,
    )


def search(client: JiraClient, args: argparse.Namespace) -> str:
    data = client.search(args.jql, args.limit)
    return _dump(data) if args.json else render.search_results(data, args.jql)


def comment(client: JiraClient, args: argparse.Namespace) -> str:
    key = parse_key(args.ticket)
    body = _body(args)
    browse_url = client.settings.browse_url

    if args.dry_run:
        action = f"replace comment {args.edit} on" if args.edit else "comment on"
        return _dry_run(action, browse_url(key), body)
    if args.edit:
        result = client.update_comment(key, args.edit, body)
        return f"Comment updated: {browse_url(key, result.get('id', args.edit))}"
    result = client.add_comment(key, body)
    return f"Comment posted: {browse_url(key, result['id'])}"


def reply(client: JiraClient, args: argparse.Namespace) -> str:
    key = parse_key(args.ticket)
    url_match = _COMMENT_IN_URL.search(args.ticket)
    comment_id = args.comment_id or (url_match and url_match[1])
    if not comment_id:
        raise JiraError("which comment? pass its id, or a URL with focusedCommentId=")
    body = _body(args)
    browse_url = client.settings.browse_url

    if args.quote:
        body = _quoted_reply(client.comment(key, comment_id), body)
    if args.dry_run:
        return _dry_run(f"reply to comment {comment_id} on", browse_url(key), body)

    result = client.add_comment(key, body, parent_id=None if args.quote else comment_id)
    posted = f"Reply posted: {browse_url(key, result['id'])}"
    if not args.quote and not result.get("parentId"):
        posted += (
            "\nnote: this Jira did not attach it to the comment, so it is a regular "
            "comment; --quote makes such a reply mention and quote the original"
        )
    return posted


def _quoted_reply(parent: dict, body: str) -> str:
    author = parent.get("author") or {}
    excerpt = " ".join(str(parent.get("body") or "").split())
    if len(excerpt) > QUOTE_LIMIT:
        excerpt = excerpt[:QUOTE_LIMIT].rstrip() + "…"
    if account_id := author.get("accountId"):
        addressee = f"[~accountid:{account_id}]"
    else:
        addressee = author.get("displayName") or ""
    parts = [addressee, f"{{quote}}{excerpt}{{quote}}" if excerpt else "", body]
    return "\n".join(filter(None, parts))


def whoami(client: JiraClient, args: argparse.Namespace) -> str:
    return render.user(client.myself(), client.settings.base_url)


COMMANDS = (show, search, comment, reply, whoami)


def _add_body_arguments(parser: argparse.ArgumentParser) -> None:
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--text", metavar="TEXT", help="comment body (Jira wiki markup)")
    source.add_argument("--file", metavar="PATH", help="read the body from a file ('-' for stdin)")
    parser.add_argument("--dry-run", action="store_true", help="print the body, post nothing")


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--base-url", help="override JIRA_BASE_URL")
    common.add_argument("--email", help="override JIRA_EMAIL")

    parser = argparse.ArgumentParser(
        prog="jira.py",
        description="Read, search and comment on Jira Cloud issues.",
        epilog="A bare key or URL implies 'show': jira.py PROJ-123",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    def command(handler, **kwargs) -> argparse.ArgumentParser:
        sub = commands.add_parser(handler.__name__, parents=[common], **kwargs)
        sub.set_defaults(handler=handler)
        return sub

    sub = command(show, help="print one issue as Markdown")
    sub.add_argument("ticket", help="issue key (PROJ-123) or Jira URL")
    sub.add_argument(
        "--comments",
        type=int,
        default=DEFAULT_COMMENTS,
        metavar="N",
        help=f"newest N comments (0 = all, -1 = none; default {DEFAULT_COMMENTS})",
    )
    sub.add_argument(
        "--field", action="append", default=[], metavar="NAME", help="also print this field id"
    )
    sub.add_argument("--json", action="store_true", help="raw API response")

    sub = command(search, help="run a JQL query")
    sub.add_argument("jql", help="e.g. 'assignee = currentUser() AND statusCategory != Done'")
    sub.add_argument("--limit", type=int, default=25, metavar="N", help="max results (default 25)")
    sub.add_argument("--json", action="store_true", help="raw API response")

    sub = command(comment, help="post a comment, or replace one with --edit")
    sub.add_argument("ticket", help="issue key or Jira URL")
    sub.add_argument("--edit", metavar="ID", help="replace this comment instead of posting")
    _add_body_arguments(sub)

    sub = command(reply, help="answer a comment in its thread")
    sub.add_argument("ticket", help="issue key, or Jira URL (may carry focusedCommentId=)")
    sub.add_argument("comment_id", nargs="?", help="id of the comment to answer")
    sub.add_argument(
        "--quote",
        action="store_true",
        help="post a regular comment that mentions and quotes the original instead",
    )
    _add_body_arguments(sub)

    command(whoami, help="verify credentials")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    commands = {handler.__name__ for handler in COMMANDS}
    if argv and argv[0] not in commands and not argv[0].startswith("-"):
        argv.insert(0, "show")
    args = parser.parse_args(argv)
    try:
        client = JiraClient(load_settings(base_url=args.base_url, email=args.email))
        print(args.handler(client, args))
    except JiraError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        pass
    return 0
