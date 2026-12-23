# Quickstart
<!-- agent-hint
covers: install, first calls, example without requests
source: pyheartradio/__init__.py
generated: no
verify: python ../.github/scripts/check_examples.py
see: index.md
-->

## Install

The package needs Python 3.11 or later. Give `--prerelease=allow`: without it you get 0.1.0, which is older than these pages.

```bash
uv venv
source .venv/bin/activate
uv pip install --prerelease=allow pyheartradio
```

You need no key and no account. You are responsible for the terms of iHeartRadio.

## First call

This example sends requests to iheart.com.

```py
from pyheartradio import IHeartRadio

client = IHeartRadio()
for station in client.search_stations("jazz", max_results=3):
    print(station.title, station.stream)
```

Give `station.stream` to a media player.

## Without requests

The client sends each request through `client.session`. This session answers from made-up replies, so the example runs offline.

```python
import json

import requests

from pyheartradio import IHeartRadio


class MadeUpReplies:
    replies = {
        "search/all": {"results": {"stations": [{"id": 1, "name": "Example FM"}]}},
        "liveStations/1": {"hits": [{"description": "Made-up station", "logo": "https://cdn.example/logo.png",
                                     "streams": {"hls_stream": "https://cdn.example/live.m3u8",
                                                 "shoutcast_stream": "https://cdn.example/live.aac"}}]},
        "currentTrackMeta": {"title": "Example Song", "artist": "Example Artist"},
    }

    def get(self, url, params=None, timeout=None):
        response = requests.Response()
        response.status_code = 200
        body = next(reply for end, reply in self.replies.items() if url.endswith(end))
        response._content = json.dumps(body).encode()
        return response


client = IHeartRadio()
client.session = MadeUpReplies()

station = next(client.search_stations("example"))
print(station.title, station.stream)

playing = client.get_now_playing(station.id)
if playing is not None:
    print(playing.artist, "-", playing.title)
```

```text
Example FM https://cdn.example/live.aac
Example Artist - Example Song
```

## One result

A search returns an iterator. `next()` with a default does not raise when there is no result.

```py
station = next(client.search_stations("WNYC", max_results=1), None)
```

## More calls

```py
for podcast in client.search_podcast("radiolab", max_results=1):
    for episode in client.get_podcast_episodes(podcast.id, max_results=5):
        print(episode.title, episode.stream)
```

The scripts in [`examples/`](../examples/) send requests to iheart.com.

---
[← Prev](index.md) · [Home](index.md) · [Next →](models.md)
