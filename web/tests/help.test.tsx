import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HELP } from "../src/lib/help";
import { HelpDot, Tooltip, TooltipProvider } from "../src/components/Tooltip";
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
