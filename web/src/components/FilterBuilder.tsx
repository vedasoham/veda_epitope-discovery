/**
 * Building the SB/WB/NB sets, with the answer visible before the button.
 *
 * WHY THIS IS THE MOST CAREFUL PANEL IN THE APP
 * ---------------------------------------------
 * Steps 5 through 12 do not read NetMHC's output. They read
 * `inputs/SB_peptides.fasta`, `inputs/SB_proteins.fasta` and their WB and NB
 * siblings, which this writes. A wrong filter means nine steps run on the
 * wrong peptides and every one of them succeeds -- nothing fails, and the
 * results are quietly about the wrong thing.
 *
 * The Streamlit page had a promiscuity slider and a Generate button, and the
 * only way to learn what a threshold did was to press it, which overwrites
 * all six files. So Preview is a first-class action here, the server answers
 * it without writing anything, and the ladder shows the count at *every*
 * threshold off a single scan -- so the slider reads "3 alleles: 33
 * peptides" instead of "3".
 *
 * Build is deliberately the second button, and it says what it will
 * overwrite.
 */

import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "../lib/api";
import { count } from "../lib/format";
import { HELP } from "../lib/help";
import { BulkActions } from "./BulkActions";
import type {
  FilterPreview, FilterResult, FilterState, FilterSummaryPage,
} from "../lib/types";
import { HelpDot, Tooltip } from "./Tooltip";

const LEVELS = ["SB", "WB", "NB"] as const;

/**
 * The columns the promiscuity table shows, in this order.
 *
 * It used to show `columns.slice(0, 8)` -- the first eight of the CSV,
 * which are the S.No., the peptide and six provenance columns. The counts
 * that make a peptide promiscuous start at column 11, so the table named
 * after them never showed one. The allele *lists* stay out: they run to
 * hundreds of characters and the caption already says where the full file
 * is.
 *
 * Anything here that the file does not have is skipped, so an older
 * summary CSV still draws; a file with none of them falls back to its own
 * first eight columns rather than to an empty table.
 */
const SUMMARY_COLUMNS = [
  "S.No.", "Peptide", "Binding_Levels",
  "SB_Allele_Count", "WB_Allele_Count", "NB_Allele_Count",
  "N_Source_Proteins", "UniProt_ID", "Entry_Name", "Gene",
  "Protein_Description",
];

/** Nothing to show: the tool wrote no value, not a value of nothing. */
function blank(value: unknown) {
  return value === null || value === undefined || value === "";
}

/** The summary's columns, in reading order, restricted to what it has. */
function summaryColumns(columns: string[]) {
  const have = new Set(columns);
  const picked = SUMMARY_COLUMNS.filter((c) => have.has(c));
  return picked.length > 0 ? picked : columns.slice(0, 8);
}
const LEVEL_WORDS: Record<string, string> = {
  SB: "Strong binders", WB: "Weak binders", NB: "Non-binders",
};

