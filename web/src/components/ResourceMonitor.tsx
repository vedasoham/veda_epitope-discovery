import { useEffect, useRef, useState } from "react";
import { socketUrl } from "../lib/api";
import { bytes, celsius, percent } from "../lib/format";
import { HELP } from "../lib/help";
import {
  fillFor, levelFor, LEVEL_BAR, LEVEL_TEXT, THRESHOLDS, type MetricKey,
} from "../lib/thresholds";
import type { ResourceSample } from "../lib/types";
import { Tooltip } from "./Tooltip";

/**
 * Live machine telemetry, over a WebSocket.
 *
 * Two rules carried from the Streamlit version, both of which make the
 * difference between a monitor people read and one they learn to ignore:
 *
 * **An absent sensor is omitted, not shown as N/A.** A laptop with no GPU
 * gains nothing from two tiles saying "N/A" forever — it loses the glance
 * value of the tiles that do say something.
 *
 * **Every metric keeps its own thresholds and its own scale.** See
 * lib/thresholds.ts. Temperature in particular is drawn over 30–95 °C, not
 * 0–100, or an idle CPU's bar never leaves the first third and reads as a
 * broken widget.
 */

interface Tile {
  key: MetricKey;
  label: string;
  value: number | null;
  display: string;
  caption?: string;
  term?: string;
}

function useTelemetry(path?: string, interval = 2) {
  const [sample, setSample] = useState<ResourceSample | null>(null);
  const [connected, setConnected] = useState(false);
  const retry = useRef<number | undefined>(undefined);

  useEffect(() => {
    let socket: WebSocket | undefined;
    let closed = false;

    const connect = () => {
      if (closed) return;
      const params: Record<string, string> = { interval: String(interval) };
      if (path) params.path = path;
      socket = new WebSocket(socketUrl("/ws/resources", params));
      socket.onopen = () => setConnected(true);
      socket.onmessage = (event) => setSample(JSON.parse(event.data));
      socket.onclose = () => {
        setConnected(false);
        // A dropped socket is normal -- a laptop waking, the server
        // restarting during development. Reconnect rather than leaving a
        // monitor frozen on a reading from ten minutes ago.
        if (!closed) retry.current = window.setTimeout(connect, 2000);
      };
      socket.onerror = () => socket?.close();
    };

    connect();
    return () => {
      closed = true;
      window.clearTimeout(retry.current);
      socket?.close();
    };
  }, [path, interval]);

  return { sample, connected };
}

/**
 * "Amber above 70%, red above 90%" -- generated from the threshold table
 * rather than written out in lib/help.ts beside it. The colours ARE the
 * rule here, and a hand-written sentence is a second copy of a number that
 * is already a design decision somebody may revisit. Temperature reads in
 * degrees, everything else in per cent.
 */
function thresholdLine(key: MetricKey) {
  const t = THRESHOLDS[key];
  const unit = key === "cpuTemp" ? " °C" : "%";
  return `Amber from ${t.warn}${unit}, red from ${t.hot}${unit}.`;
}

function Gauge({ tile }: { tile: Tile }) {
  const level = levelFor(tile.key, tile.value);
  const fill = fillFor(tile.key, tile.value);
  return (
    <Tooltip
      content={
        <>
          <div>{HELP.resources[tile.key]}</div>
          <div style={{ marginTop: 6, opacity: 0.85 }}>
            {thresholdLine(tile.key)}
          </div>
        </>
      }
    >
    <div
      tabIndex={0}
      className="veda-focus"
      style={{
        cursor: "help",
        border: "1px solid var(--veda-line)",
        borderRadius: "var(--veda-radius-tile)",
        background: "var(--veda-surface)",
        padding: "0.5rem 0.6rem",
        minWidth: 0,
      }}
    >
      <div className="veda-eyebrow" style={{ marginBottom: 2 }}>
        {tile.label}
      </div>
      <div
        className="veda-nums"
        style={{
          fontSize: "1.02rem",
          fontWeight: 700,
          color: LEVEL_TEXT[level],
          lineHeight: 1.2,
        }}
      >
        {tile.display}
      </div>
      <div
        style={{
          marginTop: 6,
          height: 6,
          borderRadius: 999,
          background: "var(--veda-gauge-track)",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            width: `${fill}%`,
            height: "100%",
            borderRadius: 999,
            background: LEVEL_BAR[level],
            transition: "width var(--veda-motion-gauge)",
          }}
        />
      </div>
      {tile.caption && (
        <div
          className="veda-nums"
          style={{ fontSize: "0.63rem", color: "var(--veda-muted)", marginTop: 4 }}
        >
          {tile.caption}
        </div>
      )}
    </div>
    </Tooltip>
  );
}

