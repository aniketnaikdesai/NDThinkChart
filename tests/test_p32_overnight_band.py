"""P32 service-half evidence: the ``overnight`` session band.

Every fixture helper is module-level so the renderer half (P32-02) can reuse
them.  The s-cases exercise ``services/session_service.py`` only; the r-cases
append the renderer's constants, the JS mirror and the frozen gates.
"""

import ast
import inspect
import textwrap
from datetime import datetime, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    from backports.zoneinfo import ZoneInfo  # type: ignore

from data.models import Bar
from services import chart_model
from services.session_service import session_bands, session_bands_for_range

from ui import lwc_view as LV

try:  # the existing overlays.js harness owned by the parity suite
    from test_lwc_overlays import _run_node
except ImportError:  # pragma: no cover - package-style collection
    from tests.test_lwc_overlays import _run_node

EASTERN = ZoneInfo("America/New_York")


# ── module-level fixture helpers (reused by the renderer half) ──────────────


def et_ts(year, month, day, hour, minute=0):
    """Epoch seconds for an ET wall-clock instant through ``ZoneInfo``."""
    return int(datetime(year, month, day, hour, minute, tzinfo=EASTERN).timestamp())


def make_bar(ts, symbol="TEST", timeframe="5 mins"):
    return Bar(
        symbol=symbol,
        timeframe=timeframe,
        ts=ts,
        open=100,
        high=101,
        low=99,
        close=100,
        volume=1000,
    )


def make_bars(*ts_values, symbol="TEST", timeframe="5 mins"):
    return [make_bar(ts, symbol=symbol, timeframe=timeframe) for ts in ts_values]


def utc_dt(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc)


# ── s1: a full ET day emits exactly one entry of each kind ──────────────────


def test_s1_full_et_day_emits_pre_post_overnight_and_the_next_open_span():
    t_min = et_ts(2024, 1, 10, 4, 0)
    t_max = et_ts(2024, 1, 11, 4, 0)
    bars = make_bars(
        t_min,
        et_ts(2024, 1, 10, 12, 0),
        et_ts(2024, 1, 10, 23, 55),
        t_max,
    )
    bands = session_bands(bars, "5 mins")

    # D129: the clip end is ``t_max + one bar period``, so the 04:00 bar on
    # D+1 shades its own span and adds a second ``pre`` entry.
    kinds = [b["kind"] for b in bands]
    assert len(kinds) == 4
    assert kinds[:3] == ["pre", "post", "overnight"]
    assert kinds[3] == "pre"
    for band in bands:
        assert set(band) == {"kind", "start_ts", "end_ts"}
        assert band["end_ts"] > band["start_ts"]

    pre, post, overnight, next_open = bands
    assert pre == {
        "kind": "pre",
        "start_ts": et_ts(2024, 1, 10, 4, 0),
        "end_ts": et_ts(2024, 1, 10, 9, 30),
    }
    assert post == {
        "kind": "post",
        "start_ts": et_ts(2024, 1, 10, 16, 0),
        "end_ts": et_ts(2024, 1, 10, 20, 0),
    }
    assert overnight == {
        "kind": "overnight",
        "start_ts": et_ts(2024, 1, 10, 20, 0),
        "end_ts": et_ts(2024, 1, 11, 4, 0),
    }
    assert next_open == {
        "kind": "pre",
        "start_ts": et_ts(2024, 1, 11, 4, 0),
        "end_ts": et_ts(2024, 1, 11, 4, 5),
    }
    assert bands == sorted(bands, key=lambda b: b["start_ts"])


# ── s2: DST-transition nights are one band each, 7h and 9h ──────────────────


