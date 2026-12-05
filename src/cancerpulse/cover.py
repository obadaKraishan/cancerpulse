"""The dataset's cover, drawn from its own tables.

Ridgelines of the 16 most-read cancers in English Wikipedia: one line per article, daily from
July 2015 (a 7-day mean, so the lines read at this size), each scaled to its own peak, most-read
at the top, with each October lightly shaded. Each ridge is filled with the paper color, so a
ridge in front hides the one behind it and no two lines cross; a ridge rises at most one and a
half rows, so only spikes pass in front of the row above. Breast cancer's line is drawn in one
accent color, so its October peaks stand out against the shaded Octobers. Days before an
article's series starts are not drawn.

The family of covers: 1600 by 800 pixels, ground ``#F3EEE3``, ink ``#1E2228``, grey
``#5F646D``, soft ``#9C978D``, type Inter (SIL Open Font License 1.1; taken from its official
release, not kept in this repository). Two files, tracked in ``assets/``:

- ``cancerpulse_kaggle.png``: the picture alone, no text (Kaggle's header is small and its
  thumbnail a square crop); the Kaggle folder copies it as ``dataset-cover-image.png``;
- ``cancerpulse_cover.png``: with the name, a one-line caption and a source line (the data
  card shows it).

``cancerpulse cover`` draws both from the built tables; matplotlib (a development dependency)
does the drawing.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

WIDTH, HEIGHT, DPI = 1600, 800, 100
GROUND, INK, GREY, SOFT = "#F3EEE3", "#1E2228", "#5F646D", "#9C978D"
ACCENT = "#B23A68"  # breast cancer's line
ACCENT_QID = "Q128581"
RIDGES = 16
LIFT = 1.5  # a ridge's peak, in rows
SMOOTH_DAYS = 7
EN = "en.wikipedia"
FONT_FILES = ("Inter-Regular.ttf", "Inter-SemiBold.ttf")


@dataclass(frozen=True)
class Ridge:
    qid: str
    name: str
    values: list[float | None]  # one per day from ``start``; None before the series starts


def smooth(values: Sequence[int | None], days: int = SMOOTH_DAYS) -> list[float | None]:
    """A centred mean over ``days`` days, of the days that have a value."""
    half = days // 2
    out: list[float | None] = []
    for i in range(len(values)):
        if values[i] is None:
            out.append(None)
            continue
        window = [v for v in values[max(0, i - half) : i + half + 1] if v is not None]
        out.append(sum(window) / len(window))
    return out


def scaled(values: Sequence[float | None]) -> list[float | None]:
    """Each value over the series' own peak."""
    peak = max((v for v in values if v is not None), default=0) or 1
    return [None if v is None else v / peak for v in values]


def ridges(tables_dir: Path, start: date, end: date, n: int = RIDGES) -> list[Ridge]:
    """The ``n`` cancers most read in English Wikipedia over the span, most-read first."""
    topics = pq.read_table(tables_dir / "topics.parquet").to_pylist()
    names = {t["qid"]: t["en_title"] or t["label_en"] or t["qid"] for t in topics
             if t["kind"] == "cancer"}  # fmt: skip
    lang = pq.read_table(
        tables_dir / "views_language_daily.parquet",
        filters=[("project", "=", EN)],
        columns=["date", "qid", "views"],
    )
    lang = lang.filter(pc.is_in(lang["qid"], value_set=pa.array(sorted(names))))
    sums = lang.group_by(["qid"]).aggregate([("views", "sum")]).to_pylist()
    top = [r["qid"] for r in sorted(sums, key=lambda r: (-r["views_sum"], r["qid"]))[:n]]
    days = (end - start).days + 1
    out = []
    for qid in top:
        part = lang.filter(pc.equal(lang["qid"], qid))
        by_day = dict(zip(part["date"].to_pylist(), part["views"].to_pylist(), strict=True))
        values = [by_day.get(start + timedelta(days=i)) for i in range(days)]
        out.append(Ridge(qid, names[qid], scaled(smooth(values))))
    return out


