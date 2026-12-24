"""Every tool against the real FxTwitter API. Run with: pytest -m live"""

from typing import Any

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from fxtwitter_mcp.client import FxTwitterClient, Json
from fxtwitter_mcp.server import create_server

pytestmark = pytest.mark.live

FIRST_POST = "https://x.com/jack/status/20"
# IDs, because FxTwitter does not reliably find users by handle.
NASA = "id:11348282"
JACK = "id:12"


async def call(tool: str, **arguments: Any) -> Json:
    async with Client(create_server(FxTwitterClient())) as client:
        result = await client.call_tool(tool, arguments)
    assert isinstance(result.structured_content, dict)
    return result.structured_content


async def test_posts() -> None:
    post = await call("get_post", post=FIRST_POST, lang="es")
    assert post["text"] == "just setting up my twttr"
    assert post["translation"]["target_lang"] == "es"
    assert (await call("get_thread", post=FIRST_POST))["posts"][0]["id"] == "20"

    first = await call("get_conversation", post=FIRST_POST, limit=5)
    assert first["thread"][0]["id"] == "20"
    assert len(first["replies"]) == 5
    second = await call("get_conversation", post=FIRST_POST, limit=5, cursor=first["next_cursor"])
    assert not {p["id"] for p in first["replies"]} & {p["id"] for p in second["replies"]}


async def test_article_in_full() -> None:
    articles = await call("get_user_articles", user="X", limit=1)
    article = articles["results"][0]
    assert article["article"]["title"]
    whole = await call("get_post", post=article["id"])
    assert len(whole["article"]["text"]) > len(article["article"]["preview"])


async def test_user_posts() -> None:
    page = await call("get_user_posts", user=NASA, limit=5)
    assert page["results"]
    for post in page["results"]:
        assert "(@NASA)" in post["author"] or post["reposted_by"] == "NASA"


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("get_reposters", {"post": FIRST_POST}),
        ("get_user_media", {"user": NASA}),
        ("get_followers", {"user": NASA}),
        ("get_following", {"user": NASA}),
    ],
)
async def test_lists(tool: str, arguments: Json) -> None:
    page = await call(tool, limit=3, **arguments)
    assert 1 <= len(page["results"]) <= 3
    assert page["next_cursor"]


async def test_profile_and_trends() -> None:
    assert (await call("get_profile", user=JACK))["screen_name"] == "jack"
    assert (await call("get_account_about", user=JACK))["about_account"]["based_in"]
    trends = await call("get_trends", limit=3)
    assert trends["trends"] or trends["note"]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("get_quotes", {"post": FIRST_POST}),
        ("search_posts", {"query": "cats"}),
        ("search_users", {"query": "jack"}),
        ("typeahead", {"query": "jack"}),
    ],
)
async def test_turned_off(tool: str, arguments: Json) -> None:
    """When one of these fails, FxTwitter turned it back on: drop TURNED_OFF from the tool."""
    with pytest.raises(ToolError, match="turned off"):
        await call(tool, **arguments)
