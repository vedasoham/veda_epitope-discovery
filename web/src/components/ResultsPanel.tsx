/**
 * Step 13: every tool's main result, found, counted, collected.
 *
 * WHAT THIS PAGE IS FOR
 * ---------------------
 * No two tools agree on where a result file goes or what it is called, and
 * the differences are not cosmetic: DeepTMHMM writes JSON, Vaxign-ML writes
 * a TSV named after its input, the five Raghava tools nest one directory
 * deeper than their own name, GibbsCluster writes one `.ds.out` per group
 * count. `veda/results.py` resolves all of it. This page is the view of
 * that, plus one button that writes a tidy copy.
 *
 * THREE THINGS MOVED FROM THE STREAMLIT PAGE
 * ------------------------------------------
 * 1. The paragraph explaining the naming mess is now a tooltip. It is worth
 *    reading once and then never again, and as a permanent paragraph it
 *    pushed the table below the fold.
 *
 * 2. What has been collected is read off the disk, not kept in session
 *    state. A refresh used to lose the download buttons for files sitting
 *    right there in `results/`, and a project collected last month opened
 *    with nothing offered.
 *
 * 3. The downloads are anchors, not `download_button`. Streamlit read each
 *    file into the server's memory and pushed it over the websocket on
 *    *every* rerun -- for a workbook holding both NetMHC result sets that
 *    is hundreds of megabytes per page view. An anchor against a
 *    FileResponse streams from disk and costs nothing until it is clicked.
 */

import { useCallback, useEffect, useState } from "react";

import { ApiError, api, fileUrl } from "../lib/api";
import { count } from "../lib/format";
import type { CollectResult, ResultsSummary, ToolResultRow }
  from "../lib/types";
import { Icons } from "./Icon";
import { Tooltip } from "./Tooltip";

import { HELP } from "../lib/help";
// Every tool names its output differently -- results.csv, result.json,
// <input>.result.tsv, one .ds.out per group count. Collecting renames
// them consistently into results/. The detail belongs in the docs, not
// in a tooltip somebody is holding a pointer still to read.
const WHY = "Tool outputs are renamed consistently into results/. "
  + "Copies, not moves.";

function Kpi({ label, value, unit }: {
  label: string; value: string; unit?: string;
}) {
  return (
    // See `.veda-stat` in theme.css. This was a full `.veda-card` -- the
    // 14px radius and the drop shadow of a page-level panel, on a tile
    // 70px tall -- with a number half again as big as the identical tiles
    // on the binding pages.
    <div className="veda-stat">
      <span className="veda-eyebrow">{label}</span>
      <span className="veda-nums veda-stat-value">
        {value}
        {unit && (
          <span style={{
            fontSize: "0.78rem", fontWeight: 400, marginLeft: 4,
            color: "var(--veda-muted)",
          }}>{unit}</span>
        )}
      </span>
    </div>
  );
}

const cell: React.CSSProperties = {
  padding: "0.3rem 0.5rem", textAlign: "left", verticalAlign: "top",
  borderBottom: "1px solid var(--veda-line)",
};