def _fonts(font_dir: Path | None) -> tuple[str, str]:
    """The regular and semibold family names, after adding Inter's files to matplotlib."""
    if font_dir is None:
        return "DejaVu Sans", "DejaVu Sans"
    from matplotlib import font_manager

    found = []
    for name in FONT_FILES:
        hits = sorted(font_dir.rglob(name))
        if not hits:
            raise FileNotFoundError(f"{name} is not under {font_dir}")
        font_manager.fontManager.addfont(str(hits[0]))
        found.append(font_manager.FontProperties(fname=str(hits[0])).get_name())
    return found[0], found[1]


def fit(fig: object, text: object, width_px: float, smallest: float = 10.0) -> float:
    """Shrink ``text`` until it is at most ``width_px`` wide; returns its font size."""
    renderer = fig.canvas.get_renderer()  # type: ignore[attr-defined]
    size = text.get_fontsize()  # type: ignore[attr-defined]
    while text.get_window_extent(renderer).width > width_px and size > smallest:  # type: ignore[attr-defined]
        size -= 0.5
        text.set_fontsize(size)  # type: ignore[attr-defined]
    return size


def draw(
    path: Path,
    lines: list[Ridge],
    start: date,
    with_text: bool,
    font_dir: Path | None = None,
    caption: str = "",
    source: str = "",
    accent: str | None = ACCENT_QID,
    lift: float = LIFT,
) -> Path:
    """Write the cover (``with_text``: name, caption, source line) as a 1600 x 800 PNG; the
    ridge of ``accent`` (a Wikidata id) is drawn in the accent color."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    regular, semibold = _fonts(font_dir)
    fig = plt.figure(figsize=(WIDTH / DPI, HEIGHT / DPI), dpi=DPI, facecolor=GROUND)
    box = [0.05, 0.13, 0.90, 0.60] if with_text else [0.04, 0.07, 0.92, 0.86]
    ax = fig.add_axes(box)
    ax.set_facecolor(GROUND)
    ax.axis("off")
    days = max((len(r.values) for r in lines), default=1)
    end = start + timedelta(days=days - 1)
    for year in range(start.year, end.year + 1):
        a, b = date(year, 10, 1), date(year, 10, 31)
        if b < start or a > end:
            continue
        ax.axvspan((max(a, start) - start).days, (min(b, end) - start).days, color=SOFT,
                   alpha=0.16, linewidth=0, zorder=0)  # fmt: skip
    gap = 1.0
    n = len(lines)
    for i, r in enumerate(lines):
        base = (n - 1 - i) * gap
        xs = [d for d, v in enumerate(r.values) if v is not None]
        ys = [base + r.values[d] * lift for d in xs]  # type: ignore[operator]
        if not xs:
            continue
        z = 2 * i + 1
        color, width = (ACCENT, 1.5) if r.qid == accent else (INK, 1.05)
        ax.fill_between(xs, base - 0.02, ys, color=GROUND, linewidth=0, zorder=z)
        ax.plot(xs, ys, color=color, linewidth=width, zorder=z + 1, solid_joinstyle="round")
        ax.plot([xs[0], xs[-1]], [base, base], color=SOFT, linewidth=0.6, zorder=z + 1)
    ax.set_xlim(0, days - 1)
    ax.set_ylim(-0.2, (n - 1) * gap + lift + 0.1)
    if with_text:
        fig.text(0.05, 0.885, "CancerPulse", fontsize=44, color=INK, fontfamily=semibold,
                 va="center")  # fmt: skip
        line = fig.text(0.05, 0.80, caption, fontsize=17, color=GREY, fontfamily=regular,
                        va="center")  # fmt: skip
        fit(fig, line, 0.90 * WIDTH)
        fig.text(0.05, 0.045, source, fontsize=12.5, color=SOFT, fontfamily=regular,
                 va="center")  # fmt: skip
        for year in range(start.year + 1, end.year + 1):
            x = box[0] + box[2] * (date(year, 1, 1) - start).days / (days - 1)
            fig.text(x, 0.105, str(year), fontsize=11, color=GREY, fontfamily=regular,
                     ha="center", va="center")  # fmt: skip
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=DPI, facecolor=GROUND, metadata={"Software": None})
    plt.close(fig)
    return path
