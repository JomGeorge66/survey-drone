// Sortie colours for lines drawn over satellite imagery of paddy fields.
//
// Chosen for imagery, not for a chart surface: light, saturated hues that stay visible on green
// and brown fields and water, each line drawn over a dark casing. Checked with the dataviz skill's
// validator (all pairs, dark imagery surface): normal-vision separation >= 16.9, contrast >= 3:1.
// Violet/cyan sit at CVD dE 6.8 (deutan), so identity never relies on colour alone: every sortie is
// labelled S1, S2... on the map and in the list. The order is fixed; a sortie keeps its colour for
// the life of the survey. Past five, the hues repeat with a dash pattern (and the label).

const HUES = ["#38c6f4", "#ff8c42", "#b18cff", "#ffd23f", "#ff5ca8"];
const DASHES = [undefined, "10 6", "2 6"];

export function sortieColor(n: number): string {
  return HUES[(Math.max(1, n) - 1) % HUES.length];
}

export function sortieDash(n: number): string | undefined {
  return DASHES[Math.floor((Math.max(1, n) - 1) / HUES.length) % DASHES.length];
}

export const CASING = "rgba(10, 12, 8, 0.78)";
export const COVERED = "rgba(255, 255, 255, 0.82)";
