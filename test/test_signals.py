"""``Signals(**model.to_signals())`` for every model, with all fields set."""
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
def test_signals_takes_the_dict(model):
    assert Signals(**model.to_signals()).title == "t"


@pytest.mark.parametrize("model", [FULL[1], FULL[4]], ids=lambda m: type(m).__name__)
def test_the_duration_is_the_runtime(model):
    assert Signals(**model.to_signals()).runtime == model.duration
