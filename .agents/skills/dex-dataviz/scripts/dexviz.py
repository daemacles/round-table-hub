#!/usr/bin/env python3
# dexiotites:managed. The dexiotites installer owns this file and replaces it
#   on update. An edit made here is reported as a conflict and stops the update.
#   To change this skill for this project alone, copy its folder under another
#   name and edit the copy; the installer's --no-skill option leaves this one
#   out. To change this file for every project, report it: see section 12 of
#   docs/SOFTWARE-ENGINEERING.md.
"""The dex-dataviz visual language as code: one set of values, every renderer.

The skill `dex-dataviz` defines one look for plots, diagrams and mathematical
figures. This file is the single place its values live. Matplotlib reads them
through `apply()`. Graphviz, Mermaid and hand-written SVG or HTML read them as
text printed by the `tokens` command. The `check` command reads a finished file
and reports any colour or typeface that is not part of the language.

Usage:
    python3 dexviz.py tokens --format {json,css,dot,mermaid}
        Print the language in the form one renderer takes.
    python3 dexviz.py render FILE [--out DIR]
        Draw a Graphviz (.dot, .gv) or Mermaid (.mmd) diagram in the language,
        as SVG, PDF and PNG beside the source or in DIR. Needs `dot` and
        `rsvg-convert` for Graphviz, `mmdc` for Mermaid. Exit status 2 if a
        program is missing or fails. Prints a WARNING if no Computer Modern
        typeface is installed, because the renderers then use another one.
    python3 dexviz.py check FILE [FILE ...]
        Report colours and typefaces outside the language in .svg, .dot, .gv,
        .mmd, .html, .css and .md files. Exit status 1 if there are findings.
        Meant for sources and for matplotlib's SVG; an SVG that Mermaid wrote
        carries Mermaid's own unused style rules and is not worth checking.
    python3 dexviz.py demo DIR
        Draw a specimen sheet into DIR, to see the language on this machine.

In a plotting script:
    import dexviz
    dexviz.apply()
    fig, ax = plt.subplots(figsize=dexviz.figsize("single"))
    ...
    dexviz.save(fig, "figures/response")

Colour values are Paul Tol's, copied from https://sronpersonalpages.nl/~pault/
(read 2026-12-09): bright, pale, nightfall, and the banded schemes with 12 and
20 colours. Bright, pale and nightfall were also compared with the `tol-colors`
package, version 2.2.0. Only the standard library is needed for `tokens` and
`check`; `apply`, `save`, `nightfall` and `demo` need matplotlib 3.6 or newer.
`render` starts other programs and writes a temporary file for Mermaid.
Requires Python 3.9 or newer.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

BLACK = "#000000"
WHITE = "#FFFFFF"
# Grid lines and other marks that must stay behind the data. Tol's pale grey.
GRID = "#DDDDDD"

# Series colours, in the order Tol gives for picking them in sequence.
BRIGHT = {
    "blue": "#4477AA",
    "red": "#EE6677",
    "green": "#228833",
    "yellow": "#CCBB44",
    "cyan": "#66CCEE",
    "purple": "#AA3377",
    "grey": "#BBBBBB",
}

# Fills behind black text: diagram nodes and highlighted table cells. Each
# pairs with the bright colour of the same name, which draws its outline.
PALE = {
    "blue": "#BBCCEE",
    "red": "#FFCCCC",
    "green": "#CCDDAA",
    "yellow": "#EEEEBB",
    "cyan": "#CCEEFF",
    "grey": "#DDDDDD",
}

# Four hue bands (purple, blue, green, orange to red), light to dark within a
# band. Every colour has a different grey value.
BANDED12 = (
    "#D2D1E2", "#C1A7C4", "#AD7BA4",
    "#93C7EC", "#6DA1D6", "#3E79BD",
    "#B8D29E", "#7BB47D", "#2C925B",
    "#F4A937", "#EB7121", "#D9070D",
)
BANDED20 = (
    "#D2D1E2", "#C8B9D1", "#BEA0BF", "#B287AD", "#A56B99",
    "#9ACFF1", "#85BAE4", "#6FA3D7", "#578DC9", "#3774BA",
    "#BFD6A1", "#9CC48E", "#78B27B", "#4F9F68", "#058A53",
    "#F6B93D", "#F29B31", "#ED7A24", "#E65318", "#D9070D",
)
BANDS = 4

# Diverging gradient: dark teal, through a pale centre, to dark red.
NIGHTFALL = (
    "#125A56", "#00767B", "#238F9D", "#42A7C6", "#60BCE9", "#9DCCEF",
    "#C6DBED", "#DEE6E7", "#ECEADA", "#F0E6B2", "#F9D576", "#FFB954",
    "#FD9A44", "#F57634", "#E94C1F", "#D11807", "#A01813",
)
NIGHTFALL_CENTRE = 8
# Colour for missing or invalid values on a nightfall scale, as Tol gives it.
NIGHTFALL_BAD = WHITE

# Dash patterns in points (on, off, ...), paired with the series colours so
# that a series is never identified by colour alone. () is a solid line.
DASHES = ((), (5, 2), (1, 1.5), (5, 2, 1, 2), (8, 2), (3, 1, 1, 1, 1, 1), (2, 3))
# Marker shapes in matplotlib's notation, in the same order as the colours.
MARKERS = ("o", "s", "^", "D", "v", "P", "X")

# Typeface names, first available wins. Latin Modern and CMU are Computer
# Modern with full Unicode coverage; cmr10 and cmtt10 ship inside matplotlib.
SERIF = ("Latin Modern Roman", "CMU Serif", "Computer Modern Serif", "cmr10")
MONO = ("Latin Modern Mono", "CMU Typewriter Text", "Computer Modern Typewriter", "cmtt10")

# Sizes in points at the size the figure is printed or shown.
TEXT_PT = {"title": 10, "label": 9, "tick": 8, "note": 8, "min": 7}
LINE_PT = {"data": 1.2, "frame": 0.6, "grid": 0.4, "node": 0.8, "edge": 0.8}
# Figure widths in inches: one journal column and a full page width.
WIDTH_IN = {"single": 3.5, "double": 7.0}
# Factor on text and line sizes for a figure that will be projected.
SLIDE_SCALE = 1.6

_HEX = re.compile(r"#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b")
_FONT = re.compile(
    r"""font-family\s*[:=]\s*["']?([^;"'}<]+)|fontname\s*=\s*"?([^",\]]+)|"""
    r"""["']?fontFamily["']?\s*:\s*["'](?:\\["'])?([^"'\\]+)""",
    re.IGNORECASE,
)
_CHECKED_SUFFIXES = (".svg", ".dot", ".gv", ".mmd", ".html", ".css", ".md")
# Largest distance, in 0-255 RGB units, between a colour and the nightfall
# curve for the colour to count as a point of the gradient. Rounding a blended
# colour to 8 bits moves it by less than 1 unit on each channel.
_ON_CURVE = 2.0
# Longest time one program may take to draw a diagram.
# RATIONALE-UNKNOWN: 120 s is a guess; the first `mmdc` run on a machine took
# about 10 s here. Is there a diagram that needs longer?
_RENDER_SECONDS = 120
# Enlargement of a PNG over the diagram's size in CSS pixels (96 per inch), so
# that the picture is sharp at about 300 pixels per inch.
_PNG_ZOOM = 3


