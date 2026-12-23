# Models
<!-- agent-hint
covers: fields of the result types
source: pyheartradio/models.py
generated: no
verify: python ../.github/scripts/check_examples.py
see: index.md
-->

The results are dataclasses. `dataclasses.asdict()` turns one into a dictionary. Each has `to_external_ids()` and `to_signals()`, see [metadatarr](metadatarr.md). `SearchResults` has neither.

## Station

| Field | Type | Content |
| :--- | :--- | :--- |
| `id` | `int` | station id |
| `title` | `str` | name |
| `description` | `str` | description, or `""` |
| `image` | `str` | logo address |
| `stream` | `str` | one stream address |
| `streams` | `Dict[str, str]` | all addresses, by format name |

`stream` is the first of `shoutcast_stream`, `secure_shoutcast_stream`, `stw_stream`, `mp3`, `aac` and `hls_stream` that the station has, else the first of `streams`. A search result with no stream is left out.

## NowPlaying

| Field | Type | Content |
| :--- | :--- | :--- |
| `station_id` | `int` | the id that you gave |
| `title`, `artist`, `album`, `image` | `str` | `""` when the reply has none |
| `duration` | `Optional[int]` | seconds, or `None` |

## Podcast

| Field | Type |
| :--- | :--- |
| `id` | `int` |
| `title`, `description`, `image` | `str` |

## PodcastEpisode

| Field | Type | Content |
| :--- | :--- | :--- |
| `id`, `podcast_id` | `int` | the client sets `podcast_id` |
| `title`, `description`, `image` | `str` | |
| `duration` | `Optional[int]` | seconds, or `None` |
| `stream` | `str` | audio address, or `""` |

## Track

| Field | Type |
| :--- | :--- |
| `id` | `int` |
| `title`, `artist`, `album`, `image` | `str` |
| `artist_id`, `album_id` | `Optional[int]` |

The API gives no stream address for a track.

## Album

| Field | Type |
| :--- | :--- |
| `id` | `Optional[int]` |
| `title`, `artist`, `image` | `str` |
| `artist_id`, `year`, `track_count` | `Optional[int]` |

## Artist

| Field | Type | Content |
| :--- | :--- | :--- |
| `id` | `int` | artist id |
| `title`, `image` | `str` | name and image |
| `albums`, `tracks`, `related_artists` | `List[dict]` | the entries of the profile reply, not converted |

The keys of these dictionaries vary. `search()` gives these three lists empty.

## Playlist

| Field | Type | Content |
| :--- | :--- | :--- |
| `id` | `int` | playlist id |
| `title`, `description`, `image` | `str` | |
| `url` | `str` | web page of the playlist |

## SearchResults

| Field | Type | Content |
| :--- | :--- | :--- |
| `query` | `str` | the query |
| `stations`, `podcasts`, `artists`, `tracks`, `playlists` | list | the results |
| `failed` | `List[int]` | ids of the stations whose detail request failed |

The object is false when the five lists are empty.

## Example

```python
from dataclasses import asdict

from pyheartradio.models import PodcastEpisode

episode = PodcastEpisode(id=9, title="Example", podcast_id=4, duration=60)
print(asdict(episode)["duration"])
print(episode.to_external_ids())
print(episode.to_signals())
```

```text
60
{'iheart_episode_id': '9', 'iheart_podcast_id': '4'}
{'title': 'Example', 'medium': 'podcast', 'duration': 60}
```

---
[← Prev](quickstart.md) · [Home](index.md) · [Next →](methods.md)
