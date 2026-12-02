"""The home page, the sidebar, and the theme they share.

Kept out of `main.py` because this is presentation only: it draws, and it
returns what the user clicked. Nothing here touches a pipeline tool or a
result file -- it reads a project record and nothing else.

Two notes on the approach, since both look odd until you know why:

*Icons are inline SVG, not emoji.* Emoji render differently on every machine,
cannot take the theme's colours, and cannot show state. Each step's icon is a
hand-built 24x24 stroke drawing, recoloured per status, and injected into the
sidebar's radio list through CSS `::before` with a data URI. That is the only
way to get real graphics into `st.radio`, whose option labels are plain text:
the alternative is replacing the radio with a column of buttons, which loses
keyboard navigation and the `pipeline_step_radio` session key that every
`Proceed` button in `main.py` writes to.

*The step CSS is regenerated on each run.* A stylesheet cannot know that step 4
finished, so the status colours and ticks are baked into the rules by
`step_styles` each time the script executes. It is a few hundred bytes.
"""

from backend import projects as runs_mod

# --- palette ---------------------------------------------------------------
# The existing teal identity, kept. The old stylesheet mixed in a blue
# (#3b82f6) for every sidebar hover and selection, which fought the teal
# banner on the same screen; those are teal here. Nothing else about the
# colour scheme changes.
CYAN = "#00acc1"
TEAL = "#00796b"
TEAL_MID = "#26a69a"
TEAL_SOFT = "#4db6ac"
INK = "#0f3d3a"
TEXT = "#334155"
MUTED = "#64748b"
LINE = "#dbe7e5"
SURFACE = "#ffffff"
TINT = "#e6f6f7"

#: status -> stroke colour for an icon and its row.
STATUS_COLOUR = {
    "done": "#00897b",
    "active": "#ef8c20",
    "pending": "#94a3b8",
    "view": "#0288a6",
}


# --- icons -----------------------------------------------------------------
# 24x24, stroke-only, no fills: a stroke drawing can be recoloured by
# substituting one string, which a filled one cannot. Drawn to read at 18px,
# so no detail smaller than about 2 units.
_COMMON = ('fill="none" stroke="{c}" stroke-width="1.7" '
           'stroke-linecap="round" stroke-linejoin="round"')

