"""Calls to the FxTwitter API: https://docs.fxembed.com/api/twitter/"""

import asyncio
import re
import time
from typing import Any, TypeVar

import httpx2

Json = dict[str, Any]
K = TypeVar("K")
V = TypeVar("V")

DEFAULT_API_URL = "https://api.fxtwitter.com"
USER_AGENT = "fxtwitter-mcp/0.1"
TIMEOUT_SECONDS = 30
CACHE_SECONDS = 10 * 60
CACHE_PAGES = 32
KNOWN_USERS = 10_000

NO_SUCH_USER = (
    "FxTwitter could not find this user, or has nothing of theirs to show. It sometimes says so "
    "about accounts that exist. If the handle is right, read one of their posts first, which tells "
    "this server their ID, or use id:<numeric user ID>, or try again later."
)

_POST_ID = re.compile(r"\d{2,20}")
_POST_URL = re.compile(r"/(?:status|statuses|article)/(\d{2,20})(?!\d)")
_HANDLE = re.compile(r"@?(\w{1,20})", re.ASCII)
_USER_ID = re.compile(r"id:(\d{1,20})", re.IGNORECASE)
_PROFILE_URL = re.compile(
    r"(?:https?://)?(?:www\.|mobile\.)?(?:x|twitter|fxtwitter|fixupx|vxtwitter)\.com/@?(\w{1,20})"
    r"(?:[/?#].*)?",
    re.ASCII | re.IGNORECASE,
)


