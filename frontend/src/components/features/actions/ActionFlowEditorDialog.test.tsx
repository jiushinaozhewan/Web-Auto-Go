// @vitest-environment happy-dom
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ActionFlowEditorDialog } from './ActionFlowEditorDialog';
import { LEGACY_CUSTOM_ACTION_STORAGE_KEY } from '@/lib/custom-action-legacy';
import type { Action, CustomAction } from '@/types';

const customActionHooks = vi.hoisted(() => ({
  createMutateAsync: vi.fn(),
  deleteMutateAsync: vi.fn(),
  customActionsData: { data: [] as CustomAction[], total: 0 },
  migrateLegacy: vi.fn(),
}));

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

vi.mock('@/hooks/use-custom-actions', () => ({
  useCustomActions: () => ({ data: customActionHooks.customActionsData }),
  useCreateCustomAction: () => ({
    mutateAsync: customActionHooks.createMutateAsync,
    isPending: false,
  }),
  useDeleteCustomAction: () => ({
    mutateAsync: customActionHooks.deleteMutateAsync,
    isPending: false,
  }),
  useMigrateLegacyCustomActions: customActionHooks.migrateLegacy,
}));

beforeEach(() => {
  window.localStorage.clear();
  customActionHooks.createMutateAsync.mockReset();
  customActionHooks.createMutateAsync.mockResolvedValue({});
  customActionHooks.deleteMutateAsync.mockReset();
  customActionHooks.deleteMutateAsync.mockResolvedValue({});
  customActionHooks.customActionsData = { data: [], total: 0 };
  customActionHooks.migrateLegacy.mockClear();
});

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});

