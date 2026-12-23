"""The errors of this package.

Each error is also the error that a caller caught before: that of ``requests``
for no reply, an error status or a page that is not JSON.
"""
from functools import lru_cache
from typing import Optional

import requests


class IHeartRadioError(RuntimeError):
    """Base class of every error that this package raises."""


class NotFound(IHeartRadioError, requests.HTTPError):
    """iHeartRadio answered that the item does not exist."""

    def __init__(self, message: str, *, response=None, request=None):
        # before Python 3.14 RuntimeError.__init__ takes no keyword
        Exception.__init__(self, message)
        self.response, self.request = response, request


class Unavailable(IHeartRadioError, requests.RequestException):
    """No usable answer: time limit, connection, 429, 5xx or a block page."""

    def __init__(self, message: str, *, status: Optional[int] = None,
                 retry_after: Optional[float] = None, response=None, request=None):
        Exception.__init__(self, message)
        self.status, self.retry_after = status, retry_after
        self.response, self.request = response, request


class AccessDenied(Unavailable):
    """HTTP 401 or 403 without a block page."""


class UnreadableReply(IHeartRadioError):
    """The reply cannot be read."""

    def __init__(self, message: str):
        Exception.__init__(self, message)


def _restore(kind: type, error: type, args: tuple) -> BaseException:
    """An unpickled error of the class that :func:`also` makes."""
    return also(kind, error)(*args)


@lru_cache(maxsize=None)
def also(kind: type, error: type) -> type:
    """*kind* as a subclass of *error* too, so ``except error`` catches it."""
    def reduce(self):
        return _restore, (kind, error, self.args), self.__dict__

    return type(kind.__name__, (kind, error), {"__reduce__": reduce})


def request_failed(url: str, exc: OSError) -> Unavailable:
    """The error for a request that got no reply."""
    return also(Unavailable, type(exc))(f"{url}: {type(exc).__name__}",
                                        request=getattr(exc, "request", None))


def refused(url: str, response, exc: OSError, retry_after: Optional[float],
            item: bool) -> IHeartRadioError:
    """The error for an HTTP error status. A 404 for *item* says that the
    item does not exist."""
    status = response.status_code
    message = f"{url}: HTTP {status}"
    if status == 404 and item:
        return also(NotFound, type(exc))(message, response=response)
    denied = status in (401, 403) and "html" not in response.headers.get("Content-Type", "")
    return also(AccessDenied if denied else Unavailable, type(exc))(
        message, status=status, response=response, retry_after=retry_after)


def not_json(url: str, exc: ValueError) -> UnreadableReply:
    """The error for a reply that is not JSON."""
    error = also(UnreadableReply, type(exc))(f"{url}: the reply is not JSON")
    # what a JSONDecodeError tells a caller
    for name in ("msg", "doc", "pos", "lineno", "colno"):
        if hasattr(exc, name):
            setattr(error, name, getattr(exc, name))
    return error
