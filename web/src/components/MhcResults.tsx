/**
 * The binding table, paged out of SQLite, and the counts above it.
 *
 * WHY IT PAGES
 * ------------
 * `netmhc_results.json` is one flat list of every peptide-allele pair. On the
 * real dataset this was developed against that is 143,782 records in 26 MB,
 * for one of the two MHC steps on a small project. The Streamlit page read
 * the whole file into a DataFrame on every rerun, so it got slower the more
 * useful the run was. Here the server indexes it once and this asks for a
 * hundred rows at a time; a page is a few milliseconds whatever the size.
 *
 * `indexing: true` is the server saying the index is still being built. The
 * right response is to ask again, not to show an empty table -- an empty
 * table and a building index look identical and mean opposite things.
 *
 * WHY THE SOURCE IS ON SCREEN
 * ---------------------------
 * A run that scored every peptide as a non-binder and a run whose results
 * cannot be read both produce four zeros. `source` tells them apart, so it
 * is shown rather than hidden: "read from 1,815 peptides" and "nothing could
 * be read" are different sentences and the user needs the right one.
 */

import { useCallback, useEffect, useState } from "react";

import { ApiError, api } from "../lib/api";
import { count } from "../lib/format";
import { HELP } from "../lib/help";
import type {
  BindingLevel, MhcSummary, ResultFacets, ResultPage,
} from "../lib/types";
import { Tooltip } from "./Tooltip";

const PAGE = 100;
const LEVELS: BindingLevel[] = ["SB", "WB", "NB"];

const LEVEL_WORDS: Record<BindingLevel, string> = {
  SB: "Strong", WB: "Weak", NB: "Non-binder",
};

function Tile({ label, value, note }: {
  label: string; value: string; note?: string;
}) {
  return (
    // See `.veda-stat` in theme.css: the same box as the resource gauges
    // and the Results KPIs, which these used to be three slightly
    // different versions of.
    <div className="veda-stat">
      <span className="veda-eyebrow">{label}</span>
      <strong className="veda-nums veda-stat-value">
        {value}
      </strong>
      {note && (
        <span style={{ fontSize: "0.72rem", color: "var(--veda-muted)" }}>
          {note}
        </span>
      )}
    </div>
  );
}

