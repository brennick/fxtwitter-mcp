"""The tools as an MCP client sees them, with a fake FxTwitter behind them."""

from typing import Any

import pytest
from conftest import FakeFxTwitter, make_page, make_post, make_user
from fastmcp import Client
from fastmcp.exceptions import ToolError

from fxtwitter_mcp.client import Json
from fxtwitter_mcp.server import create_server


async def call(fx: FakeFxTwitter, tool: str, **arguments: Any) -> Json:
    async with Client(create_server(fx.client)) as client:
        result = await client.call_tool(tool, arguments)
    assert isinstance(result.structured_content, dict)
    return result.structured_content


async def test_every_tool_is_described_and_read_only(fx: FakeFxTwitter) -> None:
    async with Client(create_server(fx.client)) as client:
        tools = await client.list_tools()
    assert len(tools) == 16, "one for each FxTwitter endpoint"
    for tool in tools:
        assert tool.description, tool.name
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True


async def test_get_post(fx: FakeFxTwitter) -> None:
    author = make_user(about_account={"based_in": "Canada"})
    fx.answers["/2/status/20"] = {"code": 200, "status": make_post(), "author": author}
    link = "https://x.com/jack/status/20"
    shown = await call(fx, "get_post", post=link, lang="es", captions=True, about_account=True)
    assert shown["text"] == "just setting up my twttr"
    assert shown["about_account"] == {"based_in": "Canada"}
    assert fx.queries == [{"lang": "es", "captions": "1", "about_account": "1"}]

    full = await call(fx, "get_post", post="20", full=True)
    assert full == fx.answers["/2/status/20"]


async def test_get_thread_of_a_single_post(fx: FakeFxTwitter) -> None:
    fx.answers["/2/thread/20"] = {"code": 200, "status": make_post(), "thread": None}
    assert [post["id"] for post in (await call(fx, "get_thread", post="20"))["posts"]] == ["20"]


async def test_get_conversation_repeats_the_thread_only_once(fx: FakeFxTwitter) -> None:
    fx.answers["/2/conversation/20"] = {
        "code": 200,
        "status": make_post(),
        "thread": [make_post()],
        "replies": [make_post(str(id), "ann") for id in range(100, 103)],
        "cursor": {"bottom": "MORE"},
    }
    first = await call(fx, "get_conversation", post="20", limit=2, ranking_mode="recency")
    assert [post["id"] for post in first["thread"]] == ["20"]
    assert [post["id"] for post in first["replies"]] == ["100", "101"]
    assert fx.queries[0]["ranking_mode"] == "recency"

    second = await call(
        fx,
        "get_conversation",
        post="20",
        limit=2,
        ranking_mode="recency",
        cursor=first["next_cursor"],
    )
    assert "thread" not in second
    assert [post["id"] for post in second["replies"]] == ["102"]
    assert second["next_cursor"] == "MORE"


async def test_lists_can_be_read_to_the_end_without_losing_anything(fx: FakeFxTwitter) -> None:
    """FxTwitter ignores the count, so its pages are cut here and continued from the same place."""
    pages = {
        None: make_page([make_user(f"a{n}") for n in range(5)], "5|x"),
        "5|x": make_page([make_user(f"b{n}") for n in range(3)], "0|x"),
    }
    fx.answers["/2/profile/jack/followers"] = lambda query: (200, pages[query.get("cursor")])
    seen, cursor, calls = [], None, 0
    while calls == 0 or cursor:
        page = await call(fx, "get_followers", user="@jack", limit=2, cursor=cursor)
        seen += [user["screen_name"] for user in page["results"]]
        cursor = page["next_cursor"]
        calls += 1
    assert seen == ["a0", "a1", "a2", "a3", "a4", "b0", "b1", "b2"]
    assert calls == 5
    assert len(fx.requests) == 2, "the rest of a page should not be fetched again"