describe('ActionFlowEditorDialog', () => {
  const renderEditor = (actions: Action[], onSave = vi.fn().mockResolvedValue(undefined)) => {
    render(
      <ActionFlowEditorDialog open actions={actions} onOpenChange={vi.fn()} onSave={onSave} />,
    );
    return onSave;
  };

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
      <ActionFlowEditorDialog open actions={actions} onOpenChange={vi.fn()} onSave={onSave} />,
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

  it('moves one step to a target final position', async () => {
    const user = userEvent.setup();
    const onSave = renderEditor([
      { type: 'click', action_name: 'A' },
      { type: 'click', action_name: 'B' },
      { type: 'click', action_name: 'C' },
      { type: 'click', action_name: 'D' },
    ]);

    await user.type(screen.getByLabelText('动作 #1 目标序号'), '3');
    await user.click(screen.getByRole('button', { name: '移动动作 #1 到指定序号' }));
    await user.click(screen.getByRole('button', { name: '保存' }));

    expect(onSave).toHaveBeenCalledWith(
      [
        expect.objectContaining({ action_name: 'B' }),
        expect.objectContaining({ action_name: 'C' }),
        expect.objectContaining({ action_name: 'A' }),
        expect.objectContaining({ action_name: 'D' }),
      ],
      1,
      0,
    );
  });

  it('copies and pastes an existing step after another step', async () => {
    const user = userEvent.setup();
    const onSave = renderEditor([
      { type: 'click', action_name: 'A', selector: '#a' },
      { type: 'click', action_name: 'B', selector: '#b' },
      { type: 'click', action_name: 'C', selector: '#c' },
    ]);

    await user.click(screen.getAllByRole('button', { name: '复制步骤' })[0]);
    await user.click(screen.getAllByRole('button', { name: '粘贴到此步骤后' })[1]);
    await user.click(screen.getByRole('button', { name: '保存' }));

    expect(onSave).toHaveBeenCalledWith(
      [
        expect.objectContaining({ action_name: 'A', selector: '#a' }),
        expect.objectContaining({ action_name: 'B', selector: '#b' }),
        expect.objectContaining({ action_name: 'A', selector: '#a' }),
        expect.objectContaining({ action_name: 'C', selector: '#c' }),
      ],
      1,
      0,
    );
  });

  it('batch moves selected steps and pastes selected copies', async () => {
    const user = userEvent.setup();
    const onSave = renderEditor([
      { type: 'click', action_name: 'A' },
      { type: 'click', action_name: 'B' },
      { type: 'click', action_name: 'C' },
      { type: 'click', action_name: 'D' },
    ]);

    await user.click(screen.getByLabelText('选择动作 #2'));
    await user.click(screen.getByLabelText('选择动作 #3'));
    await user.click(screen.getByRole('button', { name: '复制所选' }));
    await user.clear(screen.getByLabelText('批量移动目标序号'));
    await user.type(screen.getByLabelText('批量移动目标序号'), '1');
    await user.click(screen.getByRole('button', { name: '移至序号' }));
    const pasteButtons = screen.getAllByRole('button', { name: '粘贴步骤' });
    await user.click(pasteButtons[pasteButtons.length - 1]);
    await user.click(screen.getByRole('button', { name: '保存' }));

    expect(onSave).toHaveBeenCalledWith(
      [
        expect.objectContaining({ action_name: 'B' }),
        expect.objectContaining({ action_name: 'C' }),
        expect.objectContaining({ action_name: 'A' }),
        expect.objectContaining({ action_name: 'D' }),
        expect.objectContaining({ action_name: 'B' }),
        expect.objectContaining({ action_name: 'C' }),
      ],
      1,
      0,
    );
  });

  it('shows legacy custom actions in the action type list', async () => {
    const user = userEvent.setup();
    window.localStorage.setItem(
      LEGACY_CUSTOM_ACTION_STORAGE_KEY,
      JSON.stringify([
        {
          id: 'xuefen_login',
          label: '学分登录',
          actions: [{ type: 'navigate', url: 'https://example.com' }],
        },
      ]),
    );

    renderEditor([{ type: 'click', selector: '#login' }]);

    await user.click(screen.getByRole('button', { name: '编辑动作 #1' }));

    expect(screen.getByRole('option', { name: '学分登录' })).toBeTruthy();
  });

  it('shows only global and current-site custom actions in a site editor', async () => {
    const user = userEvent.setup();
    customActionHooks.customActionsData = {
      data: [
        {
          id: 1,
          name: '站点 7 动作',
          type_key: 'site_7_action',
          scope: 'site',
          site_id: 7,
          enabled: true,
          is_system: false,
          actions: [{ type: 'eval', mode: 'read', script: 'site7()' }],
        },
        {
          id: 2,
          name: '站点 8 动作',
          type_key: 'site_8_action',
          scope: 'site',
          site_id: 8,
          enabled: true,
          is_system: false,
          actions: [{ type: 'eval', mode: 'read', script: 'site8()' }],
        },
        {
          id: 3,
          name: '全局动作',
          type_key: 'global_action',
          scope: 'global',
          enabled: true,
          is_system: false,
          actions: [{ type: 'wait', condition: 'timeout', duration: 1 }],
        },
      ],
      total: 3,
    };

    render(
      <ActionFlowEditorDialog
        open
        siteId={7}
        actions={[]}
        onOpenChange={vi.fn()}
        onSave={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    await user.click(screen.getByRole('button', { name: '添加动作' }));

    expect(screen.getByRole('option', { name: '站点 7 动作' })).toBeTruthy();
    expect(screen.getByRole('option', { name: '全局动作' })).toBeTruthy();
    expect(screen.queryByRole('option', { name: '站点 8 动作' })).toBeNull();
  });

  it('falls back to legacy localStorage when the backend custom action API is unavailable', async () => {
    const user = userEvent.setup();
    customActionHooks.createMutateAsync.mockRejectedValueOnce({
      request: {},
      message: 'Network Error',
    });

    renderEditor([{ type: 'click', selector: '#login' }]);

    await user.type(screen.getByLabelText('自定义类型名称'), '学分登录');
    await user.click(screen.getByRole('button', { name: '保存为动作类型' }));

    await waitFor(() => {
      const saved = JSON.parse(
        window.localStorage.getItem(LEGACY_CUSTOM_ACTION_STORAGE_KEY) || '[]',
      );
      expect(saved).toEqual([
        expect.objectContaining({
          label: '学分登录',
          actions: [expect.objectContaining({ type: 'click', selector: '#login' })],
        }),
      ]);
    });
  });

  it('deletes legacy-only custom actions from localStorage', async () => {
    const user = userEvent.setup();
    window.localStorage.setItem(
      LEGACY_CUSTOM_ACTION_STORAGE_KEY,
      JSON.stringify([
        {
          id: 'xuefen_login',
          label: '学分登录',
          actions: [{ type: 'navigate', url: 'https://example.com' }],
        },
      ]),
    );

    renderEditor([{ type: 'click', selector: '#login' }]);

    await user.click(screen.getByRole('button', { name: '删除自定义动作类型 学分登录' }));

    await waitFor(() => {
      expect(window.localStorage.getItem(LEGACY_CUSTOM_ACTION_STORAGE_KEY)).toBeNull();
    });
  });

  it('renders eval read-mode fields without the write-mode risk warning', async () => {
    const user = userEvent.setup();
    renderEditor([{ type: 'eval', mode: 'read', script: 'document.readyState' }]);

    await user.click(screen.getByRole('button', { name: '编辑动作 #1' }));

    const scriptInput = screen.getByPlaceholderText(/在页面上下文执行/) as HTMLTextAreaElement;
    expect(scriptInput.value).toBe('document.readyState');
    expect(screen.queryByText(/会改动页面/)).toBeNull();
  });

  it('shows the write-mode risk warning for a write eval action', async () => {
    const user = userEvent.setup();
    renderEditor([
      { type: 'eval', mode: 'write', script: "document.querySelector('video')?.play()" },
    ]);

    await user.click(screen.getByRole('button', { name: '编辑动作 #1' }));

    expect(screen.getByText(/会改动页面/)).toBeTruthy();
  });

  it('explains group failure handling as exiting or skipping the current round', async () => {
    const user = userEvent.setup();
    renderEditor([{ type: 'group', repeat_count: 2, on_error: 'stop', actions: [] }]);

    await user.click(screen.getByRole('button', { name: '编辑动作 #1' }));

    expect((screen.getByLabelText('循环失败处理') as HTMLSelectElement).value).toBe('stop');
    expect(screen.getByRole('option', { name: '失败后跳出循环' })).toBeTruthy();
    expect(screen.getByRole('option', { name: '失败后跳过本轮，继续下一轮' })).toBeTruthy();
    expect(
      screen.getByText(/仅当循环内动作失败时生效：跳出循环会结束整个循环；跳过本轮会忽略本轮剩余动作并进入下一轮/),
    ).toBeTruthy();
  });

  it('explains for_each failure handling as stopping the list or skipping the current item', async () => {
    const user = userEvent.setup();
    renderEditor([{ type: 'for_each', on_error: 'continue', items: [], actions: [] }]);

    await user.click(screen.getByRole('button', { name: '编辑动作 #1' }));

    expect((screen.getByLabelText('当前项失败处理') as HTMLSelectElement).value).toBe('continue');
    expect(screen.getByRole('option', { name: '失败后跳过当前项，继续下一项' })).toBeTruthy();
    expect(screen.getByRole('option', { name: '失败后跳出列表循环' })).toBeTruthy();
    expect(
      screen.getByText(/仅当当前项的循环内动作失败时生效：继续会跳过当前项剩余动作；停止会结束整个列表循环/),
    ).toBeTruthy();
  });

  it('creates eval actions with an empty read-mode script by default', async () => {
    const user = userEvent.setup();
    const onSave = renderEditor([]);

    await user.click(screen.getByRole('button', { name: '添加动作' }));
    await user.selectOptions(screen.getByLabelText('动作类型'), 'eval');
    await user.click(screen.getByRole('button', { name: '保存' }));

    expect(onSave).toHaveBeenCalledWith(
      [
        expect.objectContaining({
          type: 'eval',
          mode: 'read',
          script: '',
          as_result: false,
        }),
      ],
      1,
      0,
    );
  });

  it('renders params_schema inputs when referencing a custom action and saves entered values', async () => {
    const user = userEvent.setup();
    customActionHooks.customActionsData = {
      data: [
        {
          id: 1,
          name: '登录宏',
          type_key: 'login_macro',
          description: null,
          actions: [{ type: 'fill', selector: '#u', value: '${username}' }],
          params_schema: [{ key: 'username', label: '账号', default: '游客' }],
          enabled: true,
          is_system: false,
        },
      ],
      total: 1,
    };

    const onSave = renderEditor([]);

    await user.click(screen.getByRole('button', { name: '添加动作' }));
    await user.selectOptions(screen.getByLabelText('动作类型'), 'custom:login_macro');

    // 按 params_schema 渲染出结构化输入（label 作标签、default 作占位/初值）
    const usernameInput = screen.getByLabelText('账号') as HTMLInputElement;
    expect(usernameInput.value).toBe('游客');

    await user.clear(usernameInput);
    await user.type(usernameInput, 'alice');
    await user.click(screen.getByRole('button', { name: '保存' }));

    expect(onSave).toHaveBeenCalledWith(
      [
        expect.objectContaining({
          type: 'custom:login_macro',
          params: expect.objectContaining({ username: 'alice' }),
        }),
      ],
      1,
      0,
    );
  });
});
