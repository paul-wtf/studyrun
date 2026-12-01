export function points(n: number): string {
  return n.toLocaleString('de-DE', { maximumFractionDigits: 1 });
}

export function euro(n: number): string {
  return n.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
