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
    # --- in-page section headers. Prefixed so a step label can never
    # --- collide with one of these.
    "ui:folder":
        '<path d="M3.5 6.4a1.4 1.4 0 0 1 1.4-1.4h4.2l1.9 2.4h7.6a1.4 1.4 0 0 1 '
        '1.4 1.4v9.4a1.4 1.4 0 0 1-1.4 1.4H4.9a1.4 1.4 0 0 1-1.4-1.4z"/>',
    "ui:chart":
        '<path d="M4 19.5h16"/><path d="M7.5 19.5v-6.2"/>'
        '<path d="M12 19.5V6.5"/><path d="M16.5 19.5v-9"/>',
    "ui:list":
        '<path d="M8.5 6.5h11"/><path d="M8.5 12h11"/><path d="M8.5 17.5h11"/>'
        '<circle cx="4.8" cy="6.5" r=".9"/><circle cx="4.8" cy="12" r=".9"/>'
        '<circle cx="4.8" cy="17.5" r=".9"/>',
    "ui:globe":
        '<circle cx="12" cy="12" r="8.6"/><path d="M3.4 12h17.2"/>'
        '<path d="M12 3.4c2.3 2.4 3.5 5.4 3.5 8.6s-1.2 6.2-3.5 8.6'
        'c-2.3-2.4-3.5-5.4-3.5-8.6S9.7 5.8 12 3.4z"/>',
    "ui:dna":
        '<path d="M7 3.5c0 5.7 10 8.8 10 14.5"/>'
        '<path d="M17 3.5c0 5.7-10 8.8-10 14.5"/>'
        '<path d="M8.1 7.5h7.8"/><path d="M8.1 15.5h7.8"/>'
        '<path d="M7 20.5h10"/>',
    "ui:cluster":
        '<rect x="3.6" y="3.6" width="7" height="7" rx="1.6"/>'
        '<rect x="13.4" y="3.6" width="7" height="7" rx="1.6"/>'
        '<rect x="3.6" y="13.4" width="7" height="7" rx="1.6"/>'
        '<path d="M14.4 17h5.8"/><path d="M17.3 14.1v5.8"/>',
    "ui:sliders":
        '<path d="M4 7.5h8.2"/><path d="M18.6 7.5H20"/>'
        '<path d="M4 16.5h3.4"/><path d="M13.8 16.5H20"/>'
        '<circle cx="15.4" cy="7.5" r="2.2"/><circle cx="10.6" cy="16.5" r="2.2"/>',
    "ui:clock":
        '<circle cx="12" cy="12" r="8.6"/><path d="M12 7.2V12l3.2 2"/>',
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
/* A height in vh, so the three cards are a share of the window rather than
   whatever their text happens to come to: on a tall screen the home page was
   three short cards at the top and half a screen of white below them. */
