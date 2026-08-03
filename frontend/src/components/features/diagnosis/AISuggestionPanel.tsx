/**
 * AI 建议候选面板（Phase 2 · §7 · 2C 前端）
 *
 * 挂在诊断报告详情下：拉该报告的候选集 → 无则「生成建议」→ 展示候选（tier/理由）
 * → 「试跑」批量 dry-run（execute 档勾选「已确认」才实跑）→ 按 status 呈现证据
 * → eval/action 候选「采纳」入动作库；selector 为 advisory，不作独立采纳。
 *
 * 皇冠不变量：候选的 risk_tier 由后端 action_risk 派生，本面板只读展示、绝不据 AI 自报判风险；
 * execute 档「试跑实跑 / 采纳」是否放行由后端强制，前端仅传递 approved 意图（§7 人在回路）。
 */
import { useEffect, useMemo, useState } from 'react';
import { AlertCircle, CheckCircle2, Loader2, Sparkles, XCircle } from 'lucide-react';
import { toast } from 'sonner';

import { Button } from '@/components/ui/button';
import {
  useAdoptCandidate,
  useDryRunSuggestion,
  useGenerateSuggestions,
  useReportSuggestions,
} from '@/hooks/use-ai-suggestions';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { cn } from '@/lib/utils';
import type { AICandidate, CustomAction, DiagnosisReport, DryRunCandidateResult } from '@/types';

// —— 从 axios 错误提取后端 detail（与动作页同款约定；此处内联避免跨文件重构） ——
function getErrorMessage(error: unknown, fallback: string): string {
  if (error && typeof error === 'object' && 'response' in error) {
    const data = (error as { response?: { data?: { detail?: string } } }).response?.data;
    if (data?.detail) return data.detail;
  }
  return error instanceof Error ? error.message : fallback;
}

const TIER_LABELS: Record<string, string> = {
  diagnose: '只读',
  try: '幂等',
  execute: '副作用',
  forbidden: '禁止',
};

const TIER_CLASSES: Record<string, string> = {
  diagnose: 'bg-emerald-100 text-emerald-700',
  try: 'bg-sky-100 text-sky-700',
  execute: 'bg-amber-100 text-amber-800',
  forbidden: 'bg-red-100 text-red-700',
};

const KIND_LABELS: Record<string, string> = {
  selector: '选择器',
  eval: '脚本',
  action: '动作',
};

const STATUS_LABELS: Record<string, string> = {
  passed: '通过',
  requires_approval: '待确认',
  blocked: '已拦截',
  unconvertible: '不可转换',
  failed: '失败',
};

const STATUS_CLASSES: Record<string, string> = {
  passed: 'bg-emerald-100 text-emerald-700',
  requires_approval: 'bg-amber-100 text-amber-800',
  blocked: 'bg-red-100 text-red-700',
  unconvertible: 'bg-muted text-muted-foreground',
  failed: 'bg-red-100 text-red-700',
};

function tierLabel(tier?: string): string {
  if (!tier) return '?';
  return TIER_LABELS[tier] ?? tier;
}

function kindLabel(kind?: string): string {
  if (!kind) return '?';
  return KIND_LABELS[kind] ?? kind;
}

/** 候选生效载荷的紧凑预览（按 kind 取对应字段）。 */
function candidatePayloadPreview(candidate: AICandidate): string {
  if (candidate.kind === 'selector') {
    return candidate.selector || '(空选择器)';
  }
  if (candidate.kind === 'eval') {
    const mode = candidate.mode ? `[${candidate.mode}] ` : '';
    return `${mode}${candidate.script || '(空脚本)'}`;
  }
  if (candidate.kind === 'action') {
    return JSON.stringify(candidate.action ?? {});
  }
  return '';
}

function buildDryRunSummary(results: DryRunCandidateResult[]) {
  return results.reduce(
    (summary, result) => {
      summary.total += 1;
      if (result.ran) summary.ran += 1;
      if (result.status === 'passed') summary.passed += 1;
      if (result.status === 'requires_approval') summary.requiresApproval += 1;
      if (result.status === 'failed') summary.failed += 1;
      if (result.status === 'blocked') summary.blocked += 1;
      if (result.status === 'unconvertible') summary.unconvertible += 1;
      summary.totalDuration += Number(result.duration_ms) || 0;
      return summary;
    },
    {
      total: 0,
      ran: 0,
      passed: 0,
      requiresApproval: 0,
      failed: 0,
      blocked: 0,
      unconvertible: 0,
      totalDuration: 0,
    },
  );
}