export function FilterBuilder({ projectId }: { projectId: string }) {
  const [state, setState] = useState<FilterState | null>(null);
  const [sources, setSources] = useState<string[]>([]);
  const [levels, setLevels] = useState<string[]>(["SB", "WB", "NB"]);
  const [usePromiscuity, setUsePromiscuity] = useState(false);
  const [threshold, setThreshold] = useState(1);
  const [preview, setPreview] = useState<FilterPreview | null>(null);
  const [result, setResult] = useState<FilterResult | null>(null);
  const [table, setTable] = useState<FilterSummaryPage | null>(null);
  const shown = summaryColumns(table?.columns ?? []);
  const [busy, setBusy] = useState<"" | "preview" | "build">("");
  const [error, setError] = useState<string | null>(null);

  const base = `/projects/${projectId}/filters/mhc`;

  const loadState = useCallback(async () => {
    try {
      const next = await api.get<FilterState>(base);
      setState(next);
      // Default to every source that is actually there. Ticking one that
      // has no results only earns a warning.
      setSources((chosen) => chosen.length ? chosen
        : next.sources.filter((s) => s.present).map((s) => s.source));
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    }
  }, [base]);

  // Fetching on mount is what an effect is for: the project folder is the
  // external system. The lint rule cannot see that the state updates all
  // happen after an await, so it is silenced here rather than worked around.
  // oxlint-disable-next-line react/set-state-in-effect
  useEffect(() => { void loadState(); }, [loadState]);

  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const next = await api.get<FilterSummaryPage>(
          `${base}/summary?limit=25`);
        if (live) setTable(next);
      } catch { if (live) setTable(null); }
    })();
    return () => { live = false; };
  }, [base, result]);

  const body = {
    sources, binding_types: levels,
    use_promiscuity: usePromiscuity, promiscuity_threshold: threshold,
  };

  const ask = async () => {
    setBusy("preview"); setError(null); setResult(null);
    try {
      setPreview(await api.post<FilterPreview>(`${base}/preview`, body));
    } catch (exc) {
      setPreview(null);
      setError(exc instanceof ApiError ? exc.message : String(exc));
    } finally { setBusy(""); }
  };

  const build = async () => {
    setBusy("build"); setError(null);
    try {
      setResult(await api.post<FilterResult>(base, body));
      await loadState();
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    } finally { setBusy(""); }
  };

  const toggle = (list: string[], value: string) =>
    list.includes(value) ? list.filter((v) => v !== value) : [...list, value];

  const existing = Object.entries(state?.sets ?? {})
    .filter(([, set]) => set.present);

  return (
    <div style={{ display: "grid", gap: "0.8rem" }}>
      <p style={{
        margin: 0, fontSize: "0.8rem", color: "var(--veda-muted)",
        maxWidth: "var(--veda-measure)",
      }}>
        Every step after this one reads the files built here, not NetMHC's
        output. Preview first — it writes nothing.
      </p>

      {/* --- sources --- */}
      <fieldset style={{
        border: "1px solid var(--veda-line)", margin: 0,
        borderRadius: "var(--veda-radius-row)", padding: "0.5rem 0.7rem",
        display: "grid", gap: 6,
      }}>
        <legend style={{ fontSize: "0.74rem", color: "var(--veda-muted)",
                         padding: "0 0.3rem" }}>
          Read predictions from <HelpDot content={HELP.filter.sources} />
        </legend>
        {(state?.sources ?? []).map((source) => (
          <label key={source.source} style={{
            display: "flex", alignItems: "center", gap: 8,
            fontSize: "0.8rem",
          }}>
            <input
              type="checkbox"
              checked={sources.includes(source.source)}
              onChange={() => setSources((s) => toggle(s, source.source))}
            />
            {source.source}
            {!source.present && (
              <Tooltip content={HELP.filter.missingSource}>
                <span tabIndex={0} style={{
                  fontSize: "0.72rem", cursor: "help",
                  color: "var(--veda-status-pending)",
                }}>
                  no results on disk
                </span>
              </Tooltip>
            )}
          </label>
        ))}
        <span style={{ fontSize: "0.7rem", color: "var(--veda-muted)" }}>
          Reading both is what makes a peptide promiscuous <em>across</em>
          {" "}class I and class II mean anything.
        </span>
        {/* Two options rather than two thousand, so this is here for one
            hand to work the same way on every list in the app, not because
            ticking two boxes is a chore. */}
        <BulkActions
          total={(state?.sources ?? []).length}
          onAll={() => setSources((state?.sources ?? []).map((s) => s.source))}
          onClear={() => setSources([])}
          clearable={sources.length > 0}
          complete={sources.length === (state?.sources ?? []).length}
          allHelp={HELP.filter.selectAll}
          clearHelp={HELP.filter.clearAll}
        />
      </fieldset>

      {/* --- levels --- */}
      <fieldset style={{
        border: "1px solid var(--veda-line)", margin: 0,
        borderRadius: "var(--veda-radius-row)", padding: "0.5rem 0.7rem",
        display: "flex", gap: 14, flexWrap: "wrap",
      }}>
        <legend style={{ fontSize: "0.74rem", color: "var(--veda-muted)",
                         padding: "0 0.3rem" }}>
          Write sets for <HelpDot content={HELP.filter.levels} />
        </legend>
        {LEVELS.map((level) => (
          <label key={level} style={{
            display: "flex", alignItems: "center", gap: 6, fontSize: "0.8rem",
          }}>
            <input
              type="checkbox"
              checked={levels.includes(level)}
              onChange={() => setLevels((l) => toggle(l, level))}
            />
            {LEVEL_WORDS[level]}
          </label>
        ))}
        <BulkActions
          total={LEVELS.length}
          onAll={() => setLevels([...LEVELS])}
          onClear={() => setLevels([])}
          clearable={levels.length > 0}
          complete={levels.length === LEVELS.length}
          allHelp={HELP.filter.selectAll}
          clearHelp={HELP.filter.clearAll}
        />
        {/* What the three words mean here, which is not what they sound
            like. The level is per allele, so one peptide can be a strong
            binder to one allele and a non-binder to another and land in
            both sets. On a six-allele run that made non-binders 13,128 of
            13,150 peptides -- a number that reads as a result until you
            know it counts "failed against at least one". */}
        <p style={{
          margin: 0, flexBasis: "100%", fontSize: "0.7rem",
          color: "var(--veda-muted)", maxWidth: "var(--veda-measure)",
        }}>
          A level is per allele, so the three sets overlap: a peptide that
          binds one allele strongly and another not at all is written to
          both. Non-binders are the peptides that failed against
          <em> at least one</em> allele, which on a run over many alleles
          is nearly all of them.
        </p>
      </fieldset>

      {/* --- promiscuity --- */}
      <div style={{ display: "grid", gap: 6 }}>
        {/* The dot beside the label, not under it.
            It sits outside the <label> because anything inside one becomes
            part of the control's accessible name -- but it was also
            outside the *line*, in a block of its own, so the page showed a
            lone "?" hanging under the checkbox against the left margin,
            attached to nothing. A flex row keeps the a11y reason and puts
            it where every other field in the app puts it. */}
        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <label style={{
            display: "flex", alignItems: "center", gap: 8, fontSize: "0.8rem",
          }}>
            <input
              type="checkbox"
              checked={usePromiscuity}
              onChange={(e) => setUsePromiscuity(e.target.checked)}
            />
            Require binding to several alleles
          </label>
          <HelpDot content={HELP.filter.promiscuity} />
        </div>
        {usePromiscuity && (
          <div style={{ display: "grid", gap: 4,
                        maxWidth: "var(--veda-measure)" }}>
            <Tooltip content={HELP.filter.threshold}>
              <input
                type="range" min={1} max={12} step={1} value={threshold}
                onChange={(e) => setThreshold(Number(e.target.value))}
                aria-label="Minimum alleles"
              />
            </Tooltip>
            <span style={{ fontSize: "0.76rem", color: "var(--veda-muted)" }}>
              at least <strong className="veda-mono"
                style={{ color: "var(--veda-text)" }}>{threshold}</strong>
              {" "}allele{threshold === 1 ? "" : "s"} within the level
              {preview && (() => {
                const rung = preview.ladder.find(
                  (r) => r.threshold === threshold);
                return rung
                  ? ` — ${LEVELS.map((l) => `${l} ${rung.peptides[l] ?? 0}`)
                      .join(", ")}`
                  : "";
              })()}
            </span>
          </div>
        )}
      </div>

      {/* --- the two buttons, in that order --- */}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap",
                    alignItems: "center" }}>
        <Tooltip content={HELP.filter.preview}>
        <button
          type="button" className="veda-focus"
          onClick={() => void ask()}
          disabled={busy !== "" || sources.length === 0 || levels.length === 0}
          style={{
            font: "inherit", fontSize: "0.82rem", cursor: "pointer",
            padding: "0.4rem 0.9rem", background: "none",
            border: "1px solid var(--veda-line)", color: "var(--veda-text)",
            borderRadius: "var(--veda-radius-button)",
          }}
        >
          {busy === "preview" ? "Counting…" : "Preview"}
        </button>
        </Tooltip>
        <Tooltip content={existing.length
          ? `${HELP.filter.build} ${existing.length} `
            + `file${existing.length === 1 ? "" : "s"} will be replaced.`
          : HELP.filter.build}>
        <button
          type="button" className="veda-focus"
          onClick={() => void build()}
          disabled={busy !== "" || sources.length === 0 || levels.length === 0}
          style={{
            font: "inherit", fontSize: "0.82rem", cursor: "pointer",
            // White on the gradient; see the note on the same button in
            // ResultsPanel. Ink on it was 2.2:1.
            padding: "0.4rem 0.9rem", color: "#fff",
            background: "var(--veda-grad-primary)", border: "none",
            boxShadow: "var(--veda-shadow-primary)",
            borderRadius: "var(--veda-radius-button)",
          }}
        >
          {busy === "build" ? "Writing…" : "Build the sets"}
        </button>
        </Tooltip>
        {existing.length > 0 && (
          <Tooltip content={HELP.filter.overwrite}>
            <span tabIndex={0} style={{
              fontSize: "0.72rem", color: "var(--veda-attn-fg)",
              cursor: "help",
            }}>
              overwrites {existing.length} existing file
              {existing.length === 1 ? "" : "s"}
            </span>
          </Tooltip>
        )}
      </div>

      {error && (
        <p role="alert" style={{
          margin: 0, fontSize: "0.78rem",
          background: "var(--veda-bad-bg)",
          border: "1px solid var(--veda-bad-line)",
          color: "var(--veda-bad-fg)",
          borderRadius: "var(--veda-radius-row)",
          padding: "0.45rem 0.6rem", maxWidth: "var(--veda-measure)",
        }}>{error}</p>
      )}

      {/* --- what a preview found --- */}
      {preview && !result && (
        <div style={{
          border: "1px solid var(--veda-line)",
          borderRadius: "var(--veda-radius-row)",
          padding: "0.55rem 0.7rem", display: "grid", gap: 6,
        }}>
          <strong style={{ fontSize: "0.8rem" }}>
            Would select {count(preview.n_selected)} of{" "}
            {count(preview.n_peptides_scanned)} peptides
          </strong>
          <span className="veda-mono" style={{ fontSize: "0.76rem" }}>
            {LEVELS.filter((l) => levels.includes(l)).map(
              (l) => `${l} ${count((preview.peptides[l] ?? 0))}`
            ).join("   ")}
          </span>
          {preview.ladder.length > 1 && (
            <div style={{ display: "grid", gap: 2 }}>
              <span style={{ fontSize: "0.72rem",
                             color: "var(--veda-muted)" }}>
                strong binders by minimum allele count
              </span>
              <div style={{ display: "flex", gap: 2, alignItems: "flex-end",
                            height: 34 }}>
                {preview.ladder.map((rung) => {
                  const top = preview.ladder[0].peptides.SB || 1;
                  const n = rung.peptides.SB ?? 0;
                  return (
                    <Tooltip
                      key={rung.threshold}
                      content={`At least ${rung.threshold} allele`
                               + `${rung.threshold === 1 ? "" : "s"}: `
                               + `${n} strong binders.`}
                    >
                    <div
                      tabIndex={0}
                      style={{
                        cursor: "help",
                        width: 16, height: `${Math.max(2, (n / top) * 34)}px`,
                        background: rung.threshold === threshold
                          ? "var(--veda-grad-fill)" : "var(--veda-bar-track)",
                        borderRadius: 2,
                      }}
                    />
                    </Tooltip>
                  );
                })}
              </div>
            </div>
          )}
          {preview.warnings.map((w) => (
            <span key={w} style={{ fontSize: "0.74rem",
                                   color: "var(--veda-attn-fg)" }}>{w}</span>
          ))}
        </div>
      )}

      {/* --- what a build wrote --- */}
      {result && (
        <div role="status" style={{
          border: "1px solid var(--veda-ok-line)",
          background: "var(--veda-ok-bg)", color: "var(--veda-ok-fg)",
          borderRadius: "var(--veda-radius-row)",
          padding: "0.55rem 0.7rem", display: "grid", gap: 4,
          fontSize: "0.78rem",
        }}>
          <strong>Written.</strong>
          {LEVELS.filter((l) => (result.peptides[l] ?? 0) > 0).map((l) => (
            <span key={l} className="veda-mono">
              inputs/{l}_peptides.fasta ({count(result.peptides[l])})
              {" · "}inputs/{l}_proteins.fasta ({count(result.proteins[l])})
            </span>
          ))}
          {result.warnings.map((w) => <span key={w}>{w}</span>)}
        </div>
      )}

      {/* --- the sets on disk, and the filter that made them --- */}
      {existing.length > 0 && (
        <div style={{ display: "grid", gap: 4 }}>
          <h3 className="veda-section-header" style={{ margin: 0 }}>
            On disk now
          </h3>
          <ul style={{ margin: 0, padding: 0, listStyle: "none",
                       display: "grid", gap: 2 }}>
            {existing.map(([name, set]) => (
              <li key={name} style={{
                display: "flex", gap: 8, fontSize: "0.74rem",
                color: "var(--veda-muted)",
              }}>
                <code className="veda-mono">inputs/{name}.fasta</code>
                <span style={{ marginLeft: "auto" }}>
                  {count(set.n_records)} records
                </span>
              </li>
            ))}
          </ul>
          {state?.recorded && (
            <span style={{ fontSize: "0.72rem", color: "var(--veda-muted)" }}>
              built from {String((state.recorded.mhc_sources as string[]) ?? [])
                .split(",").join(", ")}
              {state.recorded.use_promiscuity
                ? `, at least ${String(state.recorded.promiscuity_threshold)} alleles`
                : ", any single allele"}
            </span>
          )}
        </div>
      )}

      {/* --- the promiscuity table --- */}
      {table && table.total > 0 && (
        <div style={{ display: "grid", gap: 6 }}>
          <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
            <h3 className="veda-section-header" style={{ margin: 0 }}>
              Most promiscuous peptides
            </h3>
            <span style={{ fontSize: "0.72rem", color: "var(--veda-muted)" }}>
              top {table.rows.length} of {count(table.total)} —
              the full table is in inputs/mhc_filtered_summary.csv
            </span>
          </div>
          <div style={{
            overflowX: "auto", maxHeight: 320,
            border: "1px solid var(--veda-line)",
            borderRadius: "var(--veda-radius-row)",
          }}>
            <table style={{ width: "100%", borderCollapse: "collapse",
                            fontSize: "0.72rem" }}>
              <thead>
                <tr>
                  {shown.map((c) => (
                    <th key={c} style={{
                      textAlign: "left", padding: "0.3rem 0.45rem",
                      borderBottom: "1px solid var(--veda-line)",
                      color: "var(--veda-muted)", fontWeight: 600,
                      whiteSpace: "nowrap", position: "sticky", top: 0,
                      background: "var(--veda-surface)",
                    }}>{c}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {table.rows.map((row, i) => (
                  <tr key={i}>
                    {shown.map((c) => (
                      // No `title` for the clipped text: a native tooltip
                      // is unreachable from the keyboard, which is the rule
                      // help.test.tsx holds this whole directory to. The
                      // caption above names the CSV, which has the full
                      // value and every column left out here.
                      <td key={c} className="veda-mono" style={{
                        padding: "0.22rem 0.45rem",
                        borderBottom: "1px solid var(--veda-line)",
                        whiteSpace: "nowrap", maxWidth: 220,
                        overflow: "hidden", textOverflow: "ellipsis",
                      }}>
                        {blank(row[c]) ? "—" : String(row[c])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
