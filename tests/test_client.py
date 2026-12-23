import httpx2
import pytest
from conftest import FakeFxTwitter, make_page, make_post

from fxtwitter_mcp.client import FxTwitterClient, FxTwitterError, handle, post_id


@pytest.mark.parametrize(
    "post",
    [
        "20",
        " 20 ",
        "https://x.com/jack/status/20",
        "https://twitter.com/jack/status/20?s=46&t=abc",
        "https://fxtwitter.com/jack/status/20/photo/1",
        "x.com/i/web/status/20",
        "https://x.com/i/article/20",
    ],
)
def test_post_id_reads_ids_and_links(post: str) -> None:
    assert post_id(post) == "20"


@pytest.mark.parametrize("post", ["", "jack", "https://x.com/jack", "20/../../profile/x", "1" * 21])
def test_post_id_refuses_anything_else(post: str) -> None:
    with pytest.raises(FxTwitterError, match="not a post ID"):
        post_id(post)


@pytest.mark.parametrize(
    ("user", "expected"),
    [
        ("jack", "jack"),
        ("@jack", "jack"),
        ("https://x.com/jack", "jack"),
        ("twitter.com/jack/with_replies", "jack"),
        ("https://mobile.twitter.com/jack?s=20", "jack"),
        ("ID:12", "id:12"),
    ],
)
def test_handle_reads_handles_links_and_ids(user: str, expected: str) -> None:
    assert handle(user) == expected


@pytest.mark.parametrize(
    "user", ["", "a b", "../status/20", "jack/about", "https://evil.example/a"]
)
def test_handle_refuses_anything_else(user: str) -> None:
    with pytest.raises(FxTwitterError, match="not a handle"):
        handle(user)


async def test_leaves_out_parameters_that_are_not_set(fx: FakeFxTwitter) -> None:
    fx.answers["/2/status/20"] = {"code": 200}
    await fx.client.get("/2/status/20", lang=None, captions=False, about_account=True, count=0)
    assert fx.queries == [{"about_account": "1", "count": "0"}]
    assert fx.requests[0].headers["user-agent"].startswith("fxtwitter-mcp/")


@pytest.mark.parametrize(
    ("code", "body", "message"),
    [
        (400, {"code": 400, "message": "bad cursor"}, "did not accept.*bad cursor"),
        (404, {"code": 404, "status": None}, "found nothing"),
        (404, {"code": 404, "status": {"type": "tombstone", "reason": "suspended"}}, "suspended"),
        (401, {"code": 401}, "private"),
        (429, {"code": 429}, "Wait a minute"),
        (503, {"code": 503, "message": "search is unavailable"}, "turned off.*search is unav"),
        (500, {"code": 500, "results": []}, "error 500"),
        (200, {"code": 404, "message": "gone"}, "found nothing.*gone"),
        (502, None, "error 502"),
    ],
)
async def test_explains_failures(
    fx: FakeFxTwitter, code: int, body: dict[str, object] | None, message: str
) -> None:
    fx.answers["/2/trends"] = lambda _: (code, body)
    with pytest.raises(FxTwitterError, match=message):
        await fx.client.get("/2/trends")


async def test_explains_a_connection_that_fails() -> None:
    def fail(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route")

    client = FxTwitterClient(transport=httpx2.MockTransport(fail))
    with pytest.raises(FxTwitterError, match="Could not reach"):
        await client.get("/2/trends")


async def test_no_content_is_an_empty_list(fx: FakeFxTwitter) -> None:
    fx.answers["/2/profile/jack/statuses"] = lambda _: (204, None)
    body, _ = await fx.client.timeline("jack", since=1)
    assert body["results"] == []


async def test_timeline_filters_replies_itself_when_fxtwitter_cannot(fx: FakeFxTwitter) -> None:
    to_jack, to_ann = {"screen_name": "Jack"}, {"screen_name": "ann"}
    entries = [
        make_post("1"),
        make_post("2", replying_to=to_jack),
        make_post("3", replying_to=to_ann),
        make_post("4", "ann", replying_to=to_jack),
        make_post("5", "ann"),
        make_post("6", "ann", reposted_by={"screen_name": "jack"}, replying_to=to_ann),
        {"type": "thread", "statuses": [make_post("7", "ann"), make_post("8")]},
        {"type": "thread", "statuses": [make_post("9", "ann")]},
    ]
    fx.answers["/2/profile/jack/statuses"] = lambda query: (
        (200, make_page(entries)) if query.get("with_replies") else (500, {"code": 500})
    )
    body, filtered = await fx.client.timeline("jack", count=5)
    assert filtered
    assert [entry.get("id") for entry in body["results"]] == ["1", "2", "6", None]
    assert [post["id"] for post in body["results"][3]["statuses"]] == ["8"]

    _, filtered = await fx.client.timeline("jack", with_replies=True)
    assert not filtered


async def test_timeline_filters_for_a_numeric_id_too(fx: FakeFxTwitter) -> None:
    own = make_post("1")
    fx.answers[f"/2/profile/id:{own['author']['id']}/statuses"] = lambda query: (
        (200, make_page([own, make_post("2", "ann")]))
        if query.get("with_replies")
        else (500, {"code": 500})
    )
    body, _ = await fx.client.timeline(f"id:{own['author']['id']}")
    assert [post["id"] for post in body["results"]] == ["1"]


async def test_timeline_reports_a_user_that_does_not_exist(fx: FakeFxTwitter) -> None:
    with pytest.raises(FxTwitterError, match="could not find this user"):
        await fx.client.timeline("nobody")


async def test_finds_a_user_by_id_when_fxtwitter_denies_the_handle(fx: FakeFxTwitter) -> None:
    own = make_post("1", "Jack")
    user_id = f"id:{own['author']['id']}"
    quoted = make_post("2", "ann")
    fx.answers["/2/profile/jack/media"] = make_page([quoted, own])
    fx.answers[f"/2/profile/{user_id}/followers"] = make_page([], None)
    fx.answers[f"/2/profile/{user_id}"] = {"code": 200, "user": own["author"]}
    assert (await fx.client.get_user("jack"))["user"]["screen_name"] == "Jack"

    asked = len(fx.requests)
    await fx.client.get_user("jack", "/followers")
    assert len(fx.requests) == asked + 1, "the ID is remembered for a while"


async def test_finds_the_id_wherever_the_handle_still_works(fx: FakeFxTwitter) -> None:
    own = make_post("1")
    fx.answers["/2/profile/jack/statuses"] = make_page([make_post("2", "ann"), own])
    fx.answers[f"/2/profile/id:{own['author']['id']}/media"] = make_page([own])
    assert (await fx.client.get_user("jack", "/media"))["results"] == [own]


async def test_passes_on_that_a_user_is_suspended(fx: FakeFxTwitter) -> None:
    fx.answers["/2/profile/jack"] = {"code": 404, "message": "User is suspended"}
    with pytest.raises(FxTwitterError, match="User is suspended"):
        await fx.client.get_user("jack")


async def test_knows_the_ids_of_authors_it_has_seen(fx: FakeFxTwitter) -> None:
    reply = make_post("21", "ann")
    fx.answers["/2/conversation/20"] = {"code": 200, "status": make_post(), "replies": [reply]}
    fx.answers[f"/2/profile/id:{reply['author']['id']}"] = {"code": 200, "user": reply["author"]}
    await fx.client.get("/2/conversation/20")
    assert (await fx.client.get_user("Ann"))["user"]["screen_name"] == "ann"
