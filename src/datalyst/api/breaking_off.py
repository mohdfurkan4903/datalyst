"""A reply that fails after its first parts were sent. Its status can't change any more:
only breaking off the connection tells the browser that it isn't complete. The
framework's middleware would end it like any other."""

from collections.abc import AsyncIterable, AsyncIterator, Generator

from fastapi import Request
from starlette.concurrency import iterate_in_threadpool

from datalyst.core.exceptions import DatalystError


async def while_heard(
    parts: Generator[bytes], request: Request
) -> AsyncIterator[bytes]:
    """Ends early when nobody listens any more: the framework only stops asking."""
    try:
        async for part in iterate_in_threadpool(parts):
            if await request.is_disconnected():
                return
            yield part
    except DatalystError as error:
        request.state.failure = error
    finally:
        parts.close()


async def break_off_if_failed(
    parts: AsyncIterable[bytes], request: Request
) -> AsyncIterator[bytes]:
    async for part in parts:
        yield part
    failure = getattr(request.state, "failure", None)
    if failure is not None:
        raise failure
