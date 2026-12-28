"""Makes our requests look like the browser that DEVICE in botcheck.py describes.

Chirp scores every request (`x-edge-score`). With Python's own connection or headers the score is
low, and the answers have empty names and ids of 0. Chrome's TLS handshake and headers are both
needed; one without the other did not help.
"""

import httpx
from curl_cffi import AsyncSession, CurlError, CurlHttpVersion

ORIGIN = "https://chirp.clerix.io"
HEADERS = {
    "accept": "*/*",
    "accept-language": "he-IL,he;q=0.9,en-US;q=0.8,en;q=0.7",
    "referer": f"{ORIGIN}/",
    "sec-ch-ua": '"Google Chrome";v="159", "Not/A)Brand";v="8", "Chromium";v="159"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"macOS"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
    "user-agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
    ),
}
# curl writes these itself, and has already unpacked the answer.
CURL_SENDS = {"host", "connection", "content-length", "accept-encoding"}
CURL_HANDLED = {"content-encoding", "content-length", "transfer-encoding"}


class ChromeTransport(httpx.AsyncBaseTransport):
    """Lets httpx send its requests through curl_cffi, which connects the way Chrome does."""

    def __init__(self, proxy: str | None, timeout: float):
        self._options = {"proxy": proxy, "timeout": timeout}
        self._session: AsyncSession | None = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self._session is None:
            self._session = AsyncSession(
                impersonate="chrome",
                default_headers=False,
                http_version=CurlHttpVersion.V1_1,
                trust_env=False,
                allow_redirects=False,
                **self._options,
            )
        sent = {k: v for k, v in request.headers.items() if k not in CURL_SENDS}
        if request.method == "POST":
            sent["origin"] = ORIGIN
        body = await request.aread()
        try:
            answer = await self._session.request(
                request.method, str(request.url), headers=sent, data=body or None
            )
        except CurlError as e:
            # The message is left out because it can contain the proxy's address.
            raise httpx.TransportError(f"curl error {e.code}", request=request) from None
        got = [(k, v) for k, v in answer.headers.multi_items() if k.lower() not in CURL_HANDLED]
        return httpx.Response(answer.status_code, headers=got, content=answer.content)

    async def aclose(self) -> None:
        if self._session is not None:
            await self._session.close()