ICONS = {
    # tray with an arrow going in
    "1. Upload & Filter":
        '<path d="M12 15V3"/><path d="M7.5 7.5 12 3l4.5 4.5"/>'
        '<path d="M3.5 16v3.2a1.3 1.3 0 0 0 1.3 1.3h14.4a1.3 1.3 0 0 0 1.3-1.3V16"/>',
    # one binding groove, peptide laid in it
    "2. NetMHCpan":
        '<path d="M3 14.5a9 9 0 0 1 18 0"/><path d="M7.5 18.5h9"/>'
        '<circle cx="9.5" cy="18.5" r=".6"/><circle cx="12" cy="18.5" r=".6"/>'
        '<circle cx="14.5" cy="18.5" r=".6"/>',
    # two grooves: class II is a dimer
    "3. NetMHCIIpan":
        '<path d="M3 12.5a9 9 0 0 1 18 0"/><path d="M4.5 17a7.5 7.5 0 0 1 15 0"/>'
        '<path d="M8.5 20.5h7"/>',
    # points gathered into groups
    "4. GibbsCluster":
        '<circle cx="7" cy="7.5" r="2.4"/><circle cx="17" cy="9" r="2.4"/>'
        '<circle cx="11.5" cy="17" r="2.4"/><path d="M8.9 9l1.4 5.6"/>'
        '<path d="M15.3 10.7l-2.1 4.4"/>',
    # a pin: where in the cell
    "5. DeepLoc2":
        '<path d="M12 21.5s7-6.4 7-11.2A7 7 0 0 0 5 10.3c0 4.8 7 11.2 7 11.2z"/>'
        '<circle cx="12" cy="10" r="2.5"/>',
    # a bilayer, with one helix crossing it
    "6. DeepTMHMM":
        '<path d="M2.5 8.5h19"/><path d="M2.5 15.5h19"/>'
        '<path d="M8 4.5v15"/><path d="M13.5 8.5v7"/><path d="M18 4.5v15"/>',
    # shield, checked: is it a protective antigen
    "7. Vaxign-ML":
        '<path d="M12 2.8l7.5 3.1v6.3c0 4.7-3.2 8.8-7.5 9.7-4.3-.9-7.5-5-7.5-9.7V5.9z"/>'
        '<path d="M8.8 12.1l2.3 2.3 4.1-4.5"/>',
    # pollen grain: allergenicity
    "8. AlgPred":
        '<circle cx="12" cy="12" r="3.2"/><path d="M12 3.2v2.6"/>'
        '<path d="M12 18.2v2.6"/><path d="M3.2 12h2.6"/><path d="M18.2 12h2.6"/>'
        '<path d="M5.8 5.8l1.9 1.9"/><path d="M16.3 16.3l1.9 1.9"/>'
        '<path d="M18.2 5.8l-1.9 1.9"/><path d="M7.7 16.3l-1.9 1.9"/>',
    # hazard triangle: toxicity
    "9. ToxinPred":
        '<path d="M12 3.6l8.8 16.2H3.2z"/><path d="M12 9.8v4.3"/>'
        '<path d="M12 17.1h.01"/>',
    # three-node signalling molecule
    "10. IL2Pred":
        '<circle cx="6" cy="16.5" r="2.3"/><circle cx="12" cy="6.5" r="2.3"/>'
        '<circle cx="18" cy="16.5" r="2.3"/><path d="M7.4 14.6l3.3-6"/>'
        '<path d="M13.3 8.6l3.3 6"/><path d="M8.3 16.5h7.4"/>',
    # four-node: a different interleukin
    "11. IL4Pred":
        '<circle cx="12" cy="12" r="2.3"/><circle cx="12" cy="4.6" r="1.8"/>'
        '<circle cx="18.4" cy="15.6" r="1.8"/><circle cx="5.6" cy="15.6" r="1.8"/>'
        '<path d="M12 9.7V6.4"/><path d="M13.9 13.2l2.9 1.6"/>'
        '<path d="M10.1 13.2l-2.9 1.6"/>',
    # emitted signal: interferon response
    "12. IFNEpitope":
        '<circle cx="12" cy="12" r="1.6"/>'
        '<path d="M8.6 15.4a4.8 4.8 0 0 1 0-6.8"/>'
        '<path d="M15.4 8.6a4.8 4.8 0 0 1 0 6.8"/>'
        '<path d="M5.8 18.2a8.8 8.8 0 0 1 0-12.4"/>'
        '<path d="M18.2 5.8a8.8 8.8 0 0 1 0 12.4"/>',
    # a table of collected output
    "13. Results":
        '<path d="M3.8 4.5h16.4v15H3.8z"/><path d="M3.8 9.5h16.4"/>'
        '<path d="M9.8 9.5v10"/>',
    # plotted bars
    "14. Publication Figures":
        '<path d="M3.5 20.3h17"/><path d="M7.3 20.3v-7.6"/>'
        '<path d="M12 20.3V5.9"/><path d="M16.7 20.3v-5.1"/>',
    # home
    "home":
        '<path d="M3.6 10.8L12 3.5l8.4 7.3"/>'
        '<path d="M6.1 9.7v10.1h11.8V9.7"/>',
    # the three home actions
    "open":
        '<path d="M3.5 6.2a1.3 1.3 0 0 1 1.3-1.3h4l1.8 2.3h7.6a1.3 1.3 0 0 1 1.3 1.3"/>'
        '<path d="M3.5 6.2v12a1.3 1.3 0 0 0 1.3 1.3h14.4a1.3 1.3 0 0 0 1.3-1.3V8.5"/>'
        '<path d="M9.2 13.8h5.6"/><path d="M12.6 11.4l2.4 2.4-2.4 2.4"/>',
    "new":
        '<circle cx="12" cy="12" r="8.6"/><path d="M12 7.8v8.4"/>'
        '<path d="M7.8 12h8.4"/>',
    "results":
        '<path d="M4.2 19.6h15.6"/><path d="M7.6 19.6V9.4"/>'
        '<path d="M12 19.6V4.8"/><path d="M16.4 19.6v-6.8"/>'
        '<circle cx="7.6" cy="9.4" r="1.4"/><circle cx="12" cy="4.8" r="1.4"/>'
        '<circle cx="16.4" cy="12.8" r="1.4"/>',
}


