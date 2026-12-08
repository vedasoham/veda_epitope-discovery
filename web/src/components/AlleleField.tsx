/**
 * Choosing alleles, and being honest about which ones exist.
 *
 * THE GAP IS THE POINT
 * --------------------
 * The installed NetMHCIIpan knows 11,069 alleles. This build offers 1,280 of
 * them, and every one is a DR: there are 5,910 DQ alleles and 2,069 DP
 * alleles in the tool's own table and not one is on offer. That is not a
 * detail to tuck away -- somebody designing a vaccine for a DQ-restricted
 * response will otherwise conclude the tool cannot do it.
 *
 * So the count and the gap note come from the server and are shown next to
 * the search box, not in a help bubble. Part II section 24.2.
 *
 * WHY THERE IS A LIMIT
 * --------------------
 * Twenty per run, and that is `ALLELE_LIMIT` in `mhc_runner`, not a
 * preference. The tool is invoked with its alleles on the command line, and
 * past that the line exceeds what the OS will accept -- so a longer
 * selection is split into chunks and run repeatedly, which the batch
 * progress already reports. The cap shown here is the chunk size, and
 * exceeding it costs time rather than correctness.
 */

import { useEffect, useMemo, useState } from "react";

import { ApiError, api } from "../lib/api";
import { count } from "../lib/format";
import { HELP } from "../lib/help";
import { HelpDot, Tooltip } from "./Tooltip";
import type { AlleleCatalogue } from "../lib/types";

/** Matches `mhc_runner.ALLELE_LIMIT`: a command-line length limit. */
export const CHUNK_SIZE = 20;

export function AlleleField({
  mhcClass, value, onChange, disabled, label,
}: {
  mhcClass: "mhc1" | "mhc2";
  value: string[];
  onChange: (next: string[]) => void;
  disabled?: boolean;
  label: string;
}) {
  const [catalogue, setCatalogue] = useState<AlleleCatalogue | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");

  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const next = await api.get<AlleleCatalogue>(`/alleles/${mhcClass}`);
        if (live) { setCatalogue(next); setError(null); }
      } catch (exc) {
        if (live) setError(exc instanceof ApiError ? exc.message : String(exc));
      }
    })();
    return () => { live = false; };
  }, [mhcClass]);

  const matches = useMemo(() => {
    const all = catalogue?.alleles ?? [];
    const needle = query.trim().toUpperCase();
    const hits = needle
      ? all.filter((a) => a.toUpperCase().includes(needle))
      : all;
    // Capped because the class I list is 3,586 long and a select element
    // with that many options is slower to scroll than to search.
    return hits.slice(0, 300);
  }, [catalogue, query]);

  const chosen = new Set(value);
  const toggle = (allele: string) => {
    onChange(chosen.has(allele)
      ? value.filter((a) => a !== allele)
      : [...value, allele]);
  };

  return (
    <div style={{ display: "grid", gap: 6 }}>
      <div style={{
        display: "flex", alignItems: "baseline", gap: 8, flexWrap: "wrap",
      }}>
        <span style={{
          fontSize: "0.78rem", color: "var(--veda-muted)",
          display: "inline-flex", alignItems: "center", gap: 5,
        }}>
          {label} <HelpDot content={HELP.alleles.field} />
        </span>
        <Tooltip content={HELP.alleles.chosen}>
          <strong className="veda-mono" tabIndex={0}
                  style={{ fontSize: "0.8rem", cursor: "help" }}>
            {value.length} chosen
          </strong>
        </Tooltip>
        {value.length > CHUNK_SIZE && (
          <Tooltip content={HELP.alleles.chunking}>
            <span tabIndex={0} style={{
              fontSize: "0.72rem", color: "var(--veda-attn-fg)",
              cursor: "help",
            }}>
              run in {Math.ceil(value.length / CHUNK_SIZE)} passes of{" "}
              {CHUNK_SIZE} — slower, not less accurate
            </span>
          </Tooltip>
        )}
      </div>

      {error && (
        <p role="alert" style={{
          margin: 0, fontSize: "0.76rem", color: "var(--veda-bad-fg)",
        }}>{error}</p>
      )}

      {catalogue && (
        <Tooltip content={HELP.alleles.catalogue}>
        <p tabIndex={0} style={{
          margin: 0, fontSize: "0.72rem", color: "var(--veda-muted)",
          maxWidth: "var(--veda-measure)", cursor: "help",
        }}>
          {count(catalogue.offered)} offered of{" "}
          {count(catalogue.total)} the installed tool knows.
          {catalogue.gap_note && (
            <span style={{ display: "block", marginTop: 2 }}>
              {catalogue.gap_note}
            </span>
          )}
        </p>
        </Tooltip>
      )}

      <Tooltip content={HELP.alleles.search}>
      <input
        type="search"
        value={query}
        disabled={disabled}
        placeholder="Search alleles…"
        onChange={(e) => setQuery(e.target.value)}
        aria-label="Search alleles"
        style={{
          font: "inherit", fontSize: "0.82rem", padding: "0.34rem 0.5rem",
          background: "var(--veda-surface)", color: "var(--veda-text)",
          border: "1px solid var(--veda-line)",
          borderRadius: "var(--veda-radius-row)",
        }}
      />
      </Tooltip>

      {value.length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
          {value.map((allele) => (
            <Tooltip key={allele} content={HELP.alleles.remove}>
            <button
              type="button"
              className="veda-focus veda-mono"
              disabled={disabled}
              onClick={() => toggle(allele)}
              aria-label={`Remove ${allele}`}
              style={{
                font: "inherit", fontSize: "0.72rem", cursor: "pointer",
                padding: "0.1rem 0.4rem", display: "inline-flex", gap: 4,
                background: "var(--veda-busy-bg)",
                border: "1px solid var(--veda-busy-line)",
                color: "var(--veda-busy-fg)",
                borderRadius: "999px",
              }}
            >
              {allele} ×
            </button>
            </Tooltip>
          ))}
        </div>
      )}

      <div style={{
        maxHeight: 180, overflowY: "auto",
        border: "1px solid var(--veda-line)",
        borderRadius: "var(--veda-radius-row)",
      }}>
        {matches.length === 0 && (
          <p style={{
            margin: 0, padding: "0.5rem", fontSize: "0.76rem",
            color: "var(--veda-muted)",
          }}>
            {catalogue ? "No allele matches that." : "Loading alleles…"}
          </p>
        )}
        {matches.map((allele) => (
          <label
            key={allele}
            style={{
              display: "flex", alignItems: "center", gap: 6,
              padding: "0.18rem 0.5rem", fontSize: "0.78rem",
              cursor: disabled ? "default" : "pointer",
            }}
          >
            <input
              type="checkbox"
              checked={chosen.has(allele)}
              disabled={disabled}
              onChange={() => toggle(allele)}
            />
            <span className="veda-mono">{allele}</span>
          </label>
        ))}
      </div>
    </div>
  );
}
