---
name: dex-dataviz
description: Draw plots of data, diagrams (data flow, protocols, state machines, processes, architecture) and figures of mathematical ideas for scientists and engineers, in one visual language - Paul Tol's colour schemes, Computer Modern type, fixed line weights and diagram shapes - and check the result before delivering it. Use when the user asks to plot, chart or graph data made or used in the session, to diagram or draw a system, protocol, process or state machine, to visualize or illustrate a mathematical concept, to lay out a table of results, or to restyle an existing figure. Not for dashboards, slide decks, or interface mock-ups.
---

<!-- dexiotites:managed. The dexiotites installer owns this file and replaces it
on update. An edit made here is reported as a conflict and stops the update.
To change this skill for this project alone, copy its folder under another
name and edit the copy; the installer's --no-skill option leaves this one
out. To change this file for every project, report it: see section 12 of
docs/SOFTWARE-ENGINEERING.md. -->

# dex-dataviz

A figure makes one claim and shows the evidence for it. This skill fixes how
figures look, so that every plot, diagram and mathematical figure in a project
reads as one family, and it fixes what a figure may not do to its data. The
look is defined once, in the helper `dexviz.py` at the end of this file, and
every renderer takes its values from there.

Requirement IDs (PROC-n, TRUE-n and so on) let a figure be checked against
this skill. "Must", "must not", "should" and "may" are used in their RFC 2119
senses. When requirements conflict, decide in this order: how to work (PROC) >
truthful (TRUE) > readable (READ) > the visual language (COL, TYP, DIAG, MATH,
TAB) > output (OUT). An instruction from the user, or the written rules of the
journal or venue the figure is for, outranks the visual language; say which
requirement was set aside (PROC-5).

## Procedure

1. **Check what you have.** Locate the helper: `scripts/dexviz.py` next to this
   file if it exists; otherwise write the embedded copy below to a temporary
   file outside the project. Then see which renderers are present:
   `python3 -c "import matplotlib"` for plots and mathematical figures, `dot`
   and `rsvg-convert` for graph diagrams, `mmdc` for sequence diagrams. A
   missing renderer is handled by PROC-4. matplotlib carries its own copy of
   Computer Modern; the diagram renderers need Latin Modern or CMU installed
   on the machine (`fc-list | grep -i "latin modern"`).
2. **Write the claim in one sentence,** and name the reader's medium: a paper
   or report, a slide, a README, or the chat itself. If you cannot write the
   sentence, the figure is not ready to draw; find out what the user wants to
   see or decide.
3. **Choose the form** from the table under "Choosing the form". The answer is
   sometimes a sentence or a table, not a figure.
4. **Get the data from its record** (TRUE-1): the file, log or command output
   the session made or used. The plotting script reads that file.
5. **Draw it with the renderer for that form** ("Renderers"), using the visual
   language ("The visual language").
6. **Check it** (PROC-1 to PROC-3): run `dexviz.py check`, then open the PNG
   and look at it at the size it will be read.
7. **Deliver** the files, a caption, one line of alternative text, and what
   was not checked (OUT-1 to OUT-5).

## Choosing the form

| The reader needs | Form |
|---|---|
| One number, or two | A sentence. No figure. |
| Exact values to look up or copy | A table (TAB) |
| How a quantity changes over an ordered variable | Line plot; points too if they are few |
| How two measured quantities relate | Scatter plot |
| Amounts compared across named categories | Horizontal bars from zero, sorted; or dots on a line if zero is not meaningful |
| How values are distributed | Histogram or empirical cumulative curve; box or strip plot to compare several groups |
| A value over a two-dimensional grid | Heat map with a nightfall scale (COL-6) |
| The same plot for many conditions | Small multiples: one panel each, shared axes (TRUE-8) |
| What is connected to what, or what happens after what | Graph diagram: data flow, process, architecture, dependency |
| The states of one thing and what moves it between them | State machine diagram |
| Messages between parties in time order | Sequence diagram |
| A function, a geometric construction, a transformation | Mathematical figure (MATH) |

Do not use pie charts, three-dimensional effects, or two different vertical
scales on one plot (TRUE-3, TRUE-6).

## Renderers