def svg(name, colour=TEAL, size=24):
    """One icon as an inline <svg>, for use inside an st.markdown block."""
    body = ICONS.get(name, "")
    return (f'<svg viewBox="0 0 24 24" width="{size}" height="{size}" '
            f'{_COMMON.format(c=colour)} aria-hidden="true">{body}</svg>')


def svg_data_uri(name, colour):
    """The same icon as a CSS `url(...)` value.

    Percent-encoded by hand rather than with `urllib.parse.quote`: only `#`,
    `<`, `>`, `"` and the newline actually break inside a CSS url(), and
    encoding the rest makes the stylesheet unreadable when debugging it in the
    browser's inspector.
    """
    markup = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
              f'{_COMMON.format(c=colour)}>{ICONS.get(name, "")}</svg>')
    for raw, enc in (("%", "%25"), ("#", "%23"), ("<", "%3C"), (">", "%3E"),
                     ('"', "%22"), ("\n", "")):
        markup = markup.replace(raw, enc)
    return f"url('data:image/svg+xml,{markup}')"


# --- theme -----------------------------------------------------------------

def theme_css():
    """The shared stylesheet: cards, buttons, sidebar chrome, home page.

    Returned rather than written so `main.py` keeps control of the order in
    which its style blocks land -- this one has to come after the banner's.
    """
    return f"""
<style>
/* ---------- tokens ---------- */
:root {{
  --veda-cyan: {CYAN};
  --veda-teal: {TEAL};
  --veda-mid: {TEAL_MID};
  --veda-ink: {INK};
  --veda-text: {TEXT};
  --veda-muted: {MUTED};
  --veda-line: {LINE};
  --veda-tint: {TINT};
  --veda-radius: 14px;
  --veda-shadow: 0 1px 2px rgba(15,61,58,.06), 0 8px 24px -12px rgba(15,61,58,.18);
  --veda-shadow-lift: 0 2px 4px rgba(15,61,58,.08), 0 18px 36px -16px rgba(15,61,58,.28);
}}

/* ---------- sidebar ---------- */
[data-testid="stSidebar"] {{
  background: linear-gradient(180deg, #f3fbfb 0%, #ffffff 42%, #f7fcfc 100%);
  border-right: 1px solid var(--veda-line);
}}
[data-testid="stSidebar"] > div:first-child {{ padding-top: .4rem; }}

.veda-brand {{
  display: flex; align-items: center; gap: 10px;
  padding: 2px 4px 12px 4px;
  border-bottom: 1px solid var(--veda-line);
  margin-bottom: 14px;
}}
.veda-brand-mark {{
  width: 38px; height: 38px; flex: 0 0 auto;
  border-radius: 11px;
  background: linear-gradient(135deg, var(--veda-cyan), var(--veda-teal));
  display: flex; align-items: center; justify-content: center;
  box-shadow: 0 6px 14px -6px rgba(0,121,107,.7);
}}
.veda-brand-mark svg {{ width: 21px; height: 21px; }}
.veda-brand-text {{ line-height: 1.12; min-width: 0; }}
.veda-brand-name {{
  font-family: 'Orbitron', 'Segoe UI', sans-serif;
  font-size: 1.04rem; font-weight: 800; letter-spacing: 2.2px;
  color: var(--veda-teal);
}}
.veda-brand-sub {{
  font-size: .615rem; letter-spacing: .9px; text-transform: uppercase;
  color: var(--veda-muted); white-space: nowrap;
}}

.veda-eyebrow {{
  font-size: .605rem; font-weight: 700; letter-spacing: 1.3px;
  text-transform: uppercase; color: var(--veda-muted);
  margin: 16px 4px 7px 4px;
}}

/* the active run's card */
.veda-runcard {{
  background: var(--veda-surface, #fff);
  border: 1px solid var(--veda-line);
  border-left: 3px solid var(--veda-cyan);
  border-radius: 10px;
  padding: 9px 11px 10px 11px;
  box-shadow: var(--veda-shadow);
}}
.veda-runcard-name {{
  font-size: .79rem; font-weight: 650; color: var(--veda-ink);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}}
.veda-runcard-meta {{
  display: flex; align-items: baseline; justify-content: space-between;
  gap: 8px; margin-top: 3px;
}}
.veda-runcard-status {{ font-size: .645rem; color: var(--veda-muted); }}
.veda-runcard-count {{
  font-size: .68rem; font-weight: 700; color: var(--veda-teal);
  font-variant-numeric: tabular-nums;
}}
.veda-bar {{
  height: 5px; border-radius: 3px; background: #e8eff0;
  margin-top: 7px; overflow: hidden;
}}
.veda-bar > span {{
  display: block; height: 100%; border-radius: 3px;
  background: linear-gradient(90deg, var(--veda-cyan), var(--veda-mid));
}}

/* ---------- sidebar step list ---------- */
[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] {{ gap: 0; }}
[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label {{
  position: relative;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 9px;
  padding: 6px 26px 6px 38px;
  margin-bottom: 1px;
  min-height: 34px;
  align-items: center;
  color: var(--veda-text);
  font-size: .775rem;
  transition: background .14s ease, border-color .14s ease, transform .14s ease;
  box-shadow: none;
  width: 100%; box-sizing: border-box; display: flex;
}}
/* One line per step. "14. Publication Figures" is the longest label and wraps
   without this, which breaks the even rhythm of the list. */
[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label p {{
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  margin: 0 !important;
}}
/* the icon */
[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label::before {{
  content: ""; position: absolute; left: 9px; top: 50%;
  transform: translateY(-50%);
  width: 20px; height: 20px;
  background-repeat: no-repeat; background-position: center;
  background-size: 20px 20px;
  opacity: .92;
}}
[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label:hover {{
  background: var(--veda-tint);
  border-color: rgba(0,172,193,.35);
  color: var(--veda-teal);
}}
[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label:has(input:checked) {{
  background: linear-gradient(90deg, rgba(0,172,193,.14), rgba(38,166,154,.07));
  border-color: rgba(0,172,193,.45);
  color: var(--veda-teal);
  font-weight: 650;
  box-shadow: inset 2px 0 0 var(--veda-cyan);
}}
/* hide the radio dot: the icon and the highlight already say which row it is */
[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label > div:first-child {{
  display: none !important;
}}

/* ---------- buttons ---------- */
[data-testid="stSidebar"] .stButton > button {{
  border-radius: 9px;
  border: 1px solid var(--veda-line);
  background: #fff;
  color: var(--veda-teal);
  font-weight: 600; font-size: .78rem;
  padding: .3rem .6rem;
  transition: all .14s ease;
}}
[data-testid="stSidebar"] .stButton > button:hover {{
  border-color: var(--veda-cyan);
  background: var(--veda-tint);
  color: var(--veda-teal);
}}
.stButton > button[kind="primary"] {{
  background: linear-gradient(135deg, var(--veda-cyan), var(--veda-teal));
  border: none; color: #fff; font-weight: 650;
  box-shadow: 0 8px 18px -10px rgba(0,121,107,.9);
}}
.stButton > button[kind="primary"]:hover {{
  filter: brightness(1.06);
  box-shadow: 0 10px 22px -10px rgba(0,121,107,1);
}}

/* ---------- home page ---------- */
.veda-home-lead {{
  text-align: center;
  max-width: 620px; margin: -.2rem auto 1.1rem auto;
  color: var(--veda-muted); font-size: .86rem; line-height: 1.5;
}}
.veda-card {{
  text-align: center;
  padding: 4px 6px 2px 6px;
}}
.veda-card-icon {{
  width: 46px; height: 46px; margin: 2px auto 11px auto;
  border-radius: 14px;
  background: linear-gradient(135deg, var(--veda-tint), #ffffff);
  border: 1px solid var(--veda-line);
  display: flex; align-items: center; justify-content: center;
  box-shadow: inset 0 1px 0 #fff, 0 10px 20px -14px rgba(15,61,58,.55);
}}
.veda-card-title {{
  font-size: .96rem; font-weight: 700; color: var(--veda-ink);
  margin-bottom: 5px;
}}
.veda-card-body {{
  font-size: .79rem; color: var(--veda-muted); line-height: 1.45;
  min-height: 2.7rem;
}}
.veda-card-count {{
  display: inline-block; margin-bottom: 10px;
  font-size: .66rem; font-weight: 700; letter-spacing: .5px;
  text-transform: uppercase;
  color: var(--veda-teal); background: var(--veda-tint);
  border: 1px solid rgba(0,172,193,.3);
  border-radius: 999px; padding: 2px 9px;
}}
.veda-card-count.is-empty {{
  color: var(--veda-muted); background: #f1f5f5;
  border-color: var(--veda-line);
}}

/* a run in one of the home page lists */
.veda-runrow {{
  display: flex; align-items: center; gap: 12px;
  min-width: 0;
}}
.veda-runrow-main {{ flex: 1 1 auto; min-width: 0; }}
.veda-runrow-name {{
  font-size: .9rem; font-weight: 650; color: var(--veda-ink);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}}
.veda-runrow-meta {{
  font-size: .72rem; color: var(--veda-muted); margin-top: 2px;
}}
.veda-chip {{
  flex: 0 0 auto;
  font-size: .64rem; font-weight: 700; letter-spacing: .4px;
  text-transform: uppercase;
  border-radius: 999px; padding: 3px 10px;
  border: 1px solid transparent; white-space: nowrap;
}}
.veda-chip.done {{ color: #00695c; background: #d7f2ec; border-color: #a9e0d5; }}
.veda-chip.progress {{ color: #9a5800; background: #fdf0d8; border-color: #f3d9a6; }}
.veda-chip.empty {{ color: #51606f; background: #eef2f5; border-color: #dbe3e9; }}
.veda-chip.missing {{ color: #9a2b2b; background: #fdeaea; border-color: #f3c0c0; }}

/* a project's directory, shown wherever the project is */
.veda-runcard-path, .veda-runrow-path {{
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: .615rem; color: var(--veda-muted);
  margin-top: 5px; overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap;
  /* No direction:rtl here. It truncates from the left, which is what you
     want for a long path -- but it also relocates the leading "/" to the
     end, so /home/x/data was displayed as home/x/data/. */
}}
.veda-runcard-warn {{
  margin-top: 7px; font-size: .64rem; line-height: 1.35;
  color: #9a5800; background: #fdf4e3; border: 1px solid #f0dcb4;
  border-radius: 6px; padding: 5px 7px;
}}
.veda-counters {{
  text-align: center; color: var(--veda-muted);
  font-size: .72rem; margin: 2px 0 14px 0;
}}
.veda-counters b {{ color: var(--veda-teal); font-weight: 700; }}

/* ---------- step page header ---------- */
.veda-steptitle {{
  display: flex; align-items: center; gap: 13px; margin-bottom: 2px;
}}
.veda-steptitle-icon {{
  width: 44px; height: 44px; flex: 0 0 auto; border-radius: 13px;
  background: linear-gradient(135deg, var(--veda-tint), #fff);
  border: 1px solid var(--veda-line);
  display: flex; align-items: center; justify-content: center;
}}
.veda-steptitle-text h2 {{
  margin: 0 !important; padding: 0 !important;
  font-size: 1.42rem !important; font-weight: 700; color: var(--veda-ink);
  letter-spacing: -.2px;
}}
.veda-steptitle-text p {{
  margin: 2px 0 0 0 !important; font-size: .84rem; color: var(--veda-muted);
}}
.veda-steptitle-num {{
  margin-left: auto; flex: 0 0 auto;
  font-size: .66rem; font-weight: 700; letter-spacing: .8px;
  text-transform: uppercase; color: var(--veda-muted);
  background: #f1f6f6; border: 1px solid var(--veda-line);
  border-radius: 999px; padding: 4px 11px;
}}

/* ---------- width and rhythm ----------
   layout="wide" let every page stretch to the window, so on a 1600px screen
   a line of body text ran the full width and the three home cards were
   pulled into letterboxes. The column is capped and centred instead; wide
   tables and the plotly figures still set their own width inside it. */
.block-container {{
  max-width: 1080px !important;
  padding-top: 1.1rem !important;
  padding-bottom: 3.5rem !important;
}}

/* The banner was 180px tall and repeated on all fifteen pages, pushing the
   actual content below the fold on a laptop. Same design, less of it. */
.main-header {{
  min-height: 96px !important;
  border-radius: 12px !important;
  padding: 10px clamp(12px, 1.4vw, 22px) !important;
  margin-bottom: 1.2rem !important;
  box-shadow: 0 6px 16px -8px rgba(0, 121, 107, .45) !important;
}}
.main-header h1 {{
  font-size: clamp(.78rem, 1.35vw, 1.3rem) !important;
  letter-spacing: .5px !important;
}}
.IEL-logo {{
  font-size: clamp(1rem, 1.6vw, 1.6rem) !important;
  letter-spacing: 3.5px !important;
  margin-bottom: 1px !important;
}}
.institute-logo {{
  width: clamp(44px, 4.2vw, 62px) !important;
  height: clamp(44px, 4.2vw, 62px) !important;
  box-shadow: 0 2px 8px rgba(0,0,0,.35) !important;
}}
.right-logo {{
  width: clamp(38px, 3.6vw, 54px) !important;
  height: clamp(38px, 3.6vw, 54px) !important;
}}
.right-logo-container {{ gap: clamp(6px, .8vw, 12px) !important; }}

/* Streamlit's own bordered container, themed to match */
[data-testid="stVerticalBlockBorderWrapper"] {{
  border-radius: var(--veda-radius) !important;
  border-color: var(--veda-line) !important;
  background: #fff;
  box-shadow: var(--veda-shadow);
}}
</style>
"""


