# pyheartradio

A Python client for the iHeartRadio API: search radio stations, podcasts, artists, tracks and playlists, and get the stream addresses of stations and podcast episodes. It needs no key.

## Install

Python 3.11 or later:

```bash
uv venv
source .venv/bin/activate
uv pip install --prerelease=allow pyheartradio
```

## Use

This example sends requests to iheart.com.

```py
from pyheartradio import IHeartRadio

client = IHeartRadio()
for station in client.search_stations("jazz", max_results=3):
    print(station.title, station.stream)
```

You are responsible for the terms of iHeartRadio.

## Documentation

See [docs/index.md](docs/index.md). Scripts are in [examples/](examples/).

## License

Apache-2.0