def test_s2_dst_transition_nights_are_single_bands():
    # Spring forward: 20:00 EST on 2024-03-09 == 01:00 UTC on 2024-03-10;
    # 04:00 EDT on 2024-03-10 == 08:00 UTC -> a 7 real-hour band.
    spring_bars = make_bars(
        et_ts(2024, 3, 9, 4, 0),
        et_ts(2024, 3, 9, 23, 55),
        et_ts(2024, 3, 10, 4, 0),
    )
    spring = [b for b in session_bands(spring_bars, "5 mins") if b["kind"] == "overnight"]
    assert len(spring) == 1
    spring_band = spring[0]
    assert spring_band["start_ts"] == et_ts(2024, 3, 9, 20, 0)
    assert spring_band["end_ts"] == et_ts(2024, 3, 10, 4, 0)
    assert utc_dt(spring_band["start_ts"]) == datetime(
        2024, 3, 10, 1, 0, tzinfo=timezone.utc
    )
    assert utc_dt(spring_band["end_ts"]) == datetime(
        2024, 3, 10, 8, 0, tzinfo=timezone.utc
    )
    assert spring_band["end_ts"] - spring_band["start_ts"] == 7 * 3600

    # Autumn back: 20:00 EDT on 2024-11-02 == 00:00 UTC on 2024-11-03;
    # 04:00 EST on 2024-11-03 == 09:00 UTC -> a 9 real-hour band.
    autumn_bars = make_bars(
        et_ts(2024, 11, 2, 4, 0),
        et_ts(2024, 11, 2, 23, 55),
        et_ts(2024, 11, 3, 4, 0),
    )
    autumn = [b for b in session_bands(autumn_bars, "5 mins") if b["kind"] == "overnight"]
    assert len(autumn) == 1
    autumn_band = autumn[0]
    assert autumn_band["start_ts"] == et_ts(2024, 11, 2, 20, 0)
    assert autumn_band["end_ts"] == et_ts(2024, 11, 3, 4, 0)
    assert utc_dt(autumn_band["start_ts"]) == datetime(
        2024, 11, 3, 0, 0, tzinfo=timezone.utc
    )
    assert utc_dt(autumn_band["end_ts"]) == datetime(
        2024, 11, 3, 9, 0, tzinfo=timezone.utc
    )
    assert autumn_band["end_ts"] - autumn_band["start_ts"] == 9 * 3600


# ── s3a: a 00:00 first bar clips the previous day's overnight to t_min ──────


def test_s3a_first_bar_midnight_clips_overnight_left_edge_to_t_min():
    t_min = et_ts(2024, 1, 10, 0, 0)
    t_max = et_ts(2024, 1, 10, 12, 0)
    bands = session_bands(make_bars(t_min, t_max), "5 mins")

    overnight = [b for b in bands if b["kind"] == "overnight"]
    assert overnight == [
        {
            "kind": "overnight",
            "start_ts": t_min,
            "end_ts": et_ts(2024, 1, 10, 4, 0),
        }
    ]
    assert all(b["start_ts"] >= t_min for b in bands)
    assert all(b["end_ts"] <= t_max for b in bands)


# ── s3b: a 23:55 last bar clips the evening overnight to its own span ──────


def test_s3b_last_bar_2355_clips_overnight_right_edge_to_the_bar_span():
    t_min = et_ts(2024, 1, 10, 5, 0)
    t_max = et_ts(2024, 1, 11, 23, 55)
    clip_end = t_max + 300  # D129: one 5-minute bar period past t_max
    bands = session_bands(make_bars(t_min, et_ts(2024, 1, 11, 12, 0), t_max), "5 mins")

    evening = [
        b
        for b in bands
        if b["kind"] == "overnight" and b["start_ts"] == et_ts(2024, 1, 11, 20, 0)
    ]
    assert len(evening) == 1
    assert evening[0]["end_ts"] == clip_end
    assert all(b["end_ts"] <= clip_end for b in bands)
    assert all(b["start_ts"] >= t_min for b in bands)

    # A load that starts after a window's mapped start is clipped, never
    # extended left of t_min.
    day_one_pre = [b for b in bands if b["kind"] == "pre"][0]
    assert day_one_pre["start_ts"] == t_min
    assert day_one_pre["end_ts"] == et_ts(2024, 1, 10, 9, 30)


# ── s4: the pre/post golden literal (written from the pre-change contract) ──

GOLDEN_PRE_POST = [
    {
        "kind": "pre",
        "start_ts": et_ts(2024, 1, 10, 5, 0),
        "end_ts": et_ts(2024, 1, 10, 9, 30),
    },
    {
        "kind": "post",
        "start_ts": et_ts(2024, 1, 10, 16, 0),
        "end_ts": et_ts(2024, 1, 10, 20, 0),
    },
    {
        "kind": "pre",
        "start_ts": et_ts(2024, 1, 11, 4, 0),
        "end_ts": et_ts(2024, 1, 11, 9, 30),
    },
    {
        "kind": "post",
        "start_ts": et_ts(2024, 1, 11, 16, 0),
        # D129: the load-edge clip ends on the newest bar's own span; the
        # posted window's 20:00 end stays wider, so this is ``t_max + period``.
        "end_ts": et_ts(2024, 1, 11, 19, 5),
    },
]


def test_s4_pre_post_entries_match_golden_literal():
    t_min = et_ts(2024, 1, 10, 5, 0)
    t_max = et_ts(2024, 1, 11, 19, 0)
    bars = make_bars(t_min, et_ts(2024, 1, 10, 12, 0), t_max)
    bands = session_bands(bars, "5 mins")

    live_pre_post = [b for b in bands if b["kind"] != "overnight"]
    assert live_pre_post == GOLDEN_PRE_POST


