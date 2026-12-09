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
look is defined once, in the helper `scripts/dexviz.py` next to this file,
and every renderer takes its values from there.

Requirement IDs (PROC-n, TRUE-n and so on) let a figure be checked against
this skill. "Must", "must not", "should" and "may" are used in their RFC 2119
senses. When requirements conflict, decide in this order: how to work (PROC) >
truthful (TRUE) > readable (READ) > the visual language (COL, TYP, DIAG, MATH,
TAB) > output (OUT). An instruction from the user, or the written rules of the
journal or venue the figure is for, outranks the visual language; say which
requirement was set aside (PROC-5).

## Procedure

1. **Check what you have.** The helper is `scripts/dexviz.py` next to this
   file. Run it and import it; do not read it into the conversation, because
   "The helper" below says everything you need to call it. Then see which
   renderers are present:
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

## The helper

`scripts/dexviz.py` needs Python 3.9 or newer. Give its path to `python3`; the
file may not be marked executable.

| Command | What it does |
|---|---|
| `python3 dexviz.py render FILE [--out DIR]` | Draws a `.dot`, `.gv` or `.mmd` source as SVG, PDF and PNG. Exit status 2 if a program is missing or fails. Prints a WARNING if Computer Modern is not installed. |
| `python3 dexviz.py check FILE ...` | Reports colours and typefaces outside the language in `.svg`, `.dot`, `.gv`, `.mmd`, `.html`, `.css` and `.md` files. Exit status 1 on findings. Not for an SVG that Mermaid wrote. |
| `python3 dexviz.py tokens --format json\|css\|dot\|mermaid` | Prints the language in the form one renderer takes. |
| `python3 dexviz.py demo DIR` | Draws a specimen sheet, to see the language on this machine. |

A plotting script imports the helper as a module. Run the script with the
helper's folder on the module path:
`PYTHONPATH=<this skill's folder>/scripts python3 plot.py`.

| Call | What it does |
|---|---|
| `dexviz.apply(context="paper")` | Sets matplotlib's defaults to the language. `"slide"` scales text and lines for projection. |
| `dexviz.figsize(width="single", aspect=0.62)` | Returns a size in inches. `width` is `"single"`, `"double"` or a number of inches. |
| `dexviz.series_colors(n)` | Returns the colours for `n` unordered series, 1 to 20 (COL-2). |
| `dexviz.grouped_colors([3, 2, 3])` | Returns one list of colours per group: up to 4 groups of up to 5 (COL-5). |
| `dexviz.nightfall(kind="diverging", steps=None)` | Returns a colour map. `kind` is `"diverging"`, `"warm"` or `"cool"`; `steps` makes flat steps (COL-6). |
| `dexviz.save(fig, stem)` | Writes `stem.pdf`, `stem.svg` and `stem.png`. Raises on a character the typeface cannot draw. |
| `dexviz.BLACK`, `GRID`, `BRIGHT`, `PALE`, `MARKERS`, `LINE_PT`, `TEXT_PT` | The values by name. `BRIGHT` and `PALE` are keyed by colour name. |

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
