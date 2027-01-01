export function formatDateTime(value: string | null): string {
  if (value === null) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString();
}

export function formatBytes(written: number | null, total: number): string {
  if (written === null) {
    return `${String(total)} bytes total`;
  }
  return `${String(written)} / ${String(total)} bytes`;
}

export function formatStatus(value: string): string {
  return value.replaceAll("_", " ");
}
