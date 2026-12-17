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
 * WHY THE SPECIES BOXES ARE NOT A CONVENIENCE
 * -------------------------------------------
 * The offered list is 3,586 long for class I and 2,915 of those are human.
 * Everything else -- 415 monkey, 105 chimpanzee, 86 bovine, 53 pig, 6
 * mouse, 3 dog, 2 horse, 1 gorilla -- sits past the point where any
 * sensible page size stops, so without a filter by species those 671
 * alleles cannot be reached at all. They could not be reached before this:
 * the picker asked for `/alleles/mhc1` with no limit, got the server's
 * default 500, and searched inside those 500 in the browser, so a search
 * for a mouse allele found nothing and said "No allele matches that".
 *
 * So the filtering happens on the server now, which is what `q`, `species`
 * and `limit` were always there for. The client sends what is ticked and
 * typed and renders the answer. It never decides which allele belongs to
 * which species -- that is `config.NETMHCPAN_SPECIES_ALLELES`, one
 * definition, because the whole run is decided by which alleles were
 * ticked.
 *
 * NO SPECIES, NO ALLELES
 * ----------------------
 * Nothing ticked offers nothing, rather than offering everything. That is
 * the Streamlit app's rule, kept deliberately: `available_alleles` started
 * empty there and only grew as species were ticked, so choosing an allele
 * meant choosing an animal first.
 *
 * It is the same rule as the input file in `StepRunner` -- nothing is
 * chosen until somebody chooses it -- and for the same reason. A list that
 * opens with all 3,586 is a list where `Patr-A0101` and `HLA-A01:01` sit a
 * few rows apart, and running a human study against a chimpanzee allele is
 * not visible in the output: it is a table of plausible numbers about the
 * wrong animal.
 *
 * The API does not enforce this and should not: `/alleles` with no species
 * means every species, which is what the offered/total counts are built
 * from. The rule is the picker's, and it lives here.
 *
 * SELECT ALL MEANS ALL
 * --------------------
 * Streamlit's button read "Select All Visible" and meant the whole
 * filtered list, because its dropdown held the whole filtered list. Here
 * the list is cut to `SHOWN`, so "all" has to go and fetch the rest:
 * ticking Human and pressing it is 2,915 alleles of which 300 are drawn,
 * and taking only the drawn 300 would be the same silent truncation the
 * species boxes exist to undo. The count is in the button's own label, so
 * the number arrives before the click rather than after it.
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

import { useCallback, useEffect, useMemo, useState } from "react";
import type { CSSProperties } from "react";

import { ApiError, api } from "../lib/api";
import { count } from "../lib/format";
import { HELP } from "../lib/help";
import { BulkActions } from "./BulkActions";
import { HelpDot, Tooltip } from "./Tooltip";
import type { AlleleCatalogue, AlleleSpecies } from "../lib/types";

/** Matches `mhc_runner.ALLELE_LIMIT`: a command-line length limit. */
export const CHUNK_SIZE = 20;

/** How many rows the list shows at once. The server is asked for exactly
 *  this many and reports how many matched, so the shortfall can be said
 *  out loud rather than looking like the end of the list. */
const SHOWN = 300;

/** Long enough that typing does not fire a request per keystroke, short
 *  enough that it still feels like the list is following along. */
const SETTLE_MS = 180;

/** The endpoint's own ceiling. Asked for only when "select all" needs the
 *  whole match instead of the page on screen. */
const EVERY = 20000;

/** The species row's two text links. */
const LINK: CSSProperties = {
  font: "inherit", fontSize: "0.72rem", cursor: "pointer",
  background: "none", border: "none", padding: 0,
  color: "var(--veda-muted)", textDecoration: "underline",
  textUnderlineOffset: 3,
};

/** How many chosen alleles are drawn as removable chips. "Select all" on
 *  human class I chooses 2,915 of them, and 2,915 chips is not a way to
 *  remove one -- it is a wall between the picker and the rest of the step.
 *  Past this the row says how many more there are; a particular allele is
 *  still taken out by searching for it and unticking it in the list.
 *
 *  A little over CHUNK_SIZE, so a selection somebody built by hand is
 *  still shown whole and only a bulk one gets cut. */
