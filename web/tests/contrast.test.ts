/**
 * The label on a primary button has to be readable on it.
 *
 * `--veda-ink` is #0f3d3a. `--veda-grad-primary` darkens to #00796b. Ink
 * on that gradient is 2.2:1 -- under WCAG AA at any size, and it was the
 * pairing on five of the app's primary buttons, Run among them. So the
 * control every tool page is built around carried the least readable
 * label on its page, and sat next to Open and New project, which were
 * already white and looked like a different, crisper component.
 *
 * Scanned in the source rather than asserted through a render, because
 * the rule is about every such button, including the ones no test
 * mounts, and because a render gives back the unresolved `var(...)`.
 */

import fs from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

const SRC = path.resolve(__dirname, "../src");

function files(dir: string, out: [string, string][] = []): [string, string][] {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) files(full, out);
    else if (/\.tsx?$/.test(entry.name)) {
      out.push([path.relative(SRC, full), fs.readFileSync(full, "utf8")]);
    }
  }
  return out;
}

describe("button contrast", () => {
  it("never puts ink on the primary gradient", () => {
    // The gradient and the colour have to be set in the same style
    // object for this to be the pairing that reaches the screen, so the
    // window is one object's worth of source, not the whole file.
    const offenders: string[] = [];
    for (const [name, text] of files(SRC)) {
      for (const match of text.matchAll(/style=\{\{[\s\S]*?\}\}/g)) {
        const block = match[0];
        if (!block.includes("--veda-grad-primary")) continue;
        // A conditional is how the two-state buttons do it correctly:
        // ink on the grey disabled fill, white on the gradient.
        const inkIsConditional = /color:[^,;]*\?[^,;]*--veda-ink/.test(block)
          || /color:[^,;]*--veda-ink[^,;]*:/.test(block);
        if (block.includes("--veda-ink") && !inkIsConditional) {
          offenders.push(name);
        }
      }
    }
    expect(offenders).toEqual([]);
  });
});
