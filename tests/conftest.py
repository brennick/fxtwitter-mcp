import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest

from fxtwitter_mcp.client import FxTwitterClient, Json


class FakeFxTwitter:
    """Answers with what a test put in `answers`, and remembers what it was asked."""

    def __init__(self) -> None:
        self.answers: dict[str, Json | Callable[[dict[str, str]], tuple[int, Json | None]]] = {}
        self.requests: list[httpx2.Request] = []
        self.client = FxTwitterClient(transport=httpx2.MockTransport(self._answer))

    @property
    def queries(self) -> list[dict[str, str]]:
        return [dict(request.url.params) for request in self.requests]

    def _answer(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        answer = self.answers.get(request.url.path)
        if answer is None:
            return httpx2.Response(404, json={"code": 404, "message": "User not found"})
        if callable(answer):
            code, body = answer(dict(request.url.params))
            return httpx2.Response(code, content=json.dumps(body) if body is not None else b"")
        return httpx2.Response(answer.get("code", 200), json=answer)


@pytest.fixture
def fx() -> FakeFxTwitter:
    return FakeFxTwitter()


def make_post(id: str = "20", author: str = "jack", **fields: Any) -> Json:
    return {
        "type": "status",
        "id": id,
        "url": f"https://x.com/{author}/status/{id}",
        "text": "just setting up my twttr",
        "author": make_user(author),
        "created_at": "Tue Mar 21 20:50:14 +0000 2006",
        "created_timestamp": 1142974214,
        "likes": 5,
        "reposts": 0,
        "views": None,
        "replying_to": None,
        "reposted_by": None,
        "community_note": None,
        "media": {},
        "possibly_sensitive": False,
        **fields,
    }


def make_user(name: str = "jack", **fields: Any) -> Json:
    return {
        "type": "profile",
        "id": str(sum(name.encode())),
        "screen_name": name,
        "name": name.title(),
        "url": f"https://x.com/{name}",
        "description": "",
        "joined": "Tue Mar 21 20:50:14 +0000 2006",
        "followers": 0,
        "website": None,
        "verification": {"verified": True, "type": "individual"},
        "banner_url": "https://pbs.twimg.com/banner",
        **fields,
    }


def make_page(results: list[Json], bottom: str | None = "NEXT") -> Json:
    return {"code": 200, "results": results, "cursor": {"top": None, "bottom": bottom}}