# ── s5: daily-and-coarser, empty, and a load ending exactly at 20:00 ────────


def test_s5_daily_and_coarser_empty_and_the_2000_edge_shades_its_own_span():
    bars = make_bars(et_ts(2024, 1, 10, 4, 0), et_ts(2024, 1, 10, 23, 55))
    for timeframe in ("1 day", "1 week", "1 month"):
        assert session_bands(bars, timeframe) == []

    assert session_bands([], "5 mins") == []

    # D129: the 20:00 bar is inside the overnight window and its own span is
    # now shaded; the half-open window keeps the next window's zero-width clip
    # empty (the e > s gate below).
    edge = session_bands(
        make_bars(et_ts(2024, 1, 10, 4, 0), et_ts(2024, 1, 10, 20, 0)), "5 mins"
    )
    assert [b for b in edge if b["kind"] == "overnight"] == [{
        "kind": "overnight",
        "start_ts": et_ts(2024, 1, 10, 20, 0),
        "end_ts": et_ts(2024, 1, 10, 20, 5),
    }]
    assert all(b["end_ts"] > b["start_ts"] for b in edge)


# ── s6: the range helper inherits the kind, and shared edges are adjacent ───


def test_s6_for_range_matches_and_bands_are_adjacent():
    t_min = et_ts(2024, 1, 10, 0, 0)
    t_max = et_ts(2024, 1, 11, 23, 55)
    bars = make_bars(
        t_min,
        et_ts(2024, 1, 10, 12, 0),
        et_ts(2024, 1, 11, 12, 0),
        t_max,
    )
    bands = session_bands(bars, "5 mins")
    ranged = session_bands_for_range(t_min, t_max, "5 mins")

    # The helper fakes two bars from the same endpoints, so it is identical.
    assert ranged == bands

    # post.end == overnight.start and overnight.end == the next pre start.
    for band in bands:
        if band["kind"] == "post":
            matching = [
                o
                for o in bands
                if o["kind"] == "overnight" and o["start_ts"] == band["end_ts"]
            ]
            assert len(matching) == 1, band
        if band["kind"] == "overnight" and band["end_ts"] < t_max:
            matching = [
                p
                for p in bands
                if p["kind"] == "pre" and p["start_ts"] == band["end_ts"]
            ]
            assert len(matching) == 1, band

    # 20:00 falls inside [overnight.start, overnight.end); 04:00 does not and
    # is the pre start.
    evening = [
        b
        for b in bands
        if b["kind"] == "overnight" and b["start_ts"] == et_ts(2024, 1, 10, 20, 0)
    ]
    assert len(evening) == 1
    ts_2000 = et_ts(2024, 1, 10, 20, 0)
    ts_0400 = et_ts(2024, 1, 11, 4, 0)
    assert evening[0]["start_ts"] <= ts_2000 < evening[0]["end_ts"]
    assert not (evening[0]["start_ts"] <= ts_0400 < evening[0]["end_ts"])
    assert [
        b for b in bands if b["kind"] == "pre" and b["start_ts"] == ts_0400
    ]

    # No two emitted bands overlap by a positive length.
    ordered = sorted(bands, key=lambda b: b["start_ts"])
    for previous, current in zip(ordered, ordered[1:]):
        assert previous["end_ts"] <= current["start_ts"]


# ── renderer half (P32-02): constants, the JS mirror, the frozen body ──────

REPO = Path(__file__).resolve().parent.parent


