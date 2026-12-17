import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HELP } from "../src/lib/help";
import { HelpDot, Tooltip, TooltipProvider } from "../src/components/Tooltip";
import { ParamField } from "../src/components/ParamField";
import { ResourceMonitor } from "../src/components/ResourceMonitor";
import { THRESHOLDS } from "../src/lib/thresholds";
import { FakeSocket } from "./setup";
import { sample } from "./fixtures";

/**
 * The hover documentation itself.
 *
 * Three different things are being pinned down here and they fail for
 * different reasons, so they are separate tests:
 *
 *   * the mechanism -- that hovering actually opens something, and that a
 *     keyboard reaches it. Help nobody can get to is not help;
 *   * the standalone case -- that a tooltip renders without the app-level
 *     provider. Radix throws when its provider is missing, which made
 *     adding a tooltip to the banner break six unrelated tests. Hover text
 *     must never be the reason a render fails;
 *   * the coverage -- that lib/help.ts and the components have not drifted
 *     apart in either direction.
 */

const SRC = path.join(
  path.dirname(fileURLToPath(import.meta.url)), "..", "src");

function sources(): string {
  const out: string[] = [];
  const walk = (dir: string) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (/\.tsx?$/.test(entry.name) && entry.name !== "help.ts") {
        out.push(fs.readFileSync(full, "utf8"));
      }
    }
  };
  walk(SRC);
  return out.join("\n");
}

/** Every leaf of HELP, as the dotted path a component would write. */
function leaves(node: unknown, prefix = "HELP"): string[] {
  if (typeof node === "string") return [prefix];
  return Object.entries(node as Record<string, unknown>)
    .flatMap(([key, value]) => leaves(value, `${prefix}.${key}`));
}