function Row({ row, base }: { row: ToolResultRow; base: string }) {
  return (
    <Tooltip content={row.found
      ? `${row.tool} — result is on disk.`
      : `${row.tool} — nothing produced yet.`}>
    <tr tabIndex={0} style={{
      opacity: row.found ? 1 : 0.55, cursor: "help",
    }}>
      <td style={{ ...cell, width: "2.2rem" }} className="veda-nums">
        {row.step}
      </td>
      <td style={cell}>
        <div style={{ color: "var(--veda-text)" }}>{row.tool}</div>
        {row.source && (
          <code className="veda-mono" style={{
            fontSize: "0.72rem", color: "var(--veda-muted)",
          }}>{row.source}</code>
        )}
        {/* An unreadable file is not a missing one, and the difference is
            the whole reason this column exists. */}
        {row.error && (
          <div style={{ fontSize: "0.7rem", color: "var(--veda-bad-fg)" }}>
            {row.error}
          </div>
        )}
        {!row.error && row.note && (
          <div style={{ fontSize: "0.7rem", color: "var(--veda-muted)" }}>
            {row.note}
          </div>
        )}
      </td>
      <td style={{ ...cell, textAlign: "right" }} className="veda-nums">
        {row.rows === null ? "—" : count(row.rows)}
      </td>
      <td style={{ ...cell, textAlign: "right" }} className="veda-nums">
        {row.size_kb === null ? "—" : `${row.size_kb.toFixed(1)} kB`}
      </td>
      <td style={{ ...cell, textAlign: "right", whiteSpace: "nowrap" }}>
        {row.collected ? (
          <a
            className="veda-focus"
            href={fileUrl(`${base}/files/${encodeURIComponent(row.canonical)}`)}
            download={row.canonical}
            style={{
              fontSize: "0.74rem", color: "var(--veda-teal)",
              textDecoration: "none", display: "inline-flex",
              alignItems: "center", gap: 4,
            }}
          >
            <Icons.download size={13} /> CSV
          </a>
        ) : (
          <span style={{ fontSize: "0.72rem",
                         color: "var(--veda-status-pending)" }}>
            {row.found ? "collect first" : ""}
          </span>
        )}
      </td>
    </tr>
    </Tooltip>
  );
}

function DownloadLink({ href, name, children }: {
  href: string; name: string; children: React.ReactNode;
}) {
  return (
    <a
      className="veda-focus" href={href} download={name}
      style={{
        fontSize: "0.8rem", color: "var(--veda-ink)",
        textDecoration: "none", display: "inline-flex", alignItems: "center",
        gap: 6, padding: "0.35rem 0.8rem",
        background: "var(--veda-surface)",
        border: "1px solid var(--veda-line)",
        borderRadius: "var(--veda-radius-button)",
      }}
    >
      <Icons.download size={14} /> {children}
    </a>
  );
}

