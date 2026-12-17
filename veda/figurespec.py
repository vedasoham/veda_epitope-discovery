"""What the ten publication figures are, said as data.

WHY THIS IS SERVER-SIDE AND THE DRAWING IS NOT
----------------------------------------------
Step 14's figures are redrawn constantly -- a colour, an axis title, a bar
width, a font size, about sixteen controls each and roughly a hundred and
sixty in all. Every one of those in Streamlit was a full script rerun: the
page re-read both NetMHC result JSONs, rebuilt ten Plotly figures in Python
and re-sent them over the websocket to move a legend. So the drawing now
happens in the browser, from records fetched once, and a restyle costs no
request at all.

What stays here is the figures' *identity*: the slug each one is saved
under, which records it reads, which way its bars point, and the defaults
its customizer opens on. Those are a contract. The filename a figure lands
in the project under is part of what a paper's methods section can cite, and
a client inventing it would make the name depend on which client you used.

THE DPI THE FILENAME CLAIMS
---------------------------
Streamlit wrote `<slug>_600dpi.png` and rasterised at `PUB_SCALE = 3`. Its
own comment does the arithmetic: 800x600 at scale 3 is 2400x1800 px, which
is 300 DPI across 8x6 inches. So every PNG this pipeline has ever exported
is labelled 600 DPI and is 300. `EXPORT_DPI` and `EXPORT_SCALE` are tied
together here so the two cannot disagree again; at the declared 600 the
scale is 6, and an 800x600 figure exports at 4800x3600.

The convention is that a figure's pixel size divided by `BASE_DPI` is its
size in inches -- 800x600 is 8x6. DPI has no other meaning for a raster
with no physical size recorded in it, which is why the number is declared
rather than measured.

THE PALETTE IS A DECISION, NOT A PORT
-------------------------------------
Part II section 21.4 and 28.2: the figures default to Plotly's pastels and
none of the VEDA design tokens appears in them. The recommendation there is
Option A -- keep the pastels, so figures already in draft stay reproducible
-- with the VEDA ramp offered as a one-click preset in the customizer. That
is what this does: `palette` names the default, `PALETTES` carries the VEDA
ramp alongside the pastels so one press switches, and every per-category
colour picker stays, because that is how a figure gets matched to a
journal's house style.
"""

from dataclasses import dataclass
from typing import Optional

#: Plotly's qualitative sequences, as hex, because the browser needs them
#: and `plotly.express` is not in the browser. Taken from the installed
#: plotly rather than transcribed from the docs.
PASTEL1 = ("#fbb4ae", "#b3cde3", "#ccebc5", "#decbe4", "#fed9a6", "#ffffcc",
           "#e5d8bd", "#fddaec", "#f2f2f2")
SET3 = ("#8dd3c7", "#ffffb3", "#bebada", "#fb8072", "#80b1d3", "#fdb462",
        "#b3de69", "#fccde5", "#d9d9d9", "#bc80bd", "#ccebc5", "#ffed6f")
SET2 = ("#66c2a5", "#fc8d62", "#8da0cb", "#e78ac3", "#a6d854", "#ffd92f",
        "#e5c494", "#b3b3b3")

#: The VEDA ramp: section 28.2's Option B offered as a preset rather than
#: imposed as the default, which is what Option A asks for.
#:
#: Six of the eight are design tokens unchanged -- teal, cyan, the active
#: amber, the idle slate, and two of the pale lines -- plus a light teal and
#: a dark amber chosen to space the luminances out. Option B asked for a
#: ramp "checked for colour-blind safety and greyscale print", and this one
#: was, against the palette it would replace. Against Pastel1 (measured in
#: tests/test_figurespec.py, which fails if either claim stops holding):
#:
#:                     Pastel1   VEDA
#:   greyscale gap     0.008     0.035   smallest luminance step
#:   deuteranopia      2.7       5.8     smallest CIELab distance
#:   protanopia        1.8       6.9
#:   tritanopia        6.0       12.2
#:
#: Better on every one of them, which is the only reason it is offered at
#: all. It is still not the default: figures already in draft were drawn in
#: pastels and have to stay reproducible.
VEDA = ("#00796b", "#00acc1", "#ef8c20", "#51606f", "#80cbc4", "#5c3c00",
        "#a9e0d5", "#dbe3e9")