describe("hover help", () => {
  it("opens on hover", async () => {
    render(
      <TooltipProvider>
        <Tooltip content="Only accepts 10 to 20 amino acids.">
          <button type="button">Threshold</button>
        </Tooltip>
      </TooltipProvider>,
    );
    await userEvent.hover(screen.getByRole("button", { name: "Threshold" }));
    expect(await screen.findAllByText("Only accepts 10 to 20 amino acids."))
      .not.toHaveLength(0);
  });

  it("opens on keyboard focus, not only on a pointer", async () => {
    // The reason this is not a title attribute. A title is unreachable
    // without a mouse, and the rules in these strings are exactly what
    // somebody filling the form in from the keyboard needs.
    render(
      <TooltipProvider>
        <HelpDot content="Peptides shorter than the window cannot be scored." />
      </TooltipProvider>,
    );
    await userEvent.tab();
    expect(await screen.findAllByText(
      "Peptides shorter than the window cannot be scored.")).not.toHaveLength(0);
  });

  it("carries the explanation as the dot's accessible name", () => {
    render(<HelpDot content="Higher is more specific." />);
    expect(screen.getByRole("button", { name: "Higher is more specific." }))
      .toBeTruthy();
  });

  it("renders without the app-level provider", () => {
    // Radix throws without its provider. Every component here is rendered
    // on its own by some test, and a page is rendered on its own by
    // nothing at all -- but the failure mode is a blank screen, so this is
    // cheap insurance for an expensive bug.
    expect(() => render(
      <Tooltip content="x"><button type="button">y</button></Tooltip>,
    )).not.toThrow();
  });

  it("gives every machine tile its own line and its own thresholds", async () => {
    render(<TooltipProvider><ResourceMonitor /></TooltipProvider>);
    await act(async () => {});
    await act(async () => { FakeSocket.last.deliver(sample()); });

    // The disk tile. Its headline is the only one with a caption naming
    // two numbers, so it is the one most in need of a sentence.
    await userEvent.hover(screen.getByText("60%"));
    expect(await screen.findAllByText(HELP.resources.disk)).not.toHaveLength(0);
    expect(screen.getAllByText(
      `Amber from ${THRESHOLDS.disk.warn}%, red from ${THRESHOLDS.disk.hot}%.`,
    )).not.toHaveLength(0);
  });

  it("uses a real tooltip rather than a native title", () => {
    // A title attribute waits for a browser-decided delay, cannot be
    // reached from the keyboard at all, and holds one line. Everything
    // here is a rule somebody needs while filling a form in, so none of it
    // may live in a title.
    //
    // Two exceptions, both the same: a disabled button receives no pointer
    // events in some browsers, so its tooltip may never open -- and on a
    // disabled button the title IS the refusal, which is the single most
    // important thing on the panel. They keep both.
    const allowed = new Set(["StepRunner.tsx", "SafetyCard.tsx"]);
    const offenders: string[] = [];
    const walk = (dir: string) => {
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) { walk(full); continue; }
        if (!entry.name.endsWith(".tsx")) continue;
        if (allowed.has(entry.name)) continue;
        const text = fs.readFileSync(full, "utf8");
        for (const hit of text.matchAll(/\btitle=/g)) {
          // Which element does this belong to? Walk back to the nearest
          // opening tag. A capitalised one is a component of ours taking a
          // `title` prop -- Card, Group and Notice all draw it as a visible
          // heading, which is a title in the ordinary sense. A lowercase
          // one is an HTML element, and there `title` is the browser
          // tooltip this whole file exists to replace.
          const before = text.slice(0, hit.index);
          const tag = /<([A-Za-z][\w.]*)[^<]*$/.exec(before)?.[1];
          if (tag && /^[a-z]/.test(tag)) {
            const line = text.slice(0, hit.index).split("\n").length;
            offenders.push(`${entry.name}:${line} <${tag} title=`);
          }
        }
      }
    };
    walk(SRC);
    expect(offenders).toEqual([]);
  });

  it("keeps the help out of every control's accessible name", async () => {
    // The dot carries its sentence as an aria-label, so a dot inside a
    // <label> makes the control's name be the label plus the paragraph.
    // That happened, and seven tests looking fields up by their label
    // stopped finding them -- which is exactly what a screen reader would
    // have stopped finding.
    render(
      <TooltipProvider>
        <ParamField
          spec={{
            name: "threshold", kind: "slider", label: "Threshold",
            default: 0.5, minimum: 0, maximum: 1, step: 0.05, options: [],
            help: "Higher is more specific.", secret: false,
            shown_when: null, required_reason: null,
          }}
          value={0.5}
          onChange={() => {}}
        />
      </TooltipProvider>,
    );
    expect(screen.getByLabelText("Threshold")).toBeTruthy();
  });

  it("says what a parameter accepts, from the server's own numbers", () => {
    // Not a sentence typed beside the control: the range is already data,
    // and Param.coerce is what enforces it.
    render(
      <TooltipProvider>
        <ParamField
          spec={{
            name: "threshold", kind: "slider", label: "Threshold",
            default: 0.5, minimum: 0, maximum: 1, step: 0.05, options: [],
            help: "Higher is more specific.", secret: false,
            shown_when: null, required_reason: null,
          }}
          value={0.5}
          onChange={() => {}}
        />
      </TooltipProvider>,
    );
    const dot = screen.getByRole("button");
    expect(dot.getAttribute("aria-label")).toContain("Higher is more specific.");
    expect(dot.getAttribute("aria-label")).toContain("Accepts 0 to 1");
    expect(dot.getAttribute("aria-label")).toContain("in steps of 0.05");
    // Clamped, not refused -- the two halves of coerce behave differently
    // and the difference is the useful part.
    expect(dot.getAttribute("aria-label")).toContain("nearest end");
  });

  it("says a select refuses anything off its list", () => {
    render(
      <TooltipProvider>
        <ParamField
          spec={{
            name: "host", kind: "select", label: "Host", default: 1,
            minimum: null, maximum: null, step: null,
            options: [{ value: 1, label: "Human" }, { value: 2, label: "Mouse" }],
            help: "", secret: false, shown_when: null,
            required_reason: null,
          }}
          value={1}
          onChange={() => {}}
        />
      </TooltipProvider>,
    );
    const dot = screen.getByRole("button");
    expect(dot.getAttribute("aria-label"))
      .toContain("One of: Human, Mouse. Anything else is refused");
  });

  it("keeps every entry short enough to read on a hover", () => {
    // A tooltip is a reference, not a paragraph. 107 of the 130 entries
    // were over twelve words -- several over fifty -- and a tooltip that
    // long covers the controls it is explaining and is gone before it can
    // be read. Anything that needs more words needs a place on the page.
    const LIMIT = 12;
    const tooLong = leaves(HELP)
      .map((dotted) => {
        // leaves() prefixes every path with "HELP", which is not a key.
        const text = dotted.split(".").slice(1).reduce<unknown>(
          (node, key) => (node as Record<string, unknown>)[key], HELP);
        return [dotted, String(text).trim().split(/\s+/).length] as const;
      })
      .filter(([, words]) => words > LIMIT);
    expect(tooLong).toEqual([]);
  });

  it("has no entry that nothing uses", () => {
    const src = sources();
    const unused = leaves(HELP).filter((dotted) => {
      if (src.includes(dotted)) return false;
      // ResourceMonitor indexes its section by MetricKey rather than
      // naming each tile, which is the point of keying it that way.
      const section = dotted.split(".").slice(0, 2).join(".");
      return !src.includes(`${section}[`);
    });
    expect(unused).toEqual([]);
  });
});
