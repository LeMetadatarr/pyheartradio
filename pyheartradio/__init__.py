import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Iterator, List, Optional

import requests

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


class IHeartRadioError(RuntimeError):
    """The API gave a reply that cannot be read."""


def _listed(data, *keys) -> list:
    """The list under the first of *keys* that *data* holds."""
    for key in keys:
        if isinstance(data, dict) and isinstance(data.get(key), list):
            return data[key]
    raise IHeartRadioError(f"no {keys[0]!r} list in the reply: {str(data)[:200]}")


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

    def _get(self, url: str, params: Optional[dict] = None) -> dict:
        resp = self.session.get(url, params=params, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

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

    def _parallel(self, fn, items: list) -> List[tuple]:
        """Run ``fn(item)`` for each item in parallel; return (item, result) pairs
        in the original order. Items whose fetch raised are logged and skipped;
        when every fetch raised, the first error is raised."""
        if not items:
            return []
        results: dict = {}
        errors: list = []
        workers = max(1, min(self.max_workers, len(items)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(fn, item): i for i, item in enumerate(items)}
            for fut in as_completed(futures):
                idx = futures[fut]
                exc = fut.exception()
                if exc is not None:
                    errors.append(exc)
                    LOG.warning("detail request failed for %s: %s", items[idx], exc)
                else:
                    results[idx] = (items[idx], fut.result())
        if not results:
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

    @staticmethod
    def _album_from_raw(raw: dict) -> Album:
        album_id: Optional[int] = raw.get("id") or raw.get("albumId") or None
        released = raw.get("releaseDate")  # milliseconds, negative before 1970
        year = None if released is None else (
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

        def fetch(raw: dict) -> dict:
            return self._get(self.station_stream_url.format(stream_id=raw["id"]))

        for raw, res in self._parallel(fetch, raws):
            hit = self._hit_from_detail(res)
            station = self._station_from_raw(raw, hit)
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
        for raw in raws:
            yield Podcast(
                id=raw["id"],
                title=raw.get("title", ""),
                description=raw.get("description", ""),
                image=raw.get("image", ""),
            )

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
        for raw in raws:
            yield Track(
                id=raw["id"],
                title=raw.get("title", ""),
                artist=raw.get("artistName", ""),
                album=raw.get("albumName", ""),
                image=raw.get("image", ""),
                artist_id=raw.get("artistId"),
                album_id=raw.get("albumId"),
            )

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

        def fetch(raw: dict) -> dict:
            return self._get(self.artist_profile_url.format(artist_id=raw["id"]))

        for raw, profile in self._parallel(fetch, raws):
            yield Artist(
                id=raw["id"],
                title=raw.get("name", ""),
                image=raw.get("image", ""),
                albums=profile.get("albums", []),
                tracks=profile.get("tracks", []),
                related_artists=profile.get("relatedTo", []),
            )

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
        for raw in raws:
            urls = raw.get("urls", {})
            yield Playlist(
                id=raw["id"],
                title=raw.get("name", ""),
                description=raw.get("description", ""),
                image=urls.get("image", ""),
                url=urls.get("web", ""),
            )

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

        def fetch_station(raw: dict) -> dict:
            return self._get(self.station_stream_url.format(stream_id=raw["id"]))

        stations: List[Station] = []
        for raw, hit_res in self._parallel(fetch_station, station_raws):
            hit = self._hit_from_detail(hit_res)
            station = self._station_from_raw(raw, hit)
            if station:
                stations.append(station)

        podcasts = [
            Podcast(id=r["id"], title=r.get("title", ""),
                    description=r.get("description", ""), image=r.get("image", ""))
            for r in podcast_raws
        ]
        artists = [
            Artist(id=r["id"], title=r.get("name", ""), image=r.get("image", ""))
            for r in artist_raws
        ]
        tracks = [
            Track(id=r["id"], title=r.get("title", ""),
                  artist=r.get("artistName", ""), album=r.get("albumName", ""),
                  image=r.get("image", ""), artist_id=r.get("artistId"),
                  album_id=r.get("albumId"))
            for r in track_raws
        ]
        playlists = [
            Playlist(id=r["id"], title=r.get("name", ""),
                     description=r.get("description", ""),
                     image=r.get("urls", {}).get("image", ""),
                     url=r.get("urls", {}).get("web", ""))
            for r in playlist_raws
        ]

        return SearchResults(query=query, stations=stations, podcasts=podcasts,
                             artists=artists, tracks=tracks, playlists=playlists)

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
        resp = self.session.get(self.now_playing_url.format(stream_id=station_id), timeout=self.timeout)
        if resp.status_code in (204, 410):
            return None
        resp.raise_for_status()
        data = resp.json()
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

        def fetch(raw: dict) -> dict:
            return self._get(self.podcast_stream_url.format(episode_id=raw["id"]))

        params, seen, left = None, set(), max_results
        while left is None or left > 0:
            res = self._get(url, params)
            raws = _listed(res, "data")[:left]
            for raw, stream_res in self._parallel(fetch, raws):
                yield PodcastEpisode(
                    id=raw["id"],
                    podcast_id=podcast_id,
                    title=raw.get("title", ""),
                    description=raw.get("description", ""),
                    image=raw.get("imageUrl", ""),
                    duration=raw.get("duration"),
                    stream=stream_res.get("episode", {}).get("mediaUrl", ""),
                )
            if left is not None:
                left -= len(raws)
            page = (res.get("links") or {}).get("next")
            if not raws or not page or page in seen:
                return
            seen.add(page)
            params = {"pageKey": page}

    def get_track(self, track_id: int) -> Optional[Track]:
        """Fetch a track by its iHeartRadio ID.

        Parameters
        ----------
        track_id:
            The numeric iHeartRadio track ID.

        Returns ``None`` when the API has no track with the ID. An ID out of
        range raises :class:`requests.HTTPError` (HTTP 400).
        """
        data = self._get(self.track_url.format(track_id=track_id))
        raws = _listed(data, "tracks")
        if not raws:
            return None
        raw = raws[0]
        return Track(
            id=raw["id"],
            title=raw.get("title", ""),
            artist=raw.get("artistName", ""),
            album=raw.get("albumName", ""),
            image=raw.get("imageUrl", ""),
            artist_id=raw.get("artistId"),
            album_id=raw.get("albumId"),
        )

    def get_artist_albums(self, artist_id: int) -> Iterator[Album]:
        """Fetch albums for a known artist ID without a full profile fetch.

        Parameters
        ----------
        artist_id:
            The numeric iHeartRadio artist ID from a
            :meth:`search_artist` result.
        """
        data = self._get(self.artist_albums_url.format(artist_id=artist_id))
        for raw in _listed(data, "data", "albums"):
            yield self._album_from_raw(raw)

    def get_similar_artists(self, artist_id: int) -> Iterator[Artist]:
        """Fetch artists similar to a given artist ID.

        Parameters
        ----------
        artist_id:
            The numeric iHeartRadio artist ID.
        """
        data = self._get(self.similar_artists_url.format(artist_id=artist_id))
        # The live endpoint nests results under "similarArtists" with
        # "artistId"/"artistName"/"link" fields; "artists"/"data"/"id"/"name"/
        # "image" are kept as fallbacks for alternate response shapes.
        # an artist without similar ones has "similarArtists": null
        if isinstance(data, dict) and data.get("similarArtists", []) is None:
            return
        raws = _listed(data, "similarArtists", "artists", "data")
        for raw in raws:
            yield Artist(
                id=raw.get("artistId") or raw.get("id") or 0,
                title=raw.get("artistName") or raw.get("name") or "",
                image=raw.get("link") or raw.get("image") or raw.get("imageUrl") or "",
            )
