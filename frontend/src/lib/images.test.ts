import { describe, expect, it } from 'vitest';
import { fitWithin } from './images.ts';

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
