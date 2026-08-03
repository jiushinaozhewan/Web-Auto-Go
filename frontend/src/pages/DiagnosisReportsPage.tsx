/**
 * 诊断报告页（Phase 1 · §6）
 *
 * 展示页面形态分析与证据包（皇冠资产）。报告由拾取/执行侧诊断生成
 * （executor 接入为后续切片）；本页消费 /diagnosis-reports 展示与管理报告。
 * master-detail：左列表 + 右证据包；证据包已随列表返回，详情本地选取。
 */
import { useEffect, useState } from 'react';
import { AlertCircle, FileSearch, Loader2, Trash2 } from 'lucide-react';
import { toast } from 'sonner';

import apiClient from '@/lib/api-client';
import { AISuggestionPanel } from '@/components/features/diagnosis/AISuggestionPanel';
import {
  useDeleteDiagnosisReport,
  useDeleteDiagnosisReports,
  useDiagnosisReports,
} from '@/hooks/use-diagnosis-reports';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import type { DiagnosisReport } from '@/types';

const ARCHETYPE_LABELS: Record<string, string> = {
  native_video: '原生视频(A)',
  shadow_dom: 'Shadow DOM(B)',
  overlay: '遮罩(C)',
  iframe: 'iframe',
  canvas: 'canvas',
  spa: 'SPA',
  unknown: '未知',
};

function archetypeLabel(archetype?: string | null): string {
  if (!archetype) return '未知';
  return ARCHETYPE_LABELS[archetype] ?? archetype;
}

function getErrorMessage(error: unknown, fallback: string): string {
  if (error && typeof error === 'object' && 'response' in error) {
    const data = (error as { response?: { data?: { detail?: string } } }).response?.data;
    if (data?.detail) return data.detail;
  }
  return error instanceof Error ? error.message : fallback;
}

function ReportScreenshot({ reportId }: { reportId: number }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    // 截图端点挂 verify_api_key，<img> 裸 GET 无法带 header；改用 apiClient 拉 blob。
    let cancelled = false;
    let objectUrl: string | null = null;
    setUrl(null);
    setFailed(false);
    apiClient
      .get(`/diagnosis-reports/${reportId}/screenshot`, { responseType: 'blob' })
      .then((res) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(res.data as Blob);
        setUrl(objectUrl);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [reportId]);

  if (failed) return <span className="text-muted-foreground">（截图加载失败）</span>;
  if (!url) return <span className="text-muted-foreground">加载中…</span>;
  return <img src={url} alt="诊断截图" className="mt-1 max-h-[50vh] max-w-full rounded border" />;
}

function ReportDetail({ report }: { report: DiagnosisReport }) {
  return (
    <div className="min-w-0 space-y-3 rounded-lg border p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded bg-primary px-2 py-0.5 text-xs font-medium text-primary-foreground">
          {archetypeLabel(report.archetype)}
        </span>
        <span className="text-sm text-muted-foreground">#{report.id}</span>
        {report.created_at ? (
          <span className="text-xs text-muted-foreground">{report.created_at}</span>
        ) : null}
      </div>

      <div className="space-y-1 text-sm">
        <div>
          <span className="text-muted-foreground">页面 URL：</span>
          <span className="break-all">{report.page_url || '(无)'}</span>
        </div>
        {report.site_id != null ? (
          <div>
            <span className="text-muted-foreground">站点 ID：</span>
            {report.site_id}
          </div>
        ) : null}
        {report.screenshot_path ? (
          <div>
            <span className="text-muted-foreground">截图：</span>
            <ReportScreenshot reportId={report.id} />
          </div>
        ) : null}
      </div>

      <div>
        <div className="mb-1 text-sm font-medium">证据包</div>
        <pre className="max-h-[60vh] max-w-full overflow-auto whitespace-pre-wrap break-words rounded bg-muted p-3 text-xs">
          {JSON.stringify(report.evidence ?? {}, null, 2)}
        </pre>
      </div>

      {/* AI 建议候选（Phase 2 · §7 · 2C）：由本报告证据生成 → 试跑 → 采纳 */}
      <AISuggestionPanel report={report} />
    </div>
  );
}

