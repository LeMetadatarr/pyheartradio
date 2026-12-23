"""The error classes of the client contract. No network."""
import copy
import json
import logging
import pathlib
import pickle
import random
import sys

import pytest
import requests

import pyheartradio.errors
from pyheartradio import AccessDenied, IHeartRadio, IHeartRadioError, NotFound, Unavailable, UnreadableReply

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
LIVE = json.loads((FIXTURES / "live_shapes.json").read_text(encoding="utf-8"))
SIMILAR = json.loads((FIXTURES / "similar_artists_27770.json").read_text(encoding="utf-8"))

# not recorded: the shapes that the client reads
SEARCH = {"results": {
    "stations": [{"id": 1, "name": "S"}], "artists": [{"id": 2, "name": "A", "image": "i"}],
    "tracks": [{"id": 3, "title": "T", "artistName": "A", "albumName": "B", "artistId": 2, "albumId": 4}],
    "playlists": [{"id": 5, "name": "P", "urls": {"web": "w", "image": "i"}}],
    "podcasts": [{"id": 6, "title": "C", "description": "d"}]}}
STATION = {"hits": [{"streams": {"mp3": "http://x"}, "logo": "l", "description": "d"}]}
PROFILE = {"albums": [{"id": 4}], "tracks": [], "relatedTo": []}
EPISODE = {"episode": {"mediaUrl": "http://m"}}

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
    "now": lambda api: api.get_now_playing(1),
}
BY_ID = ["episodes", "get_track", "albums", "similar", "now"]
SEARCHES = [c for c in CALLS if c not in BY_ID]


def reply(body="", status=200, headers=None):
    resp = requests.Response()
    resp.status_code, resp.encoding = status, "utf-8"
    resp._content = body.encode() if isinstance(body, str) else json.dumps(body).encode()
    resp.headers.update(headers or {})
    return resp


def client(answer):
    api = IHeartRadio()
    api.asked = []

    def get(url, params=None, timeout=None):
        api.asked.append(url)
        got = answer(url, params)
        if isinstance(got, BaseException):
            raise got
        return got

    api.session.get = get
    return api


def body_for(url, params):
    for part, body in (("search/all", SEARCH), ("liveStations", STATION), ("currentTrackMeta", LIVE["now_playing"]),
                       ("artists/profiles", PROFILE), ("/albums", LIVE["albums"]), ("getSimilar", SIMILAR),
                       ("catalog/tracks", LIVE["track"]), ("podcast/episodes/", EPISODE)):
        if part in url:
            return body
    return LIVE["episodes"] if params is None else {**LIVE["episodes_page_2"], "links": {}}


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    slept = []
    monkeypatch.setattr("time.sleep", slept.append)
    return slept


def raised(call, answer):
    with pytest.raises(IHeartRadioError) as caught:
        CALLS[call](client(answer))
    return caught.value


@pytest.mark.parametrize("call", CALLS)
def test_the_fixtures_answer_each_call(call):
    assert CALLS[call](client(lambda u, p: reply(body_for(u, p))))


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("status, kind", [(500, Unavailable), (503, Unavailable), (429, Unavailable),
                                          (400, Unavailable), (401, AccessDenied), (403, AccessDenied)])
def test_an_http_error(call, status, kind):
    error = raised(call, lambda *a: reply("", status))
    assert isinstance(error, kind) and isinstance(error, requests.HTTPError)
    assert error.status == status and error.response.status_code == status


@pytest.mark.parametrize("call", BY_ID)
def test_a_404_for_an_id_is_not_found(call):
    error = raised(call, lambda *a: reply("", 404))
    assert isinstance(error, NotFound) and isinstance(error, requests.HTTPError)


@pytest.mark.parametrize("call", SEARCHES)
def test_a_404_for_a_search_is_not_a_miss(call):
    error = raised(call, lambda *a: reply("", 404))
    assert isinstance(error, Unavailable) and error.status == 404


@pytest.mark.parametrize("call", CALLS)
def test_a_block_page_is_unavailable(call):
    error = raised(call, lambda *a: reply("<html/>", 403, {"Content-Type": "text/html"}))
    assert isinstance(error, Unavailable) and not isinstance(error, AccessDenied)


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("cause", [requests.ConnectionError, requests.ReadTimeout, requests.exceptions.RetryError,
                                   requests.exceptions.ChunkedEncodingError,
                                   requests.exceptions.ContentDecodingError, requests.TooManyRedirects,
                                   requests.exceptions.SSLError, requests.exceptions.ProxyError, TimeoutError])
