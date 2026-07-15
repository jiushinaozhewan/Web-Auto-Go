// @vitest-environment happy-dom
import { describe, expect, it } from 'vitest';

import {
  resolveCaptchaStrategySelection,
  type CaptchaStrategySelectionSource,
} from './PickDialog';
import type { CaptchaStrategyInfo } from '@/types';

const strategies: CaptchaStrategyInfo[] = [
  { id: 'manual-review', name: 'Manual Review', supported_types: [] },
  { id: 'dddocr-text', name: 'DddOCR', supported_types: ['text'] },
  { id: 'paddle-general', name: 'PaddleOCR', supported_types: ['text'] },
];

function resolve(
  currentId: string,
  source: CaptchaStrategySelectionSource,
  preferredId: string,
) {
  return resolveCaptchaStrategySelection({
    currentId,
    source,
    preferredId,
    options: strategies,
  });
}

describe('resolveCaptchaStrategySelection', () => {
  it('lets a site preferred strategy override an automatic fallback', () => {
    expect(resolve('dddocr-text', 'auto', 'paddle-general')).toEqual({
      id: 'paddle-general',
      source: 'site_preferred',
    });
  });

  it('does not override a user-selected strategy', () => {
    expect(resolve('dddocr-text', 'user', 'paddle-general')).toEqual({
      id: 'dddocr-text',
      source: 'user',
    });
  });

  it('falls back to the first non-manual strategy when no site preference exists', () => {
    expect(resolve('', 'none', '')).toEqual({
      id: 'dddocr-text',
      source: 'auto',
    });
  });
});
