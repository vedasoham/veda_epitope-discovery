import * as RadixTooltip from "@radix-ui/react-tooltip";
import { createContext, useContext, type ReactNode } from "react";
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

/**
 * Whether an app-level provider is above us.
 *
 * Radix throws if a tooltip is rendered without its provider, which makes
 * hover documentation able to take a page down -- and did: adding a
 * tooltip to the banner broke six tests that render the banner on its own,
 * and the same thing would happen to any component rendered outside the
 * shell. Help text must never be the reason a render fails. When no
 * provider is found, each tooltip brings its own.
 *
 * The app-level one is still worth having, and is still what App renders:
 * `skipDelayDuration` is what lets a row of tiles open instantly once the
 * first has opened, and that only works when they share a provider.
 */
const HasProvider = createContext(false);

export function TooltipProvider({ children }: { children: ReactNode }) {
  return (
    <HasProvider value={true}>
      <RadixTooltip.Provider delayDuration={250} skipDelayDuration={400}>
        {children}
      </RadixTooltip.Provider>
    </HasProvider>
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

  const root = (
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

  return <Standalone>{root}</Standalone>;
}

/** The provider of last resort. See HasProvider. */
function Standalone({ children }: { children: ReactNode }) {
  if (useContext(HasProvider)) return <>{children}</>;
  return (
    <RadixTooltip.Provider delayDuration={250}>
      {children}
    </RadixTooltip.Provider>
  );
}

/**
 * The `?` affordance: a small circle that says "there is an explanation
 * here, hover or focus me".
 *
 * It is a span and not a button on purpose. Most of these sit inside a
 * <label>, and a button there forwards its click to the label's control --
 * which on a checkbox means reading the help toggles the setting. A span
 * with tabIndex and role="button" is reachable from the keyboard, which is
 * the part that matters, and preventDefault stops the label forwarding.
 *
 * The explanation is also the accessible name, so a screen reader gets the
 * text rather than the word "question mark".
 */
export function HelpDot({
  content, term, side = "top", size = 14,
}: {
  content?: ReactNode;
  term?: string;
  side?: "top" | "right" | "bottom" | "left";
  size?: number;
}) {
  const entry = term ? lookup(term) : undefined;
  if (!content && !entry) return null;
  const spoken = typeof content === "string"
    ? content
    : entry ? `${entry.term}. ${entry.short}` : "Help";

  return (
    <Tooltip content={content} term={term} side={side}>
      <span
        role="button"
        tabIndex={0}
        aria-label={spoken}
        className="veda-focus"
        onClick={(e) => e.preventDefault()}
        style={{
          cursor: "help",
          color: "var(--veda-muted)",
          fontSize: Math.round(size * 0.72),
          lineHeight: 1,
          border: "1px solid var(--veda-line)",
          borderRadius: "999px",
          width: size,
          height: size,
          minWidth: size,
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          userSelect: "none",
          verticalAlign: "middle",
        }}
      >?</span>
    </Tooltip>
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
