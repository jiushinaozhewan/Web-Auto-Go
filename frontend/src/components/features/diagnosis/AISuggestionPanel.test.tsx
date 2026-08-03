// @vitest-environment happy-dom
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { toast } from 'sonner';

import { AISuggestionPanel } from './AISuggestionPanel';
import type {
  AISuggestion,
  CustomAction,
  DiagnosisReport,
  SuggestionDryRunResponse,
} from '@/types';

const h = vi.hoisted(() => ({
  suggestions: { data: undefined, isLoading: false, isError: false } as {
    data: { data: AISuggestion[]; total: number } | undefined;
    isLoading: boolean;
    isError: boolean;
  },
  generateMutate: vi.fn(),
  dryRunSpy: vi.fn(),
  adoptMutate: vi.fn(),
  adoptMutateImpl: vi.fn(),
  adoptSuccess: {
    id: 2,
    name: '播放视频',
    type_key: 'play_video',
    scope: 'site',
    site_id: 7,
    actions: [],
    enabled: true,
    is_system: false,
  } as CustomAction,
  dryRunResult: {
    suggestion_id: 1,
    report_id: 1,
    url: 'https://v.test/watch',
    results: [],
  } as SuggestionDryRunResponse,
}));

vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

vi.mock('@/hooks/use-ai-suggestions', () => ({
  useReportSuggestions: () => h.suggestions,
  useGenerateSuggestions: () => ({ mutate: h.generateMutate, isPending: false }),
  useDryRunSuggestion: () => ({
    // 同步回调 onSuccess，模拟 dry-run 完成后渲染结果
    mutate: (vars: unknown, opts?: { onSuccess?: (d: SuggestionDryRunResponse) => void }) => {
      h.dryRunSpy(vars);
      opts?.onSuccess?.(h.dryRunResult);
    },
    isPending: false,
  }),
  useAdoptCandidate: () => ({
    mutate: (
      vars: unknown,
      opts?: { onSuccess?: (action: CustomAction) => void; onError?: (error: unknown) => void },
    ) => {
      h.adoptMutate(vars);
      h.adoptMutateImpl(vars, opts);
      opts?.onSuccess?.(h.adoptSuccess);
    },
    isPending: false,
  }),
}));

const REPORT: DiagnosisReport = {
  id: 1,
  site_id: 7,
  page_url: 'https://v.test/watch',
  evidence: {},
};

function seedSuggestion(candidates: AISuggestion['candidates']): void {
  const suggestion: AISuggestion = {
    id: 1,
    report_id: 1,
    profile_id: 'online_light',
    model_name: 'm',
    candidates,
    used_tokens: 0,
  };
  h.suggestions = { data: { data: [suggestion], total: 1 }, isLoading: false, isError: false };
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  h.adoptMutateImpl = vi.fn();
  h.adoptSuccess = {
    id: 2,
    name: '播放视频',
    type_key: 'play_video',
    scope: 'site',
    site_id: 7,
    actions: [],
    enabled: true,
    is_system: false,
  };
});

