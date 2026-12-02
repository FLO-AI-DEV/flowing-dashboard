/* The FLO labels, cut from the PDFs in /logos to transparent artwork in public/brand/labels. Each logo is used as a
   mask and filled with a colour, so it follows the theme (and prints dark ink on the cardboard boxes). */

export interface Label {
  slug: string;
  name: string; // shown after "FLO"
}

export const LABELS: Label[] = [
  { slug: "basic", name: "Basic" },
  { slug: "classic", name: "Classic" },
  { slug: "premium", name: "Premium" },
  { slug: "roots", name: "Roots" },
  { slug: "label", name: "Label" },
  { slug: "mumbai", name: "Mumbai" },
  { slug: "export", name: "Export" },
];

/** artwork width / height, the same for every label */
export const LABEL_RATIO = 900 / 497;

export const logoUrl = (slug: string) => `/brand/labels/${slug}.png`;

/** Session flag: the landing opens first once per browser session, then "/" goes to the dashboard directly. */
const ENTERED_KEY = "flowing-entered";

export function markEntered() {
  try {
    sessionStorage.setItem(ENTERED_KEY, "1");
    sessionStorage.setItem("flowing-intro", "1");
  } catch {
    /* ignore */
  }
}

export function hasEntered(): boolean {
  try {
    return sessionStorage.getItem(ENTERED_KEY) === "1";
  } catch {
    return true;
  }
}