def test_a_network_error_is_still_that_error(call, cause):
    first = cause("down")
    error = raised(call, lambda *a: first)
    assert isinstance(error, Unavailable) and isinstance(error, cause)
    assert error.__cause__ is first and error.status is None
    _copies(error)


def _copies(error):
    assert str(error) == error.args[0]
    for other in (pickle.loads(pickle.dumps(error)), copy.copy(error), copy.deepcopy(error)):
        assert type(other) is type(error) and str(other) == str(error) and other.status == error.status


@pytest.mark.parametrize("cause", [requests.exceptions.InvalidURL, requests.exceptions.MissingSchema,
                                   requests.exceptions.InvalidHeader])
def test_a_malformed_request_is_not_unavailable(cause):
    first = cause("bad")
    with pytest.raises(cause) as caught:
        client(lambda *a: first).get_track(1)
    assert caught.value is first


@pytest.mark.parametrize("call", BY_ID)
def test_a_404_web_page_is_unavailable(call):
    error = raised(call, lambda *a: reply("<html/>", 404, {"Content-Type": "text/html"}))
    assert isinstance(error, Unavailable) and error.status == 404


@pytest.mark.parametrize("status, value, seconds", [
    (408, None, None), (503, "120", 120.0), (503, "nan", None), (503, "soon", None), (503, "1.5", None), (503, "1e3", None),
    (503, "Wed, 21 Oct 2015 07:28:00 GMT", 0.0), (429, "inf", None)])
def test_the_attributes_of_a_refusal(status, value, seconds):
    error = raised("get_track", lambda *a: reply("", status, {"Retry-After": value} if value else {}))
    assert isinstance(error, Unavailable)
    assert (error.status, error.retry_after, error.response.status_code) == (status, seconds, status)
    assert isinstance(error.__cause__, requests.HTTPError)
    _copies(error)


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("text, kind", [('{"a": ' + "9" * 5000 + "}", ValueError),
                                        ("[" * 100000 + "]" * 100000, RecursionError)])
def test_a_reply_too_large_to_read_is_unreadable(call, text, kind):
    error = raised(call, lambda *a: reply(text))
    assert isinstance(error, UnreadableReply)
    # from 3.14 json reads the nesting, and the layout is then refused
    if kind is ValueError or sys.version_info < (3, 14):
        assert isinstance(error, kind) and error.status == 200
    _copies(error)


@pytest.mark.parametrize("depth", [200, 900, 1500, 5000])
@pytest.mark.parametrize("call", CALLS)
def test_a_deeply_nested_value_in_a_reply(call, depth):
    deep = '{"a": ' * depth + "1" + "}" * depth
    with pytest.raises(IHeartRadioError):
        CALLS[call](client(lambda *a: reply('{"error": ' + deep + "}")))


@pytest.mark.parametrize("releaseDate", [float("inf"), 10 ** 30])
def test_a_date_out_of_range_is_unreadable(releaseDate):
    error = raised("albums", lambda *a: reply({"data": [{"releaseDate": releaseDate}]}))
    assert isinstance(error, UnreadableReply) and isinstance(error, OverflowError)
    _copies(error)


@pytest.mark.parametrize("call, part", [("now", "currentTrackMeta"), ("stations", "liveStations"),
                                        ("artist", "artists/profiles"), ("episodes", "podcast/episodes/")])
def test_a_reply_that_is_no_record_is_still_an_attribute_error(call, part):
    def answer(url, params):
        return reply(["x"] if part in url else body_for(url, params))

    error = raised(call, answer)
    assert isinstance(error, AttributeError)
    _copies(error)


def test_a_failed_detail_beside_a_station_without_stream_is_not_empty():
    two = {"results": {**SEARCH["results"], "stations": [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]}}

    def answer(url, params):
        if "search/all" in url:
            return reply(two)
        return reply("", 500) if url.endswith("/1") else reply({"hits": []})

    assert raised("stations", answer).status == 500


def test_a_number_is_a_query():
    assert list(client(lambda u, p: reply(body_for(u, p))).search_track(1999))


@pytest.mark.parametrize("call", CALLS)
def test_a_page_that_is_no_json_is_unreadable(call):
    error = raised(call, lambda *a: reply("<html>down</html>"))
    assert isinstance(error, UnreadableReply) and isinstance(error, requests.JSONDecodeError)
    assert error.__cause__ is not None and error.pos == 0
    other = pickle.loads(pickle.dumps(error))
    assert type(other) is type(error) and other.pos == 0


