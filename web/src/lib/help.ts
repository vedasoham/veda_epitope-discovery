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

  // --- the shell: sidebar, project header --------------------------------
  shell: {
    brand:
      "VEDA — Vaccine Epitope Discovery & Analysis.",
    project:
      "The project this page is working in. Every file below is read from "
      + "and written to its folder.",
    directory:
      "The folder holding this project. Everything the pipeline produces "
      + "is written here, and nothing outside it is touched.",
    steps:
      "The fourteen steps, in the order they feed each other. Their state "
      + "is read from the project folder rather than remembered, so a "
      + "step shown as finished really does have its output on disk — "
      + "including output produced before this project was created.",
    allProjects:
      "Back to the project list. Any run in progress keeps going: a run "
      + "belongs to the project, not to this page.",
  },

  // --- the step panel, shared by all twelve tools ------------------------
  step: {
    input:
      "Which file this tool reads. The list is what this project has "
      + "produced so far, newest route first. Nothing is selected to begin "
      + "with on purpose: several steps accept four different peptide "
      + "sets, and running the wrong one does not look like a failure — it "
      + "is a table of plausible numbers about the wrong peptides.",
    noInput:
      "This step reads a file an earlier step writes, and that file is not "
      + "in the project folder yet. Run the earlier step, or open a "
      + "project whose folder already has one.",
    run:
      "Starts the tool in the background. You can leave the page: the run "
      + "belongs to the project, not to this tab, and its output is "
      + "written into the project folder as it goes.",
    status:
      "The run's state and how long it has been in it. Elapsed time is "
      + "wall-clock from when the tool started, not CPU time.",
    progress:
      "How much of the work is done. For the binding predictors this "
      + "counts batches rather than peptides, so it moves in steps.",
    files:
      "Everything this step reads and writes, with the size it is on disk "
      + "now. \u201cnot yet\u201d means the file has not been written — it is "
      + "where the output will go, not a missing input.",
    log:
      "Everything the tool printed, as it printed it. This is where a "
      + "tool's own error message appears when a run fails.",
    gate:
      "The server's own reason for refusing this run, checked again when "
      + "Run is pressed. It is shown here rather than after a failed "
      + "attempt so the fix comes before the wait.",
    healed:
      "This run was started by a server process that is no longer "
      + "running, so VEDA cannot tell whether the tool finished. It is "
      + "marked stopped rather than guessed at. Check the files below and "
      + "the log, then run it again if the output is incomplete.",
    nextStep:
      "The step that reads what this one just wrote. It is a suggestion, "
      + "not an order — skipping tools is normal.",
  },

  // --- the cards each step adds below its runner -------------------------
  panel: {
    predictions:
      "Every peptide-allele pair this run scored, paged from an index "
      + "built once when the run finished. The table opens at the same "
      + "speed whether the run produced ten thousand rows or ten million.",
    clusters:
      "What GibbsCluster made of the peptides: one group per motif it "
      + "found, with the sequence logo drawn for each. A cluster count is "
      + "asked for, not discovered — trying two or three values and "
      + "comparing the logos is the usual way round.",
    mhcFilter:
      "Splits the binding predictions into the peptide and protein sets "
      + "every step from here on reads. Preview counts what the rules "
      + "would keep and writes nothing; only Build writes files.",
    antigens:
      "Vaxign-ML's protegenicity scores for the proteins, highest first. "
      + "This is the step that decides which proteins' peptides the "
      + "cytokine and safety tools will see.",
    safePeptides:
      "The peptides AlgPred called non-allergenic and ToxinPred called "
      + "non-toxic — the intersection, not either list on its own. Steps "
      + "10, 11 and 12 all read the file it writes, so it has to be built "
      + "before any of them.",
    results:
      "Each tool's main output file, collected under one naming scheme so "
      + "they can be read side by side. Nothing is recomputed here.",
    figures:
      "Ten figures over the whole pipeline. Each is sized and downloaded "
      + "on its own, and each reads the files already on disk — opening "
      + "this page runs no tool.",
  },

  // --- the length filter badge --------------------------------------------
  length: {
    range:
      "The peptide lengths this tool accepts, in amino acids. Anything "
      + "outside it is left out of the copy the tool is given.",
    kept:
      "How many sequences in the chosen file fall inside the length "
      + "window, out of how many it holds. This is counted before the run, "
      + "so an input that would produce nothing is visible now rather than "
      + "as an empty results table later.",
    dropped:
      "Sequences outside the window. They are filtered out rather than "
      + "sent: IL4Pred in particular discards the entire file if one "
      + "peptide is out of range, so a single 23-mer would otherwise cost "
      + "the whole run.",
  },

} as const;