def step_styles(statuses):
    """Per-row icon and status colour for the sidebar's step list.

    `statuses` maps a step label to "done", "active", "pending" or "view".
    Written as `:nth-child` rules because the rows are `st.radio` options,
    which carry no attribute of their own to hook onto -- their order is the
    only thing that identifies them, and it is fixed by `runs.STEP_LABELS`.
    """
    out = ["<style>"]
    sel = '[data-testid="stSidebar"] .stRadio > div[role="radiogroup"] > label'
    for i, label in enumerate(runs_mod.STEP_LABELS, start=1):
        status = statuses.get(label, "pending")
        colour = STATUS_COLOUR.get(status, STATUS_COLOUR["pending"])
        out.append(
            f'{sel}:nth-child({i})::before{{background-image:{svg_data_uri(label, colour)};}}')
        if status == "pending":
            out.append(f'{sel}:nth-child({i}){{color:#8c9aa8;}}')
        if status == "done":
            # A tick on the right edge, so a glance down the list shows how
            # far the run got without reading any of the labels.
            out.append(
                f'{sel}:nth-child({i})::after{{content:"";position:absolute;'
                f'right:11px;top:50%;width:11px;height:11px;'
                f'transform:translateY(-50%);background-repeat:no-repeat;'
                f'background-position:center;background-size:11px 11px;'
                f'background-image:{_tick_uri(colour)};}}')
        if status == "active":
            out.append(
                f'{sel}:nth-child({i})::after{{content:"";position:absolute;'
                f'right:13px;top:50%;width:7px;height:7px;margin-top:-3.5px;'
                f'border-radius:50%;background:{colour};'
                f'box-shadow:0 0 0 3px {colour}33;}}')
    out.append("</style>")
    return "\n".join(out)


