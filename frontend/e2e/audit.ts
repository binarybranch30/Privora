// In-page checks for the accessibility and layout passes (backlog U1, U2). No extra dependency: each
// check runs as a script in the page and returns what failed, so a failure message names the element.

import type { Page } from "@playwright/test";

export type ContrastFailure = { text: string; where: string; ratio: number; needed: number; fg: string; bg: string };

/**
 * WCAG 2.2 text contrast (1.4.3): 4.5:1, or 3:1 for large text. The background is every translucent
 * background colour between the text and the page, composited in order; background images (subtle
 * gradient tints) are ignored. Hidden, aria-hidden, screen-reader-only and disabled text is skipped.
 */
export async function contrastFailures(page: Page, scope = "body"): Promise<ContrastFailure[]> {
  return page.evaluate((root: string) => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
    const rgba = (value: string): [number, number, number, number] => {
      if (!value || value === "transparent") return [0, 0, 0, 0];
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = "#000";
      ctx.fillStyle = value;
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
      return [r, g, b, a / 255];
    };
    const over = (top: number[], bottom: number[]) => [0, 1, 2].map(i => top[i] * top[3] + bottom[i] * (1 - top[3]));
    const luminance = (c: number[]) => {
      const [r, g, b] = c.map(v => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const ratio = (a: number[], b: number[]) => { const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
    const ground = rgba(getComputedStyle(document.body).backgroundColor);
    const background = (element: Element) => {
      const layers: number[][] = [];
      for (let node: Element | null = element; node && node !== document.documentElement; node = node.parentElement) {
        const color = rgba(getComputedStyle(node).backgroundColor);
        if (color[3] > 0) layers.push(color);
        if (color[3] >= 1) break;
      }
      let base = ground.slice(0, 3);
      for (const layer of layers.reverse()) base = over(layer, base);
      return base;
    };
    const hidden = (element: Element) => {
      if (element.closest("[aria-hidden='true'], .sr-only, [hidden], button:disabled, input:disabled, option")) return true;
      for (let node: Element | null = element; node; node = node.parentElement) {
        const style = getComputedStyle(node);
        if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) return true;
      }
      const box = element.getBoundingClientRect();
      return box.width < 1 || box.height < 1;
    };
    const failures: { text: string; where: string; ratio: number; needed: number; fg: string; bg: string }[] = [];
    const seen = new Set<string>();
    for (const element of document.querySelectorAll(`${root} *`)) {
      const text = [...element.childNodes].filter(node => node.nodeType === Node.TEXT_NODE).map(node => node.textContent ?? "").join("").trim();
      if (!text || hidden(element)) continue;
      const style = getComputedStyle(element);
      const svg = element instanceof SVGElement;
      const fill = rgba(svg ? style.fill : style.color);
      if (fill[3] === 0) continue; // gradient-clipped text is checked by its fallback, not here
      const size = parseFloat(style.fontSize);
      const large = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
      const needed = large ? 3 : 4.5;
      const bg = background(svg ? (element.closest("svg")?.parentElement ?? element) : element);
      const fg = over(fill, bg);
      const value = ratio(fg, bg);
      if (value + 0.005 < needed) {
        const where = element.tagName.toLowerCase() + (element.getAttribute("class") ? "." + (element.getAttribute("class") ?? "").trim().split(/\s+/).join(".") : "");
        const key = where + "|" + style.color + "|" + text.slice(0, 20);
        if (seen.has(key)) continue;
        seen.add(key);
        failures.push({ text: text.slice(0, 60), where, ratio: Math.round(value * 100) / 100, needed,
          fg: `rgb(${fg.map(Math.round).join(" ")})`, bg: `rgb(${bg.map(Math.round).join(" ")})` });
      }
    }
    return failures;
  }, scope);
}

/** Elements wider than the viewport, when the page scrolls sideways (WCAG 1.4.10 reflow at 320–375 px). */
export async function horizontalOverflow(page: Page) {
  return page.evaluate(() => {
    const width = document.documentElement.clientWidth;
    if (document.documentElement.scrollWidth <= width) return { scrolls: false, width, offenders: [] as string[] };
    const offenders: string[] = [];
    for (const element of document.querySelectorAll("body *")) {
      const box = element.getBoundingClientRect();
      if (box.right > width + 1 && box.width > 0) {
        // Skip children of a container that scrolls on its own.
        let inner = false;
        for (let node = element.parentElement; node && node !== document.body; node = node.parentElement) {
          const overflow = getComputedStyle(node).overflowX;
          if (overflow === "auto" || overflow === "scroll" || overflow === "hidden") { inner = true; break; }
        }
        if (!inner) offenders.push(`${element.tagName.toLowerCase()}.${(element.getAttribute("class") ?? "").trim().split(/\s+/).join(".")} right=${Math.round(box.right)}`);
      }
    }
    return { scrolls: true, width, offenders: offenders.slice(0, 12) };
  });
}

/** Visible text containing a digit inside `scope`, rendered smaller than `min` px (SVG text is scaled by its viewBox). */
export async function smallNumbers(page: Page, scope: string, min = 14) {
  return page.evaluate(({ scope, min }) => {
    const small: string[] = [];
    for (const element of document.querySelectorAll(`${scope} *`)) {
      const text = [...element.childNodes].filter(node => node.nodeType === Node.TEXT_NODE).map(node => node.textContent ?? "").join("").trim();
      // "e2e" is this suite's workspace name, not a figure.
      if (!/\d/.test(text.replace(/e2e/g, "")) || element.closest("[aria-hidden='true'], .sr-only")) continue;
      const box = element.getBoundingClientRect();
      if (box.width < 1 || box.height < 1) continue;
      const style = getComputedStyle(element);
      if (style.visibility === "hidden" || style.display === "none") continue;
      let size = parseFloat(style.fontSize);
      if (element instanceof SVGElement) {
        const svg = element.closest("svg");
        const view = svg?.viewBox.baseVal;
        if (svg && view && view.width) size *= svg.getBoundingClientRect().width / view.width;
      }
      if (size + 0.01 < min) small.push(`${element.tagName.toLowerCase()}.${(element.getAttribute("class") ?? "").trim().split(/\s+/).join(".")} "${text.slice(0, 30)}" ${size.toFixed(1)}px`);
    }
    return [...new Set(small)];
  }, { scope, min });
}

/** Animations still running on their own (CSS or Web Animations). Calm motion should leave none. */
export async function runningAnimations(page: Page) {
  // Calm motion shortens every animation to .01 ms rather than removing it, so a live decision that lands in
  // the same frame as this snapshot (likely on a slow CI runner) shows one "running". Only animations that
  // actually last (longer than 1 ms, including infinite ones) count.
  return page.evaluate(() => document.getAnimations()
    .filter(animation => animation.playState === "running" && Number(animation.effect?.getComputedTiming().activeDuration ?? Infinity) > 1)
    .map(animation => {
      const target = (animation.effect as KeyframeEffect | null)?.target as Element | null;
      const name = (animation as CSSAnimation).animationName ?? "web-animation";
      return `${name} on ${target ? target.tagName.toLowerCase() + "." + (target.getAttribute("class") ?? "").trim().split(/\s+/).join(".") : "?"}`;
    }));
}
