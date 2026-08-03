// @vitest-environment happy-dom
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { toast } from 'sonner';

import { DiagnosisReportsPage } from './DiagnosisReportsPage';
import type { DiagnosisReport } from '@/types';

const hooks = vi.hoisted(() => ({
  state: { data: undefined, isLoading: false, isError: false } as {
    data: { data: DiagnosisReport[]; total: number } | undefined;
    isLoading: boolean;
    isError: boolean;
  },
  deleteReport: vi.fn(),
  deleteReports: vi.fn(),
}));

vi.mock('@/hooks/use-diagnosis-reports', () => ({
  useDiagnosisReports: () => hooks.state,
  useDeleteDiagnosisReport: () => ({ mutateAsync: hooks.deleteReport, isPending: false }),
  useDeleteDiagnosisReports: () => ({ mutateAsync: hooks.deleteReports, isPending: false }),
}));

vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

// 面板另有独立测试；此处 stub 掉，避免其内部 useQuery 需 QueryClientProvider 干扰页面测试
vi.mock('@/components/features/diagnosis/AISuggestionPanel', () => ({
  AISuggestionPanel: () => null,
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('DiagnosisReportsPage', () => {
  it('shows empty state when there are no reports', () => {
    hooks.state = { data: { data: [], total: 0 }, isLoading: false, isError: false };
    render(<DiagnosisReportsPage />);
    expect(screen.getByText('暂无诊断报告')).toBeTruthy();
  });

  it('renders the list and shows the evidence bundle when a report is selected', async () => {
    const user = userEvent.setup();
    const reports: DiagnosisReport[] = [
      {
        id: 1,
        site_id: 7,
        page_url: 'https://example.com/a',
        archetype: 'shadow_dom',
        evidence: { shadow_present: true, page_url: 'https://example.com/a' },
        screenshot_path: null,
        created_at: '2026-07-21',
      },
    ];
    hooks.state = { data: { data: reports, total: 1 }, isLoading: false, isError: false };
    render(<DiagnosisReportsPage />);

    // 列表项按 archetype 显示中文标签
    expect(screen.getByText(/Shadow DOM\(B\)/)).toBeTruthy();
    // 未选中前不展示证据包内容
    expect(screen.queryByText(/shadow_present/)).toBeNull();

    await user.click(screen.getByRole('button', { name: '查看诊断报告 #1' }));

    // 选中后右侧展示证据包 JSON
    expect(screen.getByText(/shadow_present/)).toBeTruthy();
  });

  it('supports deleting a single diagnosis report from the list', async () => {
    const user = userEvent.setup();
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    hooks.deleteReport.mockResolvedValue(undefined);
    const reports: DiagnosisReport[] = [
      {
        id: 1,
        page_url: 'https://example.com/a',
        archetype: 'shadow_dom',
        evidence: {},
      },
    ];
    hooks.state = { data: { data: reports, total: 1 }, isLoading: false, isError: false };
    render(<DiagnosisReportsPage />);

    await user.click(screen.getByRole('button', { name: '删除诊断报告 #1' }));

    expect(window.confirm).toHaveBeenCalledWith('确定删除诊断报告 #1？此操作不可恢复。');
    expect(hooks.deleteReport).toHaveBeenCalledWith(1);
    expect(toast.success).toHaveBeenCalledWith('诊断报告已删除');
  });

  it('supports selecting reports and deleting them in bulk', async () => {
    const user = userEvent.setup();
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    hooks.deleteReports.mockResolvedValue({ requested: 2, deleted: 2 });
    const reports: DiagnosisReport[] = [
      { id: 1, page_url: 'https://example.com/a', archetype: 'shadow_dom', evidence: {} },
      { id: 2, page_url: 'https://example.com/b', archetype: 'overlay', evidence: {} },
    ];
    hooks.state = { data: { data: reports, total: 2 }, isLoading: false, isError: false };
    render(<DiagnosisReportsPage />);

    await user.click(screen.getByLabelText('选择诊断报告 #1'));
    await user.click(screen.getByLabelText('选择诊断报告 #2'));
    await user.click(screen.getByRole('button', { name: '批量删除所选报告' }));

    expect(window.confirm).toHaveBeenCalledWith('确定删除选中的 2 份诊断报告？此操作不可恢复。');
    expect(hooks.deleteReports).toHaveBeenCalledWith([1, 2]);
    expect(toast.success).toHaveBeenCalledWith('已删除 2 份诊断报告');
  });
});