def language_colors() -> set[str]:
    """Return every fixed colour of the language as upper-case `#RRGGBB` strings."""
    fixed = {BLACK, WHITE, GRID, *BRIGHT.values(), *PALE.values()}
    return fixed | set(BANDED12) | set(BANDED20) | set(NIGHTFALL)


def series_colors(n: int) -> list[str]:
    """Choose the colours for `n` series that have no order among them.

    One scheme is used for the whole figure; schemes are never mixed.

    Args:
        n: Number of series, 1 to 20.

    Returns:
        `n` colours: bright for up to 7, bright plus black for 8, the first `n`
        of banded-12 for 9 to 12, and the first `n` of banded-20 for 13 to 20.

    Raises:
        ValueError: if `n` is below 1 or above 20. Above 20 the figure needs
            another form: small multiples, or the smallest series merged.
    """
    if n < 1:
        raise ValueError("a figure needs at least one series")
    if n <= len(BRIGHT):
        return list(BRIGHT.values())[:n]
    if n == len(BRIGHT) + 1:
        return [*BRIGHT.values(), BLACK]
    if n <= len(BANDED12):
        return list(BANDED12[:n])
    if n <= len(BANDED20):
        return list(BANDED20[:n])
    raise ValueError(
        f"{n} series: no scheme has more than {len(BANDED20)} colours. "
        "Use small multiples or merge the smallest series."
    )


