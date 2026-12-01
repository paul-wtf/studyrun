import { describe, expect, it, vi } from 'vitest';
import { encodeWithin, fitWithin } from './images.ts';

describe('fitWithin', () => {
  it.each([
    [4000, 3000, { width: 2000, height: 1500 }],
    [3000, 4000, { width: 1500, height: 2000 }],
    [1200, 900, { width: 1200, height: 900 }],
    [2001, 1001, { width: 2000, height: 1000 }]
  ])('shrinks %ix%i to the long side limit', (w, h, expected) => {
    expect(fitWithin(w, h, 2000)).toEqual(expected);
  });
});

describe('encodeWithin', () => {
  const sized = (bytes: Record<number, number>) => vi.fn(async (q: number) => new Blob([new Uint8Array(bytes[q])]));

  it('keeps quality 0.85 when the page fits', async () => {
    const encode = sized({ 0.85: 900, 0.7: 500 });
    expect((await encodeWithin(encode, 1000))?.size).toBe(900);
    expect(encode).toHaveBeenCalledTimes(1);
  });

  it('re-encodes at 0.7 when the page is too large', async () => {
    const encode = sized({ 0.85: 1200, 0.7: 800 });
    expect((await encodeWithin(encode, 1000))?.size).toBe(800);
    expect(encode.mock.calls.map((c) => c[0])).toEqual([0.85, 0.7]);
  });

  it('gives up when even 0.7 is too large', async () => {
    expect(await encodeWithin(sized({ 0.85: 1500, 0.7: 1100 }), 1000)).toBeNull();
  });
});
