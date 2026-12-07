"""The figure contract, and the one claim in it that is a measurement.

Most of `figurespec` is declarations, and a test that restated them would
only be a second copy. What is worth testing is the arithmetic that ties
`EXPORT_SCALE` to the DPI in a filename -- the thing Streamlit got wrong for
every PNG it ever wrote -- and the palette claim.

THE PALETTE CLAIM
-----------------
Part II section 28.2 offered a VEDA ramp on the condition that it be
"checked for colour-blind safety and greyscale print". Writing that check
into a comment would make it an assertion about a past afternoon. Written
here it is a property of the palette: if someone adjusts a colour to look
better on screen and in doing so makes two bars indistinguishable to a
reader with deuteranopia, this fails and says which pair.

The simulation matrices are Machado, Oliveira & Fernandes (2009) at full
severity, applied in linear RGB -- the same approach Chrome's and Firefox's
own accessibility tools use. CIELab distance is a crude perceptual metric
but the right kind of crude here: the question is not how different two
colours look, it is whether a reader can tell two bars apart at all.
"""

import itertools
import math

import pytest

from veda import figurespec


# --- the colour science, in the plain arithmetic it actually is ---------------

def _channels(value):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _linear(byte):
    channel = byte / 255
    if channel <= 0.04045:
        return channel / 12.92
    return ((channel + 0.055) / 1.055) ** 2.4


def _linear_rgb(value):
    return tuple(_linear(c) for c in _channels(value))


def _luminance(value):
    r, g, b = _linear_rgb(value)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


#: Machado et al. (2009), severity 1.0, for linear RGB.
DEUTERANOPIA = ((0.367322, 0.860646, -0.227968),
                (0.280085, 0.672501, 0.047413),
                (-0.011820, 0.042940, 0.968881))
PROTANOPIA = ((0.152286, 1.052583, -0.204868),
              (0.114503, 0.786281, 0.099216),
              (-0.003882, -0.048116, 1.051998))
TRITANOPIA = ((1.255528, -0.076749, -0.178779),
              (-0.078411, 0.930809, 0.147602),
              (0.004733, 0.691367, 0.303900))

#: sRGB D65 to XYZ, and the white point.
TO_XYZ = ((0.4124, 0.3576, 0.1805),
          (0.2126, 0.7152, 0.0722),
          (0.0193, 0.1192, 0.9505))
WHITE = (0.95047, 1.0, 1.08883)


def _multiply(matrix, vector):
    return tuple(sum(row[i] * vector[i] for i in range(3)) for row in matrix)


def _lab(linear_rgb):
    xyz = _multiply(TO_XYZ, linear_rgb)

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    fx, fy, fz = (f(c / w) for c, w in zip(xyz, WHITE))
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def _closest_pair(palette, matrix=None):
    """The two colours hardest to tell apart, and how far apart they are."""
    seen = [_linear_rgb(c) for c in palette]
    if matrix is not None:
        seen = [_multiply(matrix, c) for c in seen]
    pairs = (((a, b), math.dist(_lab(seen[a]), _lab(seen[b])))
             for a, b in itertools.combinations(range(len(palette)), 2))
    (left, right), distance = min(pairs, key=lambda item: item[1])
    return (palette[left], palette[right]), distance


def _smallest_luminance_step(palette):
    """What greyscale print has to resolve: the closest two tones."""
    tones = sorted(_luminance(c) for c in palette)
    return min(b - a for a, b in zip(tones, tones[1:]))


# --- the palette claim --------------------------------------------------------

VISION = (("deuteranopia", DEUTERANOPIA),
          ("protanopia", PROTANOPIA),
          ("tritanopia", TRITANOPIA))


@pytest.mark.parametrize("name,matrix", VISION)
def test_the_veda_ramp_separates_better_than_the_palette_it_replaces(
        name, matrix):
    """Section 28.2's colour-blind condition, as a comparison.

    Not an absolute threshold, deliberately: Pastel1 is what ten figures
    are already drawn in and what journals accept, so "no worse than the
    default" is the honest bar. The ramp clears it with room.
    """
    (worst_pair, veda) = _closest_pair(figurespec.VEDA, matrix)
    (_, pastel) = _closest_pair(figurespec.PASTEL1, matrix)
    assert veda > pastel, (
        f"under {name} the VEDA ramp's closest pair {worst_pair} is "
        f"{veda:.1f} apart, against Pastel1's {pastel:.1f}")


def test_the_veda_ramp_survives_greyscale_print_better_too():
    """The other half of 28.2's condition.

    A figure printed in black and white keeps only luminance, and two bars
    at the same tone become one bar. Pastel1's closest two tones are 0.008
    apart out of 1.0, which is why its bars need outlines to be readable in
    print; the ramp's are spaced four times as far.
    """
    veda = _smallest_luminance_step(figurespec.VEDA)
    pastel = _smallest_luminance_step(figurespec.PASTEL1)
    assert veda > pastel * 3, f"VEDA {veda:.3f} vs Pastel1 {pastel:.3f}"


def test_the_veda_ramp_is_offered_but_is_not_the_default():
    """Option A, in one assertion.

    Figures already in draft were drawn in pastels. Making the brand ramp
    the default would quietly redraw every one of them.
    """
    assert figurespec.PALETTES["veda"] == figurespec.VEDA
    assert all(spec.palette != "veda" for spec in figurespec.ALL)


def test_every_palette_is_hex_and_long_enough_for_its_figures():
    """The browser resolves a palette by name and cycles it. A palette
    shorter than a figure's categories repeats a colour, which is legible;
    a palette holding a CSS colour name is not, because `plotspec` passes
    these straight into a Plotly marker."""
    widest = max(len(spec.colors) for spec in figurespec.ALL)
    for name, palette in figurespec.PALETTES.items():
        assert len(palette) >= max(widest, 3), name
        for colour in palette:
            assert len(colour) == 7 and colour[0] == "#", (name, colour)
            int(colour[1:], 16)


# --- the DPI arithmetic -------------------------------------------------------

def test_the_scale_and_the_dpi_in_the_filename_cannot_disagree():
    """The Streamlit bug this file exists to prevent.

    It wrote `<slug>_600dpi.png` and rasterised at scale 3, so every PNG
    the pipeline has produced is 300 DPI under a name claiming 600. The
    scale is derived from the DPI here, and the filename is built from the
    same constant, so one cannot be changed without the other.
    """
    assert figurespec.EXPORT_SCALE == (figurespec.EXPORT_DPI
                                       // figurespec.BASE_DPI)
    for spec in figurespec.ALL:
        assert f"{figurespec.EXPORT_DPI}dpi" in spec.filenames["png"]

    # And the claim the number makes: an 800x600 layout is 8x6 inches, so
    # at 600 DPI it is 4800x3600 px.
    spec = figurespec.BY_SLUG["fig1"]
    width = spec.width * figurespec.EXPORT_SCALE
    height = spec.height * figurespec.EXPORT_SCALE
    inches = (spec.width / figurespec.BASE_DPI,
              spec.height / figurespec.BASE_DPI)
    assert (width / inches[0], height / inches[1]) == (
        figurespec.EXPORT_DPI, figurespec.EXPORT_DPI)
