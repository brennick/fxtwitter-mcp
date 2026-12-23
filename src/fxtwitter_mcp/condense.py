"""Shorten FxTwitter's answers to what someone reading a post would want to know.

One page of replies is about 65 KB as FxTwitter sends it. Most of that is author banners, text
offsets and video encodings.
"""

from datetime import UTC, datetime
from typing import Any

from fxtwitter_mcp.client import Json


def post(status: Json, *, whole_article: bool = False) -> Json:
    if status.get("type") == "tombstone":
        return _filled(
            id=status.get("id"),
            url=status.get("url"),
            unavailable=status.get("reason") or "unavailable",
            message=status.get("message"),
        )
    replying_to = status.get("replying_to") or {}
    quote = status.get("quote")
    article = status.get("article")
    return _filled(
        id=status.get("id"),
        url=status.get("url"),
        author=_byline(status.get("author") or {}),
        created_at=_time(status),
        text=status.get("text"),
        translation=_pick(status.get("translation"), "text", "source_lang", "target_lang"),
        lang=status.get("lang"),
        replying_to=_pick(replying_to, "screen_name", "status"),
        reposted_by=(status.get("reposted_by") or {}).get("screen_name"),
        likes=status.get("likes"),
        reposts=status.get("reposts"),
        quotes=status.get("quotes"),
        replies=status.get("replies"),
        views=status.get("views"),
        bookmarks=status.get("bookmarks"),
        possibly_sensitive=status.get("possibly_sensitive"),
        media=_media(status.get("media") or {}),
        poll=_poll(status.get("poll")),
        link=_pick(status.get("card"), "url", "title", "description"),
        article=_article(article, whole=whole_article) if article else None,
        community=_pick(status.get("community"), "id", "name"),
        community_note=(status.get("community_note") or {}).get("text"),
        quote=post(quote) if quote else None,
    )


def timeline_entry(entry: Json) -> Json:
    """A post, or posts that FxTwitter grouped because they belong to one conversation."""
    if entry.get("type") != "thread":
        return post(entry)
    return _filled(
        conversation_id=entry.get("conversation_id"),
        posts=[post(status) for status in entry.get("statuses") or []],
        more_posts_in_thread=entry.get("truncated"),
    )


def user(profile: Json) -> Json:
    verification = profile.get("verification") or {}
    return _filled(
        screen_name=profile.get("screen_name"),
        name=profile.get("name"),
        id=profile.get("id"),
        url=profile.get("url"),
        description=profile.get("description"),
        location=profile.get("location"),
        website=(profile.get("website") or {}).get("url"),
        joined=_joined(profile.get("joined")),
        birthday=profile.get("birthday"),
        verified=(verification.get("type") or True) if verification.get("verified") else None,
        protected=profile.get("protected"),
        followers=profile.get("followers"),
        following=profile.get("following"),
        posts=profile.get("statuses"),
        likes=profile.get("likes"),
        about_account=profile.get("about_account"),
    )


def trend(item: Json) -> Json:
    related = [topic.get("name") for topic in item.get("grouped_topics") or []]
    return _filled(
        name=item.get("name"), rank=item.get("rank"), context=item.get("context"), related=related
    )


def _filled(**fields: Any) -> Json:
    """Only the fields that say something. Zero does: a post can have no likes."""
    return {
        name: value
        for name, value in fields.items()
        if value is not None and value is not False and value != "" and value != [] and value != {}
    }


def _pick(source: Json | None, *names: str) -> Json:
    return _filled(**{name: (source or {}).get(name) for name in names})


def _byline(author: Json) -> str | None:
    handle, name = author.get("screen_name"), author.get("name")
    return f"{name} (@{handle})" if name and handle else name or handle