def _tick_uri(colour):
    markup = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
              f'fill="none" stroke="{colour}" stroke-width="3.4" '
              'stroke-linecap="round" stroke-linejoin="round">'
              '<path d="M4 13l5.5 5.5L20 5.5"/></svg>')
    for raw, enc in (("#", "%23"), ("<", "%3C"), (">", "%3E"), ('"', "%22")):
        markup = markup.replace(raw, enc)
    return f"url('data:image/svg+xml,{markup}')"


def statuses_for(directory):
    """Step label -> status, for the step list.

    Delegates to the registry, which derives it from what is on disk: the
    cached stage in the registry is for listing many projects quickly, not
    for drawing the page of the one that is open.
    """
    return runs_mod.statuses_for(directory)


# --- sidebar ---------------------------------------------------------------

def sidebar_brand():
    return (
        '<div class="veda-brand">'
        f'<div class="veda-brand-mark">{svg("home", "#ffffff", 21)}</div>'
        '<div class="veda-brand-text">'
        '<div class="veda-brand-name">VEDA</div>'
        '<div class="veda-brand-sub">Epitope Discovery</div>'
        '</div></div>'
    )


def project_card(rec, warning=None):
    """The open project: name, where its data is, and how far it has got."""
    stage = rec.get("stage") or {}
    done = int(stage.get("done", 0))
    total = int(stage.get("total", 12)) or 12
    pct = int(round(100 * done / total))
    status = rec.get("status", "ongoing")
    if status == "finished":
        tail = "finished"
    elif done == 0:
        tail = "nothing run yet"
    else:
        tail = "next: " + str(stage.get("next", "")).split(". ", 1)[-1]
    directory = str(rec.get("directory", ""))
    warn = ""
    if warning:
        warn = (f'<div class="veda-runcard-warn">{_esc(warning)}</div>')
    return (
        '<div class="veda-runcard">'
        f'<div class="veda-runcard-name" title="{_esc(rec.get("name",""))}">'
        f'{_esc(rec.get("name",""))}</div>'
        '<div class="veda-runcard-meta">'
        f'<span class="veda-runcard-status">{_esc(tail)}</span>'
        f'<span class="veda-runcard-count">{done}/{total}</span>'
        '</div>'
        f'<div class="veda-bar"><span style="width:{pct}%"></span></div>'
        f'<div class="veda-runcard-path" title="{_esc(directory)}">{_esc(directory)}</div>'
        f'{warn}</div>'
    )


