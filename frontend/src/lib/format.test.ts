import { describe, expect, it } from 'vitest';
import { megabytes } from './format.ts';

describe('megabytes', () => {
  it.each([
    [3 * 1024 * 1024, '3 MB'],
    [20 * 1024 * 1024, '20 MB'],
    [1.5 * 1024 * 1024, '1,5 MB']
  ])('writes %i bytes as %s', (bytes, expected) => {
    expect(megabytes(bytes)).toBe(expected);
  });
});