@pytest.mark.parametrize("call", CALLS)
def test_another_layout_is_unreadable(call):
    assert isinstance(raised(call, lambda *a: reply({"error": "maintenance"})), UnreadableReply)


@pytest.mark.parametrize("call, part", [("stations", "liveStations"),
                                        ("artist", "artists/profiles"), ("episodes", "podcast/episodes/")])
def test_a_detail_reply_of_another_layout_is_not_empty(call, part):
    def answer(url, params):
        return reply({"error": "maintenance"} if part in url else body_for(url, params))

    assert isinstance(raised(call, answer), UnreadableReply)


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("seconds", ["0", "2", "60"])
def test_a_429_with_a_short_wait_is_asked_again(call, seconds, waits):
    refused = set()

    def answer(url, params):
        if url not in refused:
            refused.add(url)
            return reply("", 429, {"Retry-After": seconds})
        return reply(body_for(url, params))

    assert CALLS[call](client(answer))
    assert waits and set(waits) == {float(seconds)}


@pytest.mark.parametrize("call", CALLS)
def test_a_429_with_a_long_wait_raises_at_once(call, waits):
    error = raised(call, lambda *a: reply("", 429, {"Retry-After": "61"}))
    assert (error.status, error.retry_after, waits) == (429, 61.0, [])


def test_a_429_that_stays_raises(waits):
    api = client(lambda *a: reply("", 429, {"Retry-After": "1"}))
    with pytest.raises(Unavailable):
        api.get_track(1)
    assert len(api.asked) == 3 and waits == [1.0, 1.0]


ONE_BAD = {
    "podcast": ("podcasts", lambda got: len(got)),
    "track": ("tracks", lambda got: len(got)),
    "playlist": ("playlists", lambda got: len(got)),
    "stations": ("stations", lambda got: len(got)),
    "artist": ("artists", lambda got: len(got)),
}


@pytest.mark.parametrize("call", ONE_BAD)
def test_a_bad_item_is_skipped_with_a_warning(call, caplog):
    key, count = ONE_BAD[call]
    results = {**SEARCH["results"], key: [{}, "text", *SEARCH["results"][key]]}

    def answer(url, params):
        return reply({"results": results} if "search/all" in url else body_for(url, params))

    assert count(CALLS[call](client(answer))) == 1
    assert [r.levelno for r in caplog.records].count(logging.WARNING) >= 1


@pytest.mark.parametrize("call", ONE_BAD)
def test_bad_items_only_are_unreadable(call):
    results = {**SEARCH["results"], ONE_BAD[call][0]: [{}, "text"]}
    assert isinstance(raised(call, lambda *a: reply({"results": results})), UnreadableReply)


@pytest.mark.parametrize("call, body", [("albums", {"data": [{"releaseDate": "x"}, {"title": "a"}]}),
                                        ("similar", {"artists": ["text", {"name": "a"}]})])
def test_a_bad_item_of_a_list_is_skipped(call, body):
    assert len(CALLS[call](client(lambda *a: reply(body)))) == 1


def _nodes(value, path=()):
    yield path
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for key, child in items:
        yield from _nodes(child, path + (key,))


def _damage(body, rng):
    text = json.dumps(body)
    if rng.random() < 0.15:
        return text[:rng.randrange(len(text))]
    body = json.loads(text)
    for _ in range(rng.randint(1, 3)):
        path = rng.choice(list(_nodes(body)))
        wrong = rng.choice([None, "x", "", 0, -1, 10 ** 30, 1.5, True, [], {}, [None], ["x"], {"a": 1}])
        if not path:
            body = wrong
            continue
        target = body
        for key in path[:-1]:
            target = target[key]
        if rng.random() < 0.3:
            del target[path[-1]]
        else:
            target[path[-1]] = wrong
    return json.dumps(body)


def test_damaged_replies_give_a_result_or_an_error_of_the_package():
    rng = random.Random(20261223)
    names = list(CALLS)
    for number in range(3000):
        call = names[number % len(names)]
        sent = []

        def answer(url, params, sent=sent):
            body = body_for(url, params)
            if rng.random() < 0.6:
                text = _damage(body, rng)
                sent.append((url, text))
                return reply(text)
            return reply(body)

        api = client(answer)
        api.max_workers = 1  # one order of requests for one seed
        try:
            got = CALLS[call](api)
            for item in got if isinstance(got, list) else [got]:
                if hasattr(item, "to_external_ids"):
                    item.to_external_ids()
                    item.to_signals()
        except IHeartRadioError:
            pass
        except Exception as exc:
            raise AssertionError(f"reply {number} ({call}): {exc!r}: {str(sent)[:600]}") from exc