def grouped_colors(sizes: list[int]) -> list[list[str]]:
    """Choose colours for series that fall into groups, one hue band per group.

    Args:
        sizes: Number of series in each group, in order. At most 4 groups of at
            most 5 series each.

    Returns:
        One list of colours per group, light to dark. Banded-12 is used when
        every group has at most 3 series, otherwise banded-20.

    Raises:
        ValueError: if there are more than 4 groups, or a group is empty or
            has more than 5 series.
    """
    if not sizes or len(sizes) > BANDS:
        raise ValueError(f"the banded schemes have {BANDS} hue bands; got {len(sizes)} groups")
    scheme = BANDED12 if max(sizes) <= len(BANDED12) // BANDS else BANDED20
    per_band = len(scheme) // BANDS
    if min(sizes) < 1 or max(sizes) > per_band:
        raise ValueError("each group needs 1 to 5 series")
    return [list(scheme[g * per_band:g * per_band + size]) for g, size in enumerate(sizes)]


def nightfall_colors(kind: str = "diverging") -> list[str]:
    """Return the nightfall colours for one kind of ordered data.

    Args:
        kind: "diverging" for values on both sides of a reference value: all 17
            colours, teal to red. "warm" or "cool" for values that only
            increase from a low end: the half from the pale centre to dark red,
            or from the pale centre to dark teal. Each half runs light to dark.

    Returns:
        The colours in order of increasing value.

    Raises:
        ValueError: if `kind` is not one of the three names.
    """
    if kind == "diverging":
        return list(NIGHTFALL)
    if kind == "warm":
        return list(NIGHTFALL[NIGHTFALL_CENTRE:])
    if kind == "cool":
        return list(NIGHTFALL[NIGHTFALL_CENTRE::-1])
    raise ValueError(f"unknown nightfall kind {kind!r}; use diverging, warm or cool")


def nightfall(kind: str = "diverging", steps: int | None = None):
    """Build a matplotlib colour map from nightfall.

    Args:
        kind: As for `nightfall_colors`.
        steps: None for a continuous map. A number of 2 or more for that many
            flat steps, taken at equal distances along the continuous map; an
            odd number keeps the pale centre of a diverging map.

    Returns:
        A matplotlib `Colormap` named `nightfall`, `nightfall_warm` or
        `nightfall_cool`, with missing values drawn in `NIGHTFALL_BAD`.

    Raises:
        ValueError: if `kind` is unknown or `steps` is below 2.
    """
    from matplotlib.colors import LinearSegmentedColormap, ListedColormap

    name = "nightfall" if kind == "diverging" else f"nightfall_{kind}"
    stops = nightfall_colors(kind)
    cmap = LinearSegmentedColormap.from_list(name, stops)
    if steps is not None:
        if steps < 2:
            raise ValueError("a stepped colour map needs at least 2 steps")
        # Blended here, not read from the continuous map: its table of 256
        # entries does not hold the 17 colours exactly.
        rgb = [[channel / 255 for channel in _rgb(c)] for c in stops]
        picked = []
        for i in range(steps):
            position = i / (steps - 1) * (len(rgb) - 1)
            low = min(int(position), len(rgb) - 2)
            t = position - low
            picked.append([a + t * (b - a) for a, b in zip(rgb[low], rgb[low + 1])])
        cmap = ListedColormap(picked, name=name)
    cmap.set_bad(NIGHTFALL_BAD)
    return cmap