def _time(status: Json) -> str | None:
    timestamp = status.get("created_timestamp")
    if not isinstance(timestamp, int | float):
        return status.get("created_at")
    return datetime.fromtimestamp(timestamp, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _joined(joined: str | None) -> str | None:
    try:
        return datetime.strptime(joined or "", "%a %b %d %H:%M:%S %z %Y").date().isoformat()
    except ValueError:
        return joined


def _media(media: Json) -> list[Json]:
    items = media.get("all") or [*(media.get("photos") or []), *(media.get("videos") or [])]
    items = [item for item in items if item.get("type") != "mosaic_photo"]
    if external := media.get("external"):
        items.append(external)
    shown = [
        _filled(
            type=item.get("type"),
            url=item.get("url"),
            alt=item.get("altText"),
            seconds=item.get("duration"),
            thumbnail=item.get("thumbnail_url"),
            captions=[
                _pick(track, "language", "auto_generated", "segments")
                for track in item.get("captions") or []
            ],
        )
        for item in items
    ]
    if broadcast := media.get("broadcast"):
        stream = (broadcast.get("stream") or {}).get("url")
        shown.append(
            _filled(
                type="broadcast",
                url=broadcast.get("url"),
                title=broadcast.get("title"),
                state=broadcast.get("state"),
                stream=stream,
            )
        )
    return shown


def _poll(poll: Json | None) -> Json | None:
    if not poll:
        return None
    return _filled(
        choices=[_pick(choice, "label", "count", "percentage") for choice in poll["choices"]],
        total_votes=poll.get("total_votes"),
        ends_at=poll.get("ends_at"),
    )


def _article(article: Json, *, whole: bool) -> Json:
    text = _article_text(article) if whole else ""
    return _filled(
        title=article.get("title"),
        text=text,
        preview=None if text else article.get("preview_text"),
    )


_PREFIXES = {
    "header-one": "# ",
    "header-two": "## ",
    "header-three": "### ",
    "blockquote": "> ",
    "unordered-list-item": "- ",
    "ordered-list-item": "1. ",
}


def _article_text(article: Json) -> str:
    """The article as Markdown."""
    content = article.get("content") or {}
    entities = {str(entry.get("key")): entry["value"] for entry in content.get("entityMap") or []}
    media = {item.get("media_id"): item for item in article.get("media_entities") or []}
    paragraphs = []
    for block in content.get("blocks") or []:
        # Offsets count UTF-16 units, as JavaScript does, so an emoji is two.
        text = str(block.get("text") or "").encode("utf-16-le")
        for span in sorted(block.get("entityRanges") or [], key=_offset, reverse=True):
            start, end = 2 * span["offset"], 2 * (span["offset"] + span["length"])
            shown = text[start:end].decode("utf-16-le", "replace")
            embed = _embed(entities.get(str(span.get("key"))) or {}, media, shown)
            text = text[:start] + embed.encode("utf-16-le") + text[end:]
        paragraph = text.decode("utf-16-le", "replace").strip()
        if paragraph:
            paragraphs.append(_PREFIXES.get(str(block.get("type")), "") + paragraph)
    return "\n\n".join(paragraphs)


def _offset(span: Json) -> int:
    return int(span["offset"])


def _embed(entity: Json, media: dict[Any, Json], shown: str) -> str:
    """What to write in place of a link, or of the blank that stands for something embedded."""
    data = entity.get("data") or {}
    match entity.get("type"):
        case "TWEET":
            return f"[Embedded post: https://x.com/i/status/{data.get('tweetId')}]"
        case "MARKDOWN":
            return str(data.get("markdown") or "")
        case "LINK" if data.get("url"):
            return f"[{shown}]({data['url']})"
        case "MEDIA":
            items = [media.get(item.get("mediaId")) for item in data.get("mediaItems") or []]
            return "\n".join(_article_media(item) for item in items if item)
    return shown


def _article_media(item: Json) -> str:
    info = item.get("media_info") or {}
    if image := info.get("original_img_url"):
        return f"[Image: {image}]"
    variants = info.get("variants") or (info.get("video_info") or {}).get("variants") or []
    if not variants:
        return "[Video]"
    best = max(variants, key=lambda variant: variant.get("bit_rate") or 0)
    return f"[Video: {best.get('url')}]"
