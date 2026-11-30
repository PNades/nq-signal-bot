// The Home title's two faces, each loaded as its own font family (design pass 2026-11-30, finding 1, owner: "Cream"
// never renders italic). The title is drawn on a canvas; with both faces under one family name ("Instrument Serif",
// normal and italic) the canvas sometimes drew "Cream" from the italic face although its font string was upright
// (about half of Full loads in the pass's Playwright runs). Here each face is the only face of its family, so the
// family name alone picks the glyphs: no style matching, nothing to pick wrongly. Same files as the CSS faces (bundled
// woff2, same origin, so the CSP allows them and the browser caches one copy).
import uprightUrl from "@fontsource/instrument-serif/files/instrument-serif-latin-400-normal.woff2?url";
import italicUrl from "@fontsource/instrument-serif/files/instrument-serif-latin-400-italic.woff2?url";

export const TITLE_UPRIGHT = "CF Title Upright";
export const TITLE_ITALIC = "CF Title Italic";

let faces: FontFace[] | null = null;
let loading: Promise<unknown> | null = null;

function titleFaces(): FontFace[] {
  if (!faces) {
    // both with style "normal": the italic file's glyphs are already slanted, so no synthetic oblique is ever added
    faces = [new FontFace(TITLE_UPRIGHT, `url(${uprightUrl}) format("woff2")`, { style: "normal", weight: "400" }),
      new FontFace(TITLE_ITALIC, `url(${italicUrl}) format("woff2")`, { style: "normal", weight: "400" })];
    for (const f of faces) document.fonts.add(f);
  }
  return faces;
}

/** Both faces are loaded (any visit after the first: true at once). */
export function titleFontsLoaded(): boolean {
  try { return titleFaces().every((f) => f.status === "loaded"); } catch { return false; }
}

/** Loads both faces once; resolves (never rejects) when they are loaded or have failed. */
export function loadTitleFonts(): Promise<unknown> {
  if (!loading) {
    try { loading = Promise.allSettled(titleFaces().map((f) => f.load())); } catch { loading = Promise.resolve(); }
  }
  return loading;
}

/** The canvas font strings for the title at `size` px. Never the `italic` keyword: the italic face is its own family
 *  (with it, a browser would slant the slanted glyphs again). If a face failed to load, the fallbacks draw it upright. */
export function titleFonts(size: number) {
  return {
    upright: `400 ${size}px "${TITLE_UPRIGHT}", "Instrument Serif", Georgia, serif`,
    italic: `400 ${size}px "${TITLE_ITALIC}", "Instrument Serif", Georgia, serif`,
  };
}
