"""Atlassian Document Format -> Markdown."""

from __future__ import annotations

import re
from datetime import datetime, timezone

MARKS = {"strong": "**", "em": "*", "code": "`", "strike": "~~"}
PANEL_LABELS = {
    "info": "INFO",
    "note": "NOTE",
    "warning": "WARNING",
    "error": "ERROR",
    "success": "SUCCESS",
}
INLINE_TYPES = frozenset(
    {
        "text",
        "hardBreak",
        "mention",
        "emoji",
        "date",
        "status",
        "inlineCard",
        "blockCard",
        "embedCard",
        "media",
        "mediaInline",
    }
)
HEADING_OFFSET = 2  # ticket bodies are nested under the renderer's own H2 sections
_LIST_ITEM = re.compile(r"\s*(?:[-*]|\d+\.)\s")
_BLANK_RUN = re.compile(r"\n{3,}")


def to_markdown(doc) -> str:
    return _BLANK_RUN.sub("\n\n", "\n".join(_blocks([doc]))).strip()


def _inline(node) -> str:
    if not isinstance(node, dict):
        return ""
    attrs = node.get("attrs") or {}
    match node.get("type"):
        case "text":
            return _marked_text(node)
        case "hardBreak":
            return "\n"
        case "mention":
            return "@" + str(attrs.get("text") or attrs.get("displayName") or "").lstrip("@")
        case "emoji":
            return attrs.get("text") or attrs.get("shortName") or ""
        case "date":
            return _date(attrs.get("timestamp"))
        case "status":
            return f"[{attrs.get('text', '')}]"
        case "inlineCard" | "blockCard" | "embedCard":
            return attrs.get("url") or ""
        case "media" | "mediaInline":
            return f"[attachment: {attrs.get('alt') or attrs.get('id') or 'file'}]"
        case _:
            return _inline_all(node.get("content"))


def _inline_all(nodes, sep: str = "") -> str:
    return sep.join(_inline(node) for node in nodes or [])


def _marked_text(node: dict) -> str:
    text = node.get("text", "")
    for mark in node.get("marks") or []:
        kind = mark.get("type")
        if kind == "link":
            href = (mark.get("attrs") or {}).get("href")
            text = f"[{text}]({href})" if href else text
        elif wrap := MARKS.get(kind):
            text = f"{wrap}{text}{wrap}"
    return text


def _date(timestamp) -> str:
    try:
        moment = datetime.fromtimestamp(int(timestamp) / 1000, timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return str(timestamp or "")
    return moment.strftime("%Y-%m-%d")


def _blocks(nodes, indent: str = "") -> list[str]:
    """Render a node list, gathering runs of inline nodes into their own lines."""
    lines: list[str] = []
    run: list[str] = []

    def flush() -> None:
        text = "".join(run).strip()
        run.clear()
        if text:
            lines.extend(indent + line for line in text.split("\n"))

    for node in nodes or []:
        if isinstance(node, dict) and node.get("type") in INLINE_TYPES:
            run.append(_inline(node))
        else:
            flush()
            lines.extend(_block(node, indent))
    flush()
    return lines


def _block(node, indent: str) -> list[str]:
    if not isinstance(node, dict):
        return []
    attrs = node.get("attrs") or {}
    content = node.get("content") or []
    match node.get("type"):
        case "paragraph":
            text = _inline_all(content).strip()
            return [*(indent + line for line in text.split("\n")), ""] if text else [""]
        case "heading":
            level = min(int(attrs.get("level") or 3) + HEADING_OFFSET, 6)
            text = _inline_all(content).strip()
            return [f"{indent}{'#' * level} {text}", ""] if text else [""]
        case "bulletList":
            return _list(content, indent, lambda _index, _item: "- ")
        case "orderedList":
            start = int(attrs.get("order") or 1)
            return _list(content, indent, lambda index, _item: f"{start + index}. ")
        case "taskList":
            return _list(content, indent, lambda _index, item: _task_marker(item))
        case "codeBlock":
            body = "".join(c.get("text", "") for c in content if isinstance(c, dict))
            fence = f"{indent}```"
            return [
                fence + (attrs.get("language") or ""),
                *(indent + line for line in body.split("\n")),
                fence,
                "",
            ]
        case "blockquote" | "expand" | "nestedExpand":
            return _quote(content, indent, attrs.get("title"))
        case "panel":
            return _quote(content, indent, PANEL_LABELS.get(attrs.get("panelType"), "NOTE"))
        case "rule":
            return [f"{indent}---", ""]
        case "table":
            return _table(content, indent)
        case "mediaSingle" | "mediaGroup":
            refs = _inline_all(content, " ").strip()
            return [indent + refs, ""] if refs else [""]
        case _:
            return _blocks(content, indent)


def _task_marker(item: dict) -> str:
    done = str((item.get("attrs") or {}).get("state") or "").upper() == "DONE"
    return "- [x] " if done else "- [ ] "


def _list(items, indent: str, marker_for) -> list[str]:
    lines: list[str] = []
    for index, item in enumerate(items):
        lines += _list_item(item, indent, marker_for(index, item))
    return [*lines, ""]


def _list_item(item: dict, indent: str, marker: str) -> list[str]:
    pad = indent + " " * len(marker)
    inner = _rstrip_blank(_keep_nested_lists_attached(_blocks(item.get("content"), pad)))
    if not inner:
        return [indent + marker.rstrip()]
    first = inner[0]
    inner[0] = indent + marker + (first.removeprefix(pad) if first.startswith(pad) else first.strip())
    return inner


def _keep_nested_lists_attached(lines: list[str]) -> list[str]:
    kept = []
    for index, line in enumerate(lines):
        if not line.strip():
            following = next((later for later in lines[index + 1 :] if later.strip()), "")
            if _LIST_ITEM.match(following):
                continue
        kept.append(line)
    return kept


def _rstrip_blank(lines: list[str]) -> list[str]:
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def _quote(content, indent: str, title: str | None) -> list[str]:
    head = [f"{indent}> **{title}**", f"{indent}>"] if title else []
    body = [f"{indent}> {line}".rstrip() for line in _rstrip_blank(_blocks(content))]
    return [*head, *body, ""]


def _table(rows, indent: str) -> list[str]:
    def row_line(values) -> str:
        return f"{indent}| " + " | ".join(values) + " |"

    lines: list[str] = []
    for index, row in enumerate(rows):
        cells = row.get("content") or []
        values = [_cell(cell) for cell in cells]
        if index == 0:
            separator = row_line("---" for _ in values)
            if any(cell.get("type") == "tableHeader" for cell in cells):
                lines += [row_line(values), separator]
                continue
            lines += [row_line("" for _ in values), separator]
        lines.append(row_line(values))
    return [*lines, ""]


def _cell(cell: dict) -> str:
    text = " ".join(line.strip() for line in _blocks(cell.get("content")) if line.strip())
    return text.replace("|", "\\|")