# --- home page -------------------------------------------------------------

HOME_CARDS = [
    ("open", "open", "Open a run",
     "Continue a project that was started but not finished, at the step it "
     "stopped on."),
    ("new", "new", "Run Analysis",
     "Name a new project and choose the folder its data lives in. Everything "
     "it produces is written there."),
    ("results", "results", "View Results",
     "Go straight to the collected tables and publication figures of a "
     "project that already has output."),
]


def home_lead():
    return (
        '<div class="veda-home-lead">'
        'A <strong>project</strong> is a name and a folder you choose. Every '
        'table, figure and tool output it produces is written there.</div>'
    )


def counters_line(state):
    """What this install has done, from the registry."""
    c = state.get("counters") or {}
    projects = len(state.get("projects") or [])
    created = int(c.get("created", projects))
    finished = int(c.get("finished", 0))
    since = str(state.get("installed_at", ""))[:10]
    return (
        f'<div class="veda-counters"><b>{projects}</b> project'
        f'{"" if projects == 1 else "s"} listed · <b>{created}</b> created · '
        f'<b>{finished}</b> finished'
        + (f' · since {since}' if since else '') + '</div>'
    )


def home_card(icon, title, body, count_text, count_empty):
    # The chip row is always present, invisible when there is nothing to say,
    # so all three buttons line up on the same baseline.
    if count_text:
        cls = "veda-card-count is-empty" if count_empty else "veda-card-count"
        chip = f'<div class="{cls}">{_esc(count_text)}</div>'
    else:
        chip = '<div class="veda-card-count" style="visibility:hidden">.</div>'
    return (
        '<div class="veda-card">'
        f'<div class="veda-card-icon">{svg(icon, TEAL, 29)}</div>'
        f'<div class="veda-card-title">{_esc(title)}</div>'
        f'<div class="veda-card-body">{_esc(body)}</div>'
        f'{chip}</div>'
    )