def figsize(width: str | float = "single", aspect: float = 0.62) -> tuple[float, float]:
    """Return a figure size in inches.

    Args:
        width: "single" (3.5 in, one journal column), "double" (7.0 in, a full
            page width), or a width in inches.
        aspect: Height divided by width. The default is close to the golden
            ratio; use 1.0 when both axes carry the same quantity.

    Returns:
        (width, height) in inches.
    """
    inches = WIDTH_IN[width] if isinstance(width, str) else float(width)
    return (inches, inches * aspect)


def apply(context: str = "paper") -> None:
    """Set matplotlib's defaults to the visual language, for the whole process.

    Sets Computer Modern text and mathematics, the bright colours paired with
    dash patterns as the series cycle, thin black frames, no legend box, no top
    or right spine, constrained layout, and nightfall as the default colour
    map. Registers the three nightfall maps by name.

    Args:
        context: "paper" for a figure read at its printed size, or "slide" for
            one that is projected: text and lines are scaled by `SLIDE_SCALE`.

    Raises:
        ValueError: if `context` is neither "paper" nor "slide".
    """
    import matplotlib as mpl
    from cycler import cycler

    if context not in ("paper", "slide"):
        raise ValueError(f"unknown context {context!r}; use paper or slide")
    k = SLIDE_SCALE if context == "slide" else 1.0
    for kind in ("diverging", "warm", "cool"):
        cmap = nightfall(kind)
        if cmap.name not in mpl.colormaps:
            mpl.colormaps.register(cmap)
    colors = list(BRIGHT.values())
    dashes = [(0, d) if d else "-" for d in DASHES]
    mpl.rcParams.update({
        "font.family": "serif",
        "font.serif": [*SERIF, "DejaVu Serif"],
        "font.monospace": [*MONO, "DejaVu Sans Mono"],
        "mathtext.fontset": "cm",
        # Tick labels go through the mathematics renderer, so that the minus
        # sign exists even when only cmr10 is installed.
        "axes.formatter.use_mathtext": True,
        "font.size": TEXT_PT["label"] * k,
        "axes.titlesize": TEXT_PT["title"] * k,
        "axes.labelsize": TEXT_PT["label"] * k,
        "xtick.labelsize": TEXT_PT["tick"] * k,
        "ytick.labelsize": TEXT_PT["tick"] * k,
        "legend.fontsize": TEXT_PT["note"] * k,
        "axes.prop_cycle": cycler(color=colors) + cycler(linestyle=dashes),
        "lines.linewidth": LINE_PT["data"] * k,
        "lines.markersize": 4 * k,
        "axes.linewidth": LINE_PT["frame"] * k,
        "xtick.major.width": LINE_PT["frame"] * k,
        "ytick.major.width": LINE_PT["frame"] * k,
        "grid.linewidth": LINE_PT["grid"] * k,
        "grid.color": GRID,
        "axes.axisbelow": True,
        "axes.edgecolor": BLACK,
        "axes.labelcolor": BLACK,
        "text.color": BLACK,
        "xtick.color": BLACK,
        "ytick.color": BLACK,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "legend.frameon": False,
        "figure.facecolor": WHITE,
        "axes.facecolor": WHITE,
        "savefig.facecolor": WHITE,
        "figure.constrained_layout.use": True,
        "image.cmap": "nightfall",
        "figure.dpi": 150,
        "savefig.dpi": 300,
        # Type 42 keeps text in a PDF as text. Paths keep the look of an SVG
        # on a machine that lacks the typeface.
        "pdf.fonttype": 42,
        "svg.fonttype": "path",
    })


