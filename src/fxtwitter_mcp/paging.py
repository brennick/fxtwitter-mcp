"""Hand out FxTwitter's pages in the size that was asked for.

FxTwitter takes a `count` but mostly ignores it: asking for 3 reposters can return 92. Cutting the
page short would lose the rest, because its cursor leads to the page after. So while a page has
items left, `next_cursor` says how many to skip and which page that was.
"""

import re
from collections.abc import Callable

from fxtwitter_mcp.client import Json

_POSITION = re.compile(r"skip=(\d{1,5});(.*)", re.DOTALL)


class Position:
    def __init__(self, next_cursor: str | None) -> None:
        match = _POSITION.fullmatch(next_cursor or "")
        self.skip = int(match[1]) if match else 0
        self.cursor = (match[2] if match else next_cursor) or None

    @property
    def is_start(self) -> bool:
        return self.skip == 0 and self.cursor is None

    def cut(
        self, items: list[Json], after: str | None, limit: int, shape: Callable[[Json], Json]
    ) -> tuple[list[Json], str | None]:
        """The next `limit` items of this page, and the `next_cursor` that continues from there."""
        end = self.skip + limit
        shown = [shape(item) for item in items[self.skip : end]]
        if end < len(items):
            return shown, f"skip={end};{self.cursor or ''}"
        # Follower lists end with a cursor that starts with 0. An empty page is always the end,
        # unless replies were filtered out of it, which the caller knows about.
        return shown, after if after and not after.startswith("0|") else None
