/**
 * Per-metric thresholds. Part II §21.2.
 *
 * These live on the client because they are presentation: which percentage
 * counts as "hot" is a design decision, and the server has no business
 * holding one. The API sends measurements; this file decides what colour
 * they are.
 *
 * DO NOT FLATTEN THESE TO ONE PAIR. They differ per metric for reasons:
 *
 *   cpu      70/90   a machine at 70% is working, at 90% it is saturated
 *   memory   80/93   the OOM killer becomes a real risk above the second
 *   process  50/75   VEDA's *own* share. Lower on purpose: if the app is
 *                    using half the machine's RAM, that is worth noticing
 *                    long before the machine is in trouble.
 *   cpuTemp  75/88   and scaled over 30–95 °C, not 0–100. An idle CPU sits
 *                    near 30 and throttles near 95, so a bar drawn from
 *                    zero never leaves the first third and reads as broken.
 *   disk     85/95   fill is used %, the value shown is free GB
 *   gpu      75/92
 *   vram     85/95
 */

export type Level = "ok" | "warn" | "hot";

export interface Threshold {
  warn: number;
  hot: number;
  /** [min, max] for drawing the bar, which is not always [0, 100]. */
  scale: readonly [number, number];
}

export const THRESHOLDS = {
  cpu: { warn: 70, hot: 90, scale: [0, 100] },
  memory: { warn: 80, hot: 93, scale: [0, 100] },
  process: { warn: 50, hot: 75, scale: [0, 100] },
  cpuTemp: { warn: 75, hot: 88, scale: [30, 95] },
  disk: { warn: 85, hot: 95, scale: [0, 100] },
  gpu: { warn: 75, hot: 92, scale: [0, 100] },
  vram: { warn: 85, hot: 95, scale: [0, 100] },
} as const satisfies Record<string, Threshold>;

export type MetricKey = keyof typeof THRESHOLDS;

export function levelFor(metric: MetricKey, value: number | null | undefined): Level {
  if (value == null) return "ok";
  const t = THRESHOLDS[metric];
  if (value >= t.hot) return "hot";
  if (value >= t.warn) return "warn";
  return "ok";
}

/** Where along its own scale this value sits, 0–100, for the bar width. */
export function fillFor(metric: MetricKey, value: number | null | undefined): number {
  if (value == null) return 0;
  // Widened from the literal types `as const` gives, so the guard below is
  // a real runtime check rather than something TypeScript proves impossible
  // for today's table and then forgets when somebody adds a metric.
  const [min, max] = THRESHOLDS[metric].scale as readonly [number, number];
  if (max === min) return 0;
  return Math.max(0, Math.min(100, ((value - min) / (max - min)) * 100));
}

export const LEVEL_BAR: Record<Level, string> = {
  ok: "var(--veda-mid)",
  warn: "var(--veda-warn-bar)",
  hot: "var(--veda-hot-bar)",
};

export const LEVEL_TEXT: Record<Level, string> = {
  ok: "var(--veda-ink)",
  warn: "var(--veda-warn-text)",
  hot: "var(--veda-hot-text)",
};