@pytest.mark.parametrize("key", ["album", "albumName", "imagePath", "image", "imageUrl", "trackDuration", "duration"])
def test_now_playing_with_one_known_key(key):
    assert client(lambda *a: reply({key: 1})).get_now_playing(1).station_id == 1


def test_a_null_media_url_beside_a_failed_episode_is_given():
    def answer(url, params):
        if "podcast/episodes/" in url:
            return reply("", 500) if url.endswith("/1") else reply({"episode": {"mediaUrl": None}})
        return reply({"data": [{"id": 1}, {"id": 2}]})

    assert [(e.id, e.stream) for e in client(answer).get_podcast_episodes(1)] == [(2, None)]


def test_an_episode_detail_without_the_episode_key_has_no_stream():
    def answer(url, params):
        return reply({}) if "podcast/episodes/" in url else reply(body_for(url, params))

    assert {e.stream for e in client(answer).get_podcast_episodes(1)} == {""}


@pytest.mark.parametrize("status", [500, 429])
def test_a_search_raises_when_every_station_detail_fails(status):
    def answer(url, params):
        return reply("", status) if "liveStations" in url else reply(body_for(url, params))

    assert raised("search", answer).status == status


def test_a_search_names_the_station_details_that_failed():
    def answer(url, params):
        if "liveStations" in url:
            return reply("", 500) if url.endswith("/2") else reply(STATION)
        return reply({"results": {"stations": [{"id": 1}, {"id": 2}], "tracks": [{"id": 3}],
                                  "artists": [], "playlists": [], "podcasts": []}})

    found = client(answer).search("jazz")
    assert [s.id for s in found.stations] == [1] and found.failed == [2] and found.tracks


def test_a_search_with_no_failure_names_none():
    assert client(lambda u, p: reply(body_for(u, p))).search("jazz").failed == []


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("cause", [requests.exceptions.ChunkedEncodingError, requests.ConnectionError])
def test_a_body_that_breaks_is_unavailable(call, cause):
    first = cause("cut")

    class Cut(requests.Response):
        def json(self, **kwargs):
            raise first

    response = Cut()
    response.status_code = 200
    error = raised(call, lambda *a: response)
    assert isinstance(error, Unavailable) and isinstance(error, cause) and error.__cause__ is first


def test_a_base_that_python_cannot_join_is_left_out():
    assert pyheartradio.errors.also(Unavailable, UnicodeDecodeError) is Unavailable


def test_an_unreadable_reply_without_a_status():
    class Bare:
        headers = {}

    assert UnreadableReply("x", response=Bare()).status is None


def test_the_star_import():
    names = {}
    exec("from pyheartradio import *", names)
    assert {"IHeartRadio", "Station", "requests", "UnreadableReply"} <= set(names)


@pytest.mark.parametrize("call", CALLS)
def test_an_override_of_get_with_the_old_signature(call):
    class Own(IHeartRadio):
        def _get(self, url, params=None):
            return super()._get(url, params)

    api = Own()
    api.session.get = lambda url, params=None, timeout=None: reply(body_for(url, params))
    assert CALLS[call](api)


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("status", [0, 200])
def test_a_transport_error_with_a_reply_below_400_has_no_status(call, status):
    class Refused(requests.Response):
        def raise_for_status(self):
            raise requests.HTTPError("cut", response=self)

    response = Refused()
    response.status_code = status
    error = raised(call, lambda *a: response) if call != "now" or status != 204 else None
    assert isinstance(error, Unavailable) and error.status is None and f"HTTP {status}" not in str(error)


def test_a_nan_date_costs_no_album():
    albums = client(lambda *a: reply('{"data": [{"id": 1, "releaseDate": NaN, "year": 1999}]}')).get_artist_albums(1)
    assert [(a.id, a.year) for a in albums] == [(1, 1999)]


def reply_of(status, headers=True):
    response = requests.Response()
    response.status_code = status
    if not headers:
        response.headers = None
    return response


@pytest.mark.parametrize("call", CALLS)
def test_a_session_that_raises_a_package_error_gives_one_that_pickles(call):
    first = pyheartradio.errors.also(Unavailable, requests.Timeout)("inner")
    error = raised(call, fail(first))
    assert isinstance(error, requests.Timeout)
    assert type(pickle.loads(pickle.dumps(error))) is type(error)


