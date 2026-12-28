"""Fetch web pages over the computer's internet connection."""

from __future__ import annotations

import http.client
import ssl
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

import certifi


class WebError(OSError):
    """The page could not be fetched."""


@dataclass(frozen=True)
class Page:
    status: int
    url: str  # After any redirects.
    body: bytes
    sent_to: str = ""  # Where it wanted to redirect us, if that was not followed.
    cookies: dict[str, str] = field(default_factory=dict)  # Those it set just now.

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


# The address to ask from; nothing for the usual one. If only chosen apps use the VPN, what we
# ask while connected must still go through it.
source = ""


class _Handler(urllib.request.HTTPSHandler):
    def __init__(self, context: ssl.SSLContext, address: str):
        super().__init__(context=context)
        self._ours, self._address = context, address

    def https_open(self, request):
        address = source or self._address
        return self.do_open(
            http.client.HTTPSConnection,
            request,
            context=self._ours,
            source_address=(address, 0) if address else None,
        )


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # The answer that wants to send us on is what the caller gets.


@lru_cache(maxsize=4)
def _opener(follow: bool = True, address: str = "") -> urllib.request.OpenerDirector:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()  # Includes any certificate added by antivirus software.
    context.load_verify_locations(certifi.where())
    return urllib.request.build_opener(_Handler(context, address), *([] if follow else [_Stay]))


def get(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 15,
    enough: Callable[[bytearray], object] | None = None,
    limit: int = 50_000_000,
    data: bytes | None = None,
    follow: bool = True,
    method: str | None = None,
    ipv4: bool = False,
) -> Page:
    """Fetch a page, or send ``data`` if there is any. Reading stops early
    once ``enough(body)`` is true. Without ``follow``, the page's ``sent_to`` says where it
    would have sent us on. With ``ipv4``, the website sees our address of that kind.
    """
    request = urllib.request.Request(
        url,
        data,
        headers={"User-Agent": "ImmersionVPN", "Accept-Encoding": "gzip", **(headers or {})},
        method=method,
    )
    try:
        try:
            response = _opener(follow, "0.0.0.0" if ipv4 else "").open(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            response = error  # Still a page, with a status the caller may want.
        with response:
            unzip = zlib.decompressobj(31) if response.headers.get("Content-Encoding") == "gzip" else None
            body = bytearray()
            while data := response.read1(65536):
                body += unzip.decompress(data) if unzip else data
                if (enough and enough(body)) or len(body) > limit:
                    break
            cookies = dict(
                item.partition(";")[0].strip().split("=", 1)
                for item in response.headers.get_all("Set-Cookie", ())
                if "=" in item.partition(";")[0]
            )
            return Page(
                response.status,
                response.url,
                bytes(body),
                "" if follow else response.headers.get("Location") or "",
                cookies,
            )
    except (OSError, http.client.HTTPException, zlib.error) as error:
        raise WebError(str(error)) from error
