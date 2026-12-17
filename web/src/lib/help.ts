/**
 * The hover text for the controls.
 *
 * WHY THIS IS ONE FILE AND NOT A STRING NEXT TO EACH CONTROL.
 *
 * This text is read and corrected by the person who knows the science,
 * not by the person who knows React. Spread across twenty-four components
 * it is unreviewable: nobody can tell whether every control has help,
 * whether two of them contradict each other, or whether the AlgPred
 * threshold is described the same way on the step page and in the results
 * table. In one file all of that is a read through. The components stay
 * about layout and the text stays about the tool.
 *
 * It also makes the coverage testable. tests/help.test.tsx walks this
 * object and the component sources together, so a control added without
 * help, and an entry here that nothing uses any more, both fail.
 *
 * WHAT A GOOD ENTRY SAYS. A tooltip is a reminder, not documentation:
 * twelve words at the outside, and fewer where fewer will do. Keep the one
 * fact somebody hovering actually wants -- the range, the units, the file
 * that gets written, the step that has to run first -- and let the manual
 * carry the rest. Where the server already knows the rule (a parameter's
 * min and max, a step's length filter) the component appends it to the
 * text from here, so do not repeat it and do not pad it out.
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
      "Computational and Experimental Biomolecular Lab (CxBL), one of VEDA's "
      + "two labs.",
    wordmark:
      "Vaccine Epitope Discovery & Analysis: a fourteen-step pipeline to "
      + "shortlisted epitopes.",
  },

  // --- the home page ------------------------------------------------------
  home: {
    newProject:
      "Start a project. VEDA makes its folder for you.",
    name:
      "A label for the run, not a path. Changeable later.",
    autoFolder:
      "VEDA's own projects folder, in a sub-folder named after the project.",
    createIt:
      "Makes the folder shown above and opens step 1.",
    chooseFolder:
      "Browse for a folder elsewhere: an external drive or lab share.",
    cancelCreate:
      "Closes this form. Nothing has been created.",
    folder:
      "Where every table, figure and output is written. Must be writable.",
    dismiss:
      "Hides this message. It does not retry the action.",
    search:
      "Filters the list below by name, as you type.",
    showArchived:
      "Archived projects are hidden, not deleted. Tick to see them.",
    relocate:
      "Point VEDA at the folder's new location. Nothing is copied.",
    machine:
      "Live readings from this machine, sampled every two seconds.",
  },

  // --- the project card ---------------------------------------------------
  project: {
    open:
      "Open this project and go to the step it stopped on.",
    locate:
      "Tell VEDA where this folder is now. Nothing is copied.",
    opened:
      "When this project was last opened in VEDA.",
  },

  // --- the machine monitor ------------------------------------------------
  // Keyed by MetricKey, so a tile added to the monitor without a line here
  // does not type-check -- the one place in this file where the compiler
  // enforces the coverage the help test enforces everywhere else.
  resources: {
    cpu:
      "Share of all cores in use machine-wide, not VEDA alone.",
    memory:
      "System memory in use, by everything running.",
    process:
      "Memory held by the VEDA server process itself.",
    cpuTemp:
      "CPU package temperature, read from the kernel's sensors.",
    disk:
      "Space on the filesystem holding this project.",
    gpu:
      "GPU use. Only DeepLoc2 and DeepTMHMM use it; otherwise 0%.",
    vram:
      "GPU memory in use.",
    live:
      "The readings are arriving live. Not LIVE means they are stale.",
  },

  // --- the shell: sidebar, project header --------------------------------
  shell: {
    brand:
      "VEDA — Vaccine Epitope Discovery & Analysis.",
    project:
      "The project this page is working in.",
    directory:
      "The folder holding this project. Nothing outside it is touched.",
    steps:
      "The fourteen steps, in the order they feed each other.",
    allProjects:
      "Back to the project list. Any run in progress keeps going.",
  },

  // --- the step panel, shared by all twelve tools ------------------------
  step: {
    input:
      "Which file this tool reads. Nothing is preselected: pick deliberately.",
    noInput:
      "An earlier step writes this file, and it is not there yet.",
    browse:
      "Opens a file dialog and copies your choice into the project folder.",
    run:
      "Starts the tool in the background. You can leave the page.",
    status:
      "The run's state, and wall-clock time since the tool started.",
    progress:
      "How much is done. Binding predictors count batches, not peptides.",
    files:
      "What this step reads and writes, with current size on disk.",
    log:
      "Everything the tool printed, including its own error messages.",
    gate:
      "The server's reason for refusing this run, rechecked when Run is "
      + "pressed.",
    healed:
      "Started by a server process now gone. Check the files and log.",
    nextStep:
      "The step that reads what this one wrote. Skipping steps is normal.",
  },

  // --- the collected results page -----------------------------------------
  collect: {
    collect:
      "Copies each tool's main result into one folder, plus workbook and zip.",
    workbook:
      "One spreadsheet, one sheet per tool, as last collected.",
    archive:
      "Every collected CSV in one zip, for sending on or archiving.",
  },

  // --- the figure customizer ----------------------------------------------
  customize: {
    labels:
      "The words on the figure. Empty falls back to the pipeline's name.",
    title: "The heading drawn above the figure.",
    xTitle: "The label under the horizontal axis.",
    yTitle: "The label beside the vertical axis.",
    labelPosition:
      "Where each bar's value is written, or whether at all.",
    colour:
      "The palette, and any colour set by hand.",
    palette:
      "Changing the palette clears every colour set by hand.",
    swatch:
      "Sets this category's colour, overriding the palette for it alone.",
    resetColours:
      "Drops the hand-set colours and goes back to the palette.",
    type:
      "Text size and how wide the bars are drawn.",
    fontSize: "Point size of every label on the figure. Accepts 8 to 28.",
    barWidth:
      "How much of each slot a bar fills. Accepts 0.1 to 1.",
    maxBars:
      "Draws only the first so many bars, largest first.",
    axes:
      "Grid lines and the legend.",
    brokenY:
      "Splits the axis when one bar dwarfs the rest. Needs spread 500+.",
    size:
      "The figure's drawn size. Exports scale it to the project's DPI.",
    width: "Drawn width. Accepts 400 to 1600, in steps of 20.",
    height: "Drawn height. Accepts 300 to 1200, in steps of 20.",
    reset:
      "Puts this figure back to how the pipeline drew it.",
    close: "Closes the panel. Changes are already applied.",
  },

  // --- the figures page ----------------------------------------------------
  figures: {
    customize:
      "Title, axis labels, colours, type and size. Kept with the project.",
    save:
      "Writes this figure into figures/. PNG, SVG or interactive HTML.",
    saved:
      "Already in figures/. Pressing again overwrites it with the current "
      + "figure.",
    download:
      "Downloads the file in figures/, not the figure on screen.",
    notRun:
      "The step behind this figure has produced nothing. Run that step.",
    layout:
      "How many figures to a row.",
    hideUnrun:
      "Hides figures whose step has not run. Nothing is deleted.",
    saveAll:
      "Writes every figure that has data into figures/, each at its size.",
    refresh:
      "Re-reads the pipeline's output from disk, after a step finishes "
      + "elsewhere.",
    coverage:
      "How many figures have data behind them.",
  },

  // --- the binding-prediction table ---------------------------------------
  table: {
    level:
      "Narrows the table to one binding strength. Brackets count the whole "
      + "run.",
    allele:
      "Narrows the table to one allele this run actually scored.",
    peptide:
      "Shows rows whose peptide contains what you type. Matches anywhere, "
      + "ignores case.",
    sort:
      "Sorts the whole result by this column. Click again to reverse.",
    pager:
      "Paged, because a run can produce millions of rows.",
    indexing:
      "The index over this run's output is still being built.",
  },

  // --- the protective-antigen and safety panels ---------------------------
  safety: {
    antigens:
      "Vaxign-ML's score per protein, highest first. Higher means more "
      + "likely protective.",
    writeAntigens:
      "Writes these proteins' peptides into inputs/, for the safety and "
      + "cytokine steps.",
    venn:
      "What each tool cleared, and the overlap. Only the overlap is written.",
    buildSafe:
      "Writes inputs/safe_peptides.fasta and safe_proteins.fasta. Steps 10, "
      + "11 and 12 read them.",
    notReady:
      "AlgPred and ToxinPred must both finish first. Run whichever is "
      + "missing.",
  },

  // --- the clustering view -------------------------------------------------
  gibbs: {
    solution:
      "One solution per cluster count. Compare the logos and KLD.",
    logo:
      "Letter height is how strongly that residue is conserved at that "
      + "position.",
  },

  // --- the folder picker ---------------------------------------------------
  picker: {
    quick:
      "Places worth starting from: home, desktop, and any plugged-in drive.",
    remote:
      "A network mount. The containerised steps may not read it.",
    parent:
      "Up one folder.",
    path:
      "The folder currently open. This is what gets chosen.",
    filter:
      "Narrows the list to folder names containing what you type.",
    list:
      "Folders inside the one above. Only folders are listed.",
    choose:
      "Use the folder shown above. It must exist and be writable.",
    cancel:
      "Close without choosing. Nothing is created or changed.",
    space:
      "Free space where this folder lives. The predictors write the largest "
      + "files.",
  },

  // --- the MHC filter builder ---------------------------------------------
  filter: {
    sources:
      "Which binding predictions to read. Both can be ticked.",
    missingSource:
      "This predictor has no results on disk. Run that step first.",
    selectAll:
      "Ticks every option in this group, including predictors with no "
      + "results.",
    clearAll:
      "Unticks everything here. Preview and Build stay refused until "
      + "something is ticked.",
    levels:
      "Which binding strengths get their own peptide and protein files in "
      + "inputs/.",
    promiscuity:
      "Keeps only peptides binding at least this many alleles. Off means one.",
    threshold:
      "The least alleles a peptide must bind. Accepts 1 to 12.",
    preview:
      "Counts what the current rules would keep, and writes nothing.",
    build:
      "Writes the sets into the project's inputs/ folder.",
    overwrite:
      "These names already exist in inputs/ and Build will replace them.",
  },

  // --- choosing alleles ---------------------------------------------------
  alleles: {
    field:
      "Which MHC alleles to score every peptide against.",
    chosen:
      "How many alleles are selected. Run size is peptides times alleles.",
    chunking:
      "Over twenty alleles run in passes of twenty. Costs time, not accuracy.",
    catalogue:
      "Alleles this build offers, against how many the installed tool knows.",
    species:
      "Tick the animals you study; the alleles below are theirs.",
    search:
      "Filters on the server, ignoring case. Long lists cut to 300 matches.",
    remove:
      "Takes this allele out of the selection.",
    selectAll:
      "Chooses every allele the species and search match, added to your "
      + "selection.",
    clearAll:
      "Unselects every allele. The species boxes and search are left alone.",
  },

  // --- the cards each step adds below its runner -------------------------
  panel: {
    predictions:
      "Every peptide-allele pair this run scored, paged from a prebuilt "
      + "index.",
    clusters:
      "One group per motif GibbsCluster found, with a sequence logo each.",
    mhcFilter:
      "Splits the binding predictions into peptide and protein sets for "
      + "later steps.",
    antigens:
      "Vaxign-ML's protegenicity scores for the proteins, highest first.",
    safePeptides:
      "Peptides AlgPred called non-allergenic and ToxinPred called "
      + "non-toxic: the intersection.",
    results:
      "Each tool's main output, collected under one naming scheme. Nothing "
      + "is recomputed.",
    figures:
      "Ten figures over the whole pipeline, drawn from files already on disk.",
  },

  // --- the length filter badge --------------------------------------------
  length: {
    range:
      "The peptide lengths this tool accepts, in amino acids.",
    kept:
      "How many sequences in the chosen file fall inside the length window.",
    dropped:
      "Sequences outside the window. Filtered out rather than sent to the "
      + "tool.",
  },

} as const;
