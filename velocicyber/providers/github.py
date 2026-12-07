"""Bounded retries for read-only GitHub update traffic; never retry mutations."""

import asyncio
import ssl
from time import sleep as sleep

import httpx

async_sleep = asyncio.sleep
RETRY_DELAYS = (2, 5)


def retry_delay(error, attempt):
    if attempt >= len(RETRY_DELAYS) or not isinstance(
        error, (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError, TimeoutError)
    ):
        return None
    # Certificate/TLS failures require attention, not retries or relaxed verification.
    cause, seen = error, set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if (isinstance(cause, ssl.SSLError)
                and not isinstance(cause, (ssl.SSLWantReadError, ssl.SSLWantWriteError, ssl.SSLEOFError))):
            return None
        cause = cause.__cause__ or cause.__context__
    return RETRY_DELAYS[attempt]


async def get(client, url):
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            return await asyncio.wait_for(client.get(url), timeout=45)
        except (httpx.HTTPError, TimeoutError) as exc:
            delay = retry_delay(exc, attempt)
            if delay is None:
                raise
            await async_sleep(delay)
