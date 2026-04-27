/** Safe time label for chat bubbles (API may omit or mis-shape timestamps). */
export function formatChatTime(date: Date): string {
  if (!(date instanceof Date) || Number.isNaN(date.getTime())) {
    return "";
  }
  return date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}