.veda-card {{
  text-align: center;
  padding: 10px 6px 4px 6px;
  min-height: clamp(148px, 20vh, 290px);
  display: flex; flex-direction: column;
  align-items: center; justify-content: center;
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
/* Now that the cards take a third of a wide window each, the two sentences
   in them would otherwise run across 700px as a single line. The card grows
   with the window; its sentence keeps a readable measure inside it. */
.veda-card-body {{
  font-size: .79rem; color: var(--veda-muted); line-height: 1.45;
  min-height: 2.7rem;
  max-width: 27rem; margin-left: auto; margin-right: auto;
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

/* ---------- in-page section header ----------
   Replaces `st.markdown("#### \U0001F4C2 File Status")`. A markdown heading with an
   emoji in front renders at whatever size and colour the browser's emoji
   font feels like; this is the same drawing system as the sidebar, so a
   section header matches the step icon above it. */
.veda-section {{
  display: flex; align-items: center; gap: 9px;
  margin: 1.25rem 0 .55rem 0; padding-bottom: .3rem;
  border-bottom: 1px solid var(--veda-line);
}}
.veda-section-icon {{
  display: inline-flex; width: 22px; height: 22px; flex: 0 0 auto;
  align-items: center; justify-content: center;
}}
.veda-section-text {{
  font-size: .98rem; font-weight: 700; color: var(--veda-ink);
  letter-spacing: -.1px;
}}
.veda-section-note {{ font-size: .74rem; color: var(--veda-muted); margin-left: auto; }}

/* present / absent, for a file listing */
.veda-pill {{
  display: inline-flex; align-items: center; gap: 5px;
  font-size: .68rem; font-weight: 700; letter-spacing: .3px;
  border-radius: 999px; padding: 2px 9px; border: 1px solid transparent;
}}
.veda-pill.present {{ color: #00695c; background: #d7f2ec; border-color: #a9e0d5; }}
.veda-pill.absent {{ color: #9a2b2b; background: #fdeaea; border-color: #f3c0c0; }}
.veda-pill::before {{
  content: ""; width: 6px; height: 6px; border-radius: 50%;
  background: currentColor;
}}
.veda-fileline {{
  display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
  font-size: .8rem; color: var(--veda-text); margin: 2px 0;
}}
.veda-fileline-label {{ font-weight: 650; color: var(--veda-ink); }}
.veda-fileline-path {{
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: .72rem; color: var(--veda-muted);
  background: #f5f9f9; border: 1px solid var(--veda-line);
  border-radius: 5px; padding: 1px 6px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  max-width: 100%;
}}
.veda-fileline-size {{ font-size: .72rem; color: var(--veda-muted); }}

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

/* ---------- width, and clearing Streamlit's own header ----------
   Streamlit draws a 60px opaque bar at the top of the page, positioned over
   the content rather than above it. The previous padding-top of 1.1rem put
   the banner underneath it, which is why its top edge looked cut off. The
   padding has to be at least that bar's height.

   One width for every page in the app, home included. There was a second,
   narrower rule for the home page; with it, the banner on the home page and
   the banner on a step page were different sizes and sat at different
   centres, which is the first thing you notice flicking between them.

   No cap: the gutters are a percentage of the area left by the sidebar, so
   the content keeps the same proportion of the window at every size and
   zoom level instead of stopping dead at a fixed column. 2.2% a side leaves
   roughly 86% of a 2560px window in use, and the 3.5rem ceiling only ever
   applies past about 2800px, where a gutter in percent would start to look
   like a margin. */
.block-container {{
  max-width: none !important;
  width: 100% !important;
  padding-top: calc(3.75rem + .7rem) !important;
  padding-left: clamp(.7rem, 2.2%, 3.5rem) !important;
  padding-right: clamp(.7rem, 2.2%, 3.5rem) !important;
  padding-bottom: 2.2rem !important;
}}

/* The banner scales with the window instead of sitting at one height: 180px
   fixed pushed the actual content below the fold on a laptop, and 96px fixed
   left a wide screen with a letterbox. */
.main-header {{
  min-height: clamp(88px, 7.2vw, 172px) !important;
  border-radius: 14px !important;
  padding: 12px clamp(14px, 1.6vw, 26px) !important;
  margin-bottom: 1.3rem !important;
  box-shadow: 0 8px 20px -10px rgba(0, 121, 107, .5) !important;
}}
.main-header h1 {{
  font-size: clamp(.8rem, 1.45vw, 1.75rem) !important;
  letter-spacing: .5px !important;
}}
.IEL-logo {{
  font-size: clamp(1.05rem, 1.9vw, 2.45rem) !important;
  letter-spacing: 4px !important;
  margin-bottom: 2px !important;
}}
.institute-logo {{
  width: clamp(46px, 4.8vw, 108px) !important;
  height: clamp(46px, 4.8vw, 108px) !important;
  box-shadow: 0 2px 8px rgba(0,0,0,.35) !important;
}}
.right-logo {{
  width: clamp(40px, 4.2vw, 96px) !important;
  height: clamp(40px, 4.2vw, 96px) !important;
}}
.right-logo-container {{ gap: clamp(6px, .8vw, 12px) !important; }}

/* ---------- activity log ----------
   Every line here used to be a separate st.caption, so the labels and the
   values wrapped independently and nothing lined up down the sidebar. One
   grid: labels in a column of their own, values in a column of their own,
   each value free to wrap under its own label and not under the next one. */
.veda-log {{
  border: 1px solid var(--veda-line);
  border-radius: 10px;
  background: linear-gradient(180deg, #f7fcfc, #ffffff);
  padding: 9px 11px;
  margin-bottom: 9px;
}}
.veda-log-row {{
  display: grid;
  grid-template-columns: 52px minmax(0, 1fr);
  gap: 3px 7px;
  align-items: baseline;
  padding: 3px 0;
  border-bottom: 1px dashed rgba(15,61,58,.10);
}}
.veda-log-row:last-child {{ border-bottom: none; }}
.veda-log-k {{
  font-size: .58rem; font-weight: 700; letter-spacing: .7px;
  text-transform: uppercase; color: var(--veda-muted);
  white-space: nowrap;
}}
.veda-log-v {{
  font-size: .66rem; color: var(--veda-ink); font-weight: 600;
  min-width: 0; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis;
}}
/* A session id and a log path have no spaces to break at, so they get the
   smaller face and are allowed to wrap mid-string rather than overflow. */
.veda-log-v.mono {{
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: .575rem; font-weight: 500; color: var(--veda-teal);
  white-space: normal; overflow-wrap: anywhere; line-height: 1.3;
}}
.veda-log-v.quiet {{ color: var(--veda-muted); font-weight: 500; }}
.veda-log-v.warn {{ color: #b45309; }}
.veda-log-badge {{
  display: inline-block; border-radius: 999px; padding: 1px 7px;
  font-size: .6rem; font-weight: 700;
  color: var(--veda-teal); background: var(--veda-tint);
  border: 1px solid rgba(0,172,193,.3);
}}
.veda-log-badge.zero {{
  color: var(--veda-muted); background: #f1f5f5; border-color: var(--veda-line);
}}
.veda-log-badge.bad {{
  color: #9a2b2b; background: #fdeaea; border-color: #f3c0c0;
}}

/* ---------- free space ----------
   Grey caption text is exactly where the eye does not go, and the number was
   the one thing worth reading before choosing a disk. */
.veda-space {{
  display: flex; align-items: center; gap: 9px;
  border: 1px solid var(--veda-line);
  border-left: 3px solid var(--veda-mid);
  border-radius: 9px;
  background: #f6fcfb;
  padding: 7px 11px;
  margin: 2px 0 4px 0;
}}
.veda-space.low {{ border-left-color: #e0922a; background: #fdf7ec; }}
.veda-space.critical {{ border-left-color: #c23b3b; background: #fdf0f0; }}
.veda-space-main {{ font-size: .86rem; color: var(--veda-text); line-height: 1.35; }}
.veda-space-free {{ font-weight: 800; font-size: .95rem; color: #00796b; }}
.veda-space.low .veda-space-free {{ color: #b4690e; }}
.veda-space.critical .veda-space-free {{ color: #b02a2a; }}
.veda-space-where {{
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-weight: 700; font-size: .83rem; color: var(--veda-ink);
  background: #e9f5f4; border: 1px solid var(--veda-line);
  border-radius: 5px; padding: 0 5px;
}}
.veda-space-sub {{
  font-size: .68rem; color: var(--veda-muted); margin-top: 2px;
}}
.veda-space-gauge {{
  flex: 0 0 74px; height: 6px; border-radius: 3px;
  background: #e4edec; overflow: hidden; margin-left: auto;
}}
.veda-space-gauge > span {{
  display: block; height: 100%;
  background: linear-gradient(90deg, var(--veda-cyan), var(--veda-mid));
}}
.veda-space.low .veda-space-gauge > span {{ background: #e0922a; }}
.veda-space.critical .veda-space-gauge > span {{ background: #c23b3b; }}

/* ---------- resource monitor ---------- */
.veda-res {{
  display: grid; gap: 8px; margin: 2px 0 2px 0;
  grid-template-columns: repeat(auto-fit, minmax(128px, 1fr));
}}
.veda-res-tile {{
  background: var(--veda-surface, #fff);
  border: 1px solid var(--veda-line);
  border-radius: 10px; padding: 8px 10px 9px 10px;
}}
.veda-res-label {{
  font-size: .61rem; font-weight: 800; letter-spacing: .06em;
  text-transform: uppercase; color: var(--veda-muted);
}}
.veda-res-value {{
  font-size: 1.16rem; font-weight: 800; color: var(--veda-ink);
  line-height: 1.25; margin-top: 1px; font-variant-numeric: tabular-nums;
}}
.veda-res-unit {{
  font-size: .72rem; font-weight: 700; color: var(--veda-muted);
  margin-left: 2px;
}}
.veda-res-bar {{
  height: 5px; border-radius: 3px; background: #e4edec;
  overflow: hidden; margin: 6px 0 4px 0;
}}
.veda-res-bar > span {{
  display: block; height: 100%;
  background: linear-gradient(90deg, var(--veda-cyan), var(--veda-mid));
  transition: width .45s ease;
}}
.veda-res-tile.warn .veda-res-bar > span {{ background: #e0922a; }}
.veda-res-tile.hot  .veda-res-bar > span {{ background: #c23b3b; }}
.veda-res-tile.warn .veda-res-value {{ color: #b4690e; }}
.veda-res-tile.hot  .veda-res-value {{ color: #b02a2a; }}
.veda-res-sub {{
  font-size: .64rem; color: var(--veda-muted);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}}

/* ---------- a run whose folder has gone ---------- */
/* This block asks the user a question, and it used to sit directly above the
   three cards wearing the same plain border -- so it read as a fourth card.
   Amber, a rule down the left and an upper-case chip above the group put it
   in the same visual language as the low-disk warning: something to deal
   with, not somewhere to go. */
.veda-attention {{
  display: flex; align-items: center; gap: .45rem;
  margin: .1rem 0 .5rem;
  font-size: .72rem; font-weight: 800; letter-spacing: .09em;
  text-transform: uppercase; color: #8a5a00;
}}
.veda-attention::before {{
  content: ""; width: 7px; height: 7px; border-radius: 50%;
  background: #d08c15; box-shadow: 0 0 0 3px rgba(208, 140, 21, .22);
}}
[class*="st-key-vedaalert"] {{
  border: 1px solid #ecd3a2 !important;
  border-left: 4px solid #d08c15 !important;
  background: #fdf7ec !important;
  border-radius: 10px !important;
}}
.veda-alert-title {{
  font-size: .95rem; font-weight: 700; color: #7a4e00; margin-bottom: .15rem;
}}
.veda-alert-body {{ font-size: .86rem; color: var(--veda-text); line-height: 1.45; }}
.veda-alert-body code {{
  background: #f6e7cd !important; color: #6d4500 !important;
  padding: 1px 5px; border-radius: 4px; font-size: .82rem;
}}

/* ---------- folder browser ---------- */
.veda-pick-head {{
  font-size: .78rem; font-weight: 700; color: var(--veda-ink);
  margin: 2px 0 6px 0;
}}
.veda-crumb {{
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: .72rem; color: var(--veda-teal); font-weight: 600;
  background: #f1f8f8; border: 1px solid var(--veda-line);
  border-radius: 7px; padding: 5px 9px; margin-bottom: 6px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}}
/* The scrolling list of folders, and the row of quick places above it.

   `src/app/css/styles.css` styles every `.stButton > button` in the app as an
   uppercase teal gradient block -- right for an action, wrong for a list of
   sixty folder names, so these two containers opt out. The hook is the
   `st-key-...` class that `st.container(key=...)` writes into the DOM.

   The selectors say `button`, not `.stButton > button`: a button given a
   `help=` tooltip gets an extra wrapper element between the two, and the
   child combinator then matches nothing. */
[class*="st-key-vedafolders"] button {{
  text-align: left !important;
  justify-content: flex-start !important;
  text-transform: none !important;
  letter-spacing: 0 !important;
  font-weight: 500 !important;
  font-size: .78rem !important;
  color: var(--veda-text) !important;
  border: 1px solid transparent !important;
  background: transparent !important;
  box-shadow: none !important;
  padding: .2rem .5rem !important;
  min-height: 0 !important;
}}
[class*="st-key-vedafolders"] button:hover {{
  background: var(--veda-tint) !important;
  border-color: rgba(0,172,193,.35) !important;
  color: var(--veda-teal) !important;
  transform: none !important;
}}
/* The label sits in a flex wrapper of Streamlit's own, which centres it. */
[class*="st-key-vedafolders"] button > div {{
  justify-content: flex-start !important;
  width: 100% !important;
}}
[class*="st-key-vedafolders"] button p {{
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  text-align: left !important;
}}
.veda-dest {{
  font-size: .76rem; color: var(--veda-muted); margin: 6px 0 2px 0;
}}
.veda-dest b {{
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  color: var(--veda-ink); font-size: .78rem; font-weight: 700;
}}
/* the "add manually" link under the browser */
/* "or add the path manually" and friends: a link, not a button. The
   stylesheet above paints every button as a gradient block, so each of those
   properties has to be undone by name. */
.stButton > button[kind="tertiary"] {{
  background: none !important; background-image: none !important;
  box-shadow: none !important; border: none !important;
  text-transform: none !important; letter-spacing: 0 !important;
  font-size: .74rem !important; font-weight: 600 !important;
  color: var(--veda-muted) !important;
  padding: 0 !important; min-height: 0 !important;
  text-decoration: underline dotted !important;
}}
.stButton > button[kind="tertiary"]:hover {{
  color: var(--veda-teal) !important; background: none !important;
  transform: none !important; box-shadow: none !important;
}}

/* Removing a project is the one action here that cannot be undone, so it
   does not get the same confident teal as "Rename". */
[class*="st-key-vedadanger"] button {{
  background: #fff !important; background-image: none !important;
  color: #b02a2a !important;
  border: 1px solid #f0c3c3 !important;
  box-shadow: none !important;
}}
[class*="st-key-vedadanger"] button:hover {{
  background: #fdf0f0 !important; border-color: #d98787 !important;
  color: #8f2020 !important; transform: none !important;
}}

/* a project's note, wherever the project is shown */
.veda-note {{
  font-size: .74rem; color: var(--veda-text); line-height: 1.4;
  margin-top: 5px; padding-left: 8px;
  border-left: 2px solid rgba(0,172,193,.4);
}}
.veda-runcard-note {{
  font-size: .64rem; color: var(--veda-muted); line-height: 1.35;
  margin-top: 6px; padding-left: 7px;
  border-left: 2px solid rgba(0,172,193,.35);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden;
}}

/* Streamlit's own bordered container, themed to match */
[data-testid="stVerticalBlockBorderWrapper"] {{
  border-radius: var(--veda-radius) !important;
  border-color: var(--veda-line) !important;
  background: #fff;
  box-shadow: var(--veda-shadow);
}}
</style>
"""


def space_line(info, prefix="", path_hint=None):
    """Free space, said where it is.

    `info` is `projects.space_info(...)`. A bare "290.3 GB free" does not
    answer the question being asked at the moment it is shown -- which disk
    should this project go on -- so the mount point and the device are part
    of the sentence, and the number is the thing the eye lands on.
    """
    if not info:
        return ('<div class="veda-space low"><div class="veda-space-main">'
                'Cannot read the free space for that location.</div></div>')
    free = runs_mod.human_bytes(info["free"])
    total = runs_mod.human_bytes(info["total"])
    cls = ""
    if info.get("low"):
        cls = " critical"
    elif info["free"] < 20 * 1024 ** 3:
        cls = " low"
    where = _esc(path_hint or info["label"])
    bits = [f'{_esc(info["device"])}' if info.get("device") else "",
            f'{info["used_pct"]}% used of {total}']
    if info.get("mount") and info["mount"] != info["label"]:
        bits.insert(0, f'mounted at {_esc(info["mount"])}')
    sub = " · ".join(b for b in bits if b)
    return (
        f'<div class="veda-space{cls}"><div>'
        f'<div class="veda-space-main">{_esc(prefix)}'
        f'<span class="veda-space-free">{_esc(free)} free</span> on '
        f'<span class="veda-space-where">{where}</span></div>'
        f'<div class="veda-space-sub">{sub}</div></div>'
        f'<div class="veda-space-gauge"><span style="width:'
        f'{min(100, max(2, info["used_pct"]))}%"></span></div></div>'
    )


def crumb(path):
    return f'<div class="veda-crumb" title="{_esc(path)}">{_esc(path)}</div>'


def destination_line(path, exists):
    tail = ("exists already — its contents will be adopted"
            if exists else "will be created")
    return (f'<div class="veda-dest">Project folder: <b>{_esc(path)}</b> '
            f'<span>({tail})</span></div>')


def log_panel(rows):
    """The activity log's facts as one aligned grid.

    `rows` is [(label, value, css_class)]. Built as HTML rather than a stack
    of st.caption calls because captions wrap as independent paragraphs: the
    session id, the install date and the log folder each found their own left
    edge, which is what made that panel look thrown together.
    """
    out = ['<div class="veda-log">']
    for label, value, cls in rows:
        klass = f"veda-log-v {cls}".strip()
        out.append(
            f'<div class="veda-log-row"><span class="veda-log-k">'
            f'{_esc(label)}</span><span class="{klass}">{value}</span></div>')
    out.append("</div>")
    return "".join(out)


def log_badge(text, kind=""):
    """A count, for the value side of a log row. Pre-escaped: goes in raw."""
    return f'<span class="veda-log-badge {kind}">{_esc(text)}</span>'


def note_block(text, small=False):
    if not str(text or "").strip():
        return ""
    cls = "veda-runcard-note" if small else "veda-note"
    return f'<div class="{cls}">{_esc(text)}</div>'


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
        f'{note_block(rec.get("note"), small=True)}'
        f'{warn}</div>'
    )


# --- home page -------------------------------------------------------------

#: Order matters: this is the order they appear in, and the first one is the
#: action a new user needs. "New Run" rather than "Run Analysis" because the
#: button does not start an analysis -- it creates the project the analysis
#: will then be run in.
HOME_CARDS = [
    ("new", "new", "New Run",
     "Name a new project and choose the folder its data lives in. Everything "
     "it produces is written there."),
    ("open", "open", "Open a Run",
     "Continue a project that was started but not finished, at the step it "
     "stopped on."),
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
        f'{note_block(rec.get("note"), small=True)}'
        '</div>'
        f'<span class="veda-chip {chip_cls}">{_esc(chip_text)}</span>'
        '</div>'
    )


# --- step pages ------------------------------------------------------------

def section_header(text, icon="ui:folder", note=""):
    """A heading inside a step page, drawn rather than typed as an emoji."""
    tail = f'<span class="veda-section-note">{_esc(note)}</span>' if note else ""
    return (
        '<div class="veda-section">'
        f'<span class="veda-section-icon">{svg(icon, TEAL, 20)}</span>'
        f'<span class="veda-section-text">{_esc(text)}</span>{tail}</div>'
    )


def file_line(label, path, size=None, present=False):
    """One row of a file listing: name, state, path, size.

    Replaces a markdown line that said "Status: \u2705 Present". The pill takes
    the theme's colours, which an emoji cannot, and the three fields line up
    down the page instead of running together in one sentence.
    """
    pill = ('<span class="veda-pill present">present</span>' if present
            else '<span class="veda-pill absent">missing</span>')
    size_html = (f'<span class="veda-fileline-size">{_esc(size)}</span>'
                 if size and present else "")
    path_html = (f'<span class="veda-fileline-path" title="{_esc(path)}">'
                 f'{_esc(path)}</span>' if path else "")
    return (
        '<div class="veda-fileline">'
        f'<span class="veda-fileline-label">{_esc(label)}</span>'
        f'{pill}{path_html}{size_html}</div>'
    )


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


# ---------- resource monitor ----------

def _res_level(value, warn, hot):
    """Severity of a reading, as a CSS class."""
    if value is None:
        return ""
    if value >= hot:
        return " hot"
    if value >= warn:
        return " warn"
    return ""


def _res_tile(label, value, unit="", fill=None, sub="", level=""):
    """One tile: what it is, the number, how full, and the detail."""
    width = 0.0 if fill is None else max(0.0, min(100.0, float(fill)))
    unit_html = f'<span class="veda-res-unit">{_esc(unit)}</span>' if unit else ""
    return (
        f'<div class="veda-res-tile{level}">'
        f'<div class="veda-res-label">{_esc(label)}</div>'
        f'<div class="veda-res-value">{_esc(str(value))}{unit_html}</div>'
        f'<div class="veda-res-bar"><span style="width:{width:.1f}%"></span></div>'
        f'<div class="veda-res-sub">{_esc(sub)}</div>'
        f'</div>')


def resource_tiles(reading):
    """The machine's state as a row of gauges.

    This was four columns of bare st.metric numbers. A number on its own
    does not answer the question the panel is open for -- is this machine
    coping with what I just started -- because 62 means nothing without
    knowing what is high. Each tile now carries its own scale as a bar, and
    turns amber then red as it fills.

    A sensor that is not there is left out rather than printed as "N/A": a
    laptop with no GPU gained nothing from a tile saying so.
    """
    tiles = []

    cpu = reading.get("cpu_pct")
    cores = reading.get("cpu_count")
    physical = reading.get("cpu_count_physical")
    core_note = f"{cores} threads"
    if physical and cores and physical != cores:
        core_note = f"{cores} threads · {physical} cores"
    tiles.append(_res_tile(
        "CPU", f"{cpu:.0f}" if cpu is not None else "—", "%",
        fill=cpu, sub=core_note, level=_res_level(cpu, 70, 90)))

    mem = reading.get("memory") or {}
    if mem.get("total_gb"):
        tiles.append(_res_tile(
            "Memory", f"{mem['used_gb']:.1f}", f"/ {mem['total_gb']:.0f} GB",
            fill=mem.get("pct"), sub=f"{mem.get('pct', 0):.0f}% in use",
            level=_res_level(mem.get("pct"), 80, 93)))

    proc = reading.get("process") or {}
    total_mb = proc.get("total_mb")
    if total_mb is not None:
        value = (f"{total_mb / 1024:.2f}", "GB") if total_mb >= 1024 \
            else (f"{total_mb:.0f}", "MB")
        share = None
        if mem.get("total_gb"):
            share = 100.0 * total_mb / (mem["total_gb"] * 1024)
        children = proc.get("children_mb") or 0
        tiles.append(_res_tile(
            "VEDA", value[0], value[1], fill=share,
            sub=f"{children:.0f} MB in tools" if children else "server only",
            level=_res_level(share, 50, 75)))

    temp = reading.get("temperature_c")
    if temp is not None:
        # 30 C is idle, 95 C is where a CPU throttles: that is the span the
        # bar should show, not 0-100.
        tiles.append(_res_tile(
            "CPU temp", f"{temp:.0f}", "°C",
            fill=(temp - 30.0) / 65.0 * 100.0,
            sub="throttles near 95 °C",
            level=_res_level(temp, 75, 88)))

    disk = reading.get("disk")
    if disk and disk.get("total_gb"):
        tiles.append(_res_tile(
            "Disk free", f"{disk['free_gb']:.0f}", "GB",
            fill=disk.get("used_pct"),
            sub=f"{disk.get('used_pct', 0):.0f}% of "
                f"{disk['total_gb']:.0f} GB used",
            level=_res_level(disk.get("used_pct"), 85, 95)))

    gpu = reading.get("gpu")
    if gpu:
        util = gpu.get("util_pct")
        tiles.append(_res_tile(
            "GPU", f"{util:.0f}" if util is not None else "present",
            "%" if util is not None else "",
            fill=util, sub=gpu.get("name") or "",
            level=_res_level(util, 75, 92)))
        used, total = gpu.get("memory_used_mb"), gpu.get("memory_total_mb")
        if used is not None and total:
            tiles.append(_res_tile(
                "VRAM", f"{used / 1024:.1f}", f"/ {total / 1024:.0f} GB",
                fill=100.0 * used / total,
                sub=f"{100.0 * used / total:.0f}% in use",
                level=_res_level(100.0 * used / total, 85, 95)))

    return f'<div class="veda-res">{"".join(tiles)}</div>'
