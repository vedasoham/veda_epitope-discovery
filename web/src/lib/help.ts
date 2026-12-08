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
    iel:
      "Immuno Engineering Lab, one of the two labs behind VEDA.",
    cxbl:
      "Computational and Experimental Biomolecular Lab (CxBL), one of the "
      + "two labs behind VEDA.",
    wordmark:
      "VEDA — Vaccine Epitope Discovery & Analysis. A fourteen-step "
      + "pipeline from a protein set to a shortlist of epitopes, with "
      + "every tool's output written into the project folder.",
  },

  // --- the home page ------------------------------------------------------
  home: {
    newProject:
      "Start a project. Give it a name and VEDA makes the folder for "
      + "everything it produces; you only need to choose a folder yourself "
      + "to put it on another disk, or to adopt one that already holds "
      + "VEDA output.",
    name:
      "Any name you will recognise later — it labels the run, it is not a "
      + "file path. Letters, digits, spaces and punctuation are all fine. "
      + "It can be changed afterwards. The folder VEDA makes is named "
      + "after it, in lower case with spaces turned into hyphens.",
    autoFolder:
      "Where VEDA will put this project: its own projects folder, in a "
      + "sub-folder named after the project. It is made when you press "
      + "Create, along with the results/ and figures/ folders inside it. A "
      + "name already in use gets -2, -3 and so on rather than writing "
      + "into somebody else's results. Set VEDA_DATA_DIR before starting "
      + "VEDA to keep projects somewhere else — another disk, a share.",
    createIt:
      "Makes the folder shown above and opens the project at step 1. "
      + "Needs a name; nothing else is required.",
    chooseFolder:
      "Browse for a folder instead, for when the project must live "
      + "somewhere specific — an external drive, a lab share — or when a "
      + "folder already holds VEDA output you want to carry on from.",
    cancelCreate:
      "Closes this form. Nothing has been created yet, and no folder has "
      + "been made.",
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

  // --- the collected results page -----------------------------------------
  collect: {
    row:
      "One tool, and whether its main result file is in the project "
      + "folder. A greyed row means that tool has not produced output — "
      + "it is not an error, and skipping tools is normal.",
    collect:
      "Copies each tool's main result into one folder under one naming "
      + "scheme, and writes a workbook with a sheet per tool and a zip of "
      + "the CSVs. It reads what is already on disk and runs no tool.",
    workbook:
      "One spreadsheet, one sheet per tool, as collected. Downloaded "
      + "from the project folder, so collect first if a tool has run "
      + "since.",
    archive:
      "Every collected CSV in one zip, for sending on or archiving.",
  },

  // --- the figure customizer ----------------------------------------------
  customize: {
    labels:
      "The words on the figure. Left empty, each falls back to what the "
      + "pipeline named it.",
    title: "The heading drawn above the figure.",
    xTitle: "The label under the horizontal axis.",
    yTitle: "The label beside the vertical axis.",
    labelPosition:
      "Where the value for each bar is written, or whether it is written "
      + "at all.",
    colour:
      "The palette, and any colour set by hand. A hand-set colour "
      + "overrides the palette for that category only.",
    palette:
      "Changing the palette clears every colour set by hand — otherwise "
      + "the figure would not change and this control would look broken.",
    swatch:
      "Sets this category's colour, overriding the palette for it alone.",
    resetColours:
      "Drops the hand-set colours and goes back to the palette.",
    type:
      "Text size and how wide the bars are drawn.",
    fontSize: "Point size of every label on the figure. Accepts 8 to 28.",
    barWidth:
      "How much of each slot a bar fills. Accepts 0.1 to 1 — at 1 the "
      + "bars touch.",
    maxBars:
      "Draws only the first so many bars, largest first. Shown only when "
      + "there are more than twelve to draw.",
    axes:
      "Grid lines and the legend. The broken axis is the one with a "
      + "condition attached.",
    brokenY:
      "Splits the vertical axis where one bar dwarfs the rest, so the "
      + "small ones stay readable. Ignored unless the spread is over 500 "
      + "— below that the split would mislead rather than help.",
    size:
      "The figure's drawn size. Exports are this size scaled to the "
      + "project's DPI, which is why the pixel figure below is larger.",
    width: "Drawn width. Accepts 400 to 1600, in steps of 20.",
    height: "Drawn height. Accepts 300 to 1200, in steps of 20.",
    reset:
      "Puts this figure back to how the pipeline drew it. Only this "
      + "figure — the others keep their settings.",
    close: "Closes the panel. Changes are already applied.",
  },

  // --- the figures page ----------------------------------------------------
  figures: {
    customize:
      "Title, axis labels, colours, chart type and size for this figure. "
      + "Changes are kept with the project, so a figure redrawn after "
      + "another run comes back the way you left it.",
    save:
      "Writes this figure into the project's figures/ folder at the size "
      + "set in Customize. PNG for a document, SVG to edit in "
      + "Illustrator or Inkscape, HTML to keep it interactive.",
    saved:
      "Already written into figures/. Pressing it again overwrites that "
      + "file with the figure as it is drawn now.",
    download:
      "Downloads the file that is in figures/, not the figure on screen. "
      + "Save first if it has been changed since.",
    notRun:
      "The step this figure draws from has produced nothing in the "
      + "project folder, so there is no data to plot. Nothing is wrong "
      + "with the figure — run that step.",
    layout:
      "How many figures to a row. One column is the size most of these "
      + "are meant to be read at.",
    hideUnrun:
      "Hides the figures whose step has not run. Nothing is deleted and "
      + "they come back when it has.",
    saveAll:
      "Writes every figure that has data into figures/ in one go, each "
      + "at its own size.",
    refresh:
      "Re-reads the pipeline's output from disk. Use it after a step has "
      + "finished in another tab — the figures are drawn from files, and "
      + "this page does not watch them.",
    coverage:
      "How many of the figures have data behind them. The rest are "
      + "waiting on a step that has not run.",
  },

  // --- the binding-prediction table ---------------------------------------
  table: {
    level:
      "Narrows the table to one binding strength. The counts in brackets "
      + "are how many rows each would show, computed over the whole run "
      + "rather than the page on screen.",
    allele:
      "Narrows the table to one allele. The list is only the alleles this "
      + "run actually scored.",
    peptide:
      "Shows rows whose peptide contains what you type. It matches "
      + "anywhere in the sequence, not just the start, and ignores case.",
    sort:
      "Sorts the whole result by this column, not just the rows on "
      + "screen. Click again to reverse it.",
    pager:
      "The table is paged because a run can produce millions of rows. "
      + "Filtering and sorting apply to all of them, not to this page.",
    indexing:
      "The index over this run's output is still being built. It is made "
      + "once, after the run, and is what lets the table open at the same "
      + "speed whatever the run's size.",
  },

  // --- the protective-antigen and safety panels ---------------------------
  safety: {
    antigens:
      "Vaxign-ML's score for each protein, highest first. Higher means "
      + "more likely to be a protective antigen.",
    writeAntigens:
      "Writes the peptides belonging to these proteins into inputs/, "
      + "where the safety and cytokine steps can read them.",
    venn:
      "What each tool cleared, and the overlap. Only the overlap — "
      + "peptides AlgPred called non-allergenic AND ToxinPred called "
      + "non-toxic — is written as the safe set.",
    buildSafe:
      "Writes inputs/safe_peptides.fasta and inputs/safe_proteins.fasta "
      + "from the overlap. Steps 10, 11 and 12 all read them, so this has "
      + "to happen before any of those will run.",
    notReady:
      "Both AlgPred and ToxinPred have to have finished before there is "
      + "an overlap to take. Run whichever is missing first.",
  },

  // --- the clustering view -------------------------------------------------
  gibbs: {
    solution:
      "GibbsCluster is run once per cluster count and every solution is "
      + "kept. Comparing them is the work: the right number of clusters "
      + "is read off the logos and the KLD, not known in advance.",
    logo:
      "The sequence logo for this cluster. Letter height is how strongly "
      + "that residue is conserved at that position; the tallest columns "
      + "are the anchor positions of the motif.",
  },

  // --- the folder picker ---------------------------------------------------
  picker: {
    quick:
      "Places worth starting from: your home and desktop, and any disk or "
      + "drive currently plugged in.",
    remote:
      "A network mount. The containerised steps may not be able to read "
      + "it: Docker splits its -v argument on colons and these paths "
      + "contain them, and a FUSE mount made without allow_other is "
      + "invisible to root inside the container.",
    parent:
      "Up one folder.",
    path:
      "The folder currently open. This is what gets chosen.",
    filter:
      "Narrows the list below to folder names containing what you type. "
      + "Enter opens the first match, Escape clears it. It filters what "
      + "is in this folder — it does not search inside subfolders.",
    list:
      "Folders inside the one above. Only folders are listed: a project "
      + "is a folder, not a file.",
    choose:
      "Use the folder shown above. It must exist and be writable; if it "
      + "is not, the reason appears here rather than when the first step "
      + "tries to write.",
    cancel:
      "Close without choosing. Nothing is created or changed.",
    space:
      "Free space where this folder lives. The binding predictors write "
      + "the largest files in the pipeline, so this is the number that "
      + "runs out first.",
  },

  // --- the MHC filter builder ---------------------------------------------
  filter: {
    sources:
      "Which binding predictions to read. Both can be ticked, and that is "
      + "the point of the promiscuity rule below: a peptide seen by class "
      + "I and class II is only visible as such when both are read.",
    missingSource:
      "This predictor has no results in the project folder, so there is "
      + "nothing to read from it. Run that step first, or leave it "
      + "unticked.",
    levels:
      "Which binding strengths get their own files. Each ticked level "
      + "writes a peptide set and a protein set into inputs/, and the "
      + "later steps offer them by name.",
    promiscuity:
      "Keeps only peptides that bind at least this many alleles at the "
      + "chosen level. Off, a single allele is enough. A promiscuous "
      + "epitope covers more of a population with one sequence, which is "
      + "usually the point.",
    threshold:
      "The least number of alleles a peptide must bind. Accepts 1 to 12. "
      + "With a preview counted, the figures beside it are what each "
      + "level would keep at this setting.",
    ladder:
      "What each setting of the slider would keep, so the cost of being "
      + "stricter is visible before choosing. Counted by Preview.",
    preview:
      "Counts what the current rules would keep and writes nothing. It is "
      + "the first button because the answer to \u201chow many peptides is "
      + "this?\u201d is what decides the rules, and six files get overwritten "
      + "either way.",
    build:
      "Writes the sets into the project's inputs/ folder. Files already "
      + "there with the same names are replaced.",
    overwrite:
      "Files with these names already exist in inputs/ and Build will "
      + "replace them. Nothing else in the folder is touched.",
  },

  // --- choosing alleles ---------------------------------------------------
  alleles: {
    field:
      "Which MHC alleles to score every peptide against. Pick the ones "
      + "common in the population the vaccine is for — a peptide that "
      + "binds an allele nobody in that population carries covers nobody.",
    chosen:
      "How many alleles are selected. Every peptide is scored against "
      + "every one of them, so the run's size is peptides times alleles.",
    chunking:
      "More than twenty alleles are run in passes of twenty. The tool "
      + "takes its alleles on the command line and a longer line exceeds "
      + "what the operating system accepts, so this is a limit rather "
      + "than a preference. It costs time, not accuracy — the results are "
      + "the same as one long run.",
    catalogue:
      "How many alleles this build offers against how many the installed "
      + "tool actually knows. The difference is real and worth reading "
      + "before concluding an allele cannot be scored.",
    search:
      "Filters the list below. Matching is on the text anywhere in the "
      + "name and ignores case, so \u201cA*02\u201d and \u201ca*02\u201d find the same "
      + "alleles. Long lists are cut to the first 300 matches, so narrow "
      + "the search rather than scrolling.",
    remove:
      "Takes this allele out of the selection.",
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
