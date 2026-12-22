"""Recorded reply shapes; an error is never an empty result. No network."""
import json
import logging
import pathlib

import pytest
import requests

from pyheartradio import IHeartRadio, IHeartRadioError

LIVE = json.loads((pathlib.Path(__file__).parent / "fixtures" / "live_shapes.json").read_text(encoding="utf-8"))
NEXT = LIVE["episodes"]["links"]["next"]


def reply(body, status=200):
    resp = requests.Response()
    resp.status_code, resp.encoding = status, "utf-8"
    resp._content = body.encode() if isinstance(body, str) else json.dumps(body).encode()
    return resp


def client(answer):
    api = IHeartRadio()
    api.asked = []

    def get(url, params=None, timeout=None):
        api.asked.append((url, params))
        return answer(url, params)

    api.session.get = get
    return api


def test_get_track_reads_the_track():
    track = client(lambda *a: reply(LIVE["track"])).get_track(26884770)
    assert (track.id, track.artist_id, track.album_id) == (26884770, 40044, 26884768)
    assert track.artist == "Jacques Loussier Trio"
    assert track.album.startswith("My Personal Favorites") and track.image.startswith("http")


def test_get_track_without_a_track_is_none():
    assert client(lambda *a: reply({"tracks": []})).get_track(1) is None


def test_now_playing_reads_the_flat_reply():
    now = client(lambda *a: reply(LIVE["now_playing"])).get_now_playing(4242)
    assert (now.title, now.artist, now.album, now.duration) == ("The Phoenix", "Euge Groove", "The Phoenix", 320)
    assert now.image.startswith("http")


@pytest.mark.parametrize("status", [204, 410])
def test_a_station_without_metadata_is_none(status):
    body = "" if status == 204 else {"reason": ["No meta data for 4242"]}
    assert client(lambda *a: reply(body, status)).get_now_playing(4242) is None


@pytest.mark.parametrize("status", [400, 404, 500])
def test_now_playing_raises_on_another_error(status):
    with pytest.raises(requests.HTTPError):
        client(lambda *a: reply(LIVE["unknown_stream_400"], status)).get_now_playing(1)


def test_albums_have_a_year_and_a_track_count():
    albums = list(client(lambda *a: reply(LIVE["albums"])).get_artist_albums(752250))
    assert (albums[0].year, albums[0].track_count, albums[0].id) == (2018, 15, 169972731)


def test_a_year_before_1970():
    raw = {"data": [{"albumId": 1, "title": "x", "releaseDate": -31536000000}]}
    assert next(client(lambda *a: reply(raw)).get_artist_albums(1)).year == 1969


CALLS = {
    "stations": lambda api: list(api.search_stations("jazz")),
    "podcast": lambda api: list(api.search_podcast("jazz")),
    "track": lambda api: list(api.search_track("jazz")),
    "artist": lambda api: list(api.search_artist("jazz")),
    "playlist": lambda api: list(api.search_playlist("jazz")),
    "search": lambda api: api.search("jazz"),
    "episodes": lambda api: list(api.get_podcast_episodes(1)),
    "get_track": lambda api: api.get_track(1),
    "albums": lambda api: list(api.get_artist_albums(1)),
    "similar": lambda api: list(api.get_similar_artists(1)),
}


@pytest.mark.parametrize("call", CALLS)
def test_a_reply_of_another_shape_raises(call):
    with pytest.raises(IHeartRadioError):
        CALLS[call](client(lambda *a: reply({"error": "maintenance"})))


def stations(broken):
    def answer(url, params):
        if "search" in url:
            return reply({"results": {"stations": [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}],
                                      "artists": [], "tracks": [], "playlists": [], "podcasts": []}})
        station = int(url.rsplit("/", 1)[1])
        return reply("", 500) if station in broken else reply({"hits": [{"streams": {"mp3": "http://x"}}]})

    return client(answer)


@pytest.mark.parametrize("call", ["stations", "search"])
def test_when_every_detail_request_fails_it_raises(call):
    with pytest.raises(requests.HTTPError):
        CALLS[call](stations({1, 2}))


def test_when_one_detail_request_fails_the_rest_is_given_and_logged(caplog):
    with caplog.at_level(logging.WARNING):
        assert [s.title for s in stations({1}).search_stations("jazz")] == ["B"]
    assert "500" in caplog.text


def episodes(url, params):
    if "/episodes/" in url:
        return reply({"episode": {"mediaUrl": "http://m"}})
    if params is None:
        return reply(LIVE["episodes"])
    assert params == {"pageKey": NEXT}
    return reply({**LIVE["episodes_page_2"], "links": {}})


def test_episodes_follow_the_pages():
    got = list(client(episodes).get_podcast_episodes(18894587))
    expected = [e["id"] for page in ("episodes", "episodes_page_2") for e in LIVE[page]["data"]]
    assert [e.id for e in got] == expected and len(expected) == 4


@pytest.mark.parametrize("limit, pages", [(1, 1), (2, 1), (3, 2), (0, 0)])
def test_episodes_stop_at_the_limit(limit, pages):
    api = client(episodes)
    assert len(list(api.get_podcast_episodes(18894587, max_results=limit))) == limit
    assert sum(1 for url, _ in api.asked if "/podcasts/" in url) == pages
