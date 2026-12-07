import * as RadixTooltip from "@radix-ui/react-tooltip";
import type { ReactNode } from "react";
import { lookup } from "../lib/glossary";

/**
 * Hover documentation.
 *
 * Radix rather than a title attribute, for two reasons that are both about
 * people rather than looks: a title shows up after a browser-decided delay
 * with no keyboard route to it at all, and it cannot hold the second
 * sentence. Most of these terms need the second sentence — the first says
 * what it is, the second says why the number is not what you expected.
 */

export function TooltipProvider({ children }: { children: ReactNode }) {
  return (
    <RadixTooltip.Provider delayDuration={250} skipDelayDuration={400}>
      {children}
    </RadixTooltip.Provider>
  );
}

interface Props {
  children: ReactNode;
  content?: ReactNode;
  /** A key into the glossary, instead of passing content. */
  term?: string;
  side?: "top" | "right" | "bottom" | "left";
}

export function Tooltip({ children, content, term, side = "top" }: Props) {
  const entry = term ? lookup(term) : undefined;
  const body = content ?? (entry && (
    <>
      <div style={{ fontWeight: 700, marginBottom: entry.long ? 4 : 0 }}>
        {entry.term}
      </div>
      <div>{entry.short}</div>
      {entry.long && (
        <div style={{ marginTop: 6, opacity: 0.85 }}>{entry.long}</div>
      )}
    </>
  ));

  if (!body) return <>{children}</>;

  return (
    <RadixTooltip.Root>
      <RadixTooltip.Trigger asChild>{children}</RadixTooltip.Trigger>
      <RadixTooltip.Portal>
        <RadixTooltip.Content
          side={side}
          sideOffset={6}
          style={{
            maxWidth: "22rem",
            background: "var(--veda-ink)",
            color: "#f2fbfa",
            padding: "0.5rem 0.65rem",
            borderRadius: "var(--veda-radius-row)",
            fontSize: "0.74rem",
            lineHeight: 1.45,
            boxShadow: "var(--veda-shadow-lift)",
            zIndex: 60,
          }}
        >
          {body}
          <RadixTooltip.Arrow style={{ fill: "var(--veda-ink)" }} />
        </RadixTooltip.Content>
      </RadixTooltip.Portal>
    </RadixTooltip.Root>
  );
}

/** A term with a dotted underline, saying "there is more here". */
export function BioTerm({ term, children }: { term: string; children?: ReactNode }) {
  const entry = lookup(term);
  return (
    <Tooltip term={term}>
      <span
        tabIndex={0}
        className="veda-focus"
        style={{
          borderBottom: "1px dotted var(--veda-muted)",
          cursor: "help",
          borderRadius: 2,
        }}
      >
        {children ?? entry?.term ?? term}
      </span>
    </Tooltip>
  );
}