const CHIPS_SHOWN = 24;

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
  const [picked, setPicked] = useState<string[]>([]);
  // Held separately from `catalogue` so the tick boxes do not blink or
  // reorder while a filtered answer is in flight. The species and their
  // counts are a property of the build, not of the current filter.
  const [species, setSpecies] = useState<AlleleSpecies[]>([]);
  const [filling, setFilling] = useState(false);

  /** Nothing ticked yet, so nothing is on offer. See the module note. */
  const waiting = picked.length === 0;

  /** The only place the question is phrased. The list and "select all" ask
   *  it with different limits and nothing else differs, so a second copy
   *  would be a second chance for the two to disagree about which alleles
   *  "all" means. */
  const url = useCallback((limit: number) => {
    const params = new URLSearchParams();
    if (query.trim()) params.set("q", query.trim());
    // Repeated rather than comma-joined: a species name can contain a
    // comma one day, and "Equine (Horse)" already shows the names are
    // prose rather than codes.
    for (const name of picked) params.append("species", name);
    params.set("limit", String(limit));
    return `/alleles/${mhcClass}?${params.toString()}`;
  }, [mhcClass, query, picked]);

  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => {
      void (async () => {
        try {
          // With nothing ticked there are no alleles to draw, so ask for
          // the smallest list the endpoint will give. The request still has
          // to happen: the species and their counts, the offered/total line
          // and the class II gap note all come back in this same answer.
          const next = await api.get<AlleleCatalogue>(url(waiting ? 1 : SHOWN));
          if (!live) return;
          setCatalogue(next);
          if (next.species.length > 0) setSpecies(next.species);
          setError(null);
        } catch (exc) {
          if (live) setError(exc instanceof ApiError ? exc.message : String(exc));
        }
      })();
    }, SETTLE_MS);
    return () => { live = false; clearTimeout(timer); };
  }, [url, waiting]);

  // The server has already filtered, deduplicated and cut the list to
  // SHOWN. The Set is belt and braces: two identical rows collide on their
  // React key, so a duplicate that ever does come back should draw once
  // rather than break the list.
  const matches = useMemo(
    () => waiting ? [] : Array.from(new Set(catalogue?.alleles ?? [])),
    [catalogue, waiting]);

  const togglePicked = (name: string) => {
    setPicked((prev) => prev.includes(name)
      ? prev.filter((s) => s !== name)
      : [...prev, name]);
  };

  const chosen = new Set(value);
  const toggle = (allele: string) => {
    onChange(chosen.has(allele)
      ? value.filter((a) => a !== allele)
      : [...value, allele]);
  };

  /** Adds to the selection, keeping what is already there in its order.
   *  The Set is for the same reason as the one above: the same allele twice
   *  is a second pass of the tool for an identical answer. */
  const add = (incoming: string[]) =>
    onChange(Array.from(new Set([...value, ...incoming])));

  /** Everything the species boxes and the search match -- see the module
   *  note on what "all" has to mean here.
   *
   *  It adds rather than replaces. Narrowing the search, taking all of
   *  those, narrowing it differently and taking all of those is how a set
   *  gets built out of two allele families, and a replace would throw the
   *  first half away without saying so. Clear selection is the undo.
   *
   *  Always a fresh request, even when the list on screen is already the
   *  whole match: the list runs up to SETTLE_MS behind what is typed, and
   *  "all" has to mean the filter as it stands, not as it stood a moment
   *  ago. */
  const selectAll = async () => {
    setFilling(true);
    try {
      const full = await api.get<AlleleCatalogue>(url(EVERY));
      add(full.alleles);
      setError(null);
    } catch (exc) {
      setError(exc instanceof ApiError ? exc.message : String(exc));
    } finally {
      setFilling(false);
    }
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
            {count(value.length)} chosen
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

      {/* --- which species, above the search box ---
          Nothing ticked means every species, not none: an empty picker on
          arrival reads as a broken page. The counts are in the labels
          because they are what makes the list navigable -- "Gorilla (1)"
          tells somebody what they are about to be shown. */}
      {species.length > 0 && (
        <fieldset
          disabled={disabled}
          style={{
            margin: 0, padding: "0.4rem 0.55rem 0.5rem",
            border: "1px solid var(--veda-line)",
            borderRadius: "var(--veda-radius-row)",
          }}
        >
          <legend style={{
            padding: "0 4px", fontSize: "0.74rem",
            color: "var(--veda-muted)",
            display: "inline-flex", alignItems: "center", gap: 5,
          }}>
            1. Species <HelpDot content={HELP.alleles.species} />
          </legend>
          <div style={{
            display: "flex", flexWrap: "wrap", columnGap: 14, rowGap: 3,
          }}>
            {species.map((s) => (
              <label
                key={s.name}
                style={{
                  display: "inline-flex", alignItems: "center", gap: 5,
                  fontSize: "0.76rem",
                  cursor: disabled ? "default" : "pointer",
                }}
              >
                <input
                  type="checkbox"
                  checked={picked.includes(s.name)}
                  onChange={() => togglePicked(s.name)}
                />
                {s.name}{" "}
                <span style={{ color: "var(--veda-muted)" }}>
                  ({count(s.count)})
                </span>
              </label>
            ))}
            {/* Text links rather than the buttons under the allele list:
                nine tick boxes is a row somebody reads across, and two
                more buttons in it would compete with the boxes. */}
            {picked.length < species.length && (
              <button
                type="button" className="veda-focus" style={LINK}
                onClick={() => setPicked(species.map((s) => s.name))}
              >
                tick all
              </button>
            )}
            {picked.length > 0 && (
              <button
                type="button" className="veda-focus" style={LINK}
                onClick={() => setPicked([])}
              >
                untick all
              </button>
            )}
          </div>
        </fieldset>
      )}

      <Tooltip content={HELP.alleles.search}>
      <input
        type="search"
        value={query}
        // Nothing to search until a species is ticked. Left enabled it
        // would take what somebody typed and answer with the same empty
        // list, which reads as the search being broken rather than as the
        // species boxes being the step before it.
        disabled={disabled || waiting}
        placeholder={waiting
          ? "Tick a species first" : "Search alleles…"}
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
        <div style={{
          display: "flex", flexWrap: "wrap", gap: 4, alignItems: "center",
        }}>
          {value.slice(0, CHIPS_SHOWN).map((allele) => (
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
                // The "ok" triple, as on the protective-antigen chips and
                // the length badge's range chip. These were amber, and
                // twenty-six amber pills across three lines read as
                // twenty-six warnings about a selection that is simply
                // what the user asked for -- the same shape of chip, in
                // the same app, saying two different things.
                background: "var(--veda-ok-bg)",
                border: "1px solid var(--veda-ok-line)",
                color: "var(--veda-ok-fg)",
                borderRadius: "999px",
              }}
            >
              {allele} ×
            </button>
            </Tooltip>
          ))}
          {value.length > CHIPS_SHOWN && (
            <span style={{
              fontSize: "0.72rem", color: "var(--veda-muted)",
            }}>
              and {count(value.length - CHIPS_SHOWN)} more
            </span>
          )}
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
            {/* A finished step opens with the alleles it ran on already
                chosen, drawn as chips just above this box -- and the box
                itself used to say only "Tick a species above to choose
                its alleles", under six chips, as though nothing were
                chosen. Ticking a species fetches that species' whole
                list, so the alleles are not loaded to show them here;
                the chips are where they are shown. */}
            {waiting
              ? (value.length > 0
                  ? `The ${count(value.length)} above are chosen. Tick a `
                    + "species to add more."
                  : "Tick a species above to choose its alleles.")
              : catalogue ? "No allele matches that." : "Loading alleles…"}
          </p>
        )}
        {!waiting && catalogue?.truncated && (
          <p style={{
            margin: 0, padding: "0.4rem 0.5rem", fontSize: "0.72rem",
            color: "var(--veda-attn-fg)",
            borderBottom: "1px solid var(--veda-line)",
            position: "sticky", top: 0, background: "var(--veda-attn-bg)",
          }}>
            The first {count(matches.length)} of {count(catalogue.matched)}.
            Narrow it with the species boxes or the search.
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

      {/* --- the two bulk actions, below the list ---
          Below rather than above because they act on the selection the
          list shows, and the list is what the eye goes to first. No
          species ticked means no total, so only Clear survives -- and only
          if something was chosen before the species were unticked. */}
      <BulkActions
        total={waiting ? 0 : catalogue?.matched ?? 0}
        // Only when the list on screen *is* the whole match can this be
        // known: a truncated list says nothing about the rows past it, and
        // the selection may hold alleles from species no longer ticked, so
        // comparing counts would be wrong in both directions.
        complete={!waiting && !catalogue?.truncated && matches.length > 0
                  && matches.every((allele) => chosen.has(allele))}
        onAll={() => { void selectAll(); }}
        onClear={() => onChange([])}
        clearable={value.length > 0}
        disabled={disabled}
        busy={filling}
        allHelp={HELP.alleles.selectAll}
        clearHelp={HELP.alleles.clearAll}
      />
    </div>
  );
}
