/**
 * True in the public demo build. It reads recorded API answers from static files and has
 * no server, so nothing in it can start work or change anything.
 */
export const RECORDED = import.meta.env.VITE_RECORDED === "1";

export function recordedUrl(path: string): string {
  return `${import.meta.env.BASE_URL}${path.slice(1)}.json`;
}