export function DiagnosisReportsPage() {
  const { data, isLoading, isError } = useDiagnosisReports();
  const deleteReport = useDeleteDiagnosisReport();
  const deleteReports = useDeleteDiagnosisReports();
  const reports = data?.data ?? [];
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [selectedReportIds, setSelectedReportIds] = useState<Set<number>>(new Set());
  const selected = reports.find((item) => item.id === selectedId) ?? null;
  const selectedCount = selectedReportIds.size;

  useEffect(() => {
    const liveIds = new Set(reports.map((item) => item.id));
    setSelectedReportIds((prev) => {
      const kept = [...prev].filter((id) => liveIds.has(id));
      if (kept.length === prev.size && kept.every((id) => prev.has(id))) {
        return prev;
      }
      return new Set(kept);
    });
    if (selectedId != null && !liveIds.has(selectedId)) {
      setSelectedId(null);
    }
  }, [reports, selectedId]);

  const toggleReportSelection = (reportId: number, checked: boolean) => {
    setSelectedReportIds((prev) => {
      const next = new Set(prev);
      if (checked) next.add(reportId);
      else next.delete(reportId);
      return next;
    });
  };

  const removeReport = async (reportId: number) => {
    if (!window.confirm(`确定删除诊断报告 #${reportId}？此操作不可恢复。`)) return;
    try {
      await deleteReport.mutateAsync(reportId);
      setSelectedReportIds((prev) => {
        const next = new Set(prev);
        next.delete(reportId);
        return next;
      });
      if (selectedId === reportId) setSelectedId(null);
      toast.success('诊断报告已删除');
    } catch (error) {
      toast.error(getErrorMessage(error, '删除诊断报告失败'));
    }
  };

  const removeSelectedReports = async () => {
    const ids = [...selectedReportIds].sort((a, b) => a - b);
    if (ids.length === 0) return;
    if (!window.confirm(`确定删除选中的 ${ids.length} 份诊断报告？此操作不可恢复。`)) return;
    try {
      const resp = await deleteReports.mutateAsync(ids);
      if (selectedId != null && ids.includes(selectedId)) setSelectedId(null);
      setSelectedReportIds(new Set());
      toast.success(`已删除 ${resp.deleted} 份诊断报告`);
    } catch (error) {
      toast.error(getErrorMessage(error, '批量删除诊断报告失败'));
    }
  };

  return (
    <div className="p-4 md:p-6">
      <div className="mb-4 flex flex-wrap items-start gap-3">
        <div>
          <h2 className="text-2xl font-bold">诊断报告</h2>
          <p className="text-sm text-muted-foreground">
            页面形态分析与证据包。报告由拾取/执行诊断生成。
          </p>
        </div>
        {reports.length > 0 ? (
          <Button
            className="ml-auto"
            size="sm"
            variant="destructive"
            onClick={removeSelectedReports}
            disabled={selectedCount === 0 || deleteReports.isPending}
            aria-label="批量删除所选报告"
          >
            {deleteReports.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
            批量删除所选报告
            {selectedCount > 0 ? `（${selectedCount}）` : ''}
          </Button>
        ) : null}
      </div>

      {isLoading ? (
        <div className="flex items-center gap-2 text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          加载中…
        </div>
      ) : isError ? (
        <div className="flex items-center gap-2 text-destructive">
          <AlertCircle className="h-4 w-4" />
          加载诊断报告失败
        </div>
      ) : reports.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed py-16 text-muted-foreground">
          <FileSearch className="h-8 w-8" />
          <p>暂无诊断报告</p>
        </div>
      ) : (
        <div className="grid min-w-0 gap-4 md:grid-cols-[320px_1fr]">
          <ul className="min-w-0 space-y-1">
            {reports.map((item) => (
              <li key={item.id}>
                <div
                  className={cn(
                    'flex min-w-0 items-start gap-2 rounded-lg border p-2 text-sm transition-colors',
                    selectedId === item.id
                      ? 'border-primary bg-accent'
                      : 'hover:bg-accent hover:text-accent-foreground',
                  )}
                >
                  <input
                    className="mt-1"
                    type="checkbox"
                    checked={selectedReportIds.has(item.id)}
                    onChange={(event) => toggleReportSelection(item.id, event.target.checked)}
                    aria-label={`选择诊断报告 #${item.id}`}
                  />
                  <button
                    type="button"
                    aria-label={`查看诊断报告 #${item.id}`}
                    onClick={() => setSelectedId(item.id)}
                    className="min-w-0 flex-1 text-left"
                  >
                    <span className="block font-medium">
                      #{item.id} · {archetypeLabel(item.archetype)}
                    </span>
                    <span className="block w-full truncate text-xs text-muted-foreground">
                      {item.page_url || '(无 URL)'}
                    </span>
                  </button>
                  <Button
                    type="button"
                    size="icon"
                    variant="ghost"
                    className="h-8 w-8 shrink-0 text-destructive"
                    onClick={() => removeReport(item.id)}
                    disabled={deleteReport.isPending}
                    aria-label={`删除诊断报告 #${item.id}`}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              </li>
            ))}
          </ul>

          <div className="min-w-0">
            {selected ? (
              <ReportDetail report={selected} />
            ) : (
              <div className="flex h-full items-center justify-center rounded-lg border border-dashed py-16 text-sm text-muted-foreground">
                从左侧选择一份报告查看证据包
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
