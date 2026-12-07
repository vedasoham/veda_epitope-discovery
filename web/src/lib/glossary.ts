/**
 * The hover documentation, seeded from `help=` text already written on ~40
 * Streamlit widgets.
 *
 * Part II §22 calls this out as a thing to seed rather than write: the
 * explanations exist, they were drafted alongside the controls they explain,
 * and they were only ever visible on a hover nobody knew to try. Collecting
 * them here makes them a glossary the whole UI can draw on.
 */

export interface Term {
  term: string;
  short: string;
  long?: string;
}

export const GLOSSARY: Record<string, Term> = {
  sb: {
    term: "Strong binder",
    short: "A peptide predicted to bind an MHC allele tightly.",
    long: "By %rank: ≤0.5 for class I (NetMHCpan), ≤1.0 for class II " +
          "(NetMHCIIpan). The two are not the same number, and using the " +
          "class I cutoff on class II data silently demotes real binders.",
  },
  wb: {
    term: "Weak binder",
    short: "Predicted to bind, but less tightly than a strong binder.",
    long: "%rank ≤2.0 for class I, ≤5.0 for class II. Counts exclude " +
          "peptides already called strong, so the three categories add up.",
  },
  rank: {
    term: "%rank",
    short: "How this peptide's score compares to random peptides.",
    long: "Lower is better. A rank of 0.5 means the peptide scores in the " +
          "top 0.5% of a random set for that allele — which is why the " +
          "threshold is a rank and not a raw affinity.",
  },
  promiscuity: {
    term: "Promiscuity",
    short: "How many different alleles a peptide binds strongly.",
    long: "A promiscuous epitope covers more of a population with one " +
          "sequence, which is usually the point of the exercise.",
  },
  antigenicity: {
    term: "Protegenicity",
    short: "Vaxign-ML's prediction that a protein is a protective antigen.",
  },
  allergenicity: {
    term: "Allergenicity",
    short: "AlgPred 2.0's call on whether a peptide is likely allergenic.",
  },
  toxicity: {
    term: "Toxicity",
    short: "ToxinPred's call on whether a peptide is likely toxic.",
  },
  localization: {
    term: "Subcellular localisation",
    short: "Where in the cell DeepLoc2 predicts the protein ends up.",
    long: "Surface and secreted proteins are the usual targets: an epitope " +
          "the immune system never sees is not much use in a vaccine.",
  },
  bindmount: {
    term: "Bind mount",
    short: "Handing a folder on this machine to a container.",
    long: "Two things stop it. Docker parses -v on colons, and a GVFS " +
          "network mount has them in its name. And a FUSE mount made " +
          "without allow_other is unreadable by root, so the container " +
          "sees an empty folder and the run produces nothing without " +
          "erroring.",
  },
  session: {
    term: "Session",
    short: "This browser tab. Two tabs are two sessions.",
    long: "Used for project locks, so a project opened in one tab tells the " +
          "other rather than letting both write into it.",
  },
  stop: {
    term: "Stop",
    short: "Asks the running tool to end, and waits for it to.",
    long: "A marker file is written first, then the process group is " +
          "signalled. The file is what a tool running in a container can " +
          "see; the signal reaches everything the tool itself started.",
  },
  resume: {
    term: "Resume",
    short: "Pick up a run where it stopped rather than starting over.",
    long: "Batches whose results are already on disk are skipped. This is " +
          "why a run that died three hours in does not cost three hours.",
  },
};

export function lookup(key: string): Term | undefined {
  return GLOSSARY[key.toLowerCase()];
}
