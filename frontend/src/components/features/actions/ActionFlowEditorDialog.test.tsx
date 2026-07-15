// @vitest-environment happy-dom
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { ActionFlowEditorDialog } from './ActionFlowEditorDialog';
import type { Action } from '@/types';

vi.mock('@/hooks/use-captcha', () => ({
  useCaptchaStrategies: () => ({
    data: [
      { id: 'manual-review', name: 'Manual Review', supported_types: [] },
      { id: 'dddocr-text', name: 'DddOCR', supported_types: ['text'] },
      { id: 'paddle-general', name: 'PaddleOCR', supported_types: ['text'] },
    ],
    isLoading: false,
  }),
}));

afterEach(() => {
  cleanup();
});

describe('ActionFlowEditorDialog', () => {
  it('allows configuring solve_captcha wait timeout with 15000ms as the default', async () => {
    const user = userEvent.setup();
    const onSave = vi.fn().mockResolvedValue(undefined);
    const actions: Action[] = [
      {
        type: 'solve_captcha',
        source: { mode: 'dom', selector: '#captcha', attribute: 'screenshot' },
        save_as: 'captcha_text',
        allow_manual: true,
      },
    ];

    render(
      <ActionFlowEditorDialog
        open
        actions={actions}
        onOpenChange={vi.fn()}
        onSave={onSave}
      />,
    );

    await user.click(screen.getByRole('button', { name: '编辑动作 #1' }));

    const timeoutInput = screen.getByLabelText('等待超时（毫秒）') as HTMLInputElement;
    expect(timeoutInput.value).toBe('15000');

    await user.clear(timeoutInput);
    await user.type(timeoutInput, '30000');
    await user.click(screen.getByRole('button', { name: '保存' }));

    expect(onSave).toHaveBeenCalledWith(
      [
        expect.objectContaining({
          type: 'solve_captcha',
          timeout: 30000,
        }),
      ],
      1,
      0,
    );
  });
});