describe('AISuggestionPanel', () => {
  it('空态展示「生成建议」按钮', () => {
    h.suggestions = { data: { data: [], total: 0 }, isLoading: false, isError: false };
    render(<AISuggestionPanel report={REPORT} />);
    expect(screen.getByRole('button', { name: '生成建议' })).toBeTruthy();
    expect(screen.getByText(/暂无候选/)).toBeTruthy();
  });

  it('已有建议但候选为空时提示 AI 返回无法解析', () => {
    seedSuggestion([]);
    render(<AISuggestionPanel report={REPORT} />);

    expect(screen.getByRole('button', { name: '重新生成' })).toBeTruthy();
    expect(screen.getByText(/AI 返回内容未解析出可用候选/)).toBeTruthy();
  });

  it('生成建议时携带用户填写的动作目的', async () => {
    const user = userEvent.setup();
    h.suggestions = { data: { data: [], total: 0 }, isLoading: false, isError: false };
    render(<AISuggestionPanel report={REPORT} />);

    await user.type(screen.getByLabelText('AI 建议动作目的'), '点击当前视频并播放');
    await user.click(screen.getByLabelText('确认发送脱敏诊断证据'));
    await user.click(screen.getByRole('button', { name: '生成建议' }));

    expect(h.generateMutate).toHaveBeenCalledWith(
      {
        reportId: REPORT.id,
        userPrompt: '点击当前视频并播放',
        externalAiAcknowledged: true,
      },
      expect.objectContaining({
        onSuccess: expect.any(Function),
        onError: expect.any(Function),
      }),
    );
  });

  it('未确认发送脱敏诊断证据时不触发生成', async () => {
    const user = userEvent.setup();
    h.suggestions = { data: { data: [], total: 0 }, isLoading: false, isError: false };
    render(<AISuggestionPanel report={REPORT} />);

    await user.click(screen.getByRole('button', { name: '生成建议' }));

    expect(h.generateMutate).not.toHaveBeenCalled();
    expect(toast.error).toHaveBeenCalledWith('请先确认允许发送脱敏诊断证据');
  });

  it('渲染候选：selector 为 advisory 不可采纳，eval 可采纳', () => {
    seedSuggestion([
      { kind: 'selector', selector: '#play', risk_tier: 'diagnose', reason: '更稳选择器' },
      { kind: 'eval', script: 'video.play()', mode: 'write', risk_tier: 'execute', reason: '播放' },
    ]);
    render(<AISuggestionPanel report={REPORT} />);

    // kind 中文标签
    expect(screen.getByText('选择器')).toBeTruthy();
    expect(screen.getByText('脚本')).toBeTruthy();
    // selector 提示手动应用
    expect(screen.getByText(/请手动应用到目标动作/)).toBeTruthy();
    // 采纳按钮仅 eval 候选有一个（selector 无）
    expect(screen.getAllByRole('button', { name: /采纳候选/ }).length).toBe(1);
  });

  it('execute 档候选展示「已确认」勾选框，diagnose 档不展示', () => {
    seedSuggestion([
      { kind: 'selector', selector: '#play', risk_tier: 'diagnose' },
      { kind: 'eval', script: 'video.play()', mode: 'write', risk_tier: 'execute' },
    ]);
    render(<AISuggestionPanel report={REPORT} />);
    expect(screen.getByLabelText(/确认执行副作用候选 #1/)).toBeTruthy();
    expect(screen.queryByLabelText(/确认执行副作用候选 #0/)).toBeNull();
  });

  it('试跑后按 status 渲染结果徽标', async () => {
    const user = userEvent.setup();
    seedSuggestion([
      { kind: 'selector', selector: '#play', risk_tier: 'diagnose' },
      { kind: 'eval', script: 'video.play()', mode: 'write', risk_tier: 'execute' },
    ]);
    h.dryRunResult = {
      suggestion_id: 1,
      report_id: 1,
      url: 'https://v.test/watch',
      results: [
        {
          index: 0,
          kind: 'selector',
          tier: 'diagnose',
          status: 'passed',
          ran: true,
          requires_approval: false,
          value: true,
          console_errors: [],
          error: '',
          duration_ms: 12,
        },
        {
          index: 1,
          kind: 'eval',
          tier: 'execute',
          status: 'requires_approval',
          ran: false,
          requires_approval: true,
          value: null,
          console_errors: [],
          error: '',
          duration_ms: 0,
        },
      ],
    };
    render(<AISuggestionPanel report={REPORT} />);

    await user.click(screen.getByRole('button', { name: /试跑/ }));

    expect(h.dryRunSpy).toHaveBeenCalledTimes(1);
    expect(screen.getByText('通过')).toBeTruthy();
    expect(screen.getByText('待确认')).toBeTruthy();
    // passed 候选展示返回值证据
    expect(screen.getByText(/返回值/)).toBeTruthy();
  });

  it('试跑后展示整体摘要和目标页面，便于直观看到效果', async () => {
    const user = userEvent.setup();
    seedSuggestion([
      { kind: 'selector', selector: '#play', risk_tier: 'diagnose' },
      { kind: 'eval', script: 'video.play()', mode: 'write', risk_tier: 'execute' },
      { kind: 'eval', script: 'probe()', mode: 'read', risk_tier: 'diagnose' },
    ]);
    h.dryRunResult = {
      suggestion_id: 1,
      report_id: 1,
      url: 'https://v.test/watch',
      results: [
        {
          index: 0,
          kind: 'selector',
          tier: 'diagnose',
          status: 'passed',
          ran: true,
          requires_approval: false,
          value: true,
          console_errors: [],
          error: '',
          duration_ms: 12,
        },
        {
          index: 1,
          kind: 'eval',
          tier: 'execute',
          status: 'requires_approval',
          ran: false,
          requires_approval: true,
          value: null,
          console_errors: [],
          error: '',
          duration_ms: 0,
        },
        {
          index: 2,
          kind: 'eval',
          tier: 'diagnose',
          status: 'failed',
          ran: true,
          requires_approval: false,
          value: null,
          console_errors: ['TypeError: boom'],
          error: '执行失败',
          duration_ms: 20,
        },
      ],
    };
    render(<AISuggestionPanel report={REPORT} />);

    await user.click(screen.getByRole('button', { name: /试跑/ }));

    expect(screen.getByText('试跑结果')).toBeTruthy();
    expect(screen.getByText('实跑 2/3')).toBeTruthy();
    expect(screen.getByText('通过 1')).toBeTruthy();
    expect(screen.getByText('待确认 1')).toBeTruthy();
    expect(screen.getByText('失败 1')).toBeTruthy();
    expect(screen.getByText(/https:\/\/v\.test\/watch/)).toBeTruthy();
    expect(screen.getByText(/总耗时 32ms/)).toBeTruthy();
  });

  it('采纳成功后提示可在拾取模式中查看并测试动作', async () => {
    const user = userEvent.setup();
    seedSuggestion([
      {
        kind: 'eval',
        script: 'video.play()',
        mode: 'write',
        risk_tier: 'diagnose',
        reason: '播放',
      },
    ]);
    render(<AISuggestionPanel report={REPORT} />);

    await user.click(screen.getByRole('button', { name: /采纳候选 #0/ }));
    await user.type(screen.getByLabelText('候选 #0 采纳名称'), '播放视频');
    await user.click(screen.getByRole('button', { name: '确定' }));

    expect(h.adoptMutate).toHaveBeenCalledWith(expect.objectContaining({ name: '播放视频' }));
    expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('拾取'));
    expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('测试'));
  });

  it('采纳时默认选择当前站点专属作用域并提交给后端', async () => {
    const user = userEvent.setup();
    seedSuggestion([
      {
        kind: 'eval',
        script: 'video.play()',
        mode: 'write',
        risk_tier: 'diagnose',
        reason: '播放',
      },
    ]);
    render(<AISuggestionPanel report={REPORT} />);

    await user.click(screen.getByRole('button', { name: /采纳候选 #0/ }));

    const siteScope = screen.getByLabelText('当前站点专属') as HTMLInputElement;
    const globalScope = screen.getByLabelText('全局动作') as HTMLInputElement;
    expect(siteScope.checked).toBe(true);
    expect(siteScope.disabled).toBe(false);
    expect(globalScope.checked).toBe(false);

    await user.type(screen.getByLabelText('候选 #0 采纳名称'), '播放视频');
    await user.click(screen.getByRole('button', { name: '确定' }));

    expect(h.adoptMutate).toHaveBeenCalledWith(
      expect.objectContaining({ name: '播放视频', scope: 'site' }),
    );
  });

  it('采纳时用户可切换为全局动作作用域', async () => {
    const user = userEvent.setup();
    h.adoptSuccess = { ...h.adoptSuccess, scope: 'global', site_id: null };
    seedSuggestion([
      {
        kind: 'eval',
        script: 'video.play()',
        mode: 'write',
        risk_tier: 'diagnose',
        reason: '播放',
      },
    ]);
    render(<AISuggestionPanel report={REPORT} />);

    await user.click(screen.getByRole('button', { name: /采纳候选 #0/ }));
    await user.click(screen.getByLabelText('全局动作'));
    await user.type(screen.getByLabelText('候选 #0 采纳名称'), '播放视频');
    await user.click(screen.getByRole('button', { name: '确定' }));

    expect(h.adoptMutate).toHaveBeenCalledWith(
      expect.objectContaining({ name: '播放视频', scope: 'global' }),
    );
    expect(toast.success).toHaveBeenCalledWith(expect.stringContaining('全局常用'));
  });

  it('报告未关联站点时禁用站点专属并默认采纳为全局动作', async () => {
    const user = userEvent.setup();
    h.adoptSuccess = { ...h.adoptSuccess, scope: 'global', site_id: null };
    seedSuggestion([
      { kind: 'eval', script: 'probe()', mode: 'read', risk_tier: 'diagnose', reason: '探测' },
    ]);
    render(<AISuggestionPanel report={{ ...REPORT, site_id: null }} />);

    await user.click(screen.getByRole('button', { name: /采纳候选 #0/ }));

    const siteScope = screen.getByLabelText('当前站点专属') as HTMLInputElement;
    const globalScope = screen.getByLabelText('全局动作') as HTMLInputElement;
    expect(siteScope.disabled).toBe(true);
    expect(siteScope.checked).toBe(false);
    expect(globalScope.checked).toBe(true);

    await user.type(screen.getByLabelText('候选 #0 采纳名称'), '探测视频');
    await user.click(screen.getByRole('button', { name: '确定' }));

    expect(h.adoptMutate).toHaveBeenCalledWith(
      expect.objectContaining({ name: '探测视频', scope: 'global' }),
    );
  });

  it('候选长内容自动换行，避免撑破面板', () => {
    const longScript = `return "${'x'.repeat(160)}";`;
    seedSuggestion([{ kind: 'eval', script: longScript, mode: 'read', risk_tier: 'diagnose' }]);
    render(<AISuggestionPanel report={REPORT} />);

    const payload = screen.getByText(/\[read\] return/);
    expect(payload.className).toContain('whitespace-pre-wrap');
    expect(payload.className).toContain('break-words');
  });
});