export function ResultsPanel({ projectId }: { projectId: string }) {
  const [summary, setSummary] = useState<ResultsSummary | null>(null);
  const [written, setWritten] = useState<CollectResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const base = `/projects/${projectId}/results`;

  const load = useCallback(async () => {
    try {
      setSummary(await api.get<ResultsSummary>(base));
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    }
  }, [base]);

  // oxlint-disable-next-line react/set-state-in-effect
  useEffect(() => { void load(); }, [load]);

  const collect = async () => {
    setBusy(true); setError(null);
    try {
      setWritten(await api.post<CollectResult>(`${base}/collect`, {}));
      await load();
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    } finally { setBusy(false); }
  };

  if (!summary) {
    return error ? (
      <p role="alert" style={{ margin: 0, fontSize: "0.78rem",
                               color: "var(--veda-bad-fg)" }}>{error}</p>
    ) : (
      <p style={{ margin: 0, fontSize: "0.82rem",
                  color: "var(--veda-muted)" }}>Looking for results…</p>
    );
  }

  const disk = summary.on_disk;

  return (
    <div style={{ display: "grid", gap: "0.9rem" }}>
      <div style={{
        display: "grid", gap: "0.6rem",
        gridTemplateColumns: "repeat(auto-fit, minmax(10rem, 1fr))",
      }}>
        <Kpi label="Tools with results"
             value={`${summary.n_found} / ${summary.n_tools}`} />
        <Kpi label="Total rows" value={count(summary.total_rows)} />
        <Kpi label="On disk"
             value={(summary.total_kb / 1024).toFixed(1)} unit="MB" />
      </div>

      {summary.n_found === 0 ? (
        <p style={{ margin: 0, fontSize: "0.82rem",
                    color: "var(--veda-muted)" }}>
          No tool results in this project yet. Run some steps first.
        </p>
      ) : (
        <>
          <div style={{ overflowX: "auto" }}>
            <table style={{
              width: "100%", borderCollapse: "collapse",
              fontSize: "0.78rem",
            }}>
              <thead>
                <tr style={{
                  fontSize: "0.7rem", textTransform: "uppercase",
                  letterSpacing: "0.04em", color: "var(--veda-muted)",
                }}>
                  <th style={cell}>#</th>
                  <th style={cell}>Tool</th>
                  <th style={{ ...cell, textAlign: "right" }}>Rows</th>
                  <th style={{ ...cell, textAlign: "right" }}>Size</th>
                  {/* Named, because the cell under it reads "collect
                      first" on every tool that has run and nothing has
                      been collected yet. Unheaded and in the pending
                      colour, nine of those down the edge of the table
                      look like nine warnings; under "Download" it reads
                      as what it is -- the state of the download. */}
                  <th style={{ ...cell, textAlign: "right" }}>Download</th>
                </tr>
              </thead>
              <tbody>
                {summary.rows.map((row) => (
                  <Row key={row.key} row={row} base={base} />
                ))}
              </tbody>
            </table>
          </div>

          <div style={{ display: "flex", gap: 10, alignItems: "center",
                        flexWrap: "wrap" }}>
            <Tooltip content={HELP.collect.collect}>
            <button
              type="button" className="veda-focus"
              onClick={() => void collect()}
              disabled={busy}
              style={{
                font: "inherit", fontSize: "0.82rem", cursor: "pointer",
                // White, as on every other button that carries the teal
                // gradient (Open, New project, Create here). The ink it
                // used to be is #0f3d3a on a fill that darkens to #00796b
                // -- 2.2:1, so the label on the page's main action was the
                // least readable text on the page.
                padding: "0.4rem 0.9rem", color: "#fff",
                background: "var(--veda-grad-primary)", border: "none",
                boxShadow: "var(--veda-shadow-primary)",
                borderRadius: "var(--veda-radius-button)",
                display: "inline-flex", alignItems: "center", gap: 6,
              }}
            >
              <Icons.save size={14} />
              {busy ? "Collecting…" : "Collect results"}
            </button>
            </Tooltip>

            <Tooltip content={WHY} side="right">
              <span
                aria-label={WHY}
                style={{
                  cursor: "help", display: "inline-flex",
                  color: "var(--veda-muted)",
                }}
              >
                <Icons.info size={15} />
              </span>
            </Tooltip>

            {disk?.workbook && (
              <Tooltip content={`${disk.workbook} — ${HELP.collect.workbook}`}>
                <DownloadLink
                  href={fileUrl(`${base}/files/${disk.workbook}`)}
                  name={disk.workbook}
                >
                  Workbook — one sheet per tool
                </DownloadLink>
              </Tooltip>
            )}
            {disk?.archive && (
              <Tooltip content={`${disk.archive} — ${HELP.collect.archive}`}>
                <DownloadLink
                  href={fileUrl(`${base}/files/${disk.archive}`)}
                  name={disk.archive}
                >
                  Zip of CSVs
                </DownloadLink>
              </Tooltip>
            )}
          </div>

          {disk && (
            <p style={{ margin: 0, fontSize: "0.74rem",
                        color: "var(--veda-muted)" }}>
              {count(disk.n_files)} collected CSVs in{" "}
              <code className="veda-mono" style={{ fontSize: "0.7rem" }}>
                results/
              </code>
              . Collecting again overwrites them.
            </p>
          )}
        </>
      )}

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

      {written && (
        <div role="status" style={{
          fontSize: "0.78rem", display: "grid", gap: 3,
          background: "var(--veda-ok-bg)",
          border: "1px solid var(--veda-ok-line)",
          color: "var(--veda-ok-fg)",
          borderRadius: "var(--veda-radius-row)",
          padding: "0.45rem 0.6rem",
        }}>
          <span>
            Wrote {count(written.files.length)} result files and a{" "}
            {count(written.sheets.length)}-sheet workbook.
          </span>
          {/* A truncated sheet is a silent data loss in a file somebody will
              cite. Excel stops at 1,048,576 rows; the CSV beside it is
              whole. */}
          {written.sheets.filter((s) => s.truncated).map((s) => (
            <span key={s.name} style={{ color: "var(--veda-attn-fg)" }}>
              Sheet “{s.name}” was cut to {count(s.rows)} rows by Excel's
              limit — the CSV has all of them.
            </span>
          ))}
          {written.skipped.map((s) => (
            <span key={s.tool} style={{ color: "var(--veda-attn-fg)" }}>
              skipped {s.tool}: {s.reason}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