async def test_an_empty_page_is_the_end(fx: FakeFxTwitter) -> None:
    fx.answers["/2/profile/jack/media"] = make_page([], "FOREVER")
    page = await call(fx, "get_user_media", user="jack")
    assert page == {"results": [], "next_cursor": None}


async def test_user_posts_continue_past_a_page_of_replies(fx: FakeFxTwitter) -> None:
    reply = make_post("1", replying_to={"screen_name": "ann"})
    fx.answers["/2/profile/jack/statuses"] = lambda query: (
        (200, make_page([reply], "OLDER")) if query.get("with_replies") else (500, {"code": 500})
    )
    page = await call(fx, "get_user_posts", user="jack")
    assert page == {"results": [], "next_cursor": "OLDER"}


@pytest.mark.parametrize(
    ("tool", "arguments", "path", "query"),
    [
        ("get_reposters", {"post": "20"}, "/2/status/20/reposts", {"count": "20"}),
        ("get_quotes", {"post": "20"}, "/2/status/20/quotes", {"count": "20"}),
        ("get_user_articles", {"user": "jack"}, "/2/profile/jack/articles", {"count": "10"}),
        (
            "get_user_posts",
            {"user": "jack", "with_replies": True, "group_threads": True, "since": 5, "limit": 7},
            "/2/profile/jack/statuses",
            {"with_replies": "1", "groupthreads": "1", "since": "5.0", "count": "7"},
        ),
        ("get_following", {"user": "id:12"}, "/2/profile/id:12/following", {"count": "20"}),
        (
            "search_posts",
            {"query": "cats", "feed": "top", "limit": 3},
            "/2/search",
            {"q": "cats", "feed": "top", "count": "3"},
        ),
        ("search_users", {"query": "ann"}, "/2/search/users", {"q": "ann", "count": "20"}),
    ],
)
async def test_lists_ask_for_the_right_thing(
    fx: FakeFxTwitter, tool: str, arguments: Json, path: str, query: dict[str, str]
) -> None:
    fx.answers[path] = make_page([], None)
    assert (await call(fx, tool, **arguments))["results"] == []
    assert fx.queries == [query]


async def test_profile_about_trends_and_typeahead(fx: FakeFxTwitter) -> None:
    fx.answers["/2/profile/jack"] = {"code": 200, "user": make_user()}
    assert (await call(fx, "get_profile", user="x.com/jack"))["name"] == "Jack"

    fx.answers["/2/profile/jack/about"] = {"code": 200, "about_account": {"based_in": "Peru"}}
    about = await call(fx, "get_account_about", user="jack")
    assert about == {"about_account": {"based_in": "Peru"}}

    trend = {"name": "#cats", "rank": None, "context": "Trending"}
    fx.answers["/2/trends"] = {"code": 200, "trends": [trend, trend]}
    trends = await call(fx, "get_trends", limit=1)
    assert trends == {"trends": [{"name": "#cats", "context": "Trending"}]}

    fx.answers["/2/trends"] = {"code": 200, "trends": []}
    assert "no trends right now" in (await call(fx, "get_trends"))["note"]

    fx.answers["/2/typeahead"] = {"code": 200, "users": [make_user()], "topics": [{"topic": "a"}]}
    found = await call(fx, "typeahead", query="ja", result_type="users,topics")
    assert found["users"][0]["screen_name"] == "jack"
    assert found["topics"] == ["a"]


async def test_errors_reach_the_client_in_words(fx: FakeFxTwitter) -> None:
    fx.answers["/2/search"] = {"code": 503, "message": "search is unavailable"}
    with pytest.raises(ToolError, match=r"turned off.*search is unavailable"):
        await call(fx, "search_posts", query="cats")
    with pytest.raises(ToolError, match="could not find this user"):
        await call(fx, "get_profile", user="nobody")
    with pytest.raises(ToolError, match="not a post ID"):
        await call(fx, "get_post", post="hello")