#: The palettes a figure can name. The longer two are what the Streamlit
#: code built by concatenation, kept as single names so a client does not
#: have to know the recipe.
#:
#: Names live here rather than in the client because a palette name is part
#: of how a figure is reproduced: "veda" has to mean the same eight colours
#: whichever client drew it, and a per-client copy would drift.
PALETTES = {
    "pastel1": PASTEL1,
    "pastel1+set3": PASTEL1 + SET3,
    "pastel1+set3+set2": PASTEL1 + SET3 + SET2,
    "veda": VEDA,
}

#: Publication defaults, unchanged: Plotly's cleanest template and the font
#: most journals ask for.
THEME = "simple_white"
FONT_FAMILY = "Arial"

#: See the module docstring. 100 px to the inch is the convention; 600 DPI
#: is the claim; the scale follows from the two rather than being set by
#: hand next to a filename that says something else.
BASE_DPI = 100
EXPORT_DPI = 600
EXPORT_SCALE = EXPORT_DPI // BASE_DPI

#: What a figure can be exported as. PDF is absent: it needs a rasteriser on
#: the server, and the point of drawing in the browser is that nothing has
#: to make the round trip. HTML keeps the figure interactive and lets a
#: reader re-export at any size from their own browser.
FORMATS = {"png": "image/png", "svg": "image/svg+xml", "html": "text/html"}

LABEL_POSITIONS = ("inside", "outside", "none")


@dataclass(frozen=True)
class FigureSpec:
    """One figure: what it reads, how it points, what it opens on."""

    slug: str                   #: "fig1", the key in `figures.load`'s bundle
    number: int
    name: str                   #: the export filename stem
    title: str
    x_title: str
    y_title: str
    #: Which record fields are the category and the value. Three of the ten
    #: do not use Category/Count: figure 4 is peptides by allele count and
    #: figure 6 is peptides by antigenic score.
    category_field: str = "Category"
    value_field: str = "Count"
    orientation: str = "v"
    palette: str = "pastel1"
    #: Explicit per-category colours, where the figure had them instead of a
    #: palette -- figure 3's four binding classes, figure 7 and 8's
    #: blue/green/red, figure 9's grey/blue/green.
    colors: tuple = ()
    width: int = 800
    height: int = 600
    font_size: int = 14
    bar_width: float = 0.6
    label_position: str = "inside"
    legend: bool = False
    #: Figure 6 sorts ascending so the lowest score is at the top.
    sort_by: Optional[str] = None
    #: Figure 4 can have thousands of peptides; it shows the last N.
    max_bars: Optional[int] = None

    @property
    def filenames(self):
        """What a save writes, per format. The DPI is in the PNG's name."""
        return {
            "png": f"{self.name}_{EXPORT_DPI}dpi.png",
            "svg": f"{self.name}_{EXPORT_DPI}dpi.svg",
            "html": f"{self.name}.html",
        }

    def describe(self):
        """JSON for the client: identity, then the customizer's defaults."""
        return {
            "slug": self.slug,
            "number": self.number,
            "name": self.name,
            "category_field": self.category_field,
            "value_field": self.value_field,
            "orientation": self.orientation,
            "sort_by": self.sort_by,
            "filenames": self.filenames,
            "defaults": {
                "title": self.title,
                "x_title": self.x_title,
                "y_title": self.y_title,
                "font_size": self.font_size,
                "bar_width": self.bar_width,
                "width": self.width,
                "height": self.height,
                "x_grid": True,
                "y_grid": True,
                "label_position": self.label_position,
                "legend": self.legend,
                "broken_y": False,
                "palette": self.palette,
                "colors": list(self.colors),
                "max_bars": self.max_bars,
            },
        }


