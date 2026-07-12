import { describe, expect, it } from 'vitest';
import { parseBackendDateTime } from './datetime';

describe('backend datetime parsing', () => {
  it('treats timezone-less backend timestamps as UTC', () => {
    expect(parseBackendDateTime('2026-07-09T03:00:00')?.toISOString()).toBe(
      '2026-07-09T03:00:00.000Z',
    );
    expect(parseBackendDateTime('2026-07-09 03:00:00')?.toISOString()).toBe(
      '2026-07-09T03:00:00.000Z',
    );
  });

  it('keeps timestamps with explicit timezone unchanged', () => {
    expect(parseBackendDateTime('2026-07-09T03:00:00+08:00')?.toISOString()).toBe(
      '2026-07-08T19:00:00.000Z',
    );
  });
});
