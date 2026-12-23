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

    status, retry_after = 404, None

    def __init__(self, message: str, *, response=None):
        # before Python 3.14 RuntimeError.__init__ takes no keyword
        Exception.__init__(self, message)
        self.response, self.request = response, getattr(response, "request", None)


class Unavailable(IHeartRadioError, requests.RequestException):
    """No usable answer: time limit, connection, 429, 5xx or a block page."""

    def __init__(self, message: str, *, status: Optional[int] = None,
                 retry_after: Optional[float] = None, response=None, request=None):
        Exception.__init__(self, message)
        self.status, self.retry_after = status, retry_after
        self.response = response
        self.request = getattr(response, "request", None) if request is None else request


class AccessDenied(Unavailable):
    """HTTP 401 or 403 without a block page."""


class UnreadableReply(IHeartRadioError):
    """The reply cannot be read."""

    status, retry_after = None, None

    def __init__(self, message: str, *, response=None):
        Exception.__init__(self, message)
        self.response, self.request = response, getattr(response, "request", None)
        if response is not None:
            self.status = getattr(response, "status_code", None)

    def __str__(self) -> str:
        # not the quoted text of a KeyError that is mixed in
        return self.args[0]


def _restore(kind: type, error: type, args: tuple) -> BaseException:
    """An unpickled error of the class that :func:`also` makes."""
    return also(kind, error)(*args)


@lru_cache(maxsize=None)
def also(kind: type, error: type) -> type:
    """*kind* as a subclass of *error* too, so ``except error`` catches it."""
    # a class made here is not joined a second time: it could not be pickled
    if "_joined" in error.__dict__:
        return also(kind, error.__dict__["_joined"])

    def reduce(self):
        state = dict(self.__dict__)
        for name in ("errno", "strerror"):  # not in __dict__
            if getattr(self, name, None) is not None:
                state[name] = getattr(self, name)
        return _restore, (kind, error, self.args), state

    try:
        return type(kind.__name__, (kind, error), {"__reduce__": reduce, "_joined": error})
    except TypeError:  # Python cannot join the two classes
        return kind


def request_failed(url: str, exc: OSError) -> Unavailable:
    """The error for a request that got no usable reply."""
    reply = getattr(exc, "response", None)
    status = getattr(reply, "status_code", None)
    # curl_cffi gives 0 for no reply and 200 for a reply that was cut
    error = also(Unavailable, type(exc))(
        f"{url}: {type(exc).__name__}", request=getattr(exc, "request", None), response=reply,
        status=status if isinstance(status, int) and status >= 300 else None)
    for name in ("errno", "strerror", "code"):
        if getattr(exc, name, None) is not None:
            setattr(error, name, getattr(exc, name))
    return error


def refused(url: str, response, exc: OSError, retry_after: Optional[float],
            item: bool) -> IHeartRadioError:
    """The error for an HTTP error status. A 404 for *item* says that the
    item does not exist."""
    status = getattr(response, "status_code", None)
    # curl_cffi: 0 for no reply, 200 for a reply that was cut
    if isinstance(status, int) and status < 400:
        return request_failed(url, exc)
    message = f"{url}: HTTP {status}"
    html = "html" in (getattr(response, "headers", None) or {}).get("Content-Type", "")
    if status == 404 and item and not html:
        error = also(NotFound, type(exc))(message, response=response)
    else:
        denied = status in (401, 403) and not html
        error = also(AccessDenied if denied else Unavailable, type(exc))(
            message, status=status, response=response, retry_after=retry_after)
    if getattr(exc, "code", None) is not None:
        error.code = exc.code
    return error


def not_json(url: str, response, exc: Exception) -> UnreadableReply:
    """The error for a reply that cannot be read as JSON."""
    error = also(UnreadableReply, type(exc))(f"{url}: the reply is not readable JSON",
                                             response=response)
    # what a JSONDecodeError tells a caller
    for name in ("msg", "doc", "pos", "lineno", "colno"):
        if hasattr(exc, name):
            setattr(error, name, getattr(exc, name))
    return error
