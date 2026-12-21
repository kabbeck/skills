# jira skill

![A little retro robot juggles three paperwork tasks at once while its coffee spills](assets/three-armed-office-clerk.svg)

Portable Jira Cloud skill: `SKILL.md` (agent instructions) + `scripts/jira.py`
(stdlib-only Python 3.11+, zero dependencies).

```
jira/
├── SKILL.md              # frontmatter: name + description → triggers the skill
├── README.md
├── assets/               # README illustration
├── scripts/
│   ├── jira.py           # entry point, usable standalone
│   └── jira_cli/
│       ├── cli.py        # argument parsing, one function per subcommand
│       ├── config.py     # Settings: flags > environment > config file
│       ├── client.py     # JiraClient: REST calls over urllib
│       ├── adf.py        # Atlassian Document Format → Markdown
│       ├── render.py     # issue / search / user payloads → Markdown
│       └── errors.py     # JiraError, ApiError
└── tests/test_cli.py     # the CLI end to end against a fake Jira on localhost
```

## Settings

Nothing organisation-specific lives in the skill. Instance, account and
description fields come from the environment or from
`~/.config/jira-skill/config.toml` (override the path with `JIRA_CONFIG`):

```toml
base_url = "https://your-org.atlassian.net"
email = "you@example.com"
# optional: custom fields that hold the ticket body, in search order
description_fields = ["customfield_10001", "description"]
```

The same values as environment variables are `JIRA_BASE_URL`, `JIRA_EMAIL` and
`JIRA_DESCRIPTION_FIELDS` (comma-separated); they win over the file. The token
is read from `JIRA_API_TOKEN` only, so it never lands in a file, shell history
or a process list:

```fish
# ~/.config/fish/config.fish
set -gx JIRA_API_TOKEN (op read "op://private/atlassian/token")  # or plain value
```

Verify with `python3 scripts/jira.py whoami`.

## Tests

```bash
python3 -m unittest discover -s tests
```

The tests start a fake Jira on `127.0.0.1`, run the real CLI against it and
check the output and the requests it received: showing a ticket, posting and
editing a comment, replying to a comment, searching. They need no credentials
and never contact a real Jira.

## Install

**Claude Code** — already installed here as `~/.claude/skills/jira/`.
Per-project instead: copy to `<repo>/.claude/skills/jira/` and commit it
(without credentials). Check with `/skills`; invoke with `/jira` or just
mention a ticket key.

**Any other CLI (Codex, opencode, Cursor, Aider, …)** — the CLI itself is the
portable part. Copy the folder somewhere stable and point the agent at it:

```bash
cp -R ~/.claude/skills/jira ~/tools/jira-skill
```

Then either symlink into that tool's own skill/prompt directory, or add a
pointer to its instruction file (`AGENTS.md`, `.cursorrules`, opencode
instructions):

```markdown
## Jira
For any Jira ticket key (PROJ-123) or atlassian.net URL, use
`python3 ~/tools/jira-skill/scripts/jira.py <key>`.
Full usage: read ~/tools/jira-skill/SKILL.md before the first call.
```

Agents that support skill discovery read `SKILL.md` frontmatter directly; the
rest just need the one-paragraph pointer above.

## Standalone use

Works fine as a plain CLI without any agent:

```bash
python3 scripts/jira.py PROJ-123 --comments 0
python3 scripts/jira.py search 'assignee = currentUser() AND statusCategory != Done'
python3 scripts/jira.py comment PROJ-123 --file notes.txt --dry-run
python3 scripts/jira.py reply PROJ-123 10042 --text 'Agreed.' --dry-run
```