def _kind_enumerations(source):
    """Collections of string constants naming both a pre and a post kind."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Dict):
            values = [k.value for k in node.keys
                      if isinstance(k, ast.Constant) and isinstance(k.value, str)]
        elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            values = [e.value for e in node.elts
                      if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        else:
            continue
        if "pre" in values and "post" in values:
            found.append(values)
    return found


def test_r9_live_session_constants_are_the_shipped_literals():
    assert LV.SESSION_COLORS == {
        "pre": "#f59e0b", "post": "#60a5fa", "overnight": "#a1a1aa"}
    assert LV.SESSION_POST_COLOR == "#60a5fa"
    assert LV.SESSION_ALPHA == 0.10
    assert LV.SESSION_Z == -10


def test_d129_p32_constants_and_pre_post_windows_are_frozen():
    """AC-D129.4: kinds, windows, colours, alpha and z are byte-identical."""
    assert len(LV.SESSION_COLORS) == 3
    assert LV.SESSION_COLORS["pre"] == "#f59e0b"
    assert LV.SESSION_COLORS["post"] == "#60a5fa"
    assert LV.SESSION_COLORS["overnight"] == "#a1a1aa"
    assert LV.SESSION_POST_COLOR == "#60a5fa"
    assert LV.SESSION_ALPHA == 0.10
    assert LV.SESSION_Z == -10

    # A window-bounded fixture: every pre/post band ends on its own window
    # edge, so the P32 golden list is unchanged by the D129 clip amendment.
    bars = full_session_fixture("5 mins")
    live = [band for band in session_bands(bars, "5 mins")
            if band["kind"] != "overnight"]
    assert live == [
        {"kind": "pre", "start_ts": et_ts(2024, 1, 10, 4, 0),
         "end_ts": et_ts(2024, 1, 10, 9, 30)},
        {"kind": "post", "start_ts": et_ts(2024, 1, 10, 16, 0),
         "end_ts": et_ts(2024, 1, 10, 20, 0)},
        {"kind": "pre", "start_ts": et_ts(2024, 1, 11, 4, 0),
         "end_ts": et_ts(2024, 1, 11, 9, 30)},
        {"kind": "post", "start_ts": et_ts(2024, 1, 11, 16, 0),
         "end_ts": et_ts(2024, 1, 11, 20, 0)},
    ]


def test_r8_js_session_colors_mirror_python():
    out = _run_node({})
    assert out["colors"] == LV.SESSION_COLORS


def test_r9_session_regions_body_and_signature_are_frozen():
    params = list(inspect.signature(LV.session_regions).parameters.items())
    assert [name for name, _ in params] == [
        "bars", "plotted", "timeframe", "ext_hours", "symbol"]
    assert params[-1][1].default is None

    source = inspect.getsource(LV.session_regions)
    assert "if not ext_hours or not bars or is_daily_or_coarser(timeframe):" in source
    assert "if _is_futures_symbol(symbol):" in source
    assert "if start_ts <= int(bar.ts) < end_ts:" in source
    # D129: the end-edge drop is the one declared revision. The clamp is the
    # subject; both remaining drops stay and the ``end > n - 1`` drop is gone.
    # The clamp is the newest bar's right edge in logical-index space
    # (``indices[-1] + 0.5``), not the bar-count ``n - 0.5``: a within-session
    # hole makes ``indices[-1] > n - 1``, so a bar-count clamp would truncate
    # or drop the final band.
    assert "end = min(end, (indices[-1] if indices else n - 1) + 0.5)" in source
    assert "if end <= start or start < 0:" in source
    assert "end > n - 1" not in source
    assert "0 <= from < to <= indices[-1] + 0.5" in source
    assert "0 <= from < to <= n - 1" not in source
    assert "SESSION_COLORS.get(kind, SESSION_POST_COLOR)" in source


def test_r9_every_band_enumeration_names_the_three_kinds():
    # The per-file counts pin how many kind enumerations each touched file
    # carries, so an enumeration cannot be "widened until it passes" unseen.
    expected = {
        "ui/lwc_view.py": 1,
        "tests/test_lwc_overlays.py": 1,
        "tests/test_p12_mode_parity.py": 1,
        "tests/test_d48_presentation.py": 1,
        "tests/test_p32_overnight_band.py": 2,
    }
    # Built by concatenation so this pin's own source cannot trip the scan.
    forbidden = ["{" + '"pre", "post"}', "(" + '"pre", "post")']
    total = 0
    for rel, count in expected.items():
        source = (REPO / rel).read_text(encoding="utf-8")
        for literal in forbidden:
            assert literal not in source, (rel, literal)
        enumerations = _kind_enumerations(source)
        assert len(enumerations) == count, (rel, enumerations)
        for kinds in enumerations:
            assert "overnight" in kinds, (rel, kinds)
        total += len(enumerations)
    assert total == sum(expected.values())


def test_r9_four_docstring_sites_name_the_three_kinds():
    source = (REPO / "ui" / "lwc_view.py").read_text(encoding="utf-8")
    bullet = source[source.index("**overlays**"):
                    source.index("**multi-window hosting**")]
    assert "overnight" in bullet
    reference = source[source.index("# ── Phase 8 overlays"):
                       source.index("OVERLAY_CHANNEL = ")]
    assert "overnight" in reference
    assert "overnight" in LV.session_regions.__doc__
    assert "overnight" in LV._is_futures_symbol.__doc__

    # The pre/post hexes, alpha and z stay exactly as shipped.
    assert "#f59e0b" in source
    assert "#60a5fa" in source
    assert "SESSION_ALPHA = 0.10" in source
    assert "SESSION_Z = -10" in source


# ── renderer half (P32-02): the band service rendered as engine regions ─────
#
# Every case below asserts ``session_regions`` through its inputs and the
# colour table; its D129 end clamp is the one declared revision (the coverage
# gate and the two remaining drops are unchanged), so the regions are read off
# the pure function (and the view that wraps it). Fixtures are continuous at
# the timeframe's own step so the fractional indices stay on the row axis;
# sparse intra-session bars hold trading time open (``indices[-1] > n - 1``)
# and exercise the ``to <= indices[-1] + 0.5`` bound instead.

BREAK_DAY = 10
CHART_BACKGROUND = "#141822"


def bar_span(start_ts, end_ts, step_minutes, symbol="TEST", timeframe=None):
    """Continuous bars from ``start_ts`` through ``end_ts`` inclusive."""
    timeframe = timeframe if timeframe is not None else f"{step_minutes} mins"
    step = int(step_minutes) * 60
    return [make_bar(ts, symbol=symbol, timeframe=timeframe)
            for ts in range(start_ts, end_ts + step, step)]


def break_fixture(symbol="TEST", timeframe="5 mins"):
    """The AC-D110.1 break load: D 04:00-19:55, 21:00-23:55, D+1 00:00-16:00."""
    day = BREAK_DAY
    bars = bar_span(et_ts(2024, 1, day, 4, 0),
                    et_ts(2024, 1, day, 19, 55), 5, symbol, timeframe)
    bars += bar_span(et_ts(2024, 1, day, 21, 0),
                     et_ts(2024, 1, day, 23, 55), 5, symbol, timeframe)
    bars += bar_span(et_ts(2024, 1, day + 1, 0, 0),
                     et_ts(2024, 1, day + 1, 3, 55), 5, symbol, timeframe)
    bars += bar_span(et_ts(2024, 1, day + 1, 4, 0),
                     et_ts(2024, 1, day + 1, 15, 55), 5, symbol, timeframe)
    return bars


def boundary_fixture():
    """Continuous bars so every boundary instant in AC-D110.2 is a real bar."""
    day = BREAK_DAY
    bars = bar_span(et_ts(2024, 1, day, 4, 0),
                    et_ts(2024, 1, day, 20, 0), 5)
    bars += bar_span(et_ts(2024, 1, day + 1, 4, 0),
                     et_ts(2024, 1, day + 1, 9, 30), 5)
    return bars


def full_session_fixture(timeframe, day=10, month=1):
    """Two continuous 04:00-20:00 ET sessions at ``timeframe``'s own step."""
    step = int(timeframe.split()[0])
    bars = bar_span(et_ts(2024, month, day, 4, 0),
                    et_ts(2024, month, day, 20, 0), step, timeframe=timeframe)
    bars += bar_span(et_ts(2024, month, day + 1, 4, 0),
                     et_ts(2024, month, day + 1, 20, 0), step,
                     timeframe=timeframe)
    return bars


