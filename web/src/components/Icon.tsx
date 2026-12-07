/**
 * The icon set, as React components.
 *
 * The Streamlit version could not do this. `st.radio` option labels are
 * plain text, so icons had to be injected by regenerating
 * `:nth-child(i)::before` rules with percent-encoded SVG data URIs, and the
 * labels had to be Markdown-escaped because "1. " is an ordered-list marker.
 * That whole mechanism disappears here: a list item can simply contain an
 * svg.
 *
 * The drawings are kept exactly. Same 24-box, same 1.7 stroke, same round
 * caps and joins — so the two products look like the same product while
 * both exist.
 */

import type { SVGProps } from "react";

const COMMON = {
  viewBox: "0 0 24 24",
  fill: "none",
  strokeWidth: 1.7,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
};

type Props = SVGProps<SVGSVGElement> & { size?: number };

function make(path: React.ReactNode) {
  return function Icon({ size = 18, ...rest }: Props) {
    return (
      <svg
        {...COMMON}
        width={size}
        height={size}
        stroke="currentColor"
        aria-hidden
        {...rest}
      >
        {path}
      </svg>
    );
  };
}

export const Icons = {
  upload: make(<><path d="M12 16V4" /><path d="m7 9 5-5 5 5" /><path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3" /></>),
  fetch: make(<><circle cx="12" cy="12" r="9" /><path d="M3 12h18" /><path d="M12 3a15 15 0 0 1 0 18 15 15 0 0 1 0-18Z" /></>),
  mhc1: make(<><path d="M4 7h16" /><path d="M4 12h16" /><path d="M4 17h10" /></>),
  mhc2: make(<><rect x="3" y="4" width="18" height="6" rx="2" /><rect x="3" y="14" width="18" height="6" rx="2" /></>),
  cluster: make(<><circle cx="7" cy="7" r="2.5" /><circle cx="17" cy="7" r="2.5" /><circle cx="12" cy="17" r="2.5" /><path d="M8.6 8.8 11 14.5M15.4 8.8 13 14.5M9.5 7h5" /></>),
  localize: make(<><path d="M12 21s7-5.4 7-11a7 7 0 1 0-14 0c0 5.6 7 11 7 11Z" /><circle cx="12" cy="10" r="2.5" /></>),
  membrane: make(<><path d="M3 9h18M3 15h18" /><path d="M7 9v6M12 9v6M17 9v6" /></>),
  antigen: make(<><path d="M12 3 4 7v5c0 4.4 3.3 8.3 8 9 4.7-.7 8-4.6 8-9V7Z" /><path d="m9 12 2 2 4-4" /></>),
  allergen: make(<><circle cx="12" cy="12" r="3" /><path d="M12 2v4M12 18v4M2 12h4M18 12h4M5 5l2.8 2.8M16.2 16.2 19 19M19 5l-2.8 2.8M7.8 16.2 5 19" /></>),
  toxin: make(<><circle cx="12" cy="12" r="9" /><path d="M9 9h.01M15 9h.01" /><path d="M9 16c1.2-1.2 4.8-1.2 6 0" /></>),
  cytokine: make(<><path d="M4 12h3l2-5 3 10 2-5h6" /></>),
  interferon: make(<><path d="M12 3v18" /><path d="M5 8c3 1.5 11 1.5 14 0M5 16c3-1.5 11-1.5 14 0" /></>),
  results: make(<><path d="M5 20V10M12 20V4M19 20v-7" /></>),
  figures: make(<><rect x="3" y="4" width="18" height="16" rx="2" /><path d="m7 15 3.5-4 2.5 3 3-5" /></>),
  folder: make(<><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z" /></>),
  home: make(<><path d="m3 11 9-8 9 8" /><path d="M6 10v10h12V10" /></>),
  run: make(<><path d="m7 4 13 8-13 8Z" /></>),
  stop: make(<><rect x="6" y="6" width="12" height="12" rx="2" /></>),
  check: make(<><path d="m5 13 4 4 10-11" /></>),
  warn: make(<><path d="M12 4 2.5 20h19Z" /><path d="M12 10v4M12 17h.01" /></>),
  error: make(<><circle cx="12" cy="12" r="9" /><path d="m9 9 6 6M15 9l-6 6" /></>),
  info: make(<><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" /></>),
  clock: make(<><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>),
  lock: make(<><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></>),
  search: make(<><circle cx="11" cy="11" r="6" /><path d="m16 16 4 4" /></>),
  disk: make(<><ellipse cx="12" cy="6" rx="8" ry="3" /><path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6" /></>),
  chevron: make(<><path d="m9 6 6 6-6 6" /></>),
  plus: make(<><path d="M12 5v14M5 12h14" /></>),
  download: make(<><path d="M12 4v12" /><path d="m7 11 5 5 5-5" /><path d="M4 20h16" /></>),
  palette: make(<><circle cx="12" cy="12" r="9" /><circle cx="9" cy="9.5" r="1.2" /><circle cx="15" cy="9.5" r="1.2" /><circle cx="9.5" cy="15" r="1.2" /></>),
  columns: make(<><rect x="3" y="4" width="7" height="16" rx="1.5" /><rect x="14" y="4" width="7" height="16" rx="1.5" /></>),
  single: make(<><rect x="4" y="4" width="16" height="16" rx="1.5" /></>),
  close: make(<><path d="m6 6 12 12M18 6 6 18" /></>),
  save: make(<><path d="M5 5h11l3 3v11H5Z" /><path d="M9 5v5h6V5" /><rect x="8" y="13" width="8" height="6" /></>),
} as const;

export type IconName = keyof typeof Icons;

/** Which drawing belongs to which pipeline step, by label prefix. */
export const STEP_ICONS: Record<string, IconName> = {
  "1.": "upload", "2.": "mhc1", "3.": "mhc2", "4.": "cluster",
  "5.": "localize", "6.": "membrane", "7.": "antigen", "8.": "allergen",
  "9.": "toxin", "10.": "cytokine", "11.": "cytokine", "12.": "interferon",
  "13.": "results", "14.": "figures",
};

export function iconForStep(label: string): IconName {
  const key = Object.keys(STEP_ICONS).find((k) => label.startsWith(k));
  return key ? STEP_ICONS[key] : "info";
}
