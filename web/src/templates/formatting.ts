export function formatSize(widthMm: number | null, heightMm: number | null): string {
  if (widthMm === null || heightMm === null) {
    return "—";
  }
  return `${String(widthMm)} × ${String(heightMm)} mm`;
}

export function formatMillimeters(value: number | null): string {
  return value === null ? "—" : `${String(value)} mm`;
}

export function formatText(value: string | null): string {
  return value === null || value.trim() === "" ? "—" : value;
}