def rgb_channels(color):
    """``#rrggbb`` -> its three integer channels."""
    text = str(color).lstrip("#")
    return tuple(int(text[index:index + 2], 16) for index in (0, 2, 4))


def composite(color, alpha, background=CHART_BACKGROUND):
    """A region's colour composited over the chart background at ``alpha``."""
    foreground = rgb_channels(color)
    base = rgb_channels(background)
    return tuple(back + (front - back) * alpha
                 for front, back in zip(foreground, base))


def channel_distance(first, second):
    """Total channel units between two RGB triples."""
    return sum(abs(left - right) for left, right in zip(first, second))


class _SpySurface:
    """Records every attribute read and every call made on the sentinel."""

    def __init__(self, name, log):
        self._name = name
        self._log = log

    def __getattr__(self, attribute):
        self._log.append((self._name, attribute))
        return _SpySurface(f"{self._name}.{attribute}", self._log)

    def __call__(self, *args, **kwargs):
        self._log.append((self._name, "call"))
        return None


class _SpyHost:
    """A client/pacing/DB host the band render must never reach for."""

    def __init__(self):
        self.calls = []
        self.client = _SpySurface("client", self.calls)
        self.pacing = _SpySurface("pacing", self.calls)
        self.db = _SpySurface("db", self.calls)


def build_view(bars, timeframe, tz_offset=0.0, symbol="TEST"):
    """An independently built LWC view over ``bars`` (its own render pass)."""
    view = LV.LwcChartView(tz_offset=tz_offset)
    view.set_symbol(symbol)
    view.set_timeframe(timeframe)
    view.set_series("candles", bars)
    return view


