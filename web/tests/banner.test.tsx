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

  it("shows the whole crest instead of cropping it to a circle", () => {
    // It was object-fit: cover inside a 50% radius, which filled the disc
    // by cutting the ring of university text off the crest. Everything
    // here is a visual failure that no test could see, so the style is
    // what gets asserted -- these are inline styles precisely so they can
    // be read back.
    render(<Banner />);
    const crest = screen.getByAltText("Gujarat Biotechnology University");
    expect(crest.style.objectFit).toBe("contain");
    // and a white disc behind it: the crest is drawn with no background of
    // its own, so straight onto teal it was a smudge.
    expect(crest.style.background).toContain("rgb(255, 255, 255)");
    expect(crest.style.borderRadius).toBe("50%");
  });

  it("rules the name off from the subtitle", () => {
    const { container } = render(<Banner />);
    const subtitle = screen.getByText(/Vaccine Epitope Discovery & Analysis/);
    const rule = subtitle.previousElementSibling;
    expect(rule?.getAttribute("aria-hidden")).toBe("true");
    // Decorative, so it must not reach the accessibility tree as content.
    expect(container.textContent).toBe("VEDAVaccine Epitope Discovery & Analysis");
  });

  it("centres the wordmark rather than hanging it off the crest", () => {
    render(<Banner />);
    const heading = screen.getByRole("heading", { name: "VEDA" });
    expect((heading.parentElement as HTMLElement).style.textAlign).toBe("center");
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