export function ResourceMonitor({ path }: { path?: string }) {
  const { sample, connected } = useTelemetry(path);

  if (!sample) {
    return (
      <div className="veda-eyebrow" style={{ padding: "0.5rem 0" }}>
        {connected ? "Waiting for the first reading…" : "Connecting to the machine…"}
      </div>
    );
  }

  const tiles: Tile[] = [];
  const add = (tile: Tile) => {
    // The omission rule. A null here means the sensor is not there.
    if (tile.value != null) tiles.push(tile);
  };

  add({
    key: "cpu", label: "CPU", value: sample.cpu_percent,
    display: percent(sample.cpu_percent),
  });
  add({
    key: "memory", label: "Memory", value: sample.memory_percent,
    display: percent(sample.memory_percent),
    caption: sample.memory_total_bytes
      ? `${bytes(sample.memory_used_bytes)} of ${bytes(sample.memory_total_bytes)}`
      : undefined,
  });
  add({
    key: "process", label: "VEDA", value: sample.process_percent,
    display: bytes(sample.process_memory_bytes),
    caption: `${percent(sample.process_percent, 1)} of system RAM`,
  });
  add({
    key: "cpuTemp", label: "CPU temp", value: sample.cpu_temp_c,
    display: celsius(sample.cpu_temp_c),
  });
  if (sample.disk) {
    // "293.8 GB / free of 983.1 GB" read as though 293.8 GB were the used
    // figure, because the headline of every other tile is the quantity
    // being consumed and the bar beside it fills with usage. Say which
    // number is which instead of leaving the label to the reader.
    add({
      key: "disk", label: "Disk", value: sample.disk.percent,
      display: percent(sample.disk.percent),
      caption: `${bytes(sample.disk.used_bytes)} used · `
               + `${bytes(sample.disk.free_bytes)} free`,
    });
  }
  add({
    key: "gpu", label: "GPU", value: sample.gpu_percent,
    display: percent(sample.gpu_percent),
    caption: sample.gpu_name ?? undefined,
  });
  add({
    key: "vram", label: "VRAM", value: sample.vram_percent,
    display: percent(sample.vram_percent),
  });

  return (
    <section aria-label="Machine resources">
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(128px, 1fr))",
          gap: 8,
        }}
      >
        {tiles.map((tile) => (
          <Gauge key={tile.key} tile={tile} />
        ))}
      </div>
      <Tooltip
        content={
          connected
            ? HELP.resources.live
            : "The connection dropped. Retrying every 2 seconds. The "
              + "numbers above are the last ones that arrived."
        }
      >
        <div
          className="veda-eyebrow"
          tabIndex={0}
          style={{ marginTop: 6, cursor: "help", display: "inline-block" }}
        >
          <span
            aria-hidden
            style={{
              display: "inline-block", width: 6, height: 6, borderRadius: 999,
              marginRight: 6,
              background: connected
                ? "var(--veda-status-done)" : "var(--veda-status-pending)",
            }}
          />
          {connected ? "Live" : "Reconnecting"}
        </div>
      </Tooltip>
    </section>
  );
}
