"""Thin Jira Cloud REST client on top of urllib."""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request

from .config import Settings
from .errors import ApiError, JiraError

SEARCH_FIELDS = "summary,status,issuetype,priority,assignee,updated"
PAGE_SIZE = 100


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would replay a redirected POST as a GET and forward the credentials."""

    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class JiraClient:
    """Reads use REST v3 (bodies arrive as ADF). Comment writes use REST v2,
    whose `body` is wiki markup; v3 would require ADF and show markup literally.
    """

    def __init__(self, settings: Settings, *, timeout: float = 30):
        self.settings = settings
        self.timeout = timeout
        self.last_status: int | None = None
        credentials = f"{settings.email}:{settings.token}".encode()
        self._headers = {
            "Authorization": "Basic " + base64.b64encode(credentials).decode(),
            "Accept": "application/json",
        }

    def _request(self, method: str, path: str, *, params=None, payload=None) -> dict:
        url = self.settings.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = dict(self._headers)
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with _OPENER.open(request, timeout=self.timeout) as response:
                self.last_status = response.status
                body = response.read()
        except urllib.error.HTTPError as exc:
            with exc:
                location = exc.headers.get("Location")
                detail = _error_detail(exc.read())
            if 300 <= exc.code < 400 and location:
                target = urllib.parse.urlsplit(urllib.parse.urljoin(url, location))
                raise JiraError(
                    f"{self.settings.base_url} redirects to {target.scheme}://{target.netloc}; "
                    "nothing was sent there. If the instance moved, set base_url to that address"
                ) from None
            raise ApiError(exc.code, detail) from None
        except urllib.error.URLError as exc:
            raise JiraError(f"could not reach {self.settings.base_url}: {exc.reason}") from None
        except TimeoutError:
            raise JiraError(
                f"request to {self.settings.base_url} timed out after {self.timeout}s"
            ) from None
        return json.loads(body) if body else {}

    def issue(self, key: str) -> dict:
        return self._request("GET", f"/rest/api/3/issue/{key}")

    def comment(self, key: str, comment_id: str) -> dict:
        return self._request("GET", f"/rest/api/2/issue/{key}/comment/{comment_id}")

    def latest_comments(self, key: str, embedded: dict | None, limit: int | None):
        """Return (newest `limit` comments in chronological order, total).

        `embedded` is the `comment` block of an issue response; it is reused
        when it already holds every comment. `limit=None` means all.
        """
        embedded = embedded or {}
        have = embedded.get("comments") or []
        total = int(embedded.get("total") or len(have))
        want = total if limit is None else min(limit, total)
        if want <= 0:
            return [], total
        if total <= len(have):
            return have[-want:], total

        collected: list[dict] = []
        start = total - want
        while len(collected) < want:
            page = self._request(
                "GET",
                f"/rest/api/3/issue/{key}/comment",
                params={"startAt": start, "maxResults": PAGE_SIZE},
            )
            items = page.get("comments") or []
            if not items:
                break
            collected += items
            start += len(items)
        return collected[:want], total

    def search(self, jql: str, limit: int) -> dict:
        params = {"jql": jql, "maxResults": limit, "fields": SEARCH_FIELDS}
        try:
            return self._request("GET", "/rest/api/3/search/jql", params=params)
        except ApiError as exc:
            if exc.status not in (404, 405, 410):
                raise
            return self._request("GET", "/rest/api/3/search", params=params)

    def myself(self) -> dict:
        return self._request("GET", "/rest/api/3/myself")

    def add_comment(self, key: str, body: str, *, parent_id: str | None = None) -> dict:
        """`parent_id` makes the comment a threaded reply; Jira echoes it as `parentId`."""
        payload = {"body": body}
        if parent_id:
            payload["parentId"] = parent_id
        result = self._request("POST", f"/rest/api/2/issue/{key}/comment", payload=payload)
        if not result.get("id"):
            raise JiraError(
                f"Jira answered {self.last_status} but returned no comment, so nothing "
                "confirms that it was posted; check the ticket before retrying"
            )
        return result

    def update_comment(self, key: str, comment_id: str, body: str) -> dict:
        return self._request(
            "PUT", f"/rest/api/2/issue/{key}/comment/{comment_id}", payload={"body": body}
        )


def _error_detail(raw: bytes) -> str:
    text = raw.decode(errors="replace")
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict):
        messages = [str(m) for m in parsed.get("errorMessages") or []]
        messages += [f"{name}: {why}" for name, why in (parsed.get("errors") or {}).items()]
        text = "; ".join(messages) or text
    return text.strip()[:2000]
