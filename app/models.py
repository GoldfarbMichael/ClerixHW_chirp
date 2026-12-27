"""The public side of the API: what users can send and what they get back.

SearchQuery is the single definition of the search parameters. The search itself, the
/docs page and /v1/filterOptions all follow from it, so a new filter is added only here.
"""

from datetime import datetime
from typing import Annotated, Any, Literal, get_args, get_origin

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

LookupType = Literal["place", "hashtag", "person"]
Id = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


# What users send


class LookupQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: Text = Field(description="Text to look for")
    types: list[LookupType] = Field([], description="Only return these types. Repeatable.")


class SearchFilters(BaseModel):
    """The ids and filters. GUESS: `media` is an example until we have explored Chirp."""

    model_config = ConfigDict(extra="forbid")

    place_id: list[Id] = Field([], description="Posts from these places. Repeatable.")
    hashtag_id: list[Id] = Field([], description="Posts with these hashtags. Repeatable.")
    person_id: list[Id] = Field([], description="Posts by these people. Repeatable.")
    media: Literal["photo", "video"] | None = Field(None, description="Only this kind of media")


class SearchQuery(SearchFilters):
    limit: int | None = Field(None, ge=1, le=50, description="Posts per page (default 20)")
    cursor: str | None = Field(
        None, max_length=4000, description="next_cursor from the previous page. Send it alone."
    )


# What users get back


class Ref(BaseModel):
    id: str
    name: str


class LookupItem(BaseModel):
    type: LookupType
    id: str
    name: str


class Post(BaseModel):
    id: str
    text: str
    created_at: datetime
    author: Ref
    place: Ref | None
    hashtags: list[Ref]
    media: str | None


class SearchParameter(BaseModel):
    name: str
    type: Literal["id", "choice", "text", "number"]
    multiple: bool
    values: list[str] | None
    description: str


class FilterOptions(BaseModel):
    lookup_types: list[str]
    search_parameters: list[SearchParameter]


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    upstream: Literal["fake", "chirp"]
    key_configured: bool
    proxies_total: int
    proxies_resting: int


class Page(BaseModel):
    next_cursor: str | None
    has_more: bool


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
    else:
        kind = "number" if options[0] in (int, float) else "text"
    return SearchParameter(
        name=name, type=kind, multiple=multiple, values=values or None, description=description
    )
