"""Bounded retries for read-only GitHub update traffic; never retry mutations."""

import asyncio
import ssl
from time import sleep as sleep

import httpx

async_sleep = asyncio.sleep
RETRY_DELAYS = (2, 5)


def transient_connection_error(error):
    if not isinstance(
        error, (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError, TimeoutError)
    ):
        return False
    # Certificate/TLS failures require attention, not retries or relaxed verification.
    cause, seen = error, set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if (isinstance(cause, ssl.SSLError)
                and not isinstance(cause, (ssl.SSLWantReadError, ssl.SSLWantWriteError, ssl.SSLEOFError))):
            return False
        cause = cause.__cause__ or cause.__context__
    return True


def retry_delay(error, attempt):
    if attempt < len(RETRY_DELAYS) and transient_connection_error(error):
        return RETRY_DELAYS[attempt]
    return None


async def get(client, url):
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            return await asyncio.wait_for(client.get(url), timeout=45)
        except (httpx.HTTPError, TimeoutError) as exc:
            delay = retry_delay(exc, attempt)
            if delay is None:
                raise
            await async_sleep(delay)
