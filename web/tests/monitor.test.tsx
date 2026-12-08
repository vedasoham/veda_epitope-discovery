import { act } from "react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { FakeSocket } from "./setup";
import { sample } from "./fixtures";
import { ResourceMonitor } from "../src/components/ResourceMonitor";
import { TooltipProvider } from "../src/components/Tooltip";
import { fillFor, levelFor } from "../src/lib/thresholds";

async function show(path?: string) {
  const view = render(
    <TooltipProvider><ResourceMonitor path={path} /></TooltipProvider>,
  );
  // The socket reports open in a microtask, and that sets state. Flushing it
  // here keeps every test asserting on a mounted, connected component.
  await act(async () => {});
  return view;
}

async function deliver(reading: ReturnType<typeof sample>) {
  await act(async () => { FakeSocket.last.deliver(reading); });
}

describe("the resource monitor", () => {
  it("asks for a reading every 2 seconds", async () => {
    await show();
    const url = new URL(FakeSocket.last.url);
    expect(url.pathname).toBe("/api/ws/resources");
    expect(url.searchParams.get("interval")).toBe("2");
  });

  it("scopes the disk reading to the project's own folder", async () => {
    // Which matters on a machine with the project on a mounted share: the
    // root filesystem's free space says nothing about where the output goes.
    await show("/mnt/share/listeria");
    expect(new URL(FakeSocket.last.url).searchParams.get("path"))
      .toBe("/mnt/share/listeria");
  });

  it("says it is waiting rather than showing zeros", async () => {
    await show();
    expect(screen.getByText(/Waiting for the first reading/)).toBeTruthy();
  });

  it("omits an absent sensor instead of showing it as N/A", async () => {
    await show();
    await deliver(sample());  // no GPU, no temperature sensor
    expect(screen.getByText("CPU")).toBeTruthy();
    expect(screen.getByText("Memory")).toBeTruthy();
    expect(screen.queryByText("GPU")).toBeNull();
    expect(screen.queryByText("VRAM")).toBeNull();
    expect(screen.queryByText("CPU temp")).toBeNull();
    expect(screen.queryByText("—")).toBeNull();
  });

  it("shows the sensors that are there", async () => {
    await show();
    await deliver(sample({
      cpu_temp_c: 61.2, gpu_percent: 44, vram_percent: 71,
      gpu_name: "NVIDIA RTX A4000",
    }));
    expect(screen.getByText("CPU temp")).toBeTruthy();
    expect(screen.getByText("61 °C")).toBeTruthy();
    expect(screen.getByText("NVIDIA RTX A4000")).toBeTruthy();
  });

  it("draws temperature over 30-95 °C, not 0-100", async () => {
    // An idle CPU at 40 °C on a 0-100 scale sits in the first third forever
    // and the gauge reads as broken. The scale is per metric for this reason.
    expect(fillFor("cpuTemp", 40)).toBeCloseTo(((40 - 30) / 65) * 100, 5);
    expect(fillFor("cpu", 40)).toBe(40);
  });

  it("keeps each metric's own thresholds", async () => {
    // Part II §21.2. A process at 60% of system RAM is already a warning;
    // a CPU at 60% is not.
    expect(levelFor("process", 60)).toBe("warn");
    expect(levelFor("cpu", 60)).toBe("ok");
    expect(levelFor("disk", 60)).toBe("ok");
    expect(levelFor("disk", 96)).toBe("hot");
  });

  it("updates in place when the next reading arrives", async () => {
    await show();
    await deliver(sample({ cpu_percent: 12 }));
    expect(screen.getByText("12%")).toBeTruthy();
    await deliver(sample({ cpu_percent: 88 }));
    expect(screen.getByText("88%")).toBeTruthy();
    expect(screen.queryByText("12%")).toBeNull();
  });

  it("says Reconnecting rather than freezing on a stale reading", async () => {
    await show();
    await deliver(sample());
    expect(screen.getByText("Live")).toBeTruthy();
    await act(async () => { FakeSocket.last.close(); });
    expect(screen.getByText("Reconnecting")).toBeTruthy();
    // The last reading stays on screen, labelled stale, rather than the
    // tiles vanishing and the layout jumping.
    expect(screen.getByText("CPU")).toBeTruthy();
  });
});

// --- the disk tile ----------------------------------------------------------

describe("the disk tile", () => {
  it("says which number is used and which is free", async () => {
    // It read "293.8 GB / free of 983.1 GB", where the headline is the free
    // figure but every other tile's headline is the quantity consumed, and
    // the bar beside it fills with usage. Both numbers are now labelled.
    await show("/data");
    await deliver(sample({
      disk: {
        path: "/data",
        total_bytes: 983_100_000_000,
        used_bytes: 689_300_000_000,
        free_bytes: 293_800_000_000,
        percent: 70.1,
      },
    }));

    expect(screen.getByText("Disk")).toBeTruthy();
    const caption = screen.getByText(/used/);
    expect(caption.textContent).toContain("used");
    expect(caption.textContent).toContain("free");
    // And never the old phrasing, which named only one of the two.
    expect(screen.queryByText(/^free of /)).toBeNull();
  });
});
