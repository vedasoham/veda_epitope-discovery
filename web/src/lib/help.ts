/**
 * The hover text for the controls.
 *
 * WHY THIS IS ONE FILE AND NOT A STRING NEXT TO EACH CONTROL.
 *
 * This text is documentation, and documentation is read and corrected by
 * the person who knows the science, not by the person who knows React.
 * Spread across twenty-four components it is unreviewable: nobody can tell
 * whether every control has help, whether two of them contradict each
 * other, or whether the AlgPred threshold is described the same way on the
 * step page and in the results table. In one file all of that is a read
 * through. The components stay about layout and the text stays about the
 * tool.
 *
 * It also makes the coverage testable. tests/help.test.tsx walks this
 * object and the component sources together, so a control added without
 * help, and an entry here that nothing uses any more, both fail.
 *
 * WHAT A GOOD ENTRY SAYS. In order, as far as each applies:
 *
 *   1. what the control is, in the user's terms, not the code's;
 *   2. what it accepts -- the range, the units, the file kind;
 *   3. what it refuses, and what happens then;
 *   4. the consequence of changing it, where that is not obvious.
 *
 * (2) and (3) are the ones that get left out and the ones people need: a
 * threshold with a documented range is a control, and one without is a
 * guess. Where the server already knows the rule -- a parameter's min and
 * max, a step's length filter -- the component appends it to the text from
 * here rather than repeating it, so the two cannot disagree.
 *
 * `lib/glossary.ts` is a different thing and stays separate: it defines
 * domain terms (strong binder, %rank, promiscuity) that appear in many
 * places and mean the same thing everywhere. This file explains controls.
 */

export const HELP = {
  // --- the banner, on every page ------------------------------------------
  banner: {
    crest:
      "Gujarat Biotechnology University. VEDA is developed here.",
    // Deliberately no expansion of "CxBL": it is not written down anywhere
    // in either tree, and a guessed expansion of a lab's name is worse
    // than none.
    iel:
      "Immuno Engineering Lab, one of the two labs behind VEDA.",
    cxbl:
      "CxBL, one of the two labs behind VEDA.",
    wordmark:
      "VEDA — Vaccine Epitope Discovery & Analysis. A fourteen-step "
      + "pipeline from a protein set to a shortlist of epitopes, with "
      + "every tool's output written into the project folder.",
  },

  // --- the home page ------------------------------------------------------
  home: {
    newProject:
      "Start a project: a name, and a folder for everything it produces. "
      + "Pointing it at a folder that already has VEDA output adopts that "
      + "output rather than overwriting it.",
    name:
      "Any name you will recognise later — it labels the run, it is not a "
      + "file path. Letters, digits, spaces and punctuation are all fine. "
      + "It can be changed afterwards.",
    folder:
      "The folder every table, figure and tool output this project "
      + "produces is written into. It must exist and be writable. A "
      + "folder that already holds VEDA output is adopted, not "
      + "overwritten — that is how a run started elsewhere is picked up. "
      + "Avoid a network share for the containerised steps: Docker "
      + "cannot bind-mount a path with a colon in it.",
    dismiss:
      "Hides this message. It does not retry — run the action again once "
      + "whatever it reported is fixed.",
    search:
      "Filters the list below by name as you type. It searches the names "
      + "already loaded, so it never waits on the server.",
    showArchived:
      "Archived projects are hidden from this list, not deleted. Tick to "
      + "see them alongside the rest.",
    relocate:
      "VEDA stores the folder a project lives in, not a copy of its data. "
      + "A moved folder, a renamed one, an unplugged drive or a share "
      + "mounted at a different point all look the same from here: point "
      + "VEDA at where it is now and the project picks up where it was.",
    machine:
      "Live readings from this machine, sampled about every two seconds. "
      + "They are here because the heavy steps are limited by whichever of "
      + "these runs out first — usually memory or disk.",
  },

  // --- the project card ---------------------------------------------------
  project: {
    ring:
      "How many of the pipeline's steps have output in this folder.",
    open:
      "Open this project and go to the step it stopped on.",
    locate:
      "Tell VEDA where this project's folder is now. Nothing is copied or "
      + "deleted.",
    opened:
      "When this project was last opened in VEDA.",
  },

  // --- the machine monitor ------------------------------------------------
  // Keyed by MetricKey, so a tile added to the monitor without a line here
  // does not type-check -- the one place in this file where the compiler
  // enforces the coverage the help test enforces everywhere else.
  resources: {
    cpu:
      "Share of all cores in use across the machine, not by VEDA alone.",
    memory:
      "System memory in use, by everything running. The binding predictors "
      + "are the steps that run out of it first.",
    process:
      "Memory held by the VEDA server process itself. A tool running in a "
      + "container or a separate process is not counted here.",
    cpuTemp:
      "CPU package temperature, read from the kernel's sensors.",
    disk:
      "Space on the filesystem holding this project. Results are written "
      + "as each step finishes, so a step that cannot finish usually "
      + "shows up here first.",
    gpu:
      "GPU utilisation. Only DeepLoc2 and DeepTMHMM use it, and only when "
      + "they are built against a GPU; the rest of the pipeline is CPU "
      + "work and will read 0% throughout.",
    vram:
      "GPU memory in use.",
    live:
      "The readings are arriving over a live connection. If this stops "
      + "saying LIVE the numbers below are the last ones received.",
  },
} as const;