def project_row(rec):
    """One project in a home page list."""
    stage = rec.get("stage") or {}
    done = int(stage.get("done", 0))
    total = int(stage.get("total", 12)) or 12
    pct = int(round(100 * done / total))
    status = rec.get("status", "ongoing")

    if rec.get("missing"):
        chip_cls, chip_text = "missing", "data missing"
    elif status == "finished":
        chip_cls, chip_text = "done", "finished"
    elif status == "archived":
        chip_cls, chip_text = "empty", "archived"
    elif done == 0:
        chip_cls, chip_text = "empty", "not started"
    else:
        chip_cls, chip_text = "progress", f"{done} of {total}"

    bits = []
    opened = rec.get("last_opened") or rec.get("created")
    if opened:
        bits.append("opened " + str(opened).replace("T", " ")[:16]
                    if rec.get("last_opened") else
                    "created " + str(opened).replace("T", " ")[:16])
    if status != "finished" and done and not rec.get("missing"):
        bits.append("next: " + str(stage.get("next", "")))
    meta = " · ".join(bits)

    return (
        '<div class="veda-runrow"><div class="veda-runrow-main">'
        f'<div class="veda-runrow-name">{_esc(rec.get("name",""))}</div>'
        f'<div class="veda-runrow-meta">{_esc(meta)}</div>'
        f'<div class="veda-runrow-path" title="{_esc(rec.get("directory",""))}">'
        f'{_esc(rec.get("directory",""))}</div>'
        f'<div class="veda-bar" style="margin-top:7px"><span style="width:{pct}%"></span></div>'
        '</div>'
        f'<span class="veda-chip {chip_cls}">{_esc(chip_text)}</span>'
        '</div>'
    )


# --- step pages ------------------------------------------------------------

def step_header(label, blurb, run=None):
    """A step page's title block: icon, name, one line of what it does."""
    name = label.split(". ", 1)[-1]
    number = label.split(".", 1)[0]
    total = len(runs_mod.PIPELINE_STEPS)
    badge = (f"Step {number} of {total}" if label in runs_mod.PIPELINE_STEPS
             else "Overview")
    return (
        '<div class="veda-steptitle">'
        f'<div class="veda-steptitle-icon">{svg(label, TEAL, 24)}</div>'
        '<div class="veda-steptitle-text">'
        f'<h2>{_esc(name)}</h2><p>{_esc(blurb)}</p></div>'
        f'<div class="veda-steptitle-num">{_esc(badge)}</div>'
        '</div>'
    )


def _esc(text):
    """Escape for insertion into the HTML these builders return.

    Run labels come from a text box, so they reach `st.markdown(...,
    unsafe_allow_html=True)` as untrusted input; without this, typing a run
    name with a tag in it would inject markup into the sidebar.
    """
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))
