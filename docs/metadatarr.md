# metadatarr
<!-- agent-hint
covers: external ids, signals and metadatarr
source: pyheartradio/models.py
generated: no
verify: python ../.github/scripts/check_examples.py
see: index.md
-->

The models give dictionaries for [`mediavocab`](https://github.com/OpenVoiceOS/mediavocab), which [metadatarr](https://github.com/LeMetadatarr/metadatarr) uses. Install `mediavocab` and `metadatarr` for the examples that import them.

## External ids

| Model | Keys of `to_external_ids()` |
| :--- | :--- |
| `Station` | `iheart_station_id`, `stream_url` |
| `NowPlaying` | `iheart_station_id` |
| `Podcast` | `iheart_podcast_id` |
| `PodcastEpisode` | `iheart_episode_id`, `iheart_podcast_id`, `stream_url` |
| `Track` | `iheart_track_id`, `iheart_artist_id` |
| `Album` | `iheart_album_id`, `iheart_artist_id` |
| `Artist` | `iheart_artist_id` |
| `Playlist` | `iheart_playlist_id` |

A key without a value is not there. `ExternalIds.streams` makes a `radio` stream from `stream_url`.

```py
from mediavocab.models import ExternalIds
from pyheartradio.models import Station

station = Station(id=1, title="Example FM", stream="https://cdn.example/live.aac")
ids = ExternalIds.from_dict(station.to_external_ids())
for stream in ids.streams:
    print(stream.platform, stream.url)   # radio https://cdn.example/live.aac
```

## Signals

`to_signals()` returns `title` (not always for `NowPlaying`) and `medium`: `radio`, `podcast` or `music`. It adds `artist`, `album`, `duration` or `year` when the model has them.

`mediavocab.models.signals.Signals` accepts no `album` and no `duration`. For a `Track`, a `NowPlaying` or a `PodcastEpisode` that has one, `Signals(**model.to_signals())` raises a validation error. Remove these keys first:

```py
from mediavocab.models.signals import Signals
from pyheartradio.models import Track

track = Track(id=5, title="Example Song", artist="Example Artist", album="Example Album")
keys = {k: v for k, v in track.to_signals().items() if k not in ("album", "duration")}
print(Signals(**keys).artist)   # Example Artist
```

## A match for metadatarr

`consolidate` joins matches of providers and sends no request.

```py
from mediavocab.models import ExternalIds
from mediavocab.models.signals import Signals
from metadatarr.resolve.base import ProviderMatch, consolidate
from metadatarr.resolve.entities import EntityRole, ProviderEntity
from pyheartradio.models import Artist

artist = Artist(id=100, title="Example Artist")
signals = Signals(**artist.to_signals())
ids = ExternalIds.from_dict(artist.to_external_ids())
match = ProviderMatch(
    provider="iheart", confidence=0.7, signals=signals, external_ids=ids,
    relations={EntityRole.ARTIST: [ProviderEntity(role=EntityRole.ARTIST, name=artist.title,
                                                  external_ids=ids)]})
print(consolidate([match], signals).external_ids)
```

`metadatarr.resolve.base.resolve(signals)` asks the providers of metadatarr for more ids. It sends requests to their sites.

An iHeartRadio station or podcast fits `EntityRole.CHANNEL`, and an artist fits `EntityRole.ARTIST`.

---
[← Prev](errors.md) · [Home](index.md) · [Next →](advanced.md)
