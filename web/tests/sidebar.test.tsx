/**
 * The step list.
 *
 * Its five states have to be told apart without colour: a tick for
 * finished, a pulsing ring for running, a solid dot for next to run,
 * nothing for not started. The word is also carried in visually hidden
 * text, which is what these tests read -- a test that asserted on the
 * colour would pass against a sidebar nobody could use in greyscale.
 */

import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { Sidebar } from "../src/components/Sidebar";
import { TooltipProvider } from "../src/components/Tooltip";
import type { StepState } from "../src/lib/types";

function show(steps: StepState[]) {
  return render(
    <TooltipProvider><Sidebar steps={steps} /></TooltipProvider>);
}

describe("the step list", () => {
  it("says a running step is running, not next to run", () => {
    // A DeepTMHMM run holds the machine for the better part of an hour
    // while leaving the folder looking like a step nobody has started.
    show([
      { label: "5. DeepLoc2", status: "done" },
      { label: "6. DeepTMHMM", status: "running" },
      { label: "7. Vaxign-ML", status: "pending" },
    ]);
    expect(screen.getByText("running now")).toBeTruthy();
    expect(screen.queryByText("next to run")).toBeNull();
  });

  it("gives running its own marker, not the dot of next to run", () => {
    const { container } = show([
      { label: "6. DeepTMHMM", status: "running" },
    ]);
    expect(container.querySelector(".veda-running-dot")).toBeTruthy();
  });

  it("still names the other four states", () => {
    show([
      { label: "1. Upload & Filter", status: "done" },
      { label: "2. NetMHCpan", status: "active" },
      { label: "3. NetMHCIIpan", status: "pending" },
      { label: "13. Results", status: "view" },
    ]);
    for (const word of ["finished", "next to run", "not started",
                        "a view of results, not a step that runs"]) {
      expect(screen.getByText(word)).toBeTruthy();
    }
  });
});