interface CandidateRowProps {
  candidate: AICandidate;
  index: number;
  suggestionId: number;
  result: DryRunCandidateResult | undefined;
  approved: boolean;
  onToggleApproved: (index: number, next: boolean) => void;
  onAdopted?: (action: CustomAction) => void;
  reportSiteId?: number | null;
}

function CandidateRow({
  candidate,
  index,
  suggestionId,
  result,
  approved,
  onToggleApproved,
  onAdopted,
  reportSiteId,
}: CandidateRowProps) {
  const adopt = useAdoptCandidate();
  const [adopting, setAdopting] = useState(false);
  const [name, setName] = useState('');
  const canUseSiteScope = typeof reportSiteId === 'number' && reportSiteId > 0;
  const defaultScope = canUseSiteScope ? 'site' : 'global';
  const [scope, setScope] = useState<'global' | 'site'>(defaultScope);

  const tier = candidate.risk_tier || result?.tier || '';
  const isSelector = candidate.kind === 'selector';
  const isExecute = tier === 'execute';

  useEffect(() => {
    setScope(defaultScope);
  }, [defaultScope, index, suggestionId]);

  const handleAdopt = () => {
    const trimmed = name.trim();
    if (!trimmed) {
      toast.error('请填写动作名称');
      return;
    }
    adopt.mutate(
      {
        suggestionId,
        index,
        name: trimmed,
        description: candidate.reason || null,
        approved: isExecute ? approved : false,
        scope,
      },
      {
        onSuccess: (created) => {
          const place = created?.scope === 'site' ? '当前站点动作' : '全局常用';
          toast.success(`已采纳为动作「${trimmed}」。可在拾取模式的「${place}」中直接测试效果。`);
          if (created) onAdopted?.(created);
          setAdopting(false);
          setName('');
        },
        onError: (error) => toast.error(getErrorMessage(error, '采纳失败')),
      },
    );
  };

  return (
    <li className="min-w-0 space-y-2 rounded-lg border p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-muted-foreground">#{index}</span>
        <span className="rounded bg-secondary px-1.5 py-0.5 text-xs">
          {kindLabel(candidate.kind)}
        </span>
        {tier ? (
          <span
            className={cn(
              'rounded px-1.5 py-0.5 text-xs',
              TIER_CLASSES[tier] ?? 'bg-muted text-muted-foreground',
            )}
          >
            {tierLabel(tier)}
          </span>
        ) : null}
        {typeof candidate.confidence === 'number' ? (
          <span className="text-xs text-muted-foreground">
            置信 {(candidate.confidence * 100).toFixed(0)}%
          </span>
        ) : null}
        {result ? (
          <span
            className={cn(
              'ml-auto rounded px-1.5 py-0.5 text-xs',
              STATUS_CLASSES[result.status] ?? 'bg-muted text-muted-foreground',
            )}
          >
            {STATUS_LABELS[result.status] ?? result.status}
          </span>
        ) : null}
      </div>

      {candidate.reason ? (
        <div className="break-words text-muted-foreground">{candidate.reason}</div>
      ) : null}

      <pre className="max-w-full overflow-auto whitespace-pre-wrap break-words rounded bg-muted p-2 text-xs">
        {candidatePayloadPreview(candidate)}
      </pre>

      {/* dry-run 证据：返回值 / 控制台错误 / 错误信息 */}
      {result?.ran ? (
        <div className="space-y-1 text-xs">
          <div>
            <span className="text-muted-foreground">返回值：</span>
            <span className="break-all">{JSON.stringify(result.value)}</span>
          </div>
          {result.error ? (
            <div className="break-words text-destructive">错误：{result.error}</div>
          ) : null}
          {result.console_errors.length > 0 ? (
            <div className="break-words text-destructive">
              控制台：{result.console_errors.join('；')}
            </div>
          ) : null}
          <div className="text-muted-foreground">耗时 {result.duration_ms}ms</div>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center gap-3">
        {isExecute ? (
          <label className="flex items-center gap-1.5 text-xs">
            <input
              type="checkbox"
              checked={approved}
              onChange={(e) => onToggleApproved(index, e.target.checked)}
              aria-label={`确认执行副作用候选 #${index}`}
            />
            已确认（execute 档试跑实跑/采纳需勾选）
          </label>
        ) : null}

        {isSelector ? (
          <span className="text-xs text-muted-foreground">
            选择器为建议项，请手动应用到目标动作
          </span>
        ) : adopting ? (
          <span className="flex min-w-0 flex-wrap items-center gap-2">
            <input
              className="h-8 min-w-0 rounded border px-2 text-xs"
              placeholder="动作名称"
              value={name}
              onChange={(e) => setName(e.target.value)}
              aria-label={`候选 #${index} 采纳名称`}
            />
            <span className="flex flex-wrap items-center gap-2 rounded border px-2 py-1 text-xs">
              <label className="flex items-center gap-1.5">
                <input
                  type="radio"
                  name={`candidate-${suggestionId}-${index}-scope`}
                  value="site"
                  checked={scope === 'site'}
                  disabled={!canUseSiteScope}
                  onChange={() => setScope('site')}
                />
                当前站点专属
              </label>
              <label className="flex items-center gap-1.5">
                <input
                  type="radio"
                  name={`candidate-${suggestionId}-${index}-scope`}
                  value="global"
                  checked={scope === 'global'}
                  onChange={() => setScope('global')}
                />
                全局动作
              </label>
              {!canUseSiteScope ? (
                <span className="text-muted-foreground">报告未关联站点</span>
              ) : null}
            </span>
            <Button size="sm" onClick={handleAdopt} disabled={adopt.isPending}>
              {adopt.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : '确定'}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setAdopting(false)}>
              取消
            </Button>
          </span>
        ) : (
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setScope(defaultScope);
              setAdopting(true);
            }}
            aria-label={`采纳候选 #${index}`}
          >
            采纳入动作库
          </Button>
        )}
      </div>
    </li>
  );
}