def view_overnight_band(view, period):
    """The first overnight region's ``(start_ts, end_ts)`` via the view axis.

    A full 04:00-20:00 load now also emits the newest bar's own overnight span
    (D129); the reported band is the day's main one (the earliest by ``from``).
    """
    overnight = sorted(
        (region for region in view.overlays["session"]
         if region["kind"] == "overnight"),
        key=lambda region: region["from"])
    assert overnight, "no overnight region"
    region = overnight[0]
    return (
        LV.ts_for_fractional_index(
            region["from"], view.plotted_bars, view.logical_index, period),
        LV.ts_for_fractional_index(
            region["to"], view.plotted_bars, view.logical_index, period),
    )


# ── r1: grey, alpha/z, the composite floor and per-bar coverage ─────────────


def test_r1_grey_channels_composite_floor_and_per_bar_coverage():
    bars = break_fixture()
    regions = LV.session_regions(bars, bars, "5 mins", True)
    overnight = [region for region in regions if region["kind"] == "overnight"]
    assert len(overnight) == 1
    region = overnight[0]

    channels = rgb_channels(region["color"])
    assert max(channels) - min(channels) <= 12
    assert region["alpha"] == 0.10
    assert region["z"] == -10

    grey = composite(region["color"], region["alpha"])
    background = rgb_channels(CHART_BACKGROUND)
    assert channel_distance(grey, background) >= 12

    pre = [row for row in regions if row["kind"] == "pre"][0]
    post = [row for row in regions if row["kind"] == "post"][0]
    assert channel_distance(
        grey, composite(pre["color"], pre["alpha"])) >= 12
    assert channel_distance(
        grey, composite(post["color"], post["alpha"])) >= 12

    _xs, indices, _cmap = LV.drawing_axis(bars, "5 mins", True)
    window_start = et_ts(2024, 1, BREAK_DAY, 20, 0)
    window_end = et_ts(2024, 1, BREAK_DAY + 1, 4, 0)
    in_window = [position for position, bar in enumerate(bars)
                 if window_start <= bar.ts < window_end]
    assert len(in_window) == 84
    for position in in_window:
        covering = [row for row in overnight
                    if row["from"] <= indices[position] < row["to"]]
        assert len(covering) == 1, (position, bars[position].ts)


# ── r2: rendered boundaries touch; the four boundary bars classify ──────────


def test_r2_rendered_boundaries_touch_and_boundary_bars_classify():
    bars = boundary_fixture()
    regions = LV.session_regions(bars, bars, "5 mins", True)
    pre = [row for row in regions if row["kind"] == "pre"]
    post = [row for row in regions if row["kind"] == "post"]
    overnight = [row for row in regions if row["kind"] == "overnight"]
    assert len(overnight) == 1
    assert pre and post

    assert abs(post[0]["to"] - overnight[0]["from"]) <= 0.01
    next_pre = [row for row in pre
                if abs(row["from"] - overnight[0]["to"]) <= 0.01]
    assert len(next_pre) == 1

    ordered = sorted(regions, key=lambda row: row["from"])
    for earlier, later in zip(ordered, ordered[1:]):
        assert later["from"] >= earlier["to"] - 1e-9

    _xs, indices, _cmap = LV.drawing_axis(bars, "5 mins", True)

    def covering(ts):
        position = next(index for index, bar in enumerate(bars)
                        if bar.ts == ts)
        return [row["kind"] for row in regions
                if row["from"] <= indices[position] < row["to"]]

    assert covering(et_ts(2024, 1, BREAK_DAY, 20, 0)) == ["overnight"]
    assert covering(et_ts(2024, 1, BREAK_DAY + 1, 4, 0)) == ["pre"]
    assert covering(et_ts(2024, 1, BREAK_DAY + 1, 9, 30)) == []
    assert covering(et_ts(2024, 1, BREAK_DAY, 16, 0)) == ["post"]


# ── r3: clipped edges anchor at the axis ends, never extrapolate ────────────


def test_r3_clipped_edges_are_anchored_and_never_extrapolated():
    midnight = bar_span(et_ts(2024, 1, 10, 0, 0),
                        et_ts(2024, 1, 10, 4, 0), 5)
    morning = LV.session_regions(midnight, midnight, "5 mins", True)
    # D129: the 04:00 bar is inside the pre window and shades its own span.
    assert [row["kind"] for row in morning] == ["overnight", "pre"]
    assert morning[0]["from"] == 0
    assert morning[1]["from"] == len(midnight) - 1
    assert morning[1]["to"] == len(midnight) - 0.5

    evening_bars = bar_span(et_ts(2024, 1, 10, 4, 0),
                            et_ts(2024, 1, 10, 23, 55), 5)
    evening = LV.session_regions(evening_bars, evening_bars, "5 mins", True)
    heads = [row for row in evening if row["kind"] == "overnight"]
    assert len(heads) == 1
    assert heads[0]["to"] == len(evening_bars) - 0.5

    after_start = bar_span(et_ts(2024, 1, 10, 5, 0),
                           et_ts(2024, 1, 10, 9, 30), 5)
    clipped = LV.session_regions(after_start, after_start, "5 mins", True)
    assert [row["kind"] for row in clipped] == ["pre"]
    assert clipped[0]["from"] == 0

    for fixture in (midnight, evening_bars, after_start):
        for region in LV.session_regions(fixture, fixture, "5 mins", True):
            assert region["from"] >= 0
            assert region["to"] <= len(fixture) - 0.5