class FxTwitterError(Exception):
    """FxTwitter could not answer. The message is written for whoever asked."""

    def __init__(self, code: int, message: str, reason: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.reason = reason


def post_id(post: str) -> str:
    """The ID of a post, given its ID or any link to it."""
    post = post.strip()
    if _POST_ID.fullmatch(post):
        return post
    if match := _POST_URL.search(post):
        return match[1]
    raise FxTwitterError(400, f"{post!r} is not a post ID or a link to a post")


def handle(user: str) -> str:
    """What FxTwitter calls a user, given a handle, a profile link, or id: and a numeric ID."""
    user = user.strip()
    if match := _USER_ID.fullmatch(user):
        return f"id:{match[1]}"
    if match := _HANDLE.fullmatch(user) or _PROFILE_URL.fullmatch(user):
        return match[1]
    raise FxTwitterError(400, f"{user!r} is not a handle, a profile link, or id:<number>")


class FxTwitterClient:
    def __init__(
        self,
        api_url: str = DEFAULT_API_URL,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._http = httpx2.AsyncClient(
            base_url=api_url,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=TIMEOUT_SECONDS,
            transport=transport,
        )
        self._pages: dict[tuple[Any, ...], tuple[float, Json]] = {}
        self._ids: dict[str, str] = {}
        self._denied: dict[str, float] = {}

    async def get(self, path: str, *, reuse: bool = False, **params: Any) -> Json:
        """Call one endpoint. Parameters that are None or False are left out.

        With `reuse`, a response fetched in the last few minutes will do. Someone who is halfway
        through a page needs the page they started on, not one that has moved since.
        """
        query = {
            name: "1" if value is True else str(value)
            for name, value in params.items()
            if value is not None and value is not False
        }
        key = (path, *sorted((name, value) for name, value in query.items() if name != "count"))
        if reuse and key in self._pages and self._pages[key][0] > time.monotonic():
            return self._pages[key][1]
        body = await self._fetch(path, query)
        _put(self._pages, key, (time.monotonic() + CACHE_SECONDS, body), CACHE_PAGES)
        return body

    async def _fetch(self, path: str, query: dict[str, str]) -> Json:
        try:
            response = await self._http.get(path, params=query)
        except httpx2.TimeoutException as error:
            raise FxTwitterError(504, "FxTwitter took too long to answer. Try again.") from error
        except httpx2.TransportError as error:
            raise FxTwitterError(502, "Could not reach FxTwitter. Try again.") from error
        if response.status_code == 204:
            return {"code": 204, "results": [], "cursor": None}
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            code = response.status_code if response.is_error else 502
            raise FxTwitterError(code, _explain(code, None))
        # The body repeats the status code, and is the one to believe if they differ.
        said = body.get("code")
        code = said if isinstance(said, int) else response.status_code
        if code >= 400 or response.is_error:
            code = max(code, response.status_code)
            reason = _reason(body)
            raise FxTwitterError(code, _explain(code, reason), reason)
        self._learn_ids(body)
        return body

    async def get_user(
        self, user: str, endpoint: str = "", *, reuse: bool = False, **params: Any
    ) -> Json:
        """Call an endpoint under /2/profile/{user}.

        FxTwitter often answers 404 for handles that exist but that it has not looked up lately.
        Asking again does not help. Asking by numeric ID does, so look for that before giving up.
        """
        name = user.lower()
        if self._denied.get(name, 0) > time.monotonic():
            user = self._ids.get(name, user)
        try:
            return await self.get(f"/2/profile/{user}{endpoint}", reuse=reuse, **params)
        except FxTwitterError as error:
            if error.code != 404 or user.startswith("id:"):
                raise
            if name not in self._ids:
                await self._look_for_id(user)
            if name not in self._ids:
                if error.reason in (None, "User not found"):
                    raise FxTwitterError(404, NO_SUCH_USER) from error
                raise
        body = await self.get(f"/2/profile/{self._ids[name]}{endpoint}", reuse=reuse, **params)
        # Keep to the ID for now, so that the pages of a list all come from the same place.
        _put(self._denied, name, time.monotonic() + CACHE_SECONDS, KNOWN_USERS)
        return body

    async def _look_for_id(self, user: str) -> None:
        """Their posts name them, and sometimes load when nothing else does."""
        await asyncio.gather(
            self.get(f"/2/profile/{user}/media", count=1),
            self.get(f"/2/profile/{user}/statuses", with_replies=True),
            return_exceptions=True,
        )

    def _learn_ids(self, body: Json) -> None:
        """Remember the ID of everyone who wrote something in this response."""
        posts = [body.get("status")]
        for key in ("thread", "replies", "results"):
            posts += body.get(key) or []
        users = [body.get("user"), body.get("author")]
        for post in posts:
            if isinstance(post, dict):
                users.append(post if post.get("type") == "profile" else post.get("author"))
        for user in users:
            if isinstance(user, dict) and user.get("id") and user.get("screen_name"):
                _put(self._ids, user["screen_name"].lower(), f"id:{user['id']}", KNOWN_USERS)

    async def timeline(self, user: str, *, reuse: bool = False, **params: Any) -> tuple[Json, bool]:
        """A user's posts, and whether replies had to be filtered out here.

        Since December 2026 FxTwitter answers 500 for every timeline without replies, while the same
        timeline with replies works: https://github.com/FxEmbed/FxEmbed/issues/2850. So when the
        first fails, take the second and drop the replies.
        """
        try:
            return await self.get_user(user, "/statuses", reuse=reuse, **params), False
        except FxTwitterError as error:
            if error.code != 500 or params.get("with_replies"):
                raise
        params["with_replies"] = True
        body = await self.get_user(user, "/statuses", reuse=reuse, **params)
        entries = (_without_replies(entry, user) for entry in body.get("results") or [])
        return {**body, "results": [entry for entry in entries if entry is not None]}, True


def _put(items: dict[K, V], key: K, value: V, limit: int) -> None:
    """Add an item as the newest, and drop the oldest if that makes too many."""
    items.pop(key, None)
    items[key] = value
    if len(items) > limit:
        del items[next(iter(items))]


def _without_replies(entry: Json, user: str) -> Json | None:
    if entry.get("type") == "thread":
        posts = [post for post in entry.get("statuses") or [] if _is_own_post(post, user)]
        return {**entry, "statuses": posts} if posts else None
    return entry if _is_own_post(entry, user) else None


def _is_own_post(post: Json, user: str) -> bool:
    """Whether X would list it under Posts: a repost, or by the user and not a reply to others."""
    if post.get("reposted_by"):
        return True
    author = post.get("author") or {}
    names = {str(author.get("screen_name")).lower(), f"id:{author.get('id')}"}
    if user.lower() not in names:
        return False
    replying_to = post.get("replying_to")
    return not replying_to or str(replying_to.get("screen_name")).lower() in names


def _reason(body: Json) -> str | None:
    """Why FxTwitter says it failed. A post that is gone can come with a tombstone."""
    status = body.get("status")
    if isinstance(status, dict) and status.get("type") == "tombstone":
        return status.get("message") or f"This post is {status.get('reason', 'unavailable')}"
    message = body.get("message")
    return message if isinstance(message, str) and message else None


def _explain(code: int, reason: str | None) -> str:
    said = f" It said: {reason}" if reason else ""
    if code == 400:
        return f"FxTwitter did not accept the request.{said}"
    if code == 401:
        return f"FxTwitter is not allowed to see this. The account may be private.{said}"
    if code == 404:
        return f"FxTwitter found nothing there. It may be deleted, private or misspelled.{said}"
    if code == 429:
        return "Too many requests to FxTwitter. Wait a minute and try again."
    if code == 503:
        return f"FxTwitter has this feature turned off, so trying again will not help.{said}"
    return f"FxTwitter failed with error {code}. Trying again later may work.{said}"
