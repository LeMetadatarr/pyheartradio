# Errors
<!-- agent-hint
covers: the error classes of pyheartradio and what each call raises, by version
source: pyheartradio/errors.py, pyheartradio/__init__.py
generated: no
verify: python ../.github/scripts/check_examples.py
see: index.md
-->

An empty result means that iHeartRadio answered and has nothing. A failure raises a subclass of `pyheartradio.IHeartRadioError`, which is a subclass of `RuntimeError`.

## Classes

| Class | When | Attributes | Also caught as |
| :--- | :--- | :--- | :--- |
| `NotFound` | 404, not a web page, for a call with an ID | `status`, `retry_after`, `response` | `requests.HTTPError` |
| `Unavailable` | Time limit, connection, 429, 5xx, a block page, any other error status | `status`, `retry_after`, `response` | The `requests` error |
| `AccessDenied` | 401 or 403 that is not a web page. Subclass of `Unavailable` | As `Unavailable` | `requests.HTTPError` |
| `UnreadableReply` | A reply that is not readable JSON, or not of the layout that the call reads | `status`, `response` | `RuntimeError`; `requests.JSONDecodeError` for a reply that is not JSON; the error of the reading, such as `KeyError` |

The error of `requests` is also the `__cause__`. `status` is `None` when there is no reply. On `UnreadableReply`, `status` and `response` are set for a reply that is not readable JSON, and are `None` for a wrong layout.

The calls with an ID are `get_now_playing`, `get_track`, `get_artist_albums`, `get_similar_artists` and `get_podcast_episodes`. A 404 raises `Unavailable` for a search, for a detail request, for a later page of episodes, and when it is a web page. `retry_after` is `None` when the reply gives no wait.

A malformed URL or header raises the error of `requests`, such as `requests.exceptions.InvalidURL`, and not an error of this package.

`get_track` gives `None` when the API has no track with the ID. `get_now_playing` gives `None` for HTTP 204 and 410.

A result that cannot be read is skipped with a warning. When no result of a list can be read, the call raises `UnreadableReply`. When a detail request of a search or of a page fails and no other one gives a result, the first error is raised. `search()` is different for its station details: it raises the first error when every one of them fails. When only some fail, it gives the other results, and `SearchResults.failed` holds the IDs of the stations that failed. When one fails and the search has no other result at all, it raises too.

Each request can wait up to two times 60 seconds after a 429, and a call that sends several requests can wait more. A 429 that a hook of the session raises is not sent again.

A page of episodes with no readable episode is passed over with a warning when a next page follows, or when it is the last page and episodes came before. Two such pages in a row raise. A list that passed over such a page and gave no episode raises at its end.

The fields of an artist profile vary. A profile is refused only when it is no record, or when it holds an error and no data.

## By version

| Case | 0.1.2a1 and earlier | 0.1.3a1 and 0.1.3a2 | 0.1.3a3 and later |
| :--- | :--- | :--- | :--- |
| Error status | `requests.HTTPError` | `requests.HTTPError` | `NotFound`, `Unavailable` or `AccessDenied` |
| Network failure or time limit | `requests` error | `requests` error | `Unavailable` |
| Reply that is not JSON | `requests.JSONDecodeError` | `requests.JSONDecodeError` | `UnreadableReply` |
| Reply without its result list | Empty result | `IHeartRadioError` | `UnreadableReply` |
| Station detail without its data, or an error reply for a detail | Empty field or no station | Empty field or no station | `UnreadableReply` when all are so, else skipped |
| Artist profile or episode detail that is `{}` | Empty fields | Empty fields | Empty fields |
| 429 with `Retry-After` of 60 s or less | `requests.HTTPError` | `requests.HTTPError` | Waits and asks again, three attempts in total |
| Result that cannot be read | `KeyError` or other | `KeyError` or other | Skipped with a warning |

## Example

```python
import requests
from pyheartradio import IHeartRadio, NotFound, Unavailable


def missing(url, **kwargs):
    response = requests.Response()
    response.status_code = 404
    return response


client = IHeartRadio()
client.session.get = missing
try:
    client.get_track(1)
except NotFound as error:
    print("no such item", error.response.status_code)
except Unavailable as error:
    print("try later", error.status)
```

```text
no such item 404
```

---
[← Prev](methods.md) · [Home](index.md) · [Next →](metadatarr.md)
