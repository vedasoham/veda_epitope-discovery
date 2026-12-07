/**
 * Formatting the server deliberately does not do.
 *
 * Byte counts arrive as integers because the server has no business
 * deciding whether 290300000000 reads better as "290.3 GB" or "270.4 GiB".
 * One place must agree with the server exactly -- the low-space warning --
 * and that arrives as an already-formatted sentence rather than numbers to
 * re-render.
 */

const UNITS = ["B", "KB", "MB", "GB", "TB", "PB"];

export function bytes(n: number | null | undefined, digits = 1): string {
  if (n == null || !Number.isFinite(n)) return "—";
  if (n < 1000) return `${n} B`;
  let value = n;
  let unit = 0;
  while (value >= 1000 && unit < UNITS.length - 1) {
    value /= 1000;
    unit += 1;
  }
  return `${value.toFixed(digits)} ${UNITS[unit]}`;
}

/**
 * A count, grouped the way the reader's own system groups numbers.
 *
 * `toLocaleString()` and not a hand-rolled comma every three digits, which
 * was the first thing written here and was wrong: on this project's own
 * machines 143782 reads as "1,43,782", because Indian grouping is lakhs and
 * crores. Forcing en-US thousands onto that would be the app telling the
 * people using it that their number format is incorrect.
 *
 * The practical consequence is that a test must not assert a particular
 * grouping. `tests/` matches digits-with-separators rather than a literal.
 */
export function count(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "—";
  return n.toLocaleString();
}

export function percent(n: number | null | undefined, digits = 0): string {
  if (n == null || !Number.isFinite(n)) return "—";
  return `${n.toFixed(digits)}%`;
}

export function celsius(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "—";
  return `${Math.round(n)} °C`;
}

/** "3 minutes ago". Absolute dates below the fold; relative is what scans. */
export function ago(iso: string | null | undefined): string {
  if (!iso) return "never";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "never";
  const seconds = Math.max(0, (Date.now() - then) / 1000);
  if (seconds < 60) return "just now";
  const steps: [number, string][] = [
    [60, "minute"], [60, "hour"], [24, "day"], [7, "week"],
    [4.35, "month"], [12, "year"],
  ];
  let value = seconds;
  let label = "second";
  for (const [size, name] of steps) {
    if (value < size) break;
    value /= size;
    label = name;
  }
  const whole = Math.floor(value);
  return `${whole} ${label}${whole === 1 ? "" : "s"} ago`;
}

/** The last two segments of a path, for a chip that must not wrap. */
export function shortPath(path: string, keep = 2): string {
  const parts = path.split("/").filter(Boolean);
  if (parts.length <= keep) return path;
  return `…/${parts.slice(-keep).join("/")}`;
}