def save(fig, stem: str | Path, formats: tuple[str, ...] = ("pdf", "svg", "png")) -> list[Path]:
    """Write a figure once per format, at the size it was made.

    Args:
        fig: A matplotlib figure.
        stem: Output path without a suffix. Missing folders are created.
        formats: File suffixes to write. PDF and SVG are vector files for the
            document; PNG is the copy to look at.

    Returns:
        The paths written, in the order of `formats`.

    Raises:
        ValueError: if a character in the figure's text has no glyph in the
            typeface, which would print as an empty box. Greek letters and
            mathematical signs belong between dollar signs, where the
            mathematics typeface draws them. Files written before the
            character was met are left in place.
    """
    stem = Path(stem)
    stem.parent.mkdir(parents=True, exist_ok=True)
    written = []
    for suffix in formats:
        path = stem.with_name(f"{stem.name}.{suffix}")
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            fig.savefig(path)
        missing = sorted({str(w.message) for w in caught if "missing from font" in str(w.message)})
        if missing:
            raise ValueError("write these characters as mathematics, between dollar signs: "
                             + "; ".join(missing))
        written.append(path)
    return written


def _run(command: list[str], data: bytes | None = None) -> bytes:
    """Run a program and return what it printed.

    Args:
        command: Program name and arguments.
        data: Bytes to give the program as its input, or None.

    Returns:
        The program's standard output.

    Raises:
        RuntimeError: if the program is not installed, exits with an error, or
            runs for more than `_RENDER_SECONDS`.
    """
    if shutil.which(command[0]) is None:
        raise RuntimeError(f"`{command[0]}` is not installed")
    try:
        done = subprocess.run(command, input=data, capture_output=True, timeout=_RENDER_SECONDS,
                              check=False)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"`{command[0]}` ran for more than {_RENDER_SECONDS} s") from error
    if done.returncode != 0:
        raise RuntimeError(f"`{command[0]}` failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def typeface_warning() -> str:
    """Say whether a diagram renderer will find Computer Modern on this machine.

    Graphviz, `rsvg-convert` and `mmdc` take typefaces from the system, and
    draw with another one, without an error, when the named one is missing.

    Returns:
        An empty string if `fc-list` reports one of the `SERIF` families.
        Otherwise one sentence saying what is wrong, for the user to be told.
    """
    try:
        families = _run(["fc-list", ":", "family"]).decode(errors="replace").lower()
    except RuntimeError:
        return "could not confirm that a Computer Modern typeface is installed: `fc-list` did not run"
    if any(name.lower() in families for name in SERIF):
        return ""
    return ("no Computer Modern typeface is installed (Latin Modern or CMU), so the text was "
            "drawn in another typeface")


def render(source: Path, out_dir: Path | None = None) -> list[Path]:
    """Draw a diagram source in the visual language, as SVG, PDF and PNG.

    A Graphviz source gets the language's default attributes inserted after
    its first `{`, so attributes the source sets itself still win. Graphviz
    lays the graph out, then `rsvg-convert` draws the text, because older
    Graphviz versions do not find OpenType typefaces; text in the SVG becomes
    outlines, so the file looks the same where the typeface is not installed.
    A Mermaid source is drawn by `mmdc` with the language as its configuration.

    Args:
        source: A `.dot`, `.gv` or `.mmd` file.
        out_dir: Folder for the output. None means the source's folder.

    Returns:
        The three paths written: SVG, PDF, PNG.

    Raises:
        ValueError: if the suffix is none of the three, or a Graphviz source
            has no `{`.
        RuntimeError: if a program that is needed is missing or fails.
    """
    out_dir = source.parent if out_dir is None else out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs = [out_dir / f"{source.stem}.{suffix}" for suffix in ("svg", "pdf", "png")]
    suffix = source.suffix.lower()
    if suffix in (".dot", ".gv"):
        text = source.read_text(encoding="utf-8")
        brace = text.find("{")
        if brace < 0:
            raise ValueError(f"{source}: no '{{' found; is this a Graphviz graph?")
        styled = text[:brace + 1] + "\n" + tokens("dot") + text[brace + 1:]
        drawn = _run(["dot", "-Tsvg"], styled.encode("utf-8"))
        for path in outputs:
            options = ["-z", str(_PNG_ZOOM)] if path.suffix == ".png" else []
            path.write_bytes(_run(["rsvg-convert", "-f", path.suffix[1:], *options], drawn))
        return outputs
    if suffix == ".mmd":
        with tempfile.TemporaryDirectory() as scratch:
            config = Path(scratch) / "mermaid.json"
            config.write_text(tokens("mermaid"), encoding="utf-8")
            command = ["mmdc", "-i", str(source), "-c", str(config), "-b", WHITE]
            if hasattr(os, "geteuid") and os.geteuid() == 0:
                # Chromium refuses to start its sandbox as root, the usual
                # user inside a container.
                launch = Path(scratch) / "launch.json"
                launch.write_text('{"args": ["--no-sandbox"]}', encoding="utf-8")
                command += ["-p", str(launch)]
            for path in outputs:
                options = {".png": ["-s", str(_PNG_ZOOM)], ".pdf": ["-f"]}.get(path.suffix, [])
                _run([*command, "-o", str(path), *options])
        return outputs
    raise ValueError(f"{source}: cannot render a {suffix or 'suffixless'} file; use .dot, .gv or .mmd")


def tokens(fmt: str) -> str:
    """Render the language in the form one renderer takes.

    Args:
        fmt: "json" for every value by name; "css" for custom properties and
            base rules for SVG or HTML; "dot" for Graphviz default attributes
            to paste at the top of a graph; "mermaid" for a Mermaid
            configuration file.

    Returns:
        The text, ending in a newline.

    Raises:
        ValueError: if `fmt` is not one of the four names.
    """
    serif_css = ", ".join(f'"{name}"' for name in SERIF) + ", serif"
    mono_css = ", ".join(f'"{name}"' for name in MONO) + ", monospace"
    if fmt == "json":
        data = {
            "black": BLACK, "white": WHITE, "grid": GRID,
            "bright": BRIGHT, "pale": PALE,
            "banded12": BANDED12, "banded20": BANDED20,
            "nightfall": NIGHTFALL, "nightfall_bad": NIGHTFALL_BAD,
            "dashes_pt": DASHES, "markers": MARKERS,
            "serif": SERIF, "mono": MONO,
            "text_pt": TEXT_PT, "line_pt": LINE_PT, "width_in": WIDTH_IN,
        }
        return json.dumps(data, indent=2) + "\n"
    if fmt == "css":
        lines = [":root {", f"  --dex-black: {BLACK};", f"  --dex-white: {WHITE};",
                 f"  --dex-grid: {GRID};"]
        lines += [f"  --dex-{name}: {value};" for name, value in BRIGHT.items()]
        lines += [f"  --dex-pale-{name}: {value};" for name, value in PALE.items()]
        lines += [f"  --dex-nightfall-{i}: {value};" for i, value in enumerate(NIGHTFALL)]
        lines += [f"  --dex-serif: {serif_css};", f"  --dex-mono: {mono_css};", "}",
                  f"svg text, .dex {{ font-family: var(--dex-serif); font-size: {TEXT_PT['label']}pt;"
                  " fill: var(--dex-black); }",
                  f".dex-node {{ fill: var(--dex-white); stroke: var(--dex-black);"
                  f" stroke-width: {LINE_PT['node']}pt; }}",
                  f".dex-edge {{ fill: none; stroke: var(--dex-black);"
                  f" stroke-width: {LINE_PT['edge']}pt; }}"]
        return "\n".join(lines) + "\n"
    if fmt == "dot":
        font = SERIF[0]
        return (
            f'graph [fontname="{font}", fontsize={TEXT_PT["label"]}, bgcolor="{WHITE}",'
            " nodesep=0.35, ranksep=0.45];\n"
            f'node [fontname="{font}", fontsize={TEXT_PT["label"]}, shape=box, style="rounded,filled",'
            f' fillcolor="{WHITE}", color="{BLACK}", fontcolor="{BLACK}",'
            f' penwidth={LINE_PT["node"]}, margin="0.12,0.06"];\n'
            f'edge [fontname="{font}", fontsize={TEXT_PT["note"]}, color="{BLACK}",'
            f' fontcolor="{BLACK}", penwidth={LINE_PT["edge"]}, arrowsize=0.6, arrowhead=normal];\n'
        )
    if fmt == "mermaid":
        config = {
            "theme": "base",
            "themeVariables": {
                "fontFamily": serif_css,
                "fontSize": f"{TEXT_PT['label'] + 4}px",
                "background": WHITE,
                "primaryColor": WHITE,
                "primaryBorderColor": BLACK,
                "primaryTextColor": BLACK,
                "secondaryColor": PALE["blue"],
                "tertiaryColor": PALE["grey"],
                "lineColor": BLACK,
                "textColor": BLACK,
                "noteBkgColor": PALE["yellow"],
                "noteBorderColor": BLACK,
                "noteTextColor": BLACK,
                "actorBkg": WHITE,
                "actorBorder": BLACK,
                "actorTextColor": BLACK,
                "signalColor": BLACK,
                "signalTextColor": BLACK,
                "labelBoxBkgColor": WHITE,
                "labelBoxBorderColor": BLACK,
                "labelTextColor": BLACK,
                "loopTextColor": BLACK,
                "activationBkgColor": PALE["grey"],
                "activationBorderColor": BLACK,
                "edgeLabelBackground": WHITE,
            },
        }
        return json.dumps(config, indent=2) + "\n"
    raise ValueError(f"unknown format {fmt!r}; use json, css, dot or mermaid")


def _rgb(color: str) -> tuple[int, int, int]:
    """Convert `#RGB` or `#RRGGBB` to three integers from 0 to 255."""
    digits = color.lstrip("#")
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    return (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16))