export function MhcResults({ projectId, stepKey }: {
  projectId: string; stepKey: string;
}) {
  const [summary, setSummary] = useState<MhcSummary | null>(null);
  const [facets, setFacets] = useState<ResultFacets | null>(null);
  const [page, setPage] = useState<ResultPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const [level, setLevel] = useState<BindingLevel | "">("");
  const [allele, setAllele] = useState("");
  const [peptide, setPeptide] = useState("");
  const [sort, setSort] = useState("rank");
  const [descending, setDescending] = useState(false);

  const base = `/projects/${projectId}/steps/${stepKey}/results`;

  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const next = await api.get<MhcSummary>(`${base}/summary`);
        if (live) setSummary(next);
      } catch { /* the table's own error is enough */ }
    })();
    return () => { live = false; };
  }, [base]);

  const load = useCallback(async () => {
    const query = new URLSearchParams({
      offset: String(offset), limit: String(PAGE), sort,
      descending: String(descending),
    });
    if (level) query.set("level", level);
    if (allele) query.set("allele", allele);
    if (peptide.trim()) query.set("peptide", peptide.trim());
    try {
      const next = await api.get<ResultPage>(`${base}?${query}`);
      setPage(next);
      setError(null);
      return next;
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
      return null;
    }
  }, [base, offset, sort, descending, level, allele, peptide]);

  // While the index builds, ask again. 400 ms is slower than the build on
  // anything ordinary and keeps the poll from being the expensive part.
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      const next = await load();
      if (!live) return;
      if (next?.indexing) timer = setTimeout(() => void tick(), 400);
      else if (next && !facets) {
        try { setFacets(await api.get<ResultFacets>(`${base}/facets`)); }
        catch { /* filters just stay unpopulated */ }
      }
    };
    void tick();
    return () => { live = false; if (timer) clearTimeout(timer); };
    // `facets` is deliberately not a dependency: it is fetched once, and
    // listing it here would refetch the page every time it arrives.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [load, base]);

  const select: React.CSSProperties = {
    font: "inherit", fontSize: "0.76rem", padding: "0.25rem 0.4rem",
    background: "var(--veda-surface)", color: "var(--veda-text)",
    border: "1px solid var(--veda-line)",
    borderRadius: "var(--veda-radius-row)",
  };

  const sortBy = (column: string) => {
    if (sort === column) setDescending((d) => !d);
    else { setSort(column); setDescending(false); }
    setOffset(0);
  };

  return (
    <div style={{ display: "grid", gap: "0.7rem" }}>
      {summary && (
        <>
          <div style={{
            display: "grid", gap: "0.5rem",
            gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))",
          }}>
            <Tile label="Peptides" value={count(summary.n_peptides)}
                  note={`${summary.n_alleles} alleles`} />
            <Tile label="Strong binders"
                  value={count(summary.n_sb)}
                  note={`${summary.pct_sb.toFixed(1)}%${
                    summary.n_sb_events === null ? ""
                      : ` · ${count(summary.n_sb_events)} events`}`} />
            <Tile label="Weak binders" value={count(summary.n_wb)}
                  note={`${summary.pct_wb.toFixed(1)}%${
                    summary.n_wb_events === null ? ""
                      : ` · ${count(summary.n_wb_events)} events`}`} />
            <Tile label="Non-binders" value={count(summary.n_nb)}
                  note={`${summary.pct_nb.toFixed(1)}%`} />
          </div>
          <p style={{
            margin: 0, fontSize: "0.72rem", color: "var(--veda-muted)",
            maxWidth: "var(--veda-measure)",
          }}>
            {summary.source === "none"
              ? "No results could be read, so these zeros mean “nothing here”, not “nothing bound”."
              : <>
                  Strong binder is %rank ≤ {summary.cutoffs.strong}, weak ≤{" "}
                  {summary.cutoffs.weak}. A peptide counts once, at its
                  strongest level across every allele; an <em>event</em> is one
                  peptide-allele pair.
                  {summary.n_batches !== null &&
                    ` ${summary.n_batches} batches`}
                  {summary.n_parts !== null && summary.n_parts > 1 &&
                    ` × ${summary.n_parts} allele passes`}
                  {summary.source === "scan" &&
                    " · counted from the result file"}
                </>}
          </p>
        </>
      )}

      {/* --- filters --- */}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap",
                    alignItems: "center" }}>
        <Tooltip content={HELP.table.level}>
        <select
          value={level}
          onChange={(e) => {
            setLevel(e.target.value as BindingLevel | "");
            setOffset(0);
          }}
          aria-label="Binding level"
          style={select}
        >
          <option value="">Every level</option>
          {LEVELS.map((l) => {
            const n = facets?.levels.find((f) => f.name === l)?.count;
            return (
              <option key={l} value={l}>
                {LEVEL_WORDS[l]}{n === undefined ? "" : ` (${count(n)})`}
              </option>
            );
          })}
        </select>
        </Tooltip>

        <Tooltip content={HELP.table.allele}>
        <select
          value={allele}
          onChange={(e) => { setAllele(e.target.value); setOffset(0); }}
          aria-label="Allele"
          style={select}
        >
          <option value="">Every allele</option>
          {(facets?.alleles ?? []).map((a) => (
            <option key={a.name} value={a.name}>
              {a.name} ({count(a.count)})
            </option>
          ))}
        </select>
        </Tooltip>

        <Tooltip content={HELP.table.peptide}>
        <input
          type="search"
          value={peptide}
          placeholder="Peptide contains…"
          aria-label="Peptide contains"
          onChange={(e) => { setPeptide(e.target.value); setOffset(0); }}
          style={{ ...select, minWidth: 160 }}
        />
        </Tooltip>

        {page && !page.indexing && (
          <span style={{
            marginLeft: "auto", fontSize: "0.74rem",
            color: "var(--veda-muted)",
          }}>
            {page.matched === 0 ? "nothing matches" : <>
              {count((page.offset + 1))}–
              {count(Math.min(page.offset + page.limit, page.matched))}
              {" of "}{count(page.matched)}
              {page.matched !== page.total &&
                ` matched, ${count(page.total)} in all`}
            </>}
          </span>
        )}
      </div>

      {error && (
        <p role="alert" style={{
          margin: 0, fontSize: "0.78rem", color: "var(--veda-bad-fg)",
        }}>{error}</p>
      )}

      {page?.indexing && (
        <Tooltip content={HELP.table.indexing}>
        <p role="status" tabIndex={0} style={{
          margin: 0, fontSize: "0.78rem", color: "var(--veda-muted)",
          cursor: "help",
        }}>
          Indexing the results so they can be paged. This happens once per
          run and takes about a second.
        </p>
        </Tooltip>
      )}

      {page && !page.indexing && page.rows.length > 0 && (
        // Capped and scrolled, like the GibbsCluster and filter-preview
        // tables. A hundred rows at full height made the NetMHCpan page
        // four and a half thousand pixels tall: the column headings were
        // three screens above the row being read, and the pager under the
        // table could only be reached by scrolling past all of it. The
        // headings stick, so sorting stays one click away wherever you are
        // in the page.
        <div style={{
          overflowX: "auto", overflowY: "auto", maxHeight: "28rem",
          border: "1px solid var(--veda-line)",
          borderRadius: "var(--veda-radius-row)",
        }}>
          <table style={{
            width: "100%", borderCollapse: "collapse", fontSize: "0.76rem",
          }}>
            <thead>
              <tr>
                {page.columns.map((column) => (
                  <th key={column} style={{
                    textAlign: "left", padding: "0.35rem 0.5rem",
                    borderBottom: "1px solid var(--veda-line)",
                    color: "var(--veda-muted)", fontWeight: 600,
                    whiteSpace: "nowrap",
                    position: "sticky", top: 0, zIndex: 1,
                    background: "var(--veda-surface)",
                  }}>
                    <Tooltip content={`${HELP.table.sort}`}>
                    <button
                      type="button"
                      className="veda-focus"
                      onClick={() => sortBy(column)}
                      style={{
                        font: "inherit", background: "none", border: "none",
                        padding: 0, cursor: "pointer", color: "inherit",
                      }}
                    >
                      {column}
                      {sort === column && (descending ? " ↓" : " ↑")}
                    </button>
                    </Tooltip>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {page.rows.map((row, i) => (
                <tr key={`${row.peptide}-${row.allele}-${i}`}>
                  {page.columns.map((column) => {
                    const cell = (row as unknown as Record<string, unknown>)[column];
                    return (
                      <td key={column} className="veda-mono" style={{
                        padding: "0.28rem 0.5rem",
                        borderBottom: "1px solid var(--veda-line)",
                        whiteSpace: "nowrap",
                        color: column === "level" && cell === "SB"
                          ? "var(--veda-ok-fg)" : undefined,
                      }}>
                        {cell === null || cell === "" ? "—" : String(cell)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {page && !page.indexing && page.rows.length === 0 && !error && (
        <p style={{ margin: 0, fontSize: "0.78rem",
                    color: "var(--veda-muted)" }}>
          {page.total === 0
            ? "This run produced no predictions."
            : "Nothing matches those filters."}
        </p>
      )}

      {page && !page.indexing && page.matched > PAGE && (
        <Tooltip content={HELP.table.pager}>
        <div tabIndex={0} style={{ display: "flex", gap: 8, cursor: "help" }}>
          <button
            type="button" className="veda-focus"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - PAGE))}
            style={{
              font: "inherit", fontSize: "0.76rem", padding: "0.25rem 0.6rem",
              background: "none", border: "1px solid var(--veda-line)",
              color: "var(--veda-muted)", cursor: "pointer",
              borderRadius: "var(--veda-radius-button)",
            }}
          >Previous</button>
          <button
            type="button" className="veda-focus"
            disabled={offset + PAGE >= page.matched}
            onClick={() => setOffset(offset + PAGE)}
            style={{
              font: "inherit", fontSize: "0.76rem", padding: "0.25rem 0.6rem",
              background: "none", border: "1px solid var(--veda-line)",
              color: "var(--veda-muted)", cursor: "pointer",
              borderRadius: "var(--veda-radius-button)",
            }}
          >Next</button>
        </div>
        </Tooltip>
      )}
    </div>
  );
}
