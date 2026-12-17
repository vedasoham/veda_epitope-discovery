/**
 * A GibbsCluster run: its solutions, their tables, and the logos.
 *
 * EVERY SOLUTION, NOT THE OPTIMAL ONE
 * -----------------------------------
 * The tool tries each cluster count it was asked for and nominates one as
 * best. Looking at the others is the work -- a three-cluster solution whose
 * motifs are crisp is worth more than a five-cluster one the tool scored
 * higher -- so all of them are offered, fewest groups first.
 *
 * THE LOGOS WERE ALREADY THERE
 * ----------------------------
 * GibbsCluster draws a sequence logo per cluster and leaves the PNGs in its
 * output folder. The Streamlit app never showed them. Part II section 24.4:
 * they exist for every past run, so this costs nothing and changes no part
 * of the pipeline. A run whose `logos/` is empty gets a sentence saying so
 * rather than a broken image.
 *
 * ONE SOLUTION'S LOGOS, NOT ALL OF THEM
 * -------------------------------------
 * Every solution numbers its clusters from one, so a run that tried one,
 * two and three clusters leaves six logos whose cluster numbers are
 * 1, 1, 1, 2, 2, 3. Showing them together is three tiles captioned
 * "Cluster 1" meaning three different things, so the gallery follows the
 * solution chosen above and the caption names both.
 *
 * THE TABLE'S COLUMNS
 * -------------------
 * Fourteen, which is what GibbsCluster documents. A real `.ds.out` row has
 * twenty-four whitespace-separated fields because ten of them are literal
 * labels printed in front of the value they name; the server drops those.
 * The old page counted twenty-four, matched neither of its two expected
 * shapes, and showed `0 1 2 … 23` with the header line as its first row.
 *
 * AND WHY FOUR OF THEM READ "—"
 * -----------------------------
 * IP, IL, DP and DL are the position and length of an insertion and of a
 * deletion in the alignment. GibbsCluster writes -99 in all four when the
 * alignment has neither, and this app passes no indel flags, so that is
 * every row of every run it makes.
 *
 * Printed as given, a column of `-99` reads like a score: four numeric
 * columns, all large and negative, sitting beside Self and cScore, which
 * are real scores. It means "none", so it is drawn as "—" -- the same mark
 * the table already uses for a value that is not there, which is what this
 * one is. The number is not hidden: the column stays, and the note under
 * the table says what the tool wrote and why.
 */

import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "../lib/api";
import { count } from "../lib/format";
import type {
  LogoGallery, Solution, SolutionList, SolutionTable,
} from "../lib/types";

/** The four columns GibbsCluster fills with -99 when the alignment has no
 *  insertion and no deletion. See the note at the top of this file. */
const INDEL_COLUMNS = new Set(["IP", "IL", "DP", "DL"]);

/** One cell, as the table should read it rather than as the tool wrote it. */
function cell(column: string, value: unknown) {
  if (value === null || value === undefined) return "\u2014";
  if (INDEL_COLUMNS.has(column) && Number(value) === -99) return "\u2014";
  return String(value);
}

import { HELP } from "../lib/help";
import { HelpDot, Tooltip } from "./Tooltip";
/**
 * What one option in the solution picker reads.
 *
 * The run writes `images/gibbs.KLDvsClusters.tab`, which is GibbsCluster's
 * own ranking of the solutions it produced, and the picker used to list
 * them by group count alone -- so it opened on "1 cluster" because 1 sorts
 * first, with no sign anywhere on the page that the tool scored two
 * clusters higher. The list is still every solution in group order: this
 * labels them rather than choosing for the user.
 */
function solutionLabel(s: Solution) {
  const name = s.groups === null
    ? s.name
    : `${s.groups} cluster${s.groups === 1 ? "" : "s"}`;
  if (s.kld === null || s.kld === undefined) return name;
  const score = `KLD ${s.kld.toFixed(2)}`;
  return s.best ? `${name} — ${score}, the tool's best`
    : `${name} — ${score}`;
}

const PAGE = 200;