| Form | Renderer | How the language is applied |
|---|---|---|
| Plots, heat maps, mathematical figures | matplotlib | `import dexviz; dexviz.apply()` before drawing; `dexviz.save(fig, stem)` |
| Graph and state machine diagrams | Graphviz | `python3 dexviz.py render FILE.dot`; the language's defaults are inserted for you |
| Sequence diagrams | Mermaid (`sequenceDiagram`) | `python3 dexviz.py render FILE.mmd` |
| A diagram that must stay as text in Markdown that a website draws | Mermaid in a fenced block | Colours from `dexviz.py tokens --format mermaid`. The website picks the typeface, so TYP-1 cannot be met; say so. |
| A figure drawn in the chat itself, or hand-written SVG or HTML | SVG | Paste `dexviz.py tokens --format css`; use its classes and variables. The typeface is named with fallbacks, and shows only where it is installed. |
| A figure inside a LaTeX document | TikZ or pgfplots | Take the values from `dexviz.py tokens --format json`. The helper does not draw these. |

Where a harness has its own tool for drawing a visual in the conversation, use
that tool, with the language's colours, shapes and line weights.

## Requirements

### How to work (PROC)

- PROC-1: Before delivering, you MUST open the rendered PNG and look at it.
  Fix text that overlaps, is clipped or is too small, marks that hide one
  another, and anything a reader would trip on. A figure that was never
  looked at is not finished.
- PROC-2: You MUST run `python3 dexviz.py check` on each diagram source and on
  each SVG that matplotlib or you wrote. Each finding is fixed, or reported
  with its reason.
- PROC-3: The delivery MUST say what was not checked: for example that no
  colour-blindness simulation was run, or that the figure was not viewed at
  its printed size. A WARNING from `dexviz.py render` that Computer Modern is
  not installed MUST be passed on: the diagram was drawn in another typeface.
- PROC-4: If a renderer is missing, say which, and do not install it without
  asking. Use another renderer from the table only if it can draw the same
  form, and say that you did.
- PROC-5: When the user or a venue's written rules ask for something the
  language forbids (a sans-serif typeface, a house palette), follow them, and
  name the requirement set aside. Everything else in this skill still applies.
- PROC-6: The figure MUST be made by a script or a diagram source that is kept
  (OUT-2). Do not adjust a figure by hand after it is drawn.

### Truthful (TRUE)

- TRUE-1: Plot data that exists. The values MUST come from a file or record,
  read by the script; never retype numbers from memory or from the
  conversation. If any point is simulated, interpolated or invented for
  illustration, the figure itself MUST say so in its title or an annotation.
- TRUE-2: Bars and filled areas MUST start at zero. Lines and points may use a
  range that does not include zero. A broken axis is marked on the axis.
- TRUE-3: One plot has one vertical scale. Two quantities with different units
  go in two panels that share the horizontal axis.
- TRUE-4: Every error bar or band is named where the reader sees it: standard
  deviation, standard error, or a confidence interval with its level, and the
  number of samples. Where the samples are few enough to see one by one, draw
  them.
- TRUE-5: Missing data is a gap. Do not join the points on either side of it.
  On a colour scale it takes the scale's missing-data colour, and the caption
  says what that colour means.
- TRUE-6: A quantity shown by size is shown by area in proportion to it, and
  never by a three-dimensional effect.
- TRUE-7: Say what was done to the data before it was drawn: a logarithmic
  axis is labelled as one, and smoothing, binning, normalizing and filtering
  are stated in the caption with their settings.
- TRUE-8: Panels that the reader will compare MUST share axis limits and
  colour scale, unless the caption says they differ.
- TRUE-9: The colour scale matches the kind of data (COL-2, COL-6). A scale
  with two ends and a centre is only for data with a meaningful reference
  value, and the centre of the scale sits on that value.

### Readable (READ)

- READ-1: One claim to a figure. In a paper the caption states the claim and
  the figure has no title; on a slide the title states it.
- READ-2: Each axis label gives the quantity, its symbol if it has one, and
  its unit in parentheses: `Time $t$ (s)`. A quantity without a unit says so:
  `(dimensionless)` or `(count)`.
- READ-3: Make the figure at the size it will be read, with
  `dexviz.figsize`, and do not scale it afterwards. No text is smaller than
  the minimum size in TYP-2.
- READ-4: With four series or fewer whose ends sit apart, label each line at
  its end and leave the legend out. Otherwise use a legend, with the series in
  the order the eye meets them, placed where it covers no data.
- READ-5: Remove ink that carries no data: no frame on the top or right, no
  box around the legend, no background tint. Draw grid lines only when the
  reader must read values off the plot.