def on_nightfall(color: str) -> bool:
    """Say whether a colour lies on the nightfall gradient.

    A continuous colour map blends neighbouring nightfall colours, so a file
    drawn with it holds colours that are not in the list of 17.

    Args:
        color: `#RGB` or `#RRGGBB`.

    Returns:
        True if the colour is within `_ON_CURVE` RGB units of a straight line
        between two neighbouring nightfall colours.
    """
    p = _rgb(color)
    stops = [_rgb(c) for c in NIGHTFALL]
    for a, b in zip(stops, stops[1:]):
        ab = [b[i] - a[i] for i in range(3)]
        ap = [p[i] - a[i] for i in range(3)]
        t = sum(ab[i] * ap[i] for i in range(3)) / sum(c * c for c in ab)
        t = min(1.0, max(0.0, t))
        distance = sum((ap[i] - t * ab[i]) ** 2 for i in range(3)) ** 0.5
        if distance <= _ON_CURVE:
            return True
    return False


def check_text(text: str) -> list[str]:
    """Find colours and typefaces in a figure's source that are not in the language.

    Args:
        text: Contents of an SVG, Graphviz, Mermaid, HTML, CSS or Markdown file.

    Returns:
        One message per distinct finding, colours first, each in order of
        first appearance. Empty if the text uses only the language. Only
        colours written as `#RGB` or `#RRGGBB` are seen: a named colour such
        as `red`, or one written as `rgb(...)`, is not reported.
    """
    known = language_colors()
    allowed_fonts = {name.lower() for name in (*SERIF, *MONO, "serif", "monospace")}
    findings: list[str] = []
    seen: set[str] = set()
    for match in _HEX.finditer(text):
        r, g, b = _rgb(match.group())
        color = f"#{r:02X}{g:02X}{b:02X}"
        if color in seen or color in known or on_nightfall(color):
            continue
        seen.add(color)
        findings.append(f"colour {color} is not in the language")
    for match in _FONT.finditer(text):
        value = next(group for group in match.groups() if group)
        if value.strip().startswith("var("):
            continue
        first = value.split(",")[0].strip().strip("\"'").lower()
        if first in seen or first in allowed_fonts:
            continue
        seen.add(first)
        findings.append(f"typeface {first!r} is not Computer Modern")
    return findings