# ── r4: every gate yields nothing; the break yields exactly one region ──────


def test_r4_every_gate_yields_nothing_and_the_break_is_one_region():
    bars = break_fixture()
    assert LV.session_regions(bars, bars, "5 mins", False) == []

    for timeframe in ("1 day", "1 week", "1 month"):
        assert LV.session_regions(bars, bars, timeframe, True) == []

    for ext_hours in (True, False):
        assert LV.session_regions(bars, bars, "5 mins", ext_hours, "ES") == []

    rth_bars = []
    for day in (21, 22, 23, 24):
        rth_bars += bar_span(et_ts(2026, 9, day, 9, 30),
                             et_ts(2026, 9, day, 15, 59), 1,
                             timeframe="1 min")
    assert session_bands(rth_bars, "1 min") != []
    assert LV.session_regions(rth_bars, rth_bars, "1 min", True) == []

    off_axis = bar_span(et_ts(2024, 1, 10, 4, 0),
                        et_ts(2024, 1, 10, 4, 5), 5)
    off_axis += bar_span(et_ts(2024, 1, 10, 19, 0),
                         et_ts(2024, 1, 10, 19, 0), 5)
    assert session_bands(off_axis, "5 mins") != []
    # D129: a sparse axis's newest bar sits at a logical index well past the
    # bar count (``indices[-1] == 180`` for 3 bars), so the clamp is the
    # newest bar's right edge in logical-index space. The pre band ends at its
    # own 09:30 window edge (interpolated on the axis), and the post band that
    # covers the 19:00 bar ends at that bar's right edge rather than being
    # truncated by the bar count or extrapolated one index past the axis.
    sparse = LV.session_regions(off_axis, off_axis, "5 mins", True)
    _xs, indices, _cmap = LV.drawing_axis(off_axis, "5 mins", True)
    assert len(sparse) == 2
    assert sparse[0]["kind"] == "pre"
    assert sparse[1]["kind"] == "post"
    pre_end = LV.fractional_index_for_ts(
        et_ts(2024, 1, 10, 9, 30), off_axis, "5 mins", True)
    assert sparse[0]["from"] == 0
    assert sparse[0]["to"] == pre_end
    assert pre_end < indices[-1] + 0.5
    assert sparse[1]["from"] == LV.fractional_index_for_ts(
        et_ts(2024, 1, 10, 16, 0), off_axis, "5 mins", True)
    assert sparse[1]["to"] == indices[-1] + 0.5
    assert all(row["to"] <= indices[-1] + 0.5 for row in sparse)

    break_bars = [
        make_bar(et_ts(2024, 1, 10, 19, 55)),
        make_bar(et_ts(2024, 1, 10, 21, 0)),
        make_bar(et_ts(2024, 1, 10, 23, 55)),
        make_bar(et_ts(2024, 1, 11, 0, 0)),
        make_bar(et_ts(2024, 1, 11, 3, 55)),
        make_bar(et_ts(2024, 1, 11, 4, 0)),
    ]
    regions = LV.session_regions(break_bars, break_bars, "5 mins", True)
    overnight = [row for row in regions if row["kind"] == "overnight"]
    assert len(overnight) == 1
    region = overnight[0]
    _xs, indices, _cmap = LV.drawing_axis(break_bars, "5 mins", True)
    # The collapsed 19:55 -> 21:00 break sits inside the span: the region
    # starts strictly between the two bars that straddle it and covers the
    # bars after it on both sides of midnight.
    assert indices[0] < region["from"] < indices[1]
    assert region["from"] <= indices[1] < region["to"]
    assert region["from"] <= indices[3] < region["to"]
    assert region["to"] == indices[-1]


# ── r5: plotted indices, ts immutability and the silent data path ───────────