- READ-6: Sort categories by their value, unless they have an order of their
  own.
- READ-7: A series is never identified by colour alone. Lines differ by dash
  pattern as well, points by marker shape, and filled regions carry a label.
  `dexviz.apply()` pairs each series colour with a dash pattern.

### Colour (COL)

- COL-1: Use only the colours of the language, as given. Do not lighten,
  darken or blend them. Transparency is allowed for an uncertainty band and
  for overlapping points of one series.
- COL-2: Series with no order among them take `dexviz.series_colors(n)`:
  the bright scheme in its fixed order for up to 7, black as the 8th, the
  banded scheme of 12 for 9 to 12, and the banded scheme of 20 for 13 to 20.
  One scheme serves the whole figure. More than 20 series need another form:
  small multiples, or the smallest series merged into one.
- COL-3: A thing keeps its colour in every figure of the document or session.
  Removing a series does not recolour the ones that remain.
- COL-4: Black is for text, axes, annotations, and the line that is the
  reference: the theory, the baseline, the specification limit. Text is always
  black, never the colour of its series. Bright grey is for context the reader
  should see but not dwell on.
- COL-5: Series that fall into groups take `dexviz.grouped_colors`: one hue
  band for each group, light to dark within it. This is what the banded
  schemes are for.
- COL-6: Ordered values take nightfall. Values on both sides of a reference
  value take the whole scale, centred on that value. Values that only rise
  from a low end take one half, `nightfall("warm")` or `nightfall("cool")`,
  because the whole scale would show a centre that the data does not have.
  Never use a rainbow scale. A colour bar is labelled like an axis (READ-2).
- COL-7: Behind black text, as the fill of a diagram node or a table cell, use
  only the pale colours. A bright colour is too strong to read text on. A
  filled node's outline is the bright colour of the same name.
- COL-8: The banded scheme of 20 is only reasonably safe for colour-blind
  readers, so above 12 series READ-7 carries more of the load: add direct
  labels.

### Type (TYP)

- TYP-1: All text is Computer Modern: the roman for text, the typewriter face
  for names from code. Mathematics is set by the renderer's mathematics
  engine, between dollar signs, in Computer Modern.
- TYP-2: Sizes at the size the figure is read, in points: title 10, axis
  labels 9, tick labels and notes 8, never below 7. `apply("slide")` scales
  all of them for projection.
- TYP-3: Variables are italic, and units, function names such as sin and
  log, and descriptive subscripts are upright: `$v_\mathrm{max}$`,
  `$5\,\mathrm{\mu m}$`.
- TYP-4: Greek letters, relations and operators are written as mathematics,
  not typed as characters. `dexviz.save` refuses a figure with a character
  the typeface cannot draw.
- TYP-5: Labels are in sentence case, without bold or underline for emphasis.
  Names that are upper case in their source, such as protocol states, stay as
  they are. Panels are lettered (a), (b) at the top left.

### Diagrams (DIAG)

- DIAG-1: A node is one idea and an arrow is one relation. State what an arrow
  means in the caption: "sends data to", "is followed by", "depends on". One
  diagram uses one meaning of arrow.
- DIAG-2: Shapes carry kind, always the same way:

  | Kind | Shape | Graphviz |
  |---|---|---|
  | Step, component, state | Box with rounded corners | the default |
  | External party, actor | Box with square corners | `style=filled` |
  | Stored data | Cylinder | `shape=cylinder` |
  | Decision | Diamond | `shape=diamond, style=filled` |
  | Document or artifact | Folded-corner note | `shape=note, style=filled` |
  | Start | Small filled black dot | `shape=point, width=0.12, fillcolor="#000000"` |
  | End or accepting state | Doubled outline | `peripheries=2` |
  | Boundary or group | Dashed frame, label at top left | `subgraph cluster_x { style=dashed; labeljust=l; }` |

- DIAG-3: Lines carry certainty, always the same way: solid for what always
  happens or is called directly; dashed for what is optional, asynchronous or
  a reply. One arrowhead, filled. A diagram that uses both line styles says
  what each means.
- DIAG-4: A transition in a state machine is labelled
  `event [guard] / action`, leaving out the parts it lacks. An arrow in a data
  flow diagram is labelled with the data that moves. An arrow in a process is
  labelled only where the path branches.
- DIAG-5: A diagram reads in one direction: left to right for flow in time,
  top to bottom for hierarchy. Set it once (`rankdir`).
