import logging
import reprlib
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Iterator, List, Optional

import requests

from pyheartradio.errors import (
    AccessDenied,
    IHeartRadioError,
    NotFound,
    Unavailable,
    UnreadableReply,
    also,
    not_json,
    refused,
    request_failed,
)
from pyheartradio.models import (
    Album,
    Artist,
    NowPlaying,
    Playlist,
    Podcast,
    PodcastEpisode,
    SearchResults,
    Station,
    Track,
)

_DEFAULT_MAX_RESULTS = 10
_DEFAULT_MAX_WORKERS = 6

# Preferred stream format order — first match wins. Callers that need a
# specific format should inspect Station.streams directly.
_STREAM_FORMAT_PREFERENCE = (
    "shoutcast_stream",
    "secure_shoutcast_stream",
    "stw_stream",
    "mp3",
    "aac",
    "hls_stream",
)

LOG = logging.getLogger(__name__)

#: A 429 that asks for a longer wait than this raises at once.
MAX_RETRY_WAIT = 60.0
_ATTEMPTS = 3


def _listed(data, *keys) -> list:
    """The list under the first of *keys* that *data* holds."""
    for key in keys:
        if isinstance(data, dict) and isinstance(data.get(key), list):
            return data[key]
    raise UnreadableReply(f"no {keys[0]!r} list in the reply: {reprlib.repr(data)}")


def _record(raw) -> dict:
    """A search result that has an ID."""
    if not isinstance(raw, dict):
        raw["id"]  # TypeError, as the model would raise
        raise TypeError("the result is no record")
    if isinstance(raw["id"], (dict, list)):  # KeyError or TypeError for another value
        raise TypeError("the id is not a value")
    return raw


def _built(raws: list, build) -> list:
    """``build(raw)`` for each of *raws*; one that cannot be read is skipped."""
    built, error = [], None
    for raw in raws:
        try:
            built.append(build(raw))
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as exc:
            error = exc
            LOG.warning("skipped a result that cannot be read (%r): %s", exc, reprlib.repr(raw))
    if error is not None and not built:
        raise also(UnreadableReply, type(error))(f"no result of the reply can be read: {error!r}") from error
    return built


def _retry_after(response) -> Optional[float]:
    """The ``Retry-After`` of *response* in seconds, given as such or as a date."""
    value = (getattr(response, "headers", None) or {}).get("Retry-After")
    if value is None:
        return None
    value = str(value).strip()  # a reply of the caller can hold a number
    if value.isdecimal():
        return float(value)
    try:
        return max(parsedate_to_datetime(value).timestamp() - time.time(), 0.0)
    except (TypeError, ValueError, OverflowError):
        return None


class _ItemURL(str):
    """A URL that names one item: a 404 says that the item does not exist."""