ALL = (
    FigureSpec(
        slug="fig1", number=1, name="fig1_peptide_statistics",
        title="Peptide Statistics: Uploaded vs Validated",
        x_title="Category", y_title="Peptide Count",
    ),
    FigureSpec(
        slug="fig2", number=2, name="fig2_peptide_lengths",
        title="Peptide Length Distribution",
        x_title="Peptide Length", y_title="Count",
        palette="pastel1+set3",
    ),
    FigureSpec(
        slug="fig3", number=3, name="fig3_mhc_binding_summary",
        title="MHC Binding Summary",
        x_title="Binding Category", y_title="Peptide Count",
        # Total, strong, weak, non-binder: four classes that mean something,
        # so they get four fixed colours rather than the next four pastels.
        colors=("#AED6F1", "#F5B7B1", "#F9E79F", "#D7DBDD"),
        legend=True,
    ),
    FigureSpec(
        slug="fig4", number=4, name="fig4_strong_binders_by_allele",
        title="Peptides: Strong Binding Across Alleles",
        x_title="Number of Alleles (Strong Binders)", y_title="Peptide",
        category_field="Peptide", value_field="Allele_Count",
        orientation="h", colors=("#AED6F1",),
        width=1000, max_bars=50, label_position="outside",
    ),
    FigureSpec(
        slug="fig5", number=5, name="fig5_subcellular_localization",
        title="Localization Domains",
        x_title="Domain", y_title="Protein Count",
        palette="pastel1+set3+set2",
    ),
    FigureSpec(
        slug="fig6", number=6, name="fig6_antigenic_score",
        # Proteins, and a score. Vaxign-ML is handed
        # `inputs/SB_proteins.fasta`, so every label on this figure that
        # said "Peptide" named the wrong molecule; and the bars are the
        # `protegenicity` column, not the 0/1 `prediction` the figure used
        # to draw under the heading "Antigenic Score".
        title="Protegenicity Score by Protein",
        x_title="Protegenicity (0\u2013100)", y_title="Protein",
        category_field="Peptide", value_field="Antigenic_Score",
        orientation="h", palette="pastel1+set3+set2",
        font_size=12, bar_width=0.4, label_position="outside",
        sort_by="Antigenic_Score",
    ),
    FigureSpec(
        slug="fig7", number=7, name="fig7_allergenicity",
        title="Allergenicity Profile (AlgPred)",
        x_title="Category", y_title="Peptide Count",
        colors=("#AED6F1", "#ABEBC6", "#F5B7B1"),     # blue, green, red
    ),
    FigureSpec(
        slug="fig8", number=8, name="fig8_toxicity",
        title="Toxicity Profile (ToxinPred)",
        x_title="Category", y_title="Peptide Count",
        colors=("#AED6F1", "#ABEBC6", "#F5B7B1"),
    ),
    FigureSpec(
        slug="fig9", number=9, name="fig9_cytokine_inducers",
        title="Target Cytokine Inducers",
        x_title="Category", y_title="Peptide Count",
        colors=("#D7DBDD", "#A9CCE3", "#A3E4D7"),     # grey, blue, green
        label_position="outside", legend=True,
    ),
    FigureSpec(
        slug="fig10", number=10, name="fig10_pipeline_attrition",
        title="Pipeline Attrition Summary",
        x_title="Count", y_title="Stage",
        orientation="h", palette="pastel1+set3",
        label_position="outside",
    ),
)

BY_SLUG = {spec.slug: spec for spec in ALL}

#: Every filename a save can produce, which is the set the download route
#: will serve. Built from the specs so it cannot drift from them.
SAVED_NAMES = {name for spec in ALL for name in spec.filenames.values()}


def by_slug(slug):
    """The spec, or None. Callers turn None into a 404."""
    return BY_SLUG.get(slug)