@pytest.mark.parametrize("call", CALLS)
def test_errno_is_kept(call):
    error = raised(call, fail(ConnectionResetError(104, "reset")))
    assert isinstance(error, ConnectionResetError) and error.errno == 104 and error.strerror == "reset"


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("status,kind", [(302, Unavailable), (401, AccessDenied), (500, Unavailable)])
def test_an_error_of_get_that_carries_a_reply_keeps_it(call, status, kind):
    reply_held = reply_of(status)
    error = raised(call, fail(requests.HTTPError("hook", response=reply_held)))
    assert isinstance(error, kind) and error.status == status and error.response is reply_held


@pytest.mark.parametrize("call", CALLS)
def test_a_reply_without_headers(call):
    class Bare(requests.Response):
        def raise_for_status(self):
            raise requests.HTTPError("refused", response=self)

    response = Bare()
    response.status_code, response.headers = 429, None
    error = raised(call, lambda *a: response)
    assert isinstance(error, Unavailable) and error.status == 429


def fail(error):
    def answer(*args):
        raise error

    return answer


def pages(*bodies):
    """The episode pages *bodies*, one per request of the list."""
    queue = list(bodies)

    def answer(url, params):
        return reply(body_for(url, params)) if "podcast/episodes/" in url else reply(queue.pop(0))

    return answer


def page(*items, next=None):
    return {"data": list(items), "links": {"next": next} if next else {}}


def test_a_page_with_nothing_readable_is_passed_over():
    answer = pages(page({}, next="a"), page({"id": 2}))
    assert [e.id for e in client(answer).get_podcast_episodes(1)] == [2]


def test_two_pages_with_nothing_readable_raise():
    answer = pages(page({}, next="a"), page({}, next="b"), page({"id": 3}))
    with pytest.raises(UnreadableReply):
        list(client(answer).get_podcast_episodes(1))


def test_a_bad_last_page_after_items_ends_the_list(caplog):
    answer = pages(page({"id": 1}, next="a"), page({}))
    assert [e.id for e in client(answer).get_podcast_episodes(1)] == [1]
    assert "page" in caplog.text


def test_a_bad_only_page_raises():
    with pytest.raises(UnreadableReply):
        list(client(pages(page({}))).get_podcast_episodes(1))


def test_unreadable_episodes_then_an_empty_page_raise():
    with pytest.raises(UnreadableReply):
        list(client(pages(page({}, next="a"), page())).get_podcast_episodes(1))


@pytest.mark.parametrize("call", ["artist", "episodes"])
def test_a_detail_of_an_empty_record_gives_the_record(call):
    def answer(url, params):
        detail = "artists/profiles" in url or "podcast/episodes/" in url
        return reply({} if detail else body_for(url, params))

    assert CALLS[call](client(answer))


@pytest.mark.parametrize("call", CALLS)
def test_a_reply_without_headers_and_status_code(call):
    class Bare:
        def raise_for_status(self):
            raise requests.HTTPError("refused", response=self)

    error = raised(call, lambda *a: Bare())
    assert isinstance(error, Unavailable) and error.status is None


def test_a_retry_after_that_is_a_number(waits):
    class Waits(requests.Response):
        def raise_for_status(self):
            raise requests.HTTPError("slow down", response=self)

    held = Waits()
    held.status_code, held.headers = 429, {"Retry-After": 99}
    assert raised("get_track", lambda *a: held).retry_after == 99.0


@pytest.mark.parametrize("call", CALLS)
def test_errno_and_code_pass_through_copies(call):
    first = ConnectionResetError(104, "reset")
    first.code = 56
    error = raised(call, fail(first))
    for other in (error, pickle.loads(pickle.dumps(error)), copy.copy(error), copy.deepcopy(error)):
        assert (other.errno, other.strerror, other.code, str(other)) == (104, "reset", 56, str(error))


@pytest.mark.parametrize("status", [404, 403, 500])
def test_a_status_error_keeps_the_code(status):
    class Refused(requests.Response):
        def raise_for_status(self):
            error = requests.HTTPError("refused", response=self)
            error.code = 22
            raise error

    held = Refused()
    held.status_code = status
    assert raised("get_track", lambda *a: held).code == 22


def test_a_search_with_a_failed_detail_and_nothing_else_raises():
    def answer(url, params):
        if "liveStations" in url:
            return reply("", 500) if url.endswith("/2") else reply({"hits": []})
        return reply({"results": {"stations": [{"id": 1}, {"id": 2}], "tracks": [],
                                  "artists": [], "playlists": [], "podcasts": []}})

    assert raised("search", answer).status == 500
