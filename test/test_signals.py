"""``to_signals()`` of every model, with all fields set."""
import pytest
from mediavocab.models.signals import Signals

from pyheartradio.models import Album, Artist, NowPlaying, Playlist, Podcast, PodcastEpisode, Station, Track

FULL = [
    Station(id=1, title="t"),
    NowPlaying(station_id=1, title="t", artist="a", album="b", duration=200),
    Album(id=1, title="t", artist="a", year=1977),
    Podcast(id=1, title="t"),
    PodcastEpisode(id=1, title="t", duration=3240),
    Track(id=1, title="t", artist="a", album="b"),
    Artist(id=1, title="t"),
    Playlist(id=1, title="t"),
]


@pytest.mark.parametrize("model", FULL, ids=lambda m: type(m).__name__)
def test_signals_takes_the_strict_dict(model):
    signals = Signals(**model.to_signals(strict=True))
    assert signals.title == "t"
    assert signals.runtime == getattr(model, "duration", None)


def test_the_default_dict_keeps_album_and_duration():
    assert FULL[1].to_signals() == {"medium": "music", "title": "t", "artist": "a", "album": "b", "duration": 200}
    assert FULL[4].to_signals() == {"medium": "podcast", "title": "t", "duration": 3240}
    assert FULL[5].to_signals() == {"medium": "music", "title": "t", "artist": "a", "album": "b"}
