export function points(n: number): string {
  return n.toLocaleString('de-DE', { maximumFractionDigits: 1 });
}

export const tryLater = (text: string) => (/Versuch es\b/.test(text) ? text : `${text} Versuch es später noch einmal.`);

export function euro(n: number): string {
  return n.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