def test_r5_plotted_indices_ts_and_the_data_path_stay_untouched(qapp):
    bars = break_fixture()
    ts_before = [bar.ts for bar in bars]
    plotted = chart_model.plotted_index_rows(bars, "5 mins", True)
    assert plotted == list(range(len(bars)))

    regions = LV.session_regions(bars, bars, "5 mins", True)
    assert regions
    assert [bar.ts for bar in bars] == ts_before

    # The spy host is present on every seam a load path would reach for; the
    # render must not read or call any of them (client / pacing / DB).
    view = build_view(bars, "5 mins")
    spy = _SpyHost()
    view._host = spy
    view._client = spy.client
    view._pacing = spy.pacing
    view._db = spy.db
    view.set_extended_hours(True)

    assert spy.calls == []
    assert view.overlays["session"] == regions
    assert [bar.ts for bar in bars] == ts_before


# ── r6: views agree; another timeframe keeps the ET windows ─────────────────


def test_r6_views_agree_and_the_call_site_passes_the_five_inputs(qapp):
    five_minute = full_session_fixture("5 mins")
    first = build_view(five_minute, "5 mins")
    second = build_view(five_minute, "5 mins")
    assert first.overlays["session"]
    assert first.overlays["session"] == second.overlays["session"]

    fifteen_minute = full_session_fixture("15 mins")
    other = build_view(fifteen_minute, "15 mins")
    expected = (et_ts(2024, 1, BREAK_DAY, 20, 0),
                et_ts(2024, 1, BREAK_DAY + 1, 4, 0))
    assert view_overnight_band(first, 300) == expected
    assert view_overnight_band(other, 900) == expected

    five_region = [row for row in first.overlays["session"]
                   if row["kind"] == "overnight"][0]
    fifteen_region = [row for row in other.overlays["session"]
                      if row["kind"] == "overnight"][0]
    assert five_region["from"] != fifteen_region["from"]

    source = textwrap.dedent(inspect.getsource(LV.LwcChartView._render_overlays))
    calls = [node for node in ast.walk(ast.parse(source))
             if isinstance(node, ast.Call)
             and isinstance(node.func, ast.Name)
             and node.func.id == "session_regions"]
    assert len(calls) == 1
    call = calls[0]
    assert call.keywords == []
    assert [ast.unparse(argument) for argument in call.args] == [
        "self._bars", "self._plotted", "self._timeframe",
        "self._ext_hours", "self._symbol"]


# ── r7: a UTC view sees the ZoneInfo-derived winter/summer instants ─────────


def test_r7_utc_view_maps_winter_and_summer_bands_through_zoneinfo(qapp):
    winter_bars = full_session_fixture("15 mins", month=1)
    summer_bars = full_session_fixture("15 mins", month=7)
    winter = build_view(winter_bars, "15 mins", tz_offset=0)
    summer = build_view(summer_bars, "15 mins", tz_offset=0)
    assert winter.tz_offset == 0
    assert summer.tz_offset == 0

    winter_start, winter_end = view_overnight_band(winter, 900)
    summer_start, summer_end = view_overnight_band(summer, 900)

    # Winter (EST): 20:00 ET -> 01:00 UTC, 04:00 ET -> 09:00 UTC.
    assert datetime.fromtimestamp(winter_start, tz=timezone.utc) == datetime(
        2024, 1, 11, 1, 0, tzinfo=timezone.utc)
    assert datetime.fromtimestamp(winter_end, tz=timezone.utc) == datetime(
        2024, 1, 11, 9, 0, tzinfo=timezone.utc)
    # Summer (EDT): 20:00 ET -> 00:00 UTC, 04:00 ET -> 08:00 UTC.
    assert datetime.fromtimestamp(summer_start, tz=timezone.utc) == datetime(
        2024, 7, 11, 0, 0, tzinfo=timezone.utc)
    assert datetime.fromtimestamp(summer_end, tz=timezone.utc) == datetime(
        2024, 7, 11, 8, 0, tzinfo=timezone.utc)

    # The very same instants the service derives through ZoneInfo — never a
    # fixed offset (the UTC start hour moves 01:00 -> 00:00 with DST).
    winter_band = [band for band in session_bands(winter_bars, "15 mins")
                   if band["kind"] == "overnight"][0]
    summer_band = [band for band in session_bands(summer_bars, "15 mins")
                   if band["kind"] == "overnight"][0]
    assert (winter_start, winter_end) == (
        winter_band["start_ts"], winter_band["end_ts"])
    assert (summer_start, summer_end) == (
        summer_band["start_ts"], summer_band["end_ts"])
    assert winter_start == int(datetime(
        2024, 1, 10, 20, 0, tzinfo=EASTERN).timestamp())
    assert summer_start == int(datetime(
        2024, 7, 10, 20, 0, tzinfo=EASTERN).timestamp())
