from conftest import make_post, make_user

from fxtwitter_mcp import condense


def test_post_keeps_zero_and_drops_what_is_empty() -> None:
    assert condense.post(make_post()) == {
        "id": "20",
        "url": "https://x.com/jack/status/20",
        "author": "Jack (@jack)",
        "created_at": "2006-03-21T20:50:14Z",
        "text": "just setting up my twttr",
        "likes": 5,
        "reposts": 0,
    }


def test_post_with_everything() -> None:
    video = {
        "type": "video",
        "url": "https://video.twimg.com/a.mp4",
        "thumbnail_url": "https://pbs.twimg.com/a.jpg",
        "duration": 18.2,
        "formats": [{"url": "https://video.twimg.com/a.m3u8"}],
        "captions": [{"language": "en", "auto_generated": True, "segments": ["a.vtt"]}],
    }
    photo = {"type": "photo", "url": "https://pbs.twimg.com/b.jpg", "altText": "A cat"}
    shown = condense.post(
        make_post(
            replying_to={"screen_name": "ann", "status": "19", "url": "https://x.com/ann"},
            reposted_by={"screen_name": "bob", "name": "Bob"},
            quote={"type": "tombstone", "reason": "deleted", "id": "3"},
            media={"photos": [photo], "videos": [video], "all": [photo, video]},
            poll={
                "choices": [{"label": "Yes", "count": 0, "percentage": 0}],
                "total_votes": 0,
                "ends_at": "2026-12-24T00:00:00Z",
                "time_left_en": "1 day",
            },
            card={"url": "https://example.com", "title": "Example", "image": {"url": "x"}},
            translation={"text": "hola", "source_lang": "en", "target_lang": "es"},
            community={"id": "1", "name": "Cats", "admin": make_user()},
            community_note={"text": "Not a cat", "facets": []},
            possibly_sensitive=True,
        )
    )
    assert shown["replying_to"] == {"screen_name": "ann", "status": "19"}
    assert shown["reposted_by"] == "bob"
    assert shown["quote"] == {"id": "3", "unavailable": "deleted"}
    assert shown["media"] == [
        {"type": "photo", "url": "https://pbs.twimg.com/b.jpg", "alt": "A cat"},
        {
            "type": "video",
            "url": "https://video.twimg.com/a.mp4",
            "seconds": 18.2,
            "thumbnail": "https://pbs.twimg.com/a.jpg",
            "captions": [{"language": "en", "auto_generated": True, "segments": ["a.vtt"]}],
        },
    ]
    assert shown["poll"]["choices"] == [{"label": "Yes", "count": 0, "percentage": 0}]
    assert shown["link"] == {"url": "https://example.com", "title": "Example"}
    assert shown["translation"]["text"] == "hola"
    assert shown["community"] == {"id": "1", "name": "Cats"}
    assert shown["community_note"] == "Not a cat"
    assert shown["possibly_sensitive"] is True


def test_article_is_whole_only_when_asked() -> None:
    article = {
        "title": "This week",
        "preview_text": "We shipped",
        "content": {
            "blocks": [
                {"type": "header-two", "text": "Product"},
                {"type": "atomic", "text": " "},
                {"type": "unstyled", "text": "We shipped it."},
            ]
        },
    }
    status = make_post(text="", article=article)
    assert condense.post(status)["article"] == {"title": "This week", "preview": "We shipped"}
    whole = condense.post(status, whole_article=True)["article"]
    assert whole == {"title": "This week", "text": "## Product\n\nWe shipped it."}


def test_user() -> None:
    shown = condense.user(make_user(website={"url": "https://a.example", "display_url": "a"}))
    assert shown["joined"] == "2006-03-21"
    assert shown["verified"] == "individual"
    assert shown["website"] == "https://a.example"
    assert shown["followers"] == 0
    assert "banner_url" not in shown
    assert "verified" not in condense.user(make_user(verification={"verified": False}))


def test_grouped_timeline_entry() -> None:
    entry = {"type": "thread", "conversation_id": "1", "statuses": [make_post()], "truncated": True}
    shown = condense.timeline_entry(entry)
    assert shown["more_posts_in_thread"] is True
    assert shown["posts"][0]["id"] == "20"


def test_article_embeds() -> None:
    def span(key: int, offset: int = 0, length: int = 1) -> dict[str, int]:
        return {"key": key, "offset": offset, "length": length}

    def media(id: str) -> dict[str, object]:
        return {"type": "MEDIA", "data": {"mediaItems": [{"mediaId": id}]}}

    entities = [
        {"type": "TWEET", "data": {"tweetId": "20"}},
        {"type": "LINK", "data": {"url": "https://a.example"}},
        {"type": "MARKDOWN", "data": {"markdown": "```py\nx = 1\n```"}},
        media("7"),
        media("8"),
        {"type": "DIVIDER", "data": {}},
    ]
    blocks = [
        {"type": "atomic", "text": " ", "entityRanges": [span(0)]},
        {"type": "unstyled", "text": "\N{CAT} read this now", "entityRanges": [span(1, 3, 9)]},
        *({"type": "atomic", "text": " ", "entityRanges": [span(key)]} for key in (2, 3, 4, 5)),
    ]
    variants = [
        {"url": "https://v.example/a.m3u8"},
        {"url": "https://v.example/low.mp4", "bit_rate": 1},
        {"url": "https://v.example/high.mp4", "bit_rate": 2},
    ]
    article = {
        "title": "Embeds",
        "content": {
            "blocks": blocks,
            "entityMap": [{"key": str(key), "value": value} for key, value in enumerate(entities)],
        },
        "media_entities": [
            {"media_id": "7", "media_info": {"original_img_url": "https://i.example/a.jpg"}},
            {"media_id": "8", "media_info": {"variants": variants}},
        ],
    }
    shown = condense.post(make_post(article=article), whole_article=True)["article"]["text"]
    assert shown.split("\n\n") == [
        "[Embedded post: https://x.com/i/status/20]",
        "\N{CAT} [read this](https://a.example) now",
        "```py\nx = 1\n```",
        "[Image: https://i.example/a.jpg]",
        "[Video: https://v.example/high.mp4]",
    ]
