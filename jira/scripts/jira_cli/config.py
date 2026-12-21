"""Connection settings: command-line flags, then environment, then config file.

The API token is read from the environment only, so it can never show up in a
process list or be committed with a config file.
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .errors import JiraError

DEFAULT_DESCRIPTION_FIELDS = ("description",)


@dataclass(frozen=True, slots=True)
class Settings:
    base_url: str
    email: str
    token: str = field(repr=False)
    description_fields: tuple[str, ...] = DEFAULT_DESCRIPTION_FIELDS

    def browse_url(self, key: str, comment_id: str | None = None) -> str:
        url = f"{self.base_url}/browse/{key}"
        return f"{url}?focusedCommentId={comment_id}" if comment_id else url


def config_path(env: Mapping[str, str]) -> Path:
    if explicit := env.get("JIRA_CONFIG"):
        return Path(explicit).expanduser()
    root = env.get("XDG_CONFIG_HOME") or "~/.config"
    return Path(root).expanduser() / "jira-skill" / "config.toml"


def read_config_file(path: Path) -> dict:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise JiraError(f"cannot read config file {path}: {exc}") from None


def _field_names(value) -> tuple[str, ...]:
    if isinstance(value, str):
        value = value.split(",")
    return tuple(name.strip() for name in value or () if name.strip())


def load_settings(
    *,
    base_url: str | None = None,
    email: str | None = None,
    env: Mapping[str, str] | None = None,
) -> Settings:
    env = os.environ if env is None else env
    path = config_path(env)
    file = read_config_file(path)

    values = {
        "JIRA_BASE_URL": base_url or env.get("JIRA_BASE_URL") or file.get("base_url"),
        "JIRA_EMAIL": email or env.get("JIRA_EMAIL") or file.get("email"),
        "JIRA_API_TOKEN": env.get("JIRA_API_TOKEN"),
    }
    if missing := [name for name, value in values.items() if not value]:
        raise JiraError(
            f"missing setting(s): {', '.join(missing)}\n"
            f"hint: export them, or put base_url / email into {path} "
            "(the token is read from the environment only)"
        )

    description_fields = _field_names(
        env.get("JIRA_DESCRIPTION_FIELDS") or file.get("description_fields")
    )
    return Settings(
        base_url=str(values["JIRA_BASE_URL"]).rstrip("/"),
        email=str(values["JIRA_EMAIL"]),
        token=str(values["JIRA_API_TOKEN"]),
        description_fields=description_fields or DEFAULT_DESCRIPTION_FIELDS,
    )
