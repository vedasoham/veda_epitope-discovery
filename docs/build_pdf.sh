#!/usr/bin/env bash
# Render the VEDA specification HTML into PDFs.
#
# The spec is authored as HTML rather than as a PDF on purpose: a PDF cannot be
# edited, and this document is meant to be updated as the migration proceeds.
# Chrome's headless print is used instead of pandoc because the document relies
# on CSS the LaTeX path does not reproduce -- colour swatches, the @page rules,
# and the page-break control that keeps tables intact.
#
# Usage:  ./docs/build_pdf.sh
# Output: docs/VEDA_Spec_Part1_As_Built.pdf
#         docs/VEDA_Spec_Part2_To_Build.pdf

set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Whichever Chrome-family binary this machine has.
chrome=""
for candidate in google-chrome google-chrome-stable chromium chromium-browser; do
    if command -v "$candidate" >/dev/null 2>&1; then
        chrome="$candidate"
        break
    fi
done
if [ -z "$chrome" ]; then
    echo "No Chrome or Chromium on PATH. Open the .html files in a browser and" >&2
    echo "print to PDF, or install one of: google-chrome, chromium." >&2
    exit 1
fi

render() {
    local src="$1" out="$2"
    echo "  $src -> $(basename "$out")"
    # --no-pdf-header-footer keeps Chrome's own URL/date stamps off the page;
    # the document draws its own footers via @page.
    "$chrome" \
        --headless \
        --disable-gpu \
        --no-sandbox \
        --no-pdf-header-footer \
        --print-to-pdf-no-header \
        --virtual-time-budget=10000 \
        --print-to-pdf="$out" \
        "file://$src" 2>/dev/null
}

echo "Rendering VEDA specification:"
render "$here/veda_spec_part1_as_built.html" "$here/VEDA_Spec_Part1_As_Built.pdf"
render "$here/veda_spec_part2_to_build.html" "$here/VEDA_Spec_Part2_To_Build.pdf"

echo
ls -lh "$here"/VEDA_Spec_Part*.pdf
echo
echo "Done. The .html files are the editable source -- re-run this after editing them."
