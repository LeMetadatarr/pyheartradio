# Session and requests
<!-- agent-hint
covers: session, retries, proxies, parallel requests
source: pyheartradio/__init__.py
generated: no
verify: python ../.github/scripts/check_examples.py
see: index.md
-->

## Parallel requests

`search_stations`, `search_artist`, `search` and each page of `get_podcast_episodes` send their detail requests in up to `max_workers` threads, all with `client.session`. `max_workers=1` sends one after the other.

`search_stations` and `search_artist` send all detail requests before they give the first item, so a `break` saves no request. Lower `max_results` for that.

A failed detail request is logged and its result is left out. See [Errors](errors.md).

## Waits

After a 429 with a `Retry-After` of 60 seconds or less, a request waits and is sent again, three attempts in total. A 429 that a hook of the session raises is not sent again.

## Session

`client.session` is a `requests.Session`. Change it, or assign another object with the same `get` method.

```py
from requests.adapters import HTTPAdapter, Retry
from pyheartradio import IHeartRadio

client = IHeartRadio(timeout=5)
client.session.mount("https://", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=0.5)))
client.session.proxies = {"https": "http://proxy.example.com:8080"}
client.session.headers.update({"User-Agent": "MyApp/1.0"})
```

A cache is such an object too, for example `requests_cache.CachedSession` of the `requests-cache` package:

```py
import requests_cache

client.session = requests_cache.CachedSession("iheart", expire_after=3600)
```

`client.session.close()` closes the connections.

---
[← Prev](metadatarr.md) · [Home](index.md)