def _demo(out_dir: Path) -> list[Path]:
    """Draw the specimen sheet: series, a diverging field and the schemes.

    Args:
        out_dir: Folder for `specimen.pdf`, `specimen.svg` and `specimen.png`.

    Returns:
        The paths written.
    """
    import math

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    apply()
    fig, axes = plt.subplots(1, 3, figsize=figsize("double", 0.32))
    xs = [i / 40 for i in range(241)]
    for k, name in enumerate(BRIGHT):
        axes[0].plot(xs, [math.exp(-x / (2 + k)) * math.cos(2 * x + k / 2) for x in xs], label=name)
    axes[0].set(xlabel=r"Time $t$ (s)", ylabel=r"Response $y(t)$")
    axes[0].legend(ncols=4, loc="lower center", bbox_to_anchor=(0.5, 1.12), columnspacing=1.0,
                   handlelength=2.6)
    grid = [[math.sin(x / 6) * math.cos(y / 5) for x in range(40)] for y in range(30)]
    image = axes[1].imshow(grid, vmin=-1, vmax=1, origin="lower", aspect="auto")
    fig.colorbar(image, ax=axes[1], label=r"$\sin(x/6)\,\cos(y/5)$")
    axes[1].set(xlabel=r"$x$", ylabel=r"$y$", title="Nightfall, centred on 0")
    rows = (("banded 20", BANDED20), ("banded 12", BANDED12), ("pale", tuple(PALE.values())),
            ("bright + black", (*BRIGHT.values(), BLACK)))
    for row, (label, scheme) in enumerate(rows):
        for col, color in enumerate(scheme):
            axes[2].bar(col * 20 / len(scheme), 0.8, width=20 / len(scheme), bottom=row, color=color,
                        align="edge", linestyle="-")
        axes[2].text(-0.4, row + 0.4, label, ha="right", va="center")
    axes[2].set(title="Schemes", xlim=(0, 20))
    axes[2].axis("off")
    return save(fig, out_dir / "specimen")


