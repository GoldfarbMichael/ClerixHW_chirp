"""Starts the app and defines the endpoints."""

from contextlib import asynccontextmanager
from typing import Annotated, get_origin

from fastapi import Depends, FastAPI, Query, Request
from pydantic import BaseModel

from app.chirp import botcheck
from app.chirp.client import ChirpClient, TransportFactory
from app.config import Settings
from app.errors import InvalidRequest, install_error_handlers
from app.lookup import LookupService
from app.models import (
    ErrorReply,
    FilterOptions,
    Health,
    LookupItem,
    LookupQuery,
    Meta,
    Post,
    Reply,
    SearchQuery,
    filter_options,
)
from app.search import SearchService


def no_repeats(model: type[BaseModel]):
    """Reject `place_id=1&place_id=2`. FastAPI would silently keep only the last one."""
    single = {n for n, f in model.model_fields.items() if get_origin(f.annotation) is not list}

    def check(request: Request) -> None:
        for name in sorted(single):
            if len(request.query_params.getlist(name)) > 1:
                raise InvalidRequest(f"{name}: takes only one value")

    return Depends(check)


def create_app(
    # Only the tests use the parameters
    settings: Settings | None = None,
    transport_for: TransportFactory | None = None,
    bot_check=botcheck,
) -> FastAPI:
    settings = settings or Settings()
    chirp = ChirpClient(settings, transport_for, bot_check)
    lookups = LookupService(chirp, settings)
    searches = SearchService(chirp, settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await chirp.close()

    app = FastAPI(
        title="Chirp API",
        version="1.0.0",
        description="Find places, hashtags and people on Chirp, then search their posts.",
        lifespan=lifespan,
        responses={"4XX": {"model": ErrorReply}, "5XX": {"model": ErrorReply}},
    )
    install_error_handlers(app)

    @app.get("/v1/lookup", dependencies=[no_repeats(LookupQuery)])
    async def lookup(query: Annotated[LookupQuery, Query()]) -> Reply[list[LookupItem]]:
        """Text in, matching places, hashtags and people out, with their ids."""
        items, cached = await lookups.run(query)
        return Reply(data=items, meta=Meta(cached=cached))

    @app.get("/v1/search", dependencies=[no_repeats(SearchQuery)])
    async def search(query: Annotated[SearchQuery, Query()]) -> Reply[list[Post]]:
        """Ids and filters in, one page of matching posts out."""
        (posts, page), cached = await searches.run(query)
        return Reply(data=posts, page=page, meta=Meta(cached=cached))

    @app.get("/v1/filterOptions")
    async def options() -> Reply[FilterOptions]:
        """Every lookup type and search parameter. It does not filter anything itself."""
        return Reply(data=filter_options())

    @app.get("/health")
    async def health() -> Reply[Health]:
        """Whether the key is set and how many proxies are usable. It does not call Chirp."""
        proxies = chirp.pool.proxies
        resting = sum(p.is_resting for p in proxies)
        key_configured = bool(settings.tester_key.get_secret_value())
        ready = resting < len(proxies) and (key_configured or bot_check is not botcheck)
        return Reply(
            data=Health(
                status="ok" if ready else "degraded",
                key_configured=key_configured,
                proxies_total=len(proxies),
                proxies_resting=resting,
            )
        )

    return app
