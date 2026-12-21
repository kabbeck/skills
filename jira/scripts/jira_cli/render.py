"""Jira API payloads -> Markdown text."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from . import adf

_BLANK_RUN = re.compile(r"\n{3,}")
_NAME_KEYS = ("displayName", "name", "value", "text")
_META_FIELDS = (
    ("Type", "issuetype"),
    ("Status", "status"),
    ("Resolution", "resolution"),
    ("Priority", "priority"),
    ("Assignee", "assignee"),
    ("Reporter", "reporter"),
    ("Project", "project"),
    ("Labels", "labels"),
    ("Components", "components"),
    ("Fix versions", "fixVersions"),
    ("Due", "duedate"),
    ("Created", "created"),
    ("Updated", "updated"),
)
_DATE_FIELDS = frozenset({"duedate", "created", "updated"})


def field_text(value) -> str:
    match value:
        case None:
            return ""
        case str():
            return value
        case bool():
            return "yes" if value else "no"
        case {"type": "doc"}:
            return adf.to_markdown(value)
        case dict():
            return next((str(value[k]) for k in _NAME_KEYS if value.get(k)), "")
        case list():
            return ", ".join(filter(None, map(field_text, value)))
        case _:
            return str(value)


def short_date(value) -> str:
    """`2026-01-31T09:15:00.000+0100` -> `2026-01-31 09:15`."""
    if not isinstance(value, str) or len(value) < 10:
        return value or ""
    return f"{value[:10]} {value[11:16]}".strip() if "T" in value else value[:10]


def issue_line(issue: dict) -> str:
    fields = issue.get("fields") or {}
    line = issue.get("key", "?")
    if status := field_text(fields.get("status")):
        line += f" ({status})"
    if summary := field_text(fields.get("summary")):
        line += f" — {summary}"
    return line


def _document(lines: Iterable[str]) -> str:
    return _BLANK_RUN.sub("\n\n", "\n".join(lines)).strip()


def _section(title: str, lines: Sequence[str]) -> list[str]:
    return ["", f"## {title}", *lines] if lines else []


def _meta(fields: dict, extra_fields: Iterable[str]) -> list[str]:
    rows: list[tuple[str, str]] = []
    for label, name in _META_FIELDS:
        value = fields.get(name)
        text = short_date(value) if name in _DATE_FIELDS else field_text(value)
        rows.append((label, text or ("Unassigned" if name == "assignee" else "")))
        if name == "issuetype" and fields.get("parent"):
            rows.append(("Parent", issue_line(fields["parent"])))
    rows += [(name, field_text(fields.get(name))) for name in extra_fields]
    return [f"- {label}: {text}" for label, text in rows if text]


def _description(fields: dict, candidates: Iterable[str]) -> str:
    return next(filter(None, (field_text(fields.get(name)) for name in candidates)), "")


def _links(fields: dict) -> list[str]:
    lines = []
    for link in fields.get("issuelinks") or []:
        kind = link.get("type") or {}
        for direction in ("outward", "inward"):
            if target := link.get(f"{direction}Issue"):
                lines.append(f"- {kind.get(direction, 'relates to')} {issue_line(target)}")
                break
    return lines


def _attachment(attachment: dict) -> str:
    size = attachment.get("size")
    size_text = f", {round(size / 1024)} KB" if isinstance(size, int) else ""
    return f"- {attachment.get('filename', '?')} ({attachment.get('mimeType', '?')}{size_text})"


def _comments(comments: Sequence[dict], total: int) -> list[str]:
    if not total:
        return []
    note = ""
    if len(comments) < total:
        note = f" — showing newest {len(comments)}, use --comments 0 for all"
    lines = ["", f"## Comments ({total}{note})"]
    for comment in comments:
        heading = " · ".join(
            filter(
                None,
                (
                    field_text(comment.get("author")) or "unknown",
                    short_date(comment.get("created")),
                    f"#{comment['id']}" if comment.get("id") else "",                ),
            )
        )
        lines += ["", f"### {heading}", field_text(comment.get("body"))]
    return lines


def issue(
    data: dict,
    *,
    url: str,
    description_fields: Iterable[str],
    extra_fields: Iterable[str] = (),
    comments: Sequence[dict] = (),
    comment_total: int = 0,
) -> str:
    fields = data.get("fields") or {}
    description = _description(fields, description_fields)
    return _document(
        [
            f"# {data.get('key', '?')} — {field_text(fields.get('summary'))}",
            url,
            "",
            *_meta(fields, extra_fields),
            *_section("Description", [description] if description else []),
            *_section("Subtasks", [f"- {issue_line(s)}" for s in fields.get("subtasks") or []]),
            *_section("Links", _links(fields)),
            *_section("Attachments", [_attachment(a) for a in fields.get("attachment") or []]),
            *_comments(comments, comment_total),
        ]
    )


def search_results(data: dict, jql: str) -> str:
    issues = data.get("issues") or []
    total = data.get("total")
    count = f"{len(issues)} issue(s)" + (f" of {total}" if isinstance(total, int) else "")
    lines = [f"# {count} — {jql}", ""]
    for item in issues:
        fields = item.get("fields") or {}
        columns = (
            item.get("key", "?"),
            field_text(fields.get("status")),
            field_text(fields.get("issuetype")),
            field_text(fields.get("assignee")) or "Unassigned",
            short_date(fields.get("updated")),
        )
        lines.append(f"- {' · '.join(filter(None, columns))} — {field_text(fields.get('summary'))}")
    if not issues:
        lines.append("(no matches)")
    return "\n".join(lines)


def user(me: dict, base_url: str) -> str:
    return "\n".join(
        (
            f"{me.get('displayName', '?')} <{me.get('emailAddress', '?')}>",
            f"accountId: {me.get('accountId', '?')}",
            f"instance:  {base_url}",
        )
    )