- DIAG-6: Nodes are white with a black outline. Colour marks a category, with
  a pale fill and the matching bright outline (COL-7), for at most a few
  categories that the caption names. Colour is not decoration.
- DIAG-7: Above about nine nodes, split the diagram or fold detail into a
  group. Remove a node that always travels with another, and an arrow that
  the layout already implies.

### Mathematical figures (MATH)

- MATH-1: The object the figure is about is drawn in black. Bright colours
  mark what is compared with it or built on it. Construction lines,
  asymptotes and axes of symmetry are thin, grey and dashed.
- MATH-2: When both axes carry the same quantity, or the figure is geometric,
  the axes have equal scale (`ax.set_aspect("equal")`). When the origin
  matters, the axes cross at it.
- MATH-3: Label a curve beside it with its formula, set as mathematics. Mark
  and label the points the argument uses: roots, extrema, intersections.
- MATH-4: Sample a curve densely enough that it looks smooth at the figure's
  size, and break it at a discontinuity instead of joining across it.
- MATH-5: Shade a region with a pale colour and label it inside. An angle, a
  length or a vector is labelled next to it, not in a legend.

### Tables (TAB)

- TAB-1: Use a table when the reader needs exact values. Give it a caption
  above that says what the rows are.
- TAB-2: Three horizontal rules only: above the header, below the header,
  below the last row. No vertical rules, no cell borders, no striping.
- TAB-3: Numbers are right-aligned and aligned on the decimal point, with the
  same number of decimals down a column. Text is left-aligned. A header is
  aligned like its column.
- TAB-4: The unit is in the column header, not in the cells.
- TAB-5: Give the digits the measurement supports, and no more.
- TAB-6: Order the rows by the quantity the table is about, unless the reader
  will look rows up by name.
- TAB-7: Mark at most a few cells, with a pale fill (COL-7) or bold, and say
  in the caption what the mark means.
- TAB-8: In Markdown, set alignment in the delimiter row (`---:` for
  numbers). In LaTeX, use the `booktabs` rules.

### Output (OUT)

- OUT-1: Deliver a vector file (PDF or SVG) for the document and a PNG to look
  at. Never JPEG. `dexviz.save` and `dexviz.py render` write all three.
- OUT-2: Keep the plotting script or diagram source beside the figure, with
  the same file name, and keep the path of the data it reads inside it.
  Running the script again MUST give the figure again; fix the seed of
  anything random.
- OUT-3: Put figures where the project's instructions say; otherwise in
  `docs/figures/`, or `figures/` if there is no `docs/`.
- OUT-4: Write a caption: the claim, then what is plotted, then what the
  reader needs to decode it (TRUE-4, TRUE-5, TRUE-7, DIAG-1).
- OUT-5: Write one line of alternative text that says what the figure shows
  to someone who cannot see it.

## The visual language

The values below are the ones `dexviz.py` holds. If the two ever differ, the
helper is right and this table is the fault.

| Role | Name | Value |
|---|---|---|
| Text, axes, reference line | black | `#000000` |
| Page and node background | white | `#FFFFFF` |
| Grid, construction lines | grid | `#DDDDDD` |
| Series 1 to 7, in order | bright: blue, red, green, yellow, cyan, purple, grey | `#4477AA` `#EE6677` `#228833` `#CCBB44` `#66CCEE` `#AA3377` `#BBBBBB` |
| Fills behind text | pale: blue, red, green, yellow, cyan, grey | `#BBCCEE` `#FFCCCC` `#CCDDAA` `#EEEEBB` `#CCEEFF` `#DDDDDD` |
| 9 to 12 series, or up to 4 groups of 3 | banded 12 | `#D2D1E2` `#C1A7C4` `#AD7BA4` `#93C7EC` `#6DA1D6` `#3E79BD` `#B8D29E` `#7BB47D` `#2C925B` `#F4A937` `#EB7121` `#D9070D` |
| 13 to 20 series, or up to 4 groups of 5 | banded 20 | in the helper |
| Ordered values | nightfall, 17 colours, dark teal to pale to dark red | `#125A56` … `#ECEADA` … `#A01813`; all in the helper |
| Missing value on a nightfall scale | | `#FFFFFF` |

| Element | Weight (pt) |
|---|---|
| Data line | 1.2 |
| Axis line, tick | 0.6 |
| Grid line | 0.4 |
| Diagram node outline, arrow | 0.8 |

