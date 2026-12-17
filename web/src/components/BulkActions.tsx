/**
 * "Select all" and "Clear selection", the pair that sits under a list.
 *
 * WHY THIS IS ONE COMPONENT AND NOT THREE COPIES
 * ----------------------------------------------
 * Three lists in the app are chosen from rather than read: the alleles, the
 * prediction sources and the binding levels. All three decide what a run
 * is *about* -- the wrong alleles mean a table of plausible numbers for the
 * wrong animal, and the wrong sources mean nine later steps reading files
 * built from predictions nobody meant to include. A control that empties or
 * fills one of those in a single click should behave identically on all
 * three, including which half of it is even offered.
 *
 * So the rules live here rather than in each panel:
 *
 *   - "Select all" names its count. The number is the cost -- 2,915 alleles
 *     is 146 passes of the tool -- and finding that out after the click is
 *     finding it out too late.
 *   - It is disabled when everything is already chosen, where the caller
 *     can know that. The allele list cannot: its total is a server-side
 *     match count and the selection may hold alleles from species that are
 *     no longer ticked, so it passes no `complete` and the button stays
 *     live.
 *   - "Clear selection" appears only when there is a selection to clear.
 *     A button that does nothing is worse than no button, because it
 *     invites the click that teaches you so.
 *
 * Streamlit had this pair under both allele pickers ("Select All Visible"
 * and "Clear Selection") and nowhere else. The naming here says "all"
 * rather than "all visible" because this one really does take the whole
 * match -- see `AlleleField`, where the list on screen is a page of it.
 */

import { count } from "../lib/format";
import { Tooltip } from "./Tooltip";

export function BulkActions({
  total, onAll, onClear, clearable, complete = false, disabled = false,
  busy = false, allHelp, clearHelp,
}: {
  /** How many "select all" would choose. Drawn in the label. */
  total: number;
  onAll: () => void;
  onClear: () => void;
  /** Whether anything is selected, and so whether Clear is offered. */
  clearable: boolean;
  /** Everything is already chosen, where the caller can know it. */
  complete?: boolean;
  disabled?: boolean;
  /** A request is in flight. Only the allele list has one. */
  busy?: boolean;
  allHelp: string;
  clearHelp: string;
}) {
  // Nothing to take all of and nothing to clear: no row at all. "Select
  // all 0" is a button whose only job is to refuse the click it invites.
  if (!clearable && total === 0) return null;
  return (
    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
      {total > 0 && (
        <Tooltip content={allHelp}>
        <button
          type="button" className="veda-focus veda-bulk"
          disabled={disabled || busy || complete}
          onClick={onAll}
        >
          {busy ? "Selecting…" : `Select all ${count(total)}`}
        </button>
        </Tooltip>
      )}
      {clearable && (
        <Tooltip content={clearHelp}>
        <button
          type="button" className="veda-focus veda-bulk"
          disabled={disabled}
          onClick={onClear}
        >Clear selection</button>
        </Tooltip>
      )}
    </div>
  );
}