export function GibbsResults({ projectId, stepKey }: {
  projectId: string; stepKey: string;
}) {
  const [solutions, setSolutions] = useState<SolutionList | null>(null);
  const [chosen, setChosen] = useState<string>("");
  const [table, setTable] = useState<SolutionTable | null>(null);
  const [gallery, setGallery] = useState<LogoGallery | null>(null);
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const base = `/projects/${projectId}/steps/${stepKey}`;

  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const list = await api.get<SolutionList>(`${base}/solutions`);
        if (!live) return;
        setSolutions(list);
        // Open on the solution the tool itself preferred, not on
        // whichever came first in group order. GibbsCluster is run over a
        // range of group counts precisely so its KLD can pick between
        // them; opening on the 1-cluster solution when the tool scored
        // 2 clusters higher buried that answer one dropdown down.
        const best = list.solutions.find((s) => s.best);
        setChosen((c) => c || best?.name || list.solutions[0]?.name || "");
        setError(null);
      } catch (exc) {
        if (live) setError(exc instanceof ApiError ? exc.message : String(exc));
      }
    })();
    return () => { live = false; };
  }, [base]);

  // The logos belong to one solution, so they follow the chosen one.
  useEffect(() => {
    if (!chosen) return;
    let live = true;
    void (async () => {
      try {
        const g = await api.get<LogoGallery>(
          `${base}/logos?solution=${encodeURIComponent(chosen)}`);
        if (live) setGallery(g);
      } catch { /* the gallery is a bonus, not the page */ }
    })();
    return () => { live = false; };
  }, [base, chosen]);

  const load = useCallback(async () => {
    if (!chosen) return;
    try {
      setTable(await api.get<SolutionTable>(
        `${base}/solutions/${encodeURIComponent(chosen)}`
        + `?offset=${offset}&limit=${PAGE}`));
      setError(null);
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    }
  }, [base, chosen, offset]);

  // Fetching on mount is what an effect is for: the project folder is the
  // external system. The lint rule cannot see that the state updates all
  // happen after an await, so it is silenced here rather than worked around.
  // oxlint-disable-next-line react/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  if (!solutions || solutions.solutions.length === 0) {
    return (
      <p style={{ margin: 0, fontSize: "0.8rem",
                  color: "var(--veda-muted)" }}>
        {error ?? "No clustering solutions on disk yet."}
      </p>
    );
  }

  const clusterLogos = (gallery?.images ?? []);

  return (
    <div style={{ display: "grid", gap: "0.8rem" }}>
      {/* The hint sits outside the label: inside it, a screen reader reads
          the whole sentence as the control's name. */}
      <div style={{ display: "flex", alignItems: "center", gap: 8,
                    flexWrap: "wrap" }}>
        <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span style={{
            fontSize: "0.78rem", color: "var(--veda-muted)",
            display: "inline-flex", alignItems: "center", gap: 5,
          }}>
            Clustering solution
          </span>
          <Tooltip content={HELP.gibbs.solution}>
          <select
            value={chosen}
            onChange={(e) => { setChosen(e.target.value); setOffset(0); }}
            style={{
              font: "inherit", fontSize: "0.8rem", padding: "0.28rem 0.45rem",
              background: "var(--veda-surface)", color: "var(--veda-text)",
              border: "1px solid var(--veda-line)",
              borderRadius: "var(--veda-radius-row)",
            }}
          >
            {solutions.solutions.map((s) => (
              <option key={s.name} value={s.name}>
                {solutionLabel(s)}
              </option>
            ))}
          </select>
          </Tooltip>
        </label>
        <span style={{ fontSize: "0.72rem", color: "var(--veda-muted)" }}>
          every solution the run produced — comparing them is the point
          {solutions.solutions.some((s) => s.kld !== null) && (
            <>; KLD is the tool&rsquo;s own score, higher being a sharper
            motif</>
          )}
        </span>
      </div>

      {error && (
        <p role="alert" style={{
          margin: 0, fontSize: "0.78rem", color: "var(--veda-bad-fg)",
        }}>{error}</p>
      )}

      {/* --- the logos --- */}
      <div style={{ display: "grid", gap: 6 }}>
        <h3 className="veda-section-header" style={{
          margin: 0, display: "flex", alignItems: "center", gap: 6,
        }}>
          Sequence logos <HelpDot content={HELP.gibbs.logo} />
        </h3>
        {clusterLogos.length === 0 ? (
          <p style={{
            margin: 0, fontSize: "0.76rem", color: "var(--veda-muted)",
            maxWidth: "var(--veda-measure)",
          }}>
            This solution left no logos on disk. GibbsCluster writes them
            into its own <code className="veda-mono">logos/</code> folder
            when Seq2Logo is available; nothing here needs rerunning if they
            are missing, and they appear for every run that produced them.
          </p>
        ) : (
          <div style={{
            display: "grid", gap: "0.6rem",
            gridTemplateColumns: "repeat(auto-fill, minmax(190px, 1fr))",
          }}>
            {clusterLogos.map((image) => (
              <figure key={image.name} style={{
                margin: 0, display: "grid", gap: 4,
                border: "1px solid var(--veda-line)",
                borderRadius: "var(--veda-radius-tile)",
                padding: "0.4rem", background: "var(--veda-surface)",
              }}>
                <Tooltip content={HELP.gibbs.logo}>
                <img
                  src={image.url}
                  alt={image.cluster === null
                    ? `Sequence logo ${image.name}`
                    : `Sequence logo for cluster ${image.cluster}`
                      + (image.groups ? ` of ${image.groups}` : "")}
                  loading="lazy"
                  style={{ width: "100%", height: "auto", display: "block" }}
                />
                </Tooltip>
                <figcaption style={{
                  fontSize: "0.72rem", color: "var(--veda-muted)",
                }}>
                  {image.cluster === null
                    ? image.name
                    : `Cluster ${image.cluster}`
                      + (image.groups ? ` of ${image.groups}` : "")}
                </figcaption>
              </figure>
            ))}
          </div>
        )}
      </div>

      {/* --- the table --- */}
      {table && (
        <div style={{ display: "grid", gap: 6 }}>
          <div style={{
            display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap",
          }}>
            <h3 className="veda-section-header" style={{ margin: 0 }}>
              Peptide assignments
            </h3>
            <span style={{ fontSize: "0.74rem", color: "var(--veda-muted)" }}>
              {count((table.offset + 1))}–
              {count(Math.min(table.offset + table.limit, table.total))}
              {" of "}{count(table.total)}
            </span>
          </div>
          <div style={{
            overflowX: "auto", border: "1px solid var(--veda-line)",
            borderRadius: "var(--veda-radius-row)", maxHeight: 400,
          }}>
            <table style={{
              width: "100%", borderCollapse: "collapse", fontSize: "0.74rem",
            }}>
              <thead>
                <tr>
                  {table.columns.map((c) => (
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
                    {table.columns.map((c) => (
                      <td key={c} className="veda-mono" style={{
                        padding: "0.24rem 0.45rem",
                        borderBottom: "1px solid var(--veda-line)",
                        whiteSpace: "nowrap",
                      }}>
                        {cell(c, row[c])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {table.columns.some((c) => INDEL_COLUMNS.has(c)) && (
            <p style={{
              margin: 0, fontSize: "0.72rem", color: "var(--veda-muted)",
              maxWidth: "var(--veda-measure)",
            }}>
              IP, IL, DP and DL are an insertion's and a deletion's position
              and length. GibbsCluster writes <span className="veda-mono">
              −99</span> for all four when the alignment has neither, which
              is every row here: this run allowed no insertions or deletions.
            </p>
          )}
          {table.total > PAGE && (
            <Tooltip content={HELP.table.pager}>
            <div tabIndex={0} style={{
              display: "flex", gap: 8, cursor: "help",
            }}>
              <button
                type="button" className="veda-focus"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - PAGE))}
                style={{
                  font: "inherit", fontSize: "0.76rem",
                  padding: "0.25rem 0.6rem", background: "none",
                  border: "1px solid var(--veda-line)",
                  color: "var(--veda-muted)", cursor: "pointer",
                  borderRadius: "var(--veda-radius-button)",
                }}
              >Previous</button>
              <button
                type="button" className="veda-focus"
                disabled={offset + PAGE >= table.total}
                onClick={() => setOffset(offset + PAGE)}
                style={{
                  font: "inherit", fontSize: "0.76rem",
                  padding: "0.25rem 0.6rem", background: "none",
                  border: "1px solid var(--veda-line)",
                  color: "var(--veda-muted)", cursor: "pointer",
                  borderRadius: "var(--veda-radius-button)",
                }}
              >Next</button>
            </div>
            </Tooltip>
          )}
        </div>
      )}
    </div>
  );
}
