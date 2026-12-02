"""The startup banner shows only where it can be read, and never in piped output."""

import io
import re

import pytest

import banner

ANSI = re.compile(r"\x1b\[[0-9;]*m")
URL = ("Dashboard", "http://127.0.0.1:8765")
FOOTER = "Press Ctrl+C to stop."


class Terminal(io.StringIO):
    """A stream that says it is a terminal, with the encoding a console would have."""

    def __init__(self, encoding="utf-8"):
        super().__init__()
        self._encoding = encoding

    @property
    def encoding(self):
        return self._encoding

    def isatty(self):
        return True


def visible(text):
    return ANSI.sub("", text).splitlines()


def style(env=None, windows=False, stream=None):
    return banner.style_for(stream or Terminal(), env=env or {}, windows=windows)


def test_piped_output_gets_no_banner():
    assert banner.style_for(io.StringIO(), env={}, windows=False) is None


def test_terminal_that_cannot_print_braille_gets_no_banner():
    assert style(stream=Terminal(encoding="cp1252")) is None


def test_no_color_asks_for_the_plain_banner():
    assert style(env={"NO_COLOR": "1", "COLORTERM": "truecolor"}) == "plain"


def test_dumb_terminal_gets_the_plain_banner():
    assert style(env={"TERM": "dumb"}) == "plain"


def test_truecolor_terminals_get_full_color():
    assert style(env={"COLORTERM": "truecolor"}) == "truecolor"


def test_windows_consoles_get_full_color():
    assert style(windows=True) == "truecolor"


def test_other_terminals_get_256_colors():
    assert style(env={"TERM": "xterm-256color"}) == "256"


@pytest.mark.parametrize("name", ["truecolor", "256", "plain"])
def test_the_art_fits_its_stated_width(name):
    lines = visible(banner.render(name))
    assert max(len(line) for line in lines) <= banner.WIDTH


def test_no_banner_when_the_window_is_narrower_than_the_art():
    assert banner.render("truecolor", columns=banner.WIDTH - 1) is None


def test_plain_banner_has_no_color_codes():
    assert "\x1b" not in banner.render("plain", [URL], footer=FOOTER)


def test_256_color_banner_uses_palette_codes_only():
    text = banner.render("256")
    assert "\x1b[38;5;" in text and "\x1b[38;2;" not in text


def test_plain_banner_draws_only_the_briefcase():
    briefcase = {row.rstrip() for row in banner.CASE}
    plain = {line[: banner.LOGO_COLS].rstrip() for line in visible(banner.render("plain"))}
    colored = {line[: banner.LOGO_COLS].rstrip() for line in visible(banner.render("truecolor"))}
    assert plain <= briefcase
    assert not colored <= briefcase, "the colored banner should draw the sky too"


def test_banner_carries_the_tagline():
    assert any(banner.TAGLINE in line for line in visible(banner.render("plain")))


def test_details_sit_beside_the_logo_when_the_window_is_wide_enough():
    lines = visible(banner.render("plain", [URL, ("Data", "ws")], footer=FOOTER, columns=120))
    url_line = next(line for line in lines if "http://127.0.0.1:8765" in line)
    assert url_line[: banner.LOGO_COLS].strip(), "expected logo dots on the same row"
    assert "Dashboard  http://127.0.0.1:8765" in url_line
    assert any("Data       ws" in line for line in lines)
    assert any(FOOTER in line for line in lines)


def test_long_details_move_below_the_logo_to_fit_the_window():
    data = ("Data", "C:\\Users\\someone\\sponsorscan\\.sponsorscan-dashboard")
    lines = visible(banner.render("plain", [URL, data], footer=FOOTER, columns=80))
    assert max(len(line) for line in lines) <= 80
    url_line = next(line for line in lines if "http://127.0.0.1:8765" in line)
    assert url_line.startswith("Dashboard")
    assert lines[-1] == FOOTER


def test_show_writes_nothing_to_a_pipe():
    out = io.StringIO()
    assert banner.show([URL], footer=FOOTER, stream=out) is False
    assert out.getvalue() == ""


def test_show_writes_nothing_to_a_narrow_window():
    out = Terminal()
    assert banner.show(stream=out, env={}, columns=60, windows=False) is False
    assert out.getvalue() == ""


def test_show_prints_plain_when_windows_color_cannot_be_turned_on():
    # A stream with no console behind it cannot switch on color codes.
    out = Terminal()
    assert banner.show([URL], footer=FOOTER, stream=out, env={}, columns=120, windows=True)
    assert out.getvalue().strip() and "\x1b" not in out.getvalue()


def test_committed_art_has_consistent_shapes():
    assert len(banner.CASE) == len(banner.SKY) == len(banner.SKY_COLORS)
    assert all(len(row) == banner.LOGO_COLS for row in banner.CASE + banner.SKY)
    assert all(len(row) == banner.NAME_COLS for row in banner.NAME)
    assert banner.LOGO_COLS + banner.GAP + banner.NAME_COLS == banner.WIDTH
