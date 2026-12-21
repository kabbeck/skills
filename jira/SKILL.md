---
name: jira
description: Read, search, comment on and reply in Jira Cloud tickets from the shell. Use whenever an issue key like PROJ-123 or an atlassian.net/browse URL appears, or the user asks about a ticket's description, status, assignee, acceptance criteria, comments, or wants to find tickets by JQL ("my open tickets", "what's in review"). Renders ticket bodies as Markdown, including custom description fields.
---

# Jira tickets

A stdlib-only Python CLI (`scripts/jira.py`, Python 3.11+, no dependencies)
that talks to the Jira Cloud REST API. Prefer it over guessing at ticket
content or asking the user to paste it.

## Setup

| Setting | Environment | Config file key | Purpose |
| --- | --- | --- | --- |
| Instance | `JIRA_BASE_URL` | `base_url` | e.g. `https://your-org.atlassian.net` |
| Account | `JIRA_EMAIL` | `email` | Atlassian account email |
| Token | `JIRA_API_TOKEN` | — | API token from id.atlassian.com |
| Description fields | `JIRA_DESCRIPTION_FIELDS` | `description_fields` | optional; search order, default `description` |

Environment wins over the config file, `--base-url` / `--email` win over both.
The config file is `~/.config/jira-skill/config.toml` (or the path in
`JIRA_CONFIG`). The token is read from the environment only, never from a file
or a CLI argument, so it cannot leak into a process list or a commit.

```bash
python3 ~/.claude/skills/jira/scripts/jira.py PROJ-123
```

If a call fails on settings or credentials, run `jira.py whoami` to see
whether auth or the instance URL is the problem — don't retry blindly.

## Commands

| Command | Use |
| --- | --- |
| `jira.py PROJ-123` | ticket as Markdown (implies `show`) |
| `jira.py show PROJ-123 --comments 0` | include *all* comments (default: newest 20) |
| `jira.py show PROJ-123 --comments -1` | skip comments entirely |
| `jira.py show PROJ-123 --field customfield_10014` | also print a specific field id |
| `jira.py show PROJ-123 --json` | raw API response |
| `jira.py search '<JQL>' --limit 25` | one line per match |
| `jira.py comment PROJ-123 --text '...'` | post a comment (wiki markup) |
| `jira.py comment PROJ-123 --file notes.txt` | comment body from a file (`-` = stdin) |
| `jira.py comment PROJ-123 --edit 10042 --file notes.txt` | replace an existing comment |
| `jira.py reply PROJ-123 10042 --text '...'` | answer comment 10042 in its thread |
| `jira.py reply PROJ-123 10042 --quote --text '...'` | answer as a regular comment that mentions and quotes it |
| `jira.py whoami` | verify credentials and instance |

Accepts a bare key (`PROJ-123`, `proj-123`) or any Jira URL containing one
(`.../browse/PROJ-123`, `?selectedIssue=PROJ-123`). `reply` also takes the
comment id from a `?focusedCommentId=10042` URL.

## Reading tickets

- Default `show` output is already compact Markdown: metadata bullets,
  `## Description`, `## Subtasks`, `## Links`, `## Attachments`, `## Comments`.
  Use it as-is; reach for `--json` only when you need a field the renderer
  doesn't print.
- Some Jira projects keep the ticket body in a custom field instead of the
  system `description`. If a ticket looks empty, inspect `--json` for
  `customfield_*` values and list that field first in `description_fields`
  (e.g. `description_fields = ["customfield_10001", "description"]`).
- Comments carry the real decision history. When the task is "why is this
  blocked" or "what was agreed", pass `--comments 0`.
- Each comment heading ends in its id (`### Author · date · #10042`); that is
  the id `reply` and `comment --edit` take.
- Follow the graph before assuming scope: `## Subtasks` and `## Links`
  (blocks / is blocked by / relates to) list keys you can fetch in turn.

## Searching

Useful JQL, quote it in single quotes for the shell:

```
assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC
project = PROJ AND status = "In Review" ORDER BY priority DESC
project = PROJ AND updated >= -7d ORDER BY updated DESC
text ~ "login fallback" ORDER BY updated DESC
key in (PROJ-123, PROJ-456)
```

`search` prints `KEY · Status · Type · Assignee · Updated — Summary`. Fetch the
interesting ones with `show`.

## Posting comments and replies

Commenting is a write action visible to colleagues.

- Confirm the exact text with the user before posting, unless they clearly
  already asked for that specific comment to be sent.
- Use `--dry-run` to show the rendered body first.
- The body is **Jira wiki markup, not Markdown** (the tool posts via REST v2
  so markup renders): `h2. Heading`, `*bold*`, `_italic_`, `{{inline code}}`,
  `{code:python}…{code}`, `* bullet`, `# numbered`, `[label|https://url]`,
  `{quote}…{quote}`.
- For anything multi-line, write a file and use `--file` rather than fighting
  shell quoting.
- `reply` posts the comment with the original comment's id as `parentId`.
  Jira Cloud stores it as a threaded reply and echoes `parentId` in its answer
  (observed December 2026); Atlassian's REST reference does not document the
  field. When the answer carries no `parentId`, the tool says the reply ended
  up as a regular comment. `show` lists replies like any other comment; the
  issue response it reads does not say which comment a reply belongs to.
- `reply --quote` uses only documented API: a regular comment that mentions
  the original author (which notifies them) and quotes the first 280
  characters, followed by the answer.
- `--edit <id>` replaces an existing comment (PUT) instead of appending a new
  one. Editing overwrites silently — there is no revision history in the UI, so
  confirm with `--dry-run` first, and prefer a follow-up comment when the
  original wording is worth preserving for the reader.

## Failure modes

- `404` with Jira's "issue does not exist" message (in the account's
  language) — wrong key, or no permission.
- `401`/`403` — bad or expired token; the user must regenerate it at
  id.atlassian.com and re-export `JIRA_API_TOKEN`.
- `missing setting(s): …` — see Setup; the message names the config file path.
- `… redirects to https://other.atlassian.net; nothing was sent there` — the
  instance was renamed or moved. Redirects are never followed, because a
  redirected POST would arrive as a GET and post nothing; update `base_url`.
- Empty description — see the custom-field note above.
