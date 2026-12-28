"""The public side of the API: what users can send and what they get back.

SearchQuery is the single definition of the search parameters. The search itself, the
/docs page and /v1/filterOptions all follow from it, so a new filter is added only here.
"""

import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, get_args, get_origin

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    StringConstraints,
)

LookupType = Literal["place", "hashtag", "user"]  # Chirp's own names
Id = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{1,18}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def _in_utc(value: datetime) -> datetime:
    """A time without a time zone is UTC. The range keeps every time valid as Unix seconds."""
    value = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    if not 1970 <= value.year <= 2100:
        raise ValueError("the year must be between 1970 and 2100")
    return value


def _whole_day(value: Any) -> Any:
    """`until` a day includes that day, not only its first second."""
    is_day = isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", value.strip())
    return f"{value.strip()}T23:59:59" if is_day else value


# Users send a date or a time. Chirp, the cache and our cursor get Unix seconds.
Time = Annotated[
    datetime,
    AfterValidator(_in_utc),
    PlainSerializer(lambda t: int(t.timestamp()), return_type=int),
]


# What users send


class LookupQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: Text = Field(description="Text to look for")
    types: list[LookupType] = Field([], description="Only return these types. Repeatable.")


class SearchFilters(BaseModel):
    """The ids and filters. Chirp combines them: a post must match all of them.

    Chirp ignores names it does not know, so a wrong name here would look like it works.
    """

    model_config = ConfigDict(extra="forbid")

    place_id: Id | None = Field(None, description="Posts from this place")
    hashtag_id: Id | None = Field(None, description="Posts with this hashtag")
    q: Text | None = Field(
        None, description="Posts with all these words. Does not search hashtags or authors."
    )
    since: Time | None = Field(
        None,
        description="Posts from this moment on, as 2025-12-27 or 2025-12-27T10:00:00Z. "
        "Needs a place_id, hashtag_id or q.",
    )
    until: Annotated[Time | None, BeforeValidator(_whole_day)] = Field(
        None,
        description="Posts up to and including this day or moment. "
        "Needs a place_id, hashtag_id or q.",
    )
    min_likes: int | None = Field(
        None,
        ge=0,
        le=1_000_000_000,
        description="Posts with at least this many likes. Needs a place_id, hashtag_id or q.",
    )


class SearchQuery(SearchFilters):
    cursor: str | None = Field(
        None, max_length=4000, description="next_cursor from the previous page. Send it alone."
    )


# What users get back


class Ref(BaseModel):
    id: str
    name: str


class LookupItem(BaseModel):
    type: str
    id: str
    name: str
    count: int | None


class Place(Ref):
    lat: float | None
    lng: float | None


class Post(BaseModel):
    id: str
    text: str
    created_at: datetime
    author: Ref
    place: Place | None
    hashtags: list[str]
    likes: int | None
    replies: int | None
    reposts: int | None
    impressions: int | None


class SearchParameter(BaseModel):
    name: str
    type: Literal["id", "choice", "text", "number", "date"]
    multiple: bool
    values: list[str] | None
    description: str


class FilterOptions(BaseModel):
    lookup_types: list[str]
    search_parameters: list[SearchParameter]


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    key_configured: bool
    proxies_total: int
    proxies_resting: int


class Page(BaseModel):
    next_cursor: str | None
    has_more: bool
    total: int | None


class Meta(BaseModel):
    cached: bool = False


class Reply[T](BaseModel):
    """Every successful response has these three parts."""

    data: T
    page: Page | None = None
    meta: Meta = Meta()


class ErrorDetail(BaseModel):
    code: str
    message: str
    retryable: bool


class ErrorReply(BaseModel):
    error: ErrorDetail


def filter_options() -> FilterOptions:
    return FilterOptions(
        lookup_types=list(get_args(LookupType)),
        search_parameters=[
            _describe(name, field.annotation, field.description or "")
            for name, field in SearchFilters.model_fields.items()
        ],
    )


def _describe(name: str, annotation: Any, description: str) -> SearchParameter:
    multiple = get_origin(annotation) is list
    options = [a for a in get_args(annotation) if a is not type(None)] or [annotation]
    values = [str(v) for a in options if get_origin(a) is Literal for v in get_args(a)]
    if get_origin(annotation) is Literal:
        values = [str(v) for v in get_args(annotation)]
    if values:
        kind = "choice"
    elif name.endswith("_id"):
        kind = "id"
    elif datetime in (options[0], *get_args(options[0])):
        kind = "date"
    else:
        kind = "number" if options[0] in (int, float) else "text"
    return SearchParameter(
        name=name, type=kind, multiple=multiple, values=values or None, description=description
    )