class IHeartRadio:
    """Client for the iHeartRadio public API.

    All search methods return iterators of typed dataclass instances.
    The client reuses a single :class:`requests.Session` across calls and
    fetches per-item detail URLs in parallel to minimise latency.

    Parameters
    ----------
    timeout:
        HTTP request timeout in seconds (default: 10).
    max_workers:
        Maximum threads for parallel detail fetches (default: 6).

    Example
    -------
    >>> client = IHeartRadio()
    >>> for station in client.search_stations("classic rock"):
    ...     print(station.title, station.stream)
    """

    search_url = "https://us.api.iheart.com/api/v3/search/all"
    podcast_episodes_url = "https://us.api.iheart.com/api/v3/podcast/podcasts/{podcast_id}/episodes"
    podcast_stream_url = "https://us.api.iheart.com/api/v3/podcast/episodes/{episode_id}"
    station_stream_url = "https://us.api.iheart.com/api/v2/content/liveStations/{stream_id}"
    now_playing_url = "https://us.api.iheart.com/api/v3/live-meta/stream/{stream_id}/currentTrackMeta"
    artist_profile_url = "https://us.api.iheart.com/api/v3/artists/profiles/{artist_id}"
    artist_albums_url = "https://us.api.iheart.com/api/v3/catalog/artist/{artist_id}/albums"
    similar_artists_url = "https://us.api.iheart.com/api/v1/catalog/artist/{artist_id}/getSimilar"
    track_url = "https://us.api.iheart.com/api/v3/catalog/tracks/{track_id}"

    def __init__(self, timeout: int = 10, max_workers: int = _DEFAULT_MAX_WORKERS) -> None:
        self.timeout = timeout
        self.max_workers = max_workers
        self.session = requests.Session()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _request(self, url: str, params: Optional[dict] = None,
                 allow: tuple = ()) -> requests.Response:
        """The reply for *url*. A status in *allow* is not an error."""
        for attempt in range(1, _ATTEMPTS + 1):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except OSError as exc:  # the errors of requests
                if isinstance(exc, ValueError):  # a malformed URL or header
                    raise
                reply = getattr(exc, "response", None)
                if (getattr(reply, "status_code", None) or 0) >= 400:  # raised by a hook
                    raise refused(url, reply, exc, _retry_after(reply), isinstance(url, _ItemURL)) from exc
                raise request_failed(url, exc) from exc
            if allow and getattr(resp, "status_code", None) in allow:
                return resp
            try:
                resp.raise_for_status()
                return resp
            except OSError as exc:
                status = getattr(resp, "status_code", None)
                wait = _retry_after(resp) if status in (429, 503) else None
                if status != 429 or wait is None or wait > MAX_RETRY_WAIT or attempt == _ATTEMPTS:
                    raise refused(url, resp, exc, wait, isinstance(url, _ItemURL)) from exc
                time.sleep(wait)

    @staticmethod
    def _json(url: str, resp: requests.Response):
        try:
            return resp.json()
        except (ValueError, RecursionError) as exc:  # huge integer, deep nesting
            raise not_json(url, resp, exc) from exc
        except OSError as exc:  # a streaming session: the body breaks while it is read
            raise request_failed(url, exc) from exc

    def _get(self, url: str, params: Optional[dict] = None) -> dict:
        return self._json(url, self._request(url, params))

    def _search(self, query: str, max_results: int, *kinds: str) -> List[list]:
        """The result lists of one search, one for each of *kinds*."""
        flags = {kind: "true" for kind in kinds}
        data = self._get(self.search_url, self._search_payload(query, max_results, **flags))
        results = data.get("results") if isinstance(data, dict) else None
        return [_listed(results, f"{kind}s") for kind in kinds]

    def _search_payload(self, keywords: str, max_results: int, **flags) -> dict:
        base: dict = {
            "keywords": keywords,
            "maxRows": max_results,
            "bundle": "false",
            "station": "false",
            "artist": "false",
            "track": "false",
            "playlist": "false",
            "podcast": "false",
        }
        base.update(flags)
        return base

    def _parallel(self, fn, items: list, partial: bool = False,
                  errors: Optional[list] = None) -> List[tuple]:
        """Run ``fn(item)`` for each item in parallel; return (item, result) pairs
        in the original order. Items whose fetch raised are logged and skipped;
        when a fetch raised and no other gave a result, the first error is raised.
        With *partial*, it is raised only when every fetch raised. *errors*
        collects what was raised."""
        if not items:
            return []
        results: dict = {}
        errors = [] if errors is None else errors
        workers = max(1, min(self.max_workers, len(items)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(fn, item): i for i, item in enumerate(items)}
            for fut in as_completed(futures):
                idx = futures[fut]
                exc = fut.exception()
                if exc is not None:
                    errors.append(exc)
                    LOG.warning("detail request failed for %s: %s", reprlib.repr(items[idx]), exc)
                else:
                    results[idx] = (items[idx], fut.result())
        if errors and (not results if partial else all(r is None for _, r in results.values())):
            raise errors[0]
        return [results[i] for i in sorted(results)]

    @staticmethod
    def _pick_stream(streams: dict) -> str:
        """Return the preferred stream URL from a streams dict.

        Tries formats in :data:`_STREAM_FORMAT_PREFERENCE` order, then
        falls back to the first available entry. Returns ``""`` when the
        dict is empty.
        """
        for fmt in _STREAM_FORMAT_PREFERENCE:
            if fmt in streams:
                return streams[fmt]
        return next(iter(streams.values()), "")

    @staticmethod
    def _station_from_raw(raw: dict, hit: dict) -> Optional[Station]:
        streams = hit.get("streams") or {}
        if not streams:
            return None
        return Station(
            id=raw["id"],
            title=raw.get("name", ""),
            description=hit.get("description", ""),
            image=hit.get("logo", ""),
            stream=IHeartRadio._pick_stream(streams),
            streams=dict(streams),
        )

    @staticmethod
    def _hit_from_detail(res: dict) -> dict:
        """Safely extract the first hit dict from a station detail response.

        Returns ``{}`` when hits is absent *or* when the list is empty, so
        callers never receive an IndexError on a well-formed-but-empty response.
        """
        hits = res.get("hits") or []
        return hits[0] if hits else {}

    def _fetch_station(self, raw: dict) -> Optional[Station]:
        """The station of a search result, or ``None`` when it has no stream."""
        res = self._get(self.station_stream_url.format(stream_id=raw["id"]))
        try:
            if not isinstance(res.get("hits"), list):
                raise UnreadableReply(f"station {raw['id']}: no 'hits' list in the reply")
            return self._station_from_raw(raw, self._hit_from_detail(res))
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            raise also(UnreadableReply, type(exc))(
                f"station {raw['id']}: the detail reply cannot be read") from exc

    @staticmethod
    def _podcast_from_raw(raw: dict) -> Podcast:
        return Podcast(id=raw["id"], title=raw.get("title", ""),
                       description=raw.get("description", ""), image=raw.get("image", ""))

    @staticmethod
    def _track_from_raw(raw: dict, image: str = "image") -> Track:
        return Track(id=raw["id"], title=raw.get("title", ""),
                     artist=raw.get("artistName", ""), album=raw.get("albumName", ""),
                     image=raw.get(image, ""), artist_id=raw.get("artistId"),
                     album_id=raw.get("albumId"))

    @staticmethod
    def _playlist_from_raw(raw: dict) -> Playlist:
        urls = raw.get("urls", {})
        return Playlist(id=raw["id"], title=raw.get("name", ""),
                        description=raw.get("description", ""),
                        image=urls.get("image", ""), url=urls.get("web", ""))

    @staticmethod
    def _similar_from_raw(raw: dict) -> Artist:
        return Artist(
            id=raw.get("artistId") or raw.get("id") or 0,
            title=raw.get("artistName") or raw.get("name") or "",
            image=raw.get("link") or raw.get("image") or raw.get("imageUrl") or "",
        )

    @staticmethod
    def _album_from_raw(raw: dict) -> Album:
        album_id: Optional[int] = raw.get("id") or raw.get("albumId") or None
        released = raw.get("releaseDate")  # milliseconds, negative before 1970
        year = None if released is None or released != released else (
            datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=released)).year
        return Album(
            id=album_id,
            title=raw.get("title") or raw.get("albumName") or "",
            artist=raw.get("artistName") or raw.get("artist") or "",
            artist_id=raw.get("artistId"),
            year=year or raw.get("year") or raw.get("releaseYear"),
            image=raw.get("image") or raw.get("imageUrl") or "",
            track_count=raw.get("totalSongs", raw.get("trackCount")),
        )

    # ------------------------------------------------------------------
    # Search methods
    # ------------------------------------------------------------------

    def search_stations(self, search_term: str,
                        max_results: int = _DEFAULT_MAX_RESULTS) -> Iterator[Station]:
        """Search for live radio stations.

        Yields one :class:`~pyheartradio.models.Station` per result that
        has at least one playable stream URL. Detail URLs are fetched in
        parallel. Each station carries all available stream formats in
        :attr:`~pyheartradio.models.Station.streams`.

        Parameters
        ----------
        search_term:
            Free-text query, e.g. ``"classic rock"`` or ``"WNYC"``.
        max_results:
            Maximum number of search results to request (default: 10).
        """
        raws, = self._search(search_term, max_results, "station")
        for _, station in self._parallel(self._fetch_station, _built(raws, _record)):
            if station:
                yield station

    def search_podcast(self, search_term: str,
                       max_results: int = _DEFAULT_MAX_RESULTS) -> Iterator[Podcast]:
        """Search for podcast shows.

        Parameters
        ----------
        search_term:
            Free-text query, e.g. ``"true crime"`` or ``"Radiolab"``.
        max_results:
            Maximum number of search results to request (default: 10).
        """
        raws, = self._search(search_term, max_results, "podcast")
        yield from _built(raws, self._podcast_from_raw)

    def search_track(self, search_term: str,
                     max_results: int = _DEFAULT_MAX_RESULTS) -> Iterator[Track]:
        """Search for music tracks.

        .. note::
            iHeartRadio does not expose stream URLs for individual tracks
            via the public API.  Use :meth:`search_stations` or
            :meth:`search_artist` for playable content.

        Parameters
        ----------
        search_term:
            Free-text query, e.g. ``"Bohemian Rhapsody"``.
        max_results:
            Maximum number of search results to request (default: 10).
        """
        raws, = self._search(search_term, max_results, "track")
        yield from _built(raws, self._track_from_raw)

    def search_artist(self, search_term: str,
                      max_results: int = _DEFAULT_MAX_RESULTS) -> Iterator[Artist]:
        """Search for artists, with full profile data fetched in parallel.

        Parameters
        ----------
        search_term:
            Free-text query, e.g. ``"David Bowie"``.
        max_results:
            Maximum number of search results to request (default: 10).
        """
        raws, = self._search(search_term, max_results, "artist")

        def fetch(raw: dict) -> Artist:
            profile = self._get(self.artist_profile_url.format(artist_id=raw["id"]))
            if not isinstance(profile, dict):  # an AttributeError before, too
                raise also(UnreadableReply, AttributeError)(
                    f"artist {raw['id']}: the reply is no profile")
            # the fields of a profile vary, so only an error in place of them is refused
            if (not {"albums", "tracks", "relatedTo"} & profile.keys()
                    and {"error", "errors", "code", "reason"} & profile.keys()):
                raise UnreadableReply(f"artist {raw['id']}: the reply is no profile")
            return Artist(
                id=raw["id"],
                title=raw.get("name", ""),
                image=raw.get("image", ""),
                albums=profile.get("albums", []),
                tracks=profile.get("tracks", []),
                related_artists=profile.get("relatedTo", []),
            )

        for _, artist in self._parallel(fetch, _built(raws, _record)):
            yield artist

    def search_playlist(self, search_term: str,
                        max_results: int = _DEFAULT_MAX_RESULTS) -> Iterator[Playlist]:
        """Search for curated playlists.

        Parameters
        ----------
        search_term:
            Free-text query, e.g. ``"workout"`` or ``"90s hits"``.
        max_results:
            Maximum number of search results to request (default: 10).
        """
        raws, = self._search(search_term, max_results, "playlist")
        yield from _built(raws, self._playlist_from_raw)

    def search(self, query: str,
               max_results: int = _DEFAULT_MAX_RESULTS) -> SearchResults:
        """Unified search across all entity types in a single API call.

        Returns a :class:`~pyheartradio.models.SearchResults` with all entity
        types populated. Station stream URLs are fetched in parallel.

        .. note::
            Artist results from this method are stubs (id, title, image only).
            Use :meth:`search_artist` to receive fully-populated Artist objects
            with albums, tracks, and related artists.

        Parameters
        ----------
        query:
            Free-text query.
        max_results:
            Maximum results per entity type (default: 10).

        Example
        -------
        >>> results = client.search("jazz")
        >>> print(len(results.stations), "stations,", len(results.podcasts), "podcasts")
        """
        station_raws, artist_raws, track_raws, playlist_raws, podcast_raws = self._search(
            query, max_results, "station", "artist", "track", "playlist", "podcast")

        records = _built(station_raws, _record)
        errors: list = []
        found = self._parallel(self._fetch_station, records, partial=True, errors=errors)
        stations = [station for _, station in found if station]
        answered = [raw for raw, _ in found]
        failed = [raw["id"] for raw in records if raw not in answered]
        podcasts = _built(podcast_raws, self._podcast_from_raw)
        artists = _built(artist_raws,
                         lambda r: Artist(id=r["id"], title=r.get("name", ""), image=r.get("image", "")))
        tracks = _built(track_raws, self._track_from_raw)
        playlists = _built(playlist_raws, self._playlist_from_raw)

        found = SearchResults(query=query, stations=stations, podcasts=podcasts,
                              artists=artists, tracks=tracks, playlists=playlists,
                              failed=failed)
        if errors and not found:  # a failure and no result at all
            raise errors[0]
        return found

    # ------------------------------------------------------------------
    # Direct lookup methods
    # ------------------------------------------------------------------

    def get_now_playing(self, station_id: int) -> Optional[NowPlaying]:
        """Return what is currently on air for a live station.

        Parameters
        ----------
        station_id:
            The numeric iHeartRadio station ID from a
            :meth:`search_stations` result.

        Returns ``None`` when the station has no metadata (HTTP 410). Another
        error status raises :class:`requests.HTTPError`.

        Example
        -------
        >>> station = next(client.search_stations("WNYC"))
        >>> np = client.get_now_playing(station.id)
        >>> print(np.artist, "—", np.title)
        """
        url = _ItemURL(self.now_playing_url.format(stream_id=station_id))
        resp = self._request(url, allow=(204, 410))
        if getattr(resp, "status_code", None) in (204, 410):
            return None
        data = self._json(url, resp)
        # an empty reply or an empty track is a station between tracks
        known = {"currentTrack", "track", "title", "trackTitle", "artist", "artistName", "album",
                 "albumName", "imagePath", "image", "imageUrl", "trackDuration", "duration"}
        if not isinstance(data, dict):  # an AttributeError before, too
            raise also(UnreadableReply, AttributeError)(f"{url}: the reply is no record")
        if data and not known & data.keys():
            raise UnreadableReply(f"{url}: the reply holds no track: {reprlib.repr(data)}")
        # Use explicit key lookup — do not use or-chaining on dicts because
        # an empty dict {} is falsy and would incorrectly fall through to the
        # next key when the station is between tracks.
        track = data.get("currentTrack")
        if not isinstance(track, dict):
            track = data.get("track")
        if not isinstance(track, dict):
            track = data  # the live reply holds the fields at the top
        return NowPlaying(
            station_id=station_id,
            title=track.get("title") or track.get("trackTitle") or "",
            artist=track.get("artist") or track.get("artistName") or "",
            album=track.get("album") or track.get("albumName") or "",
            image=track.get("imagePath") or track.get("image") or track.get("imageUrl") or "",
            duration=track.get("trackDuration", track.get("duration")),
        )

    def get_podcast_episodes(self, podcast_id: int,
                             max_results: Optional[int] = None) -> Iterator[PodcastEpisode]:
        """Retrieve episodes for a specific podcast.

        The API gives pages of 20 episodes; each page is asked for when the
        iterator reaches it. Stream URL lookups run in parallel.

        Parameters
        ----------
        podcast_id:
            The numeric iHeartRadio podcast ID from a
            :meth:`search_podcast` result.
        max_results:
            The most episodes to give (default: all of them).
        """
        url = self.podcast_episodes_url.format(podcast_id=podcast_id)

        def fetch(raw: dict) -> tuple:
            # in a tuple: a null URL is a result, not a detail without one
            res = self._get(self.podcast_stream_url.format(episode_id=raw["id"]))
            message = f"episode {raw['id']}: the reply holds no episode"
            try:
                # without the key the stream is "", but not for an error reply
                if "episode" not in res.keys() and {"error", "errors", "code", "reason"} & res.keys():
                    raise UnreadableReply(message)
                return (res.get("episode", {}).get("mediaUrl", ""),)
            except AttributeError as exc:
                raise also(UnreadableReply, AttributeError)(message) from exc

        params, seen, left = None, set(), max_results
        given = unreadable = 0
        skipped = None  # raised at the end when the list gave nothing
        while left is None or left > 0:
            res = self._get(_ItemURL(url) if params is None else url, params)
            listed = _listed(res, "data")
            links = res.get("links") or {}
            page = links.get("next") if isinstance(links, dict) else links
            try:
                raws, unreadable = _built(listed, _record)[:left], 0
            except UnreadableReply as exc:
                unreadable, skipped = unreadable + 1, exc
                # one such page is passed over; two in a row would flood the API
                if unreadable > 1 or not (page or given):
                    raise
                raws = []
                LOG.warning("%s: no episode of a page can be read: %s", url, exc)
            for raw, stream in self._parallel(fetch, raws):
                given += 1
                yield PodcastEpisode(
                    id=raw["id"],
                    podcast_id=podcast_id,
                    title=raw.get("title", ""),
                    description=raw.get("description", ""),
                    image=raw.get("imageUrl", ""),
                    duration=raw.get("duration"),
                    stream=stream[0],
                )
            if left is not None:
                left -= len(raws)
            if not listed or not page:
                break
            if not isinstance(links, dict) or not isinstance(page, (str, int)):
                wrong = TypeError if isinstance(links, dict) else AttributeError
                raise also(UnreadableReply, wrong)(f"{url}: the link to the next page cannot be read")
            if page in seen:
                break
            seen.add(page)
            params = {"pageKey": page}
        if skipped is not None and not given:
            raise skipped

    def get_track(self, track_id: int) -> Optional[Track]:
        """Fetch a track by its iHeartRadio ID.

        Parameters
        ----------
        track_id:
            The numeric iHeartRadio track ID.

        Returns ``None`` when the API has no track with the ID. An ID out of
        range raises :class:`requests.HTTPError` (HTTP 400).
        """
        data = self._get(_ItemURL(self.track_url.format(track_id=track_id)))
        raws = _listed(data, "tracks")[:1]
        if not raws:
            return None
        return _built(raws, lambda raw: self._track_from_raw(_record(raw), image="imageUrl"))[0]

    def get_artist_albums(self, artist_id: int) -> Iterator[Album]:
        """Fetch albums for a known artist ID without a full profile fetch.

        Parameters
        ----------
        artist_id:
            The numeric iHeartRadio artist ID from a
            :meth:`search_artist` result.
        """
        data = self._get(_ItemURL(self.artist_albums_url.format(artist_id=artist_id)))
        yield from _built(_listed(data, "data", "albums"), self._album_from_raw)

    def get_similar_artists(self, artist_id: int) -> Iterator[Artist]:
        """Fetch artists similar to a given artist ID.

        Parameters
        ----------
        artist_id:
            The numeric iHeartRadio artist ID.
        """
        data = self._get(_ItemURL(self.similar_artists_url.format(artist_id=artist_id)))
        # The live endpoint nests results under "similarArtists" with
        # "artistId"/"artistName"/"link" fields; "artists"/"data"/"id"/"name"/
        # "image" are kept as fallbacks for alternate response shapes.
        # an artist without similar ones has "similarArtists": null
        if isinstance(data, dict) and data.get("similarArtists", []) is None:
            return
        yield from _built(_listed(data, "similarArtists", "artists", "data"), self._similar_from_raw)
