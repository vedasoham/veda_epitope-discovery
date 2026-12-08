import { describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { routes } from "./setup";
import { project } from "./fixtures";
import App from "../src/App";
import { Banner } from "../src/components/Banner";
import { TooltipProvider } from "../src/components/Tooltip";

/**
 * The banner, and the marks on it.
 *
 * This is a regression test before it is anything else. The component took
 * the institute crest and the lab badges as optional props, both call sites
 * passed neither, and so the app shipped a banner with no logos on it at
 * all -- while every test passed, because nothing rendered the banner. The
 * component now owns its own marks; these pin that down, and pin down that
 * the banner is on the project pages too, which it also was not.
 *
 * Asserted through `alt` text rather than by `src`, because that is the
 * thing a screen reader reaches and the thing that breaks if a file is
 * renamed out from under the component.
 */

const base = {
  "GET /api/projects": () => [project()],
  "POST /api/projects/p1/touch": () => ({}),
  "POST /api/projects/p1/lock": () => ({}),
  "DELETE /api/projects/p1/lock": () => ({}),
  "GET /api/steps": () => [],
  "GET /api/projects/p1/steps": () => [],
  "GET /api/fs/quick-locations": () => [],
  "GET /api/fs/browse": () => ({ path: "/data", parent: null, entries: [] }),
};

function marks() {
  return screen.getAllByRole("img").map((img) => img.getAttribute("alt"));
}

describe("the banner", () => {
  it("carries the institute crest and both lab badges by default", () => {
    render(<Banner />);
    expect(marks()).toEqual(expect.arrayContaining([
      "Gujarat Biotechnology University",
      "Immuno Engineering Lab",
      "CxBL",
    ]));
  });

  it("names the product without being told to", () => {
    render(<Banner />);
    expect(screen.getByRole("heading", { name: "VEDA" })).toBeTruthy();
    expect(screen.getByText(/Vaccine Epitope Discovery & Analysis/)).toBeTruthy();
  });

  it("points the badges at files that are actually shipped", () => {
    // web/public is copied verbatim into web/dist, which is tracked. A typo
    // here is a broken image in the banner and nothing in any log.
    render(<Banner />);
    const src = screen.getAllByRole("img")
      .map((img) => img.getAttribute("src"));
    expect(src).toEqual(expect.arrayContaining(
      ["/logo.png", "/iel.png", "/cxbl.png"]));
  });

  it("is on the home page", async () => {
    routes(base);
    render(<TooltipProvider><App /></TooltipProvider>);
    await screen.findByRole("button", { name: "Open" });
    expect(marks()).toEqual(expect.arrayContaining(["CxBL"]));
  });

  it("is still there after a project is opened", async () => {
    // The one that was missing. Each page used to render its own banner, so
    // the project pages simply did not have one -- which is why it lives in
    // the shell now and not in pages/Home.tsx.
    routes(base);
    render(<TooltipProvider><App /></TooltipProvider>);
    await userEvent.click(await screen.findByRole("button", { name: "Open" }));
    await waitFor(() => {
      expect(screen.getByText(project().directory)).toBeTruthy();
    });
    expect(marks()).toEqual(expect.arrayContaining([
      "Gujarat Biotechnology University",
      "Immuno Engineering Lab",
      "CxBL",
    ]));
  });
});