export function AISuggestionPanel({
  report,
  onAdopted,
}: {
  report: DiagnosisReport;
  onAdopted?: (action: CustomAction) => void;
}) {
  const { data, isLoading, isError } = useReportSuggestions(report.id);
  const generate = useGenerateSuggestions();
  const dryRun = useDryRunSuggestion();

  // 最新候选集在前（后端倒序）
  const latest = data?.data?.[0] ?? null;
  const candidates = latest?.candidates ?? [];

  const [approved, setApproved] = useState<Set<number>>(new Set());
  const [results, setResults] = useState<DryRunCandidateResult[] | null>(null);
  const [dryRunUrl, setDryRunUrl] = useState<string | null>(null);
  const [userPrompt, setUserPrompt] = useState('');
  const [externalAiAcknowledged, setExternalAiAcknowledged] = useState(false);

  // 切换报告 / 候选集时重置本地交互态，避免串档
  useEffect(() => {
    setApproved(new Set());
    setResults(null);
    setDryRunUrl(null);
    setUserPrompt('');
    setExternalAiAcknowledged(false);
  }, [report.id, latest?.id]);

  const dryRunSummary = useMemo(() => (results ? buildDryRunSummary(results) : null), [results]);

  const resultByIndex = useMemo(() => {
    const map = new Map<number, DryRunCandidateResult>();
    (results ?? []).forEach((r) => map.set(r.index, r));
    return map;
  }, [results]);

  const toggleApproved = (index: number, next: boolean) => {
    setApproved((prev) => {
      const set = new Set(prev);
      if (next) set.add(index);
      else set.delete(index);
      return set;
    });
  };

  const handleGenerate = () => {
    if (!externalAiAcknowledged) {
      toast.error('请先确认允许发送脱敏诊断证据');
      return;
    }
    generate.mutate(
      { reportId: report.id, userPrompt, externalAiAcknowledged },
      {
        onSuccess: () => {
          setResults(null);
          setDryRunUrl(null);
          setUserPrompt('');
          setExternalAiAcknowledged(false);
          toast.success('已生成 AI 建议候选');
        },
        onError: (error) => toast.error(getErrorMessage(error, '生成建议失败')),
      },
    );
  };

  const handleDryRun = () => {
    if (!latest) return;
    dryRun.mutate(
      { suggestionId: latest.id, body: { approved_indices: Array.from(approved) } },
      {
        onSuccess: (res) => {
          setResults(res.results);
          setDryRunUrl(res.url || report.page_url || null);
          toast.success('dry-run 完成');
        },
        onError: (error) => toast.error(getErrorMessage(error, 'dry-run 失败')),
      },
    );
  };

  return (
    <div className="min-w-0 space-y-3 rounded-lg border p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Sparkles className="h-4 w-4 text-primary" />
        <span className="text-sm font-medium">AI 建议候选</span>
        <div className="ml-auto flex items-center gap-2">
          <Button
            size="sm"
            variant="outline"
            onClick={handleGenerate}
            disabled={generate.isPending}
          >
            {generate.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
            {latest ? '重新生成' : '生成建议'}
          </Button>
          {latest ? (
            <Button
              size="sm"
              onClick={handleDryRun}
              disabled={dryRun.isPending || candidates.length === 0}
            >
              {dryRun.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
              试跑（dry-run）
            </Button>
          ) : null}
        </div>
      </div>

      <div className="space-y-1.5">
        <Label htmlFor={`ai-suggestion-goal-${report.id}`}>AI 建议动作目的</Label>
        <Textarea
          id={`ai-suggestion-goal-${report.id}`}
          value={userPrompt}
          onChange={(event) => setUserPrompt(event.target.value)}
          placeholder="描述你希望这个动作完成什么，例如：点击当前视频并开始播放"
          maxLength={2000}
          className="min-h-20 resize-y text-sm"
        />
        <p className="text-xs text-muted-foreground">
          先写清动作目的，再生成候选；AI 会结合诊断证据和你的目标给出建议。
        </p>
        <label className="flex items-start gap-2 text-xs text-muted-foreground">
          <input
            type="checkbox"
            checked={externalAiAcknowledged}
            onChange={(event) => setExternalAiAcknowledged(event.target.checked)}
            aria-label="确认发送脱敏诊断证据"
          />
          <span>允许将脱敏诊断证据发送给已配置的 AI 服务</span>
        </label>
      </div>

      {isLoading ? (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          加载候选…
        </div>
      ) : isError ? (
        <div className="flex items-center gap-2 text-sm text-destructive">
          <AlertCircle className="h-4 w-4" />
          加载 AI 建议失败
        </div>
      ) : !latest ? (
        <div className="flex flex-col items-center gap-2 rounded border border-dashed py-8 text-sm text-muted-foreground">
          <Sparkles className="h-6 w-6" />
          <p>暂无候选，点击「生成建议」由诊断证据生成</p>
        </div>
      ) : candidates.length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded border border-dashed py-8 text-sm text-muted-foreground">
          <AlertCircle className="h-6 w-6 text-amber-600" />
          <p>AI 返回内容未解析出可用候选，请重新生成或检查模型输出长度。</p>
        </div>
      ) : (
        <>
          <div className="text-xs text-muted-foreground">
            模型 {latest.model_name || latest.profile_id} · 候选 {candidates.length} 项
            {results ? (
              <span className="ml-2 inline-flex items-center gap-1 text-emerald-600">
                <CheckCircle2 className="h-3 w-3" />
                已试跑
              </span>
            ) : null}
          </div>
          {dryRunSummary ? (
            <div className="space-y-2 rounded-md border border-emerald-200 bg-emerald-50/60 p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                <span className="font-medium text-emerald-900">试跑结果</span>
                <span className="rounded bg-white px-2 py-0.5 text-xs text-muted-foreground">
                  实跑 {dryRunSummary.ran}/{dryRunSummary.total}
                </span>
                <span className="rounded bg-white px-2 py-0.5 text-xs text-emerald-700">
                  通过 {dryRunSummary.passed}
                </span>
                <span className="rounded bg-white px-2 py-0.5 text-xs text-amber-700">
                  待确认 {dryRunSummary.requiresApproval}
                </span>
                <span className="rounded bg-white px-2 py-0.5 text-xs text-red-700">
                  失败 {dryRunSummary.failed}
                </span>
                {dryRunSummary.blocked > 0 ? (
                  <span className="rounded bg-white px-2 py-0.5 text-xs text-red-700">
                    已拦截 {dryRunSummary.blocked}
                  </span>
                ) : null}
                {dryRunSummary.unconvertible > 0 ? (
                  <span className="rounded bg-white px-2 py-0.5 text-xs text-muted-foreground">
                    不可转换 {dryRunSummary.unconvertible}
                  </span>
                ) : null}
                <span className="rounded bg-white px-2 py-0.5 text-xs text-muted-foreground">
                  总耗时 {dryRunSummary.totalDuration}ms
                </span>
              </div>
              {dryRunUrl ? (
                <div className="break-all text-xs text-muted-foreground">目标 {dryRunUrl}</div>
              ) : null}
            </div>
          ) : null}
          <ul className="space-y-2">
            {candidates.map((candidate, index) => (
              <CandidateRow
                key={index}
                candidate={candidate}
                index={index}
                suggestionId={latest.id}
                result={resultByIndex.get(index)}
                approved={approved.has(index)}
                onToggleApproved={toggleApproved}
                onAdopted={onAdopted}
                reportSiteId={report.site_id}
              />
            ))}
          </ul>
          {results && results.every((r) => !r.ran && r.status === 'requires_approval') ? (
            <div className="flex items-center gap-2 text-xs text-amber-700">
              <XCircle className="h-3 w-3" />
              全部候选为 execute 档待确认——勾选「已确认」后再试跑方会实跑
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