Figure widths: 3.5 in for one column, 7.0 in for a full page width. Height is
0.62 of the width unless the content sets it.

## A plot, start to finish

```python
"""Step response of the three controllers. Data: results/step.csv."""
import csv
import matplotlib.pyplot as plt
import dexviz

dexviz.apply()
with open("results/step.csv", newline="") as f:
    rows = list(csv.DictReader(f))
t = [float(r["t_s"]) for r in rows]
fig, ax = plt.subplots(figsize=dexviz.figsize("single"))
for name in ("pid", "lqr", "mpc"):
    y = [float(r[name]) for r in rows]
    ax.plot(t, y, label=name.upper())
ax.legend()  # the three curves end at the same value, so no labels at the ends
ax.axhline(1.0, color=dexviz.BLACK, linewidth=dexviz.LINE_PT["frame"])
ax.set(xlabel=r"Time $t$ (s)", ylabel=r"Output $y$ (dimensionless)")
dexviz.save(fig, "docs/figures/step-response")
```

## A diagram, start to finish

```dot
digraph connection {
  rankdir=LR;
  start [shape=point, width=0.12, fillcolor="#000000"];
  closed [label="CLOSED"];
  listen [label="LISTEN"];
  open [label="ESTABLISHED", peripheries=2];
  start -> closed;
  closed -> listen [label="passive open"];
  listen -> open [label="rcv SYN / snd SYN,ACK"];
  open -> closed [label="close", style=dashed];
}
```

`python3 dexviz.py render connection.dot` writes `connection.svg`,
`connection.pdf` and `connection.png`.

## Latitude

These are yours to choose:

- The plotting library on top of matplotlib (seaborn, pandas), as long as
  `dexviz.apply()` runs first and the result meets the requirements.
- Marker shapes, and where direct labels sit.
- The aspect ratio, when the content has a natural one.
- The wording of captions and alternative text.

## Not in this skill

- Dashboards, slide decks and interface mock-ups.
- Interactive charts. A figure here is read without a pointer.
- A venue's submission rules (file type, resolution, colour space). Read the
  venue's own page for those; they change.
- Statistics: which test, which interval. The skill only requires that the
  figure names what it shows (TRUE-4).

## Checklist before delivering

- [ ] The claim is one sentence, and the caption states it (READ-1, OUT-4).
- [ ] The data was read from a file by the kept script (TRUE-1, OUT-2).
- [ ] Bars start at zero; one vertical scale; gaps are gaps (TRUE-2, TRUE-3,
      TRUE-5).
- [ ] Error bars are named; transformations are stated (TRUE-4, TRUE-7).
- [ ] Axis labels have quantity and unit (READ-2).
- [ ] Series differ by more than colour (READ-7).
- [ ] The colour scale fits the kind of data (COL-2, COL-6).
- [ ] `dexviz.py check` has no unexplained finding (PROC-2).
- [ ] The PNG was opened and looked at (PROC-1).
- [ ] Vector file, PNG, source, caption and alternative text are delivered,
      with what was not checked (OUT-1, OUT-2, OUT-4, OUT-5, PROC-3).

## Sources

- Colour: Paul Tol, "Introduction to colour schemes",
  <https://sronpersonalpages.nl/~pault/>, read 2026-12-09. The bright, pale,
  banded and nightfall schemes, the order of the bright colours, and the rule
  that pale colours go behind text are his.
- Figures: N. P. Rougier, M. Droettboom and P. E. Bourne, "Ten simple rules
  for better figures", PLOS Computational Biology 10(9), 2014,
  doi:10.1371/journal.pcbi.1003833.
- Tables: J. A. Schwabish, "Ten guidelines for better tables", Journal of
  Benefit-Cost Analysis 11(2), 2020, doi:10.1017/bca.2020.11; and the rules of
  the LaTeX `booktabs` package.
- Typesetting of quantities and units: ISO 80000-1.
- The limit of four direct labels and the rule that colour follows the thing
  come from the `dataviz` skill built into Claude. The limit of about nine
  nodes comes from the `diagram-design` skill by Cathryn Lavery.

## Embedded helper

This block must stay identical to `scripts/dexviz.py`. In the dexiotites
repository the sync regenerates that file from this block, so edit the helper
here.

<!-- embedded-file: scripts/dexviz.py -->
```python
#!/usr/bin/env python3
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
```