def main(argv: list[str] | None = None) -> int:
    """Run one command; see the module documentation.

    Args:
        argv: Arguments without the program name. None reads `sys.argv`.

    Returns:
        0 on success; 1 if `check` has findings; 2 if a file cannot be read,
        has a suffix the command does not handle, or `render` lacks a program
        or the program fails.
    """
    parser = argparse.ArgumentParser(prog="dexviz", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    p_tokens = commands.add_parser("tokens", help="print the language for one renderer")
    p_tokens.add_argument("--format", choices=("json", "css", "dot", "mermaid"), default="json")
    p_render = commands.add_parser("render", help="draw a Graphviz or Mermaid diagram")
    p_render.add_argument("file", type=Path)
    p_render.add_argument("--out", type=Path, default=None)
    p_check = commands.add_parser("check", help="report colours and typefaces outside the language")
    p_check.add_argument("files", nargs="+", type=Path)
    p_demo = commands.add_parser("demo", help="draw a specimen sheet")
    p_demo.add_argument("dir", type=Path)
    args = parser.parse_args(argv)

    if args.command == "tokens":
        sys.stdout.write(tokens(args.format))
        return 0
    if args.command == "demo":
        for path in _demo(args.dir):
            print(path)
        return 0
    if args.command == "render":
        try:
            for path in render(args.file, args.out):
                print(path)
            warning = typeface_warning()
            if warning:
                print(f"dexviz: WARNING: {warning}", file=sys.stderr)
        except (OSError, ValueError, RuntimeError) as error:
            print(f"dexviz: {error}", file=sys.stderr)
            return 2
        return 0
    total = 0
    for path in args.files:
        if path.suffix.lower() not in _CHECKED_SUFFIXES:
            print(f"dexviz: {path}: cannot check a {path.suffix or 'suffixless'} file", file=sys.stderr)
            return 2
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            print(f"dexviz: {path}: {error}", file=sys.stderr)
            return 2
        for finding in check_text(text):
            print(f"{path}: {finding}")
            total += 1
    if total:
        print(f"dexviz: {total} finding(s) in {len(args.files)} file(s)")
        return 1
    print(f"dexviz: no findings ({len(args.files)} file(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
