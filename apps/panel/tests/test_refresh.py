import asyncio

import pytest
from PIL import Image

from bitty_panel import cli
from bitty_panel.render import Animation


class Stop(Exception):
    pass


class FlakyDisplay:
    size = 32

    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.shown: list[Animation] = []
        self.closed = False

    async def show(self, animation: Animation) -> None:
        if self.failures:
            self.failures -= 1
            raise ConnectionError("out of range")
        self.shown.append(animation)

    async def close(self) -> None:
        self.closed = True


def still(color: tuple[int, int, int]) -> Animation:
    return Animation([Image.new("RGB", (32, 32), color)])


def run(
    display: FlakyDisplay, animations: list[Animation], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refresh once for each animation, then stop."""
    renders = iter(animations)
    rounds = len(animations)

    async def sleep(_: float) -> None:
        nonlocal rounds
        rounds -= 1
        if not rounds:
            raise Stop

    monkeypatch.setattr(cli.asyncio, "sleep", sleep)
    with pytest.raises(Stop):
        asyncio.run(cli._keep_showing(display, lambda: next(renders), 60))


def test_sends_only_what_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    display = FlakyDisplay(failures=0)
    red, blue = (255, 0, 0), (0, 0, 255)

    run(display, [still(red), still(red), still(blue)], monkeypatch)

    assert [a.frames[0].getpixel((0, 0)) for a in display.shown] == [red, blue]
    assert display.closed


def test_tries_again_after_the_display_was_unreachable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    display = FlakyDisplay(failures=1)

    run(display, [still((255, 0, 0)), still((255, 0, 0))], monkeypatch)

    assert len(display.shown) == 1
    assert "out of range" in capsys.readouterr().err


@pytest.mark.parametrize(("text", "seconds"), [("30s", 30), ("1m", 60), ("2h", 7200)])
def test_duration(text: str, seconds: int) -> None:
    assert cli._duration(text) == seconds


@pytest.mark.parametrize("text", ["", "0m", "1.5m", "m", "10"])
def test_bad_duration(text: str) -> None:
    with pytest.raises(Exception, match="duration"):
        cli._duration(text)


def test_a_slow_send_over_the_minute_does_not_skip_the_next_minute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 59.0  # a second before the minute, and every send takes two
    minutes: list[int] = []

    class SlowDisplay(FlakyDisplay):
        async def show(self, animation: Animation) -> None:
            nonlocal now
            now += 2
            await super().show(animation)

    def render() -> Animation:
        minutes.append(int(now // 60))
        return still((int(now // 60), 0, 0))

    async def sleep(seconds: float) -> None:
        nonlocal now
        now += seconds
        if len(minutes) == 4:
            raise Stop

    monkeypatch.setattr(cli.time, "time", lambda: now)
    monkeypatch.setattr(cli.asyncio, "sleep", sleep)
    with pytest.raises(Stop):
        asyncio.run(cli._keep_showing(SlowDisplay(failures=0), render, 60))

    assert minutes == [0, 1, 2, 3]
