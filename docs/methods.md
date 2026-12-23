# Methods
<!-- agent-hint
covers: arguments, results and requests of each call
source: pyheartradio/__init__.py
generated: no
verify: python ../.github/scripts/check_examples.py
see: index.md
-->

`IHeartRadio(timeout=10, max_workers=6)`: `timeout` is the limit of one request in seconds, `max_workers` the number of detail requests at one time. All calls below send requests to iheart.com.

## Searches

`max_results` is 10 by default.

| Method | Returns | Requests |
| :--- | :--- | :--- |
| `search_stations(search_term, max_results=10)` | iterator of `Station` | one, and one for each result |
| `search_podcast(search_term, max_results=10)` | iterator of `Podcast` | one |
| `search_track(search_term, max_results=10)` | iterator of `Track` | one |
| `search_artist(search_term, max_results=10)` | iterator of `Artist` with albums, tracks and related artists | one, and one for each result |
| `search_playlist(search_term, max_results=10)` | iterator of `Playlist` | one |
| `search(query, max_results=10)` | `SearchResults` | one, and one for each station |

`search` asks for `max_results` of each type. Its artists have `id`, `title` and `image` only. Use `search_artist` for the profiles.

An iterator sends nothing until you read the first item.

## Lookups

| Method | Returns | When there is nothing |
| :--- | :--- | :--- |
| `get_now_playing(station_id)` | `NowPlaying` | `None` (HTTP 204 or 410) |
| `get_track(track_id)` | `Track` | `None` |
| `get_artist_albums(artist_id)` | iterator of `Album` | empty |
| `get_similar_artists(artist_id)` | iterator of `Artist` | empty |
| `get_podcast_episodes(podcast_id, max_results=None)` | iterator of `PodcastEpisode` | empty |

`get_track` with an id out of the range of the API raises `requests.HTTPError` (HTTP 400).

`get_podcast_episodes` gives all episodes, or `max_results` of them. It asks for one page of 20 episodes when the iterator reaches it, and then for the stream address of each episode of the page. A podcast of 500 episodes takes 525 requests. Set `max_results`, or stop the loop, to send fewer.

See [Errors](errors.md) for the failures.

---
[← Prev](models.md) · [Home](index.md) · [Next →](errors.md)
