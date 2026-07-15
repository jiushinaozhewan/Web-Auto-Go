/**
 * 元素拾取对话框（严格对齐原版功能，采用新版 UI 外观）
 *
 * 功能点（对齐原版 SimpleSitesPage）：
 * - 点击“拾取”后立即启动 SSE（/api/sites/{id}/pick/stream）并打开日志面板
 * - 展示最后一次 pick_result（窗口信息/selector/tag/text）
 * - 展示“动作名称（可选）”输入框
 * - 展示 suggested_actions，并可一键追加到该站点 actions
 *   - 若动作类型为 extract：立即在面板中预览提取值（使用 pickResult.text）并保留 pickResult
 *   - 否则：添加成功后清除 pickResult（等待下一次拾取）
 * - 展示 log_id / status / 最后一次执行结果（预览）/ trace & screenshot 下载
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { MousePointer } from 'lucide-react';
import { toast } from 'sonner';
import type { Action, CaptchaSolveResponsePayload, CaptchaStrategyInfo, Site } from '@/types';
import { usePickStream } from '@/hooks/use-execution';
import { useCaptchaStrategies, useCaptchaTest } from '@/hooks/use-captcha';
import apiClient from '@/lib/api-client';
import { CAPTCHA_ACTION_TIMEOUT_MS } from '@/lib/action-defaults';
import { applyPickedFillValue, hasFillAction } from '@/lib/pick-actions';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Separator } from '@/components/ui/separator';
import { Switch } from '@/components/ui/switch';

export interface PickDialogProps {
  open: boolean;
  site: Site | null;
  onOpenChange: (open: boolean) => void;
  onAppendAction: (siteId: number, action: Action) => Promise<void>;
}

type PickPreview = { label: string; value: string; at: string };

const MAX_PICK_MINUTES = 120;
const ACTION_TEST_TIMEOUT_MS = 12000;

export type CaptchaStrategySelectionSource = 'none' | 'auto' | 'site_preferred' | 'user';

export function resolveCaptchaStrategySelection({
  currentId,
  source,
  preferredId,
  options,
}: {
  currentId: string;
  source: CaptchaStrategySelectionSource;
  preferredId: string;
  options: CaptchaStrategyInfo[];
}): { id: string; source: CaptchaStrategySelectionSource } {
  const sitePreferred = options.find((item) => item.id === preferredId);
  const hasCurrent = Boolean(currentId && options.some((item) => item.id === currentId));

  if (sitePreferred && source !== 'user' && currentId !== sitePreferred.id) {
    return { id: sitePreferred.id, source: 'site_preferred' };
  }

  if (hasCurrent) {
    return {
      id: currentId,
      source:
        source === 'none' && currentId === sitePreferred?.id
          ? 'site_preferred'
          : source === 'none'
            ? 'auto'
            : source,
    };
  }

  if (sitePreferred && source !== 'user') {
    return { id: sitePreferred.id, source: 'site_preferred' };
  }

  const fallback = options.find((item) => item.id !== 'manual-review') || options[0];
  return fallback ? { id: fallback.id, source: 'auto' } : { id: '', source: 'none' };
}

function formatStatusText(status: string) {
  if (status === 'success') return 'success';
  if (status === 'cancelled') return 'cancelled';
  return status || 'error';
}

function formatBytes(value: unknown): string {
  const size = Number(value);
  if (!Number.isFinite(size) || size < 0) return '';
  if (size < 1024) return `${size} bytes`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}

function formatDownloadResult(download: any): string {
  if (!download || typeof download !== 'object') return '';
  const filename = String(download.filename || download.suggested_filename || '').trim();
  if (!filename) return '';
  const sizeText = formatBytes(download.size);
  return sizeText ? `，下载 ${filename}（${sizeText}）` : `，下载 ${filename}`;
}

function formatNativePrintSaveResult(result: any): string {
  if (!result || typeof result !== 'object' || result.type !== 'native_print_save') return '';
  const filename = String(result.filename || result.value || '').trim();
  return filename ? `，已处理系统保存窗口 ${filename}` : '，已处理系统保存窗口';
}

function formatActionExecutionResult(responseData: any): string {
  const result = responseData?.download || responseData?.execution_result;
  return formatNativePrintSaveResult(result) || formatDownloadResult(result);
}

function actionResultDownloadUrl(responseData: any): string {
  const result = responseData?.download || responseData?.execution_result;
  const raw = result && typeof result === 'object' ? String(result.url || '').trim() : '';
  return raw;
}

function pickedActionLabel(action: any): string {
  return (
    action?.action_name ||
    (action?.type === 'wait' && '等待元素') ||
    (action?.type === 'click' &&
      (action?.native_print_save
        ? '点击打印并本地保存'
        : action?.expect_download
          ? '点击并下载'
          : '点击')) ||
    (action?.type === 'fill' && '填充') ||
    (action?.type === 'extract' && '提取结果') ||
    (action?.type === 'drag' && `拖动 (${action?.offset_x || 0}, ${action?.offset_y || 0})`) ||
    (action?.type === 'print' && (action?.native_print_save ? 'window.print 并本地保存' : '打印')) ||
    (action?.type ? `添加：${action.type}` : '添加')
  );
}

function visiblePickedActions(pickResult: any): any[] {
  const actions = Array.isArray(pickResult?.suggested_actions) ? pickResult.suggested_actions : [];
  if (pickResult?.selector !== '__window_print__') return actions;
  return actions.filter((action: any) => action?.type !== 'print' || action?.native_print_save);
}

function resolveApiOrigin(): string {
  // 复用与 api-client 相同的判断逻辑（仅用于拼接 artifacts 绝对链接）
  const raw = (import.meta.env.VITE_API_BASE_URL || '').toString().trim();
  const isTauri =
    typeof window !== 'undefined' &&
    typeof window.location !== 'undefined' &&
    window.location.protocol === 'tauri:';

  const base = !raw ? (isTauri ? 'http://127.0.0.1:8000/api' : '/api') : raw.replace(/\/$/, '');
  // base 形如 http://127.0.0.1:8000/api
  return base.replace(/\/api$/i, '');
}

function withApiKey(url: string): string {
  const key = (import.meta.env.VITE_API_KEY || '').toString().trim();
  if (!key) return url;
  const sep = url.includes('?') ? '&' : '?';
  return `${url}${sep}api_key=${encodeURIComponent(key)}`;
}

function toAbsoluteUrl(pathOrUrl: string): string {
  const raw = (pathOrUrl || '').toString().trim();
  if (!raw) return raw;
  if (/^https?:\/\//i.test(raw) || raw.startsWith('tauri://')) return raw;

  const origin = resolveApiOrigin();
  if (raw.startsWith('/')) return `${origin}${raw}`;
  return `${origin}/${raw}`;
}

export function PickDialog({ open, site, onOpenChange, onAppendAction }: PickDialogProps) {
  const siteId = site?.id ?? 0;
  const pick = usePickStream(siteId);
  const { data: captchaStrategiesData, isLoading: strategiesLoading } = useCaptchaStrategies();
  const captchaTest = useCaptchaTest();
  const strategyOptions: CaptchaStrategyInfo[] = useMemo(
    () => captchaStrategiesData ?? [],
    [captchaStrategiesData],
  );
  const preferredCaptchaStrategyId = site?.preferred_captcha_strategy_id || '';

  const endRef = useRef(false);
  const actionTestAbortRef = useRef<AbortController | null>(null);

  // 原版状态：动作名称、提取预览、最后一次“执行结果”展示
  const [pickedActionName, setPickedActionName] = useState('');
  const [pickedFillValue, setPickedFillValue] = useState('');
  const [pickPreview, setPickPreview] = useState<PickPreview | null>(null);
  const [switchToPopup, setSwitchToPopup] = useState(false);
  const [liveExecutionResult, setLiveExecutionResult] = useState<
    { label?: string; value?: string; extracted_at?: string } | null
  >(null);
  const [selectedStrategyId, setSelectedStrategyId] = useState('');
  const [fallbackStrategiesInput, setFallbackStrategiesInput] = useState('');
  const [captchaSaveKey, setCaptchaSaveKey] = useState('captcha_text');
  const [allowManualCaptcha, setAllowManualCaptcha] = useState(true);
  const [strategyTestResults, setStrategyTestResults] = useState<
    Record<string, CaptchaSolveResponsePayload>
  >({});
  const [testingStrategyId, setTestingStrategyId] = useState<string | null>(null);
  const [testingActionIndex, setTestingActionIndex] = useState<number | null>(null);
  const [actionTestResults, setActionTestResults] = useState<
    Record<number, { status: 'success' | 'error'; message: string; downloadUrl?: string }>
  >({});
  const [actionTestDurations, setActionTestDurations] = useState<Record<number, number>>({});
  const [strategySelectionSource, setStrategySelectionSource] =
    useState<CaptchaStrategySelectionSource>('none');

  // 原版：可清除 pickResult（例如添加 click/fill/wait 后）
  const [localPickResult, setLocalPickResult] = useState<any>(null);

  const status = pick.result?.status || null;
  const message = pick.result?.message || null;
  const artifacts = (pick.result?.artifacts || {}) as Record<string, string>;
  const logId = pick.logId ?? (typeof pick.result?.log_id === 'number' ? pick.result?.log_id : null);
  const pickImageData = useMemo(() => {
    if (!localPickResult) return '';
    const raw =
      (localPickResult.image_src || localPickResult.imageSrc || localPickResult.image || '')?.toString() ??
      '';
    return raw.trim();
  }, [localPickResult]);

  const statusPill = useMemo(() => {
    const s = status || '';
    const base = 'inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium';
    if (s === 'success') return `${base} bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-300`;
    if (s === 'cancelled') return `${base} bg-orange-100 text-orange-800 dark:bg-orange-950 dark:text-orange-300`;
    if (!s) return `${base} bg-muted text-muted-foreground`;
    return `${base} bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300`;
  }, [status]);

  const endPick = useCallback(
    async (opts?: { closeDialog?: boolean; reason?: string }) => {
      if (!siteId) return;
      if (endRef.current) return;
      endRef.current = true;

      try {
        await apiClient.post(`/sites/${siteId}/cancel`);
        if (opts?.reason) toast.message(opts.reason);
      } catch (e: any) {
        // 取消请求失败也要尽量断开 SSE，避免 UI 卡住
        const msg = e?.response?.data?.detail || e?.message || null;
        if (msg) toast.message(`结束拾取：${msg}`);
      } finally {
        pick.disconnect();
      }

      if (opts?.closeDialog !== false) {
        onOpenChange(false);
      }
    },
    [onOpenChange, pick, siteId],
  );

  const startPick = useCallback(() => {
    if (!siteId) return;

    endRef.current = false;
    toast.message('元素拾取模式启动中...', { duration: 1500 });
    pick.connect(MAX_PICK_MINUTES * 60 * 1000);
  }, [pick, siteId]);

  // 打开即启动（对齐原版：点击“拾取”就开始）
  useEffect(() => {
    if (!open) return;
    if (!siteId) return;

    endRef.current = false;
    setPickedActionName('');
    setPickedFillValue('');
    setPickPreview(null);
    setLiveExecutionResult(null);
    setLocalPickResult(null);
    setSwitchToPopup(false);
    setSelectedStrategyId(preferredCaptchaStrategyId);
    setStrategySelectionSource(preferredCaptchaStrategyId ? 'site_preferred' : 'none');
    setFallbackStrategiesInput('');
    setStrategyTestResults({});
    setCaptchaSaveKey('captcha_text');
    setAllowManualCaptcha(true);
    setActionTestResults({});
    setActionTestDurations({});
    setTestingActionIndex(null);

    startPick();

    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, preferredCaptchaStrategyId, siteId]);

  // 同步 pick_result 到本地状态（便于“添加后清空”不影响 hook 内部）
  useEffect(() => {
    if (pick.pickResult) {
      setLocalPickResult(pick.pickResult as any);
      setPickedActionName('');
      setPickedFillValue('');
      setSwitchToPopup(false);
      setStrategyTestResults({});
      setFallbackStrategiesInput('');
      setCaptchaSaveKey('captcha_text');
      setAllowManualCaptcha(true);
      setSelectedStrategyId(preferredCaptchaStrategyId);
      setStrategySelectionSource(preferredCaptchaStrategyId ? 'site_preferred' : 'none');
      setActionTestResults({});
      setActionTestDurations({});
      setTestingActionIndex(null);
    }
  }, [pick.pickResult, preferredCaptchaStrategyId]);

  const buildPickedAction = useCallback(
    (action: any): Action => {
      const name = (pickedActionName || '').trim();
      const actionWithFillValue = applyPickedFillValue(action, pickedFillValue);
      let actionToUse = name
        ? { ...actionWithFillValue, action_name: name }
        : actionWithFillValue;

      if (switchToPopup && actionToUse?.type === 'click' && actionToUse.switch_to_popup !== true) {
        actionToUse = { ...actionToUse, switch_to_popup: true };
      }

      return actionToUse as Action;
    },
    [pickedActionName, pickedFillValue, switchToPopup],
  );

  // 关闭时断开连接
  useEffect(() => {
    if (!open) {
      actionTestAbortRef.current?.abort();
      actionTestAbortRef.current = null;
      pick.disconnect();
    }
  }, [open, pick]);

  useEffect(() => {
    return () => {
      actionTestAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!strategyOptions.length) return;
    const next = resolveCaptchaStrategySelection({
      currentId: selectedStrategyId,
      source: strategySelectionSource,
      preferredId: preferredCaptchaStrategyId,
      options: strategyOptions,
    });
    if (next.id !== selectedStrategyId) setSelectedStrategyId(next.id);
    if (next.source !== strategySelectionSource) setStrategySelectionSource(next.source);
  }, [preferredCaptchaStrategyId, strategyOptions, selectedStrategyId, strategySelectionSource]);

  const handleAddPickedAction = async (action: any, index: number) => {
    if (!siteId) return;
    if (!localPickResult) return;

    try {
      const testedDuration = actionTestDurations[index];
      const actionToAdd =
        Number.isFinite(testedDuration) && testedDuration >= 0
          ? (() => {
              const builtAction = buildPickedAction(action);
              const baseTimeout = Number(builtAction.timeout);
              return {
                ...builtAction,
                timeout: Math.max(
                  Number.isFinite(baseTimeout) ? baseTimeout : 0,
                  Math.ceil(testedDuration) + 2000,
                ),
              };
            })()
          : buildPickedAction(action);
      await onAppendAction(siteId, actionToAdd as Action);
      toast.success('操作已添加到动作列表');

      // 原版逻辑：extract 立即预览；其他动作清除 pickResult
      if (actionToAdd?.type === 'extract') {
        const at = new Date().toLocaleString('zh-CN');
        const label = (actionToAdd?.result_label || '执行结果').toString();
        const value = (localPickResult?.text || '').toString();
        setPickPreview({ label, value, at });
        setLiveExecutionResult({ label, value, extracted_at: at });
      } else {
        setLocalPickResult(null);
      }
      setPickedActionName('');
      setPickedFillValue('');
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || '添加操作失败');
    }
  };

  const cancelActionTest = useCallback(() => {
    actionTestAbortRef.current?.abort();
  }, []);

  const handleTestPickedAction = async (action: any, index: number) => {
    if (!siteId) {
      toast.error('请先选择站点');
      return;
    }
    if (!localPickResult) {
      toast.error('请先拾取目标元素');
      return;
    }

    actionTestAbortRef.current?.abort();

    const actionToTest = {
      ...buildPickedAction(action),
      test_timeout: ACTION_TEST_TIMEOUT_MS,
    };
    const controller = new AbortController();
    let timedOut = false;
    const timeoutId = window.setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, ACTION_TEST_TIMEOUT_MS);

    actionTestAbortRef.current = controller;
    setTestingActionIndex(index);
    setActionTestDurations((prev) => {
      const next = { ...prev };
      delete next[index];
      return next;
    });
    setActionTestResults((prev) => ({
      ...prev,
      [index]: { status: 'success', message: '动作测试中…' },
    }));

    try {
      const response = await apiClient.post(
        `/sites/${siteId}/pick/test-action`,
        {
          action: actionToTest,
        },
        {
          signal: controller.signal,
          timeout: ACTION_TEST_TIMEOUT_MS + 1000,
        },
      );
      const durationMs = Number(response.data?.duration_ms);
      const baseTimeout = Number(actionToTest.timeout);
      const timeoutMs = Number.isFinite(durationMs)
        ? Math.max(Number.isFinite(baseTimeout) ? baseTimeout : 0, Math.ceil(durationMs) + 2000)
        : null;
      const messageText =
        timeoutMs !== null
          ? `${response.data?.message || '动作测试成功'}，耗时 ${Math.ceil(durationMs)}ms，添加时耗时 ${timeoutMs}ms${formatActionExecutionResult(response.data)}`
          : `${response.data?.message || '动作测试成功'}${formatActionExecutionResult(response.data)}`;
      if (timeoutMs !== null) {
        setActionTestDurations((prev) => ({
          ...prev,
          [index]: Math.ceil(durationMs),
        }));
      }
      setActionTestResults((prev) => ({
        ...prev,
        [index]: {
          status: 'success',
          message: messageText,
          downloadUrl: actionResultDownloadUrl(response.data),
        },
      }));
      toast.success(messageText);
    } catch (error: any) {
      const canceled =
        controller.signal.aborted ||
        error?.code === 'ERR_CANCELED' ||
        error?.name === 'CanceledError';
      const detail = error?.response?.data?.detail;
      const messageText = canceled
        ? timedOut
          ? `动作测试超过 ${Math.round(ACTION_TEST_TIMEOUT_MS / 1000)} 秒，已停止等待，页面可继续操作`
          : '动作测试已取消'
        : (typeof detail === 'string' && detail) || error?.message || '动作测试失败';
      setActionTestResults((prev) => ({
        ...prev,
        [index]: { status: 'error', message: messageText },
      }));
      setActionTestDurations((prev) => {
        const next = { ...prev };
        delete next[index];
        return next;
      });
      if (canceled && !timedOut) {
        toast.message(messageText);
      } else {
        toast.error(messageText);
      }
    } finally {
      window.clearTimeout(timeoutId);
      if (actionTestAbortRef.current === controller) {
        actionTestAbortRef.current = null;
      }
      setTestingActionIndex((current) => (current === index ? null : current));
    }
  };

  const fallbackList = useMemo(
    () =>
      fallbackStrategiesInput
        .split(',')
        .map((id) => id.trim())
        .filter((id) => id && id !== selectedStrategyId),
    [fallbackStrategiesInput, selectedStrategyId],
  );

  const handleTestStrategy = useCallback(
    async (strategyId: string) => {
      if (!pickImageData) {
        toast.error('当前拾取的元素没有可用的图片数据');
        return;
      }
      setTestingStrategyId(strategyId);
      try {
        const payload = {
          base64: pickImageData,
          metadata: {
            captcha_type: localPickResult?.tag === 'img' ? 'text' : undefined,
            site_id: site?.id ?? 0,
            action_id: null,
            dom_hints: localPickResult?.selector
              ? { selector: String(localPickResult.selector) }
              : undefined,
          },
          preferred_strategy: strategyId,
          fallback_strategies: [],
          allow_manual: false,
        };
        const response = await captchaTest.mutateAsync(payload);
        setStrategyTestResults((prev) => ({ ...prev, [strategyId]: response }));
        if (response.success) {
          setSelectedStrategyId(strategyId);
          setStrategySelectionSource('user');
          toast.success(
            `策略 ${strategyId} 识别成功：${response.result_text || '（无文本结果）'}`,
          );
        } else {
          toast.error(`策略 ${strategyId} 识别失败：${response.error || '未知错误'}`);
        }
      } catch (error: any) {
        const detail = error?.response?.data?.detail;
        const errors = Array.isArray(detail?.errors) ? detail.errors.filter(Boolean) : [];
        const msg =
          (typeof detail === 'string' && detail) ||
          (typeof detail?.error === 'string' && detail.error) ||
          (errors.length ? errors.join('\n') : '') ||
          detail?.message ||
          error?.message ||
          '识别策略测试失败';
        toast.error(msg || '识别策略测试失败');
      } finally {
        setTestingStrategyId(null);
      }
    },
    [captchaTest, localPickResult, pickImageData, site?.id],
  );

  const handleAddCaptchaAction = useCallback(async () => {
    if (!siteId) {
      toast.error('请先选择站点');
      return;
    }
    if (!localPickResult?.selector) {
      toast.error('请先拾取目标验证码元素');
      return;
    }
    if (!selectedStrategyId) {
      toast.error('请选择主策略');
      return;
    }
    const attribute = 'screenshot';
    const frameSource = {
      ...(localPickResult.frame_url ? { frame_url: String(localPickResult.frame_url) } : {}),
      ...(localPickResult.frame_name ? { frame_name: String(localPickResult.frame_name) } : {}),
      ...(typeof localPickResult.frame_index === 'number'
        ? { frame_index: localPickResult.frame_index }
        : {}),
    };
    const actionPayload: Action = {
      type: 'solve_captcha',
      action_name: pickedActionName || undefined,
      timeout: CAPTCHA_ACTION_TIMEOUT_MS,
      source: {
        mode: 'dom',
        selector: localPickResult.selector,
        ...frameSource,
        attribute,
        captcha_type: 'text',
      },
      strategy_id: selectedStrategyId,
      fallback_strategies: fallbackList,
      save_as: captchaSaveKey || 'captcha_text',
      allow_manual: allowManualCaptcha,
    };

    try {
      await onAppendAction(siteId, actionPayload as Action);
      toast.success('验证码识别动作已添加');
      setPickedActionName('');
    } catch (error: any) {
      toast.error(error?.response?.data?.detail || '添加验证码识别动作失败');
    }
  }, [
    allowManualCaptcha,
    captchaSaveKey,
    fallbackList,
    localPickResult,
    onAppendAction,
    pickedActionName,
    selectedStrategyId,
    siteId,
  ]);

  // done 时提示（对齐原版：success/warn/error）
  useEffect(() => {
    if (!pick.result) return;
    const s = pick.result.status;
    if (s === 'success') toast.success('拾取结束');
    else if (s === 'cancelled') toast.message('拾取已取消');
    else toast.error(`拾取失败: ${pick.result.message || '未知错误'}`);
  }, [pick.result]);

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          void endPick({ closeDialog: true });
          return;
        }
        onOpenChange(next);
      }}
    >
      <DialogContent className="max-w-4xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="inline-flex items-center gap-2">
            <MousePointer className="h-4 w-4" />
            实时执行日志（可视化调试）
          </DialogTitle>
          <DialogDescription>
            元素拾取模式：浏览器窗口会在运行后端的本机打开，按住 Alt 单击页面元素生成选择器与动作建议。
          </DialogDescription>
        </DialogHeader>

        {/* 拾取结果和操作选择面板（对齐原版） */}
        {localPickResult && (
          <div className="rounded-md border p-4 mb-4">
            <div className="font-medium mb-3">🎯 最后选择的元素：</div>

            {localPickResult.window?.url ? (
              <div className="text-xs text-muted-foreground mb-2">
                <div>
                  <span className="font-medium">窗口:</span> #{localPickResult.window?.no ?? '-'}{' '}
                  {localPickResult.window?.title ? `· ${localPickResult.window.title}` : ''}
                </div>
                <div className="break-all">
                  <span className="font-medium">URL:</span>{' '}
                  <code className="rounded bg-muted px-1 py-0.5">{localPickResult.window.url}</code>
                </div>
                {localPickResult.frame_url ? (
                  <div className="break-all">
                    <span className="font-medium">Frame:</span>{' '}
                    <code className="rounded bg-muted px-1 py-0.5">
                      #{localPickResult.frame_index ?? '-'} {localPickResult.frame_name || ''}{' '}
                      {localPickResult.frame_url}
                    </code>
                  </div>
                ) : null}
              </div>
            ) : null}

            <div className="rounded bg-muted p-3 text-sm mb-3">
              <div className="break-all">
                <span className="font-medium">选择器:</span>{' '}
                <code>{localPickResult.selector}</code>
              </div>
              <div>
                <span className="font-medium">标签:</span> {localPickResult.tag}
              </div>
              {localPickResult.is_drag && (
                <div>
                  <span className="font-medium">拖动偏移:</span>{' '}
                  ({localPickResult.offset_x || 0}, {localPickResult.offset_y || 0}) px
                </div>
              )}
              {localPickResult.text ? (
                <div className="break-all">
                  <span className="font-medium">文本:</span> {String(localPickResult.text)}
                </div>
              ) : null}
            </div>

            {pickPreview && (
              <div className="rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-blue-900 dark:border-blue-900 dark:bg-blue-950/40 dark:text-blue-200 mb-3">
                {pickPreview.label}（{pickPreview.at}）：{pickPreview.value || '（空）'}
              </div>
            )}

            <div className="text-sm font-medium mb-2">可用操作：</div>

            <div className="mb-3">
              <Input
                value={pickedActionName}
                onChange={(e) => setPickedActionName(e.target.value)}
                placeholder="动作名称（可选），例如：提取余额 / 点击“继续”"
              />
            </div>

            {hasFillAction(visiblePickedActions(localPickResult)) && (
              <div className="mb-3 space-y-1">
                <div className="text-sm font-medium">填充值</div>
                <Input
                  value={pickedFillValue}
                  onChange={(e) => setPickedFillValue(e.target.value)}
                  placeholder="留空则使用建议变量，例如 ${username}"
                />
              </div>
            )}

            <div className="flex items-center justify-between gap-3 mb-3">
              <div className="text-sm">
                点击后切换到新窗口
                <div className="text-xs text-muted-foreground">
                  仅对“点击”动作生效：适用于点击后会弹出登录窗口/授权页的场景
                </div>
              </div>
              <Switch checked={switchToPopup} onCheckedChange={setSwitchToPopup} />
            </div>

            <div className="flex flex-wrap gap-2">
              {visiblePickedActions(localPickResult).map((action: any, idx: number) => (
                <div key={idx} className="flex flex-wrap items-center gap-2 rounded-md border p-2">
                  <Button onClick={() => handleAddPickedAction(action, idx)}>
                    {pickedActionLabel(action)}
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => handleTestPickedAction(action, idx)}
                    disabled={testingActionIndex === idx || !pick.isConnected}
                  >
                    {testingActionIndex === idx ? '测试中…' : `测试 ${pickedActionLabel(action)}`}
                  </Button>
                  {testingActionIndex === idx ? (
                    <Button type="button" variant="outline" onClick={cancelActionTest}>
                      取消测试
                    </Button>
                  ) : null}
                  {actionTestResults[idx] ? (
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`text-xs ${
                          actionTestResults[idx].status === 'success'
                            ? 'text-green-600'
                            : 'text-red-500'
                        }`}
                      >
                        {actionTestResults[idx].message}
                      </span>
                      {actionTestResults[idx].downloadUrl ? (
                        <Button asChild size="sm" variant="outline">
                          <a
                            href={withApiKey(toAbsoluteUrl(actionTestResults[idx].downloadUrl || ''))}
                            target="_blank"
                            rel="noreferrer"
                          >
                            下载 PDF
                          </a>
                        </Button>
                      ) : null}
                    </div>
                  ) : null}
                </div>
              ))}
            </div>

            {pickImageData ? (
              <div className="mt-4 w-full max-w-3xl space-y-3 rounded-md border border-blue-200 bg-blue-50/60 p-3 dark:border-blue-900 dark:bg-blue-950/30">
                <div className="font-medium">验证码识别策略</div>
                <div className="flex flex-col gap-3">
                  <div className="flex flex-col items-center gap-2">
                    <img
                      src={pickImageData}
                      alt="captcha preview"
                      className="max-h-32 rounded border bg-white object-contain p-1"
                    />
                    <span className="text-xs text-muted-foreground">当前拾取的验证码</span>
                  </div>
                  {strategiesLoading ? (
                    <div className="text-sm text-muted-foreground">策略列表加载中…</div>
                  ) : strategyOptions.length === 0 ? (
                    <div className="text-sm text-muted-foreground">暂无可用策略，请检查配置</div>
                  ) : (
                    <div className="flex flex-col gap-3">
                      {strategyOptions.map((strategy: CaptchaStrategyInfo) => (
                        <div
                          key={strategy.id}
                          className={`w-full rounded-md border bg-white/60 p-3 text-sm dark:bg-slate-950/30 ${
                            selectedStrategyId === strategy.id ? 'border-blue-400' : ''
                          }`}
                        >
                          <div className="flex flex-wrap items-center gap-3">
                            <div className="min-w-0 flex-1 break-words">
                              <div className="font-medium">{strategy.name}</div>
                              {strategy.description ? (
                                <p className="text-xs text-muted-foreground">{strategy.description}</p>
                              ) : null}
                              {strategyTestResults[strategy.id] ? (
                                <p
                                  className={`text-xs ${
                                    strategyTestResults[strategy.id].success
                                      ? 'text-green-600'
                                      : 'text-red-500'
                                  }`}
                                >
                                  {strategyTestResults[strategy.id].success
                                    ? `识别成功：${
                                        strategyTestResults[strategy.id].result_text || '（无文本）'
                                      }`
                                    : `失败：${
                                        strategyTestResults[strategy.id].error || '未知错误'
                                      }`}
                                </p>
                              ) : null}
                            </div>
                            <div className="flex flex-col gap-2 sm:flex-row">
                              <Button
                                size="sm"
                                className="w-full sm:w-auto"
                                variant="outline"
                                disabled={
                                  !pickImageData ||
                                  (captchaTest.isPending && testingStrategyId === strategy.id)
                                }
                                onClick={() => handleTestStrategy(strategy.id)}
                              >
                                {captchaTest.isPending && testingStrategyId === strategy.id
                                  ? '测试中…'
                                  : '测试'}
                              </Button>
                              <Button
                                size="sm"
                                className="w-full sm:w-auto"
                                variant={selectedStrategyId === strategy.id ? 'default' : 'outline'}
                                onClick={() => {
                                  setSelectedStrategyId(strategy.id);
                                  setStrategySelectionSource('user');
                                }}
                              >
                                {selectedStrategyId === strategy.id ? '已选择' : '设为主策略'}
                              </Button>
                            </div>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
                <div className="grid gap-3 md:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-xs text-muted-foreground">
                      备用策略（逗号分隔）
                    </label>
                    <Input
                      value={fallbackStrategiesInput}
                      onChange={(e) => setFallbackStrategiesInput(e.target.value)}
                      placeholder="例如：paddle-general, manual-review"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs text-muted-foreground">保存变量名</label>
                    <Input
                      value={captchaSaveKey}
                      onChange={(e) => setCaptchaSaveKey(e.target.value)}
                      placeholder="captcha_text"
                    />
                  </div>
                </div>
                <div className="flex items-center justify-between">
                  <div>
                    <p className="text-sm">允许人工介入</p>
                    <p className="text-xs text-muted-foreground">
                      当所有策略失败时可提示人工输入验证码
                    </p>
                  </div>
                  <Switch checked={allowManualCaptcha} onCheckedChange={setAllowManualCaptcha} />
                </div>
                <Button
                  onClick={handleAddCaptchaAction}
                  disabled={!selectedStrategyId || !localPickResult?.selector}
                >
                  添加验证码识别动作
                </Button>
              </div>
            ) : null}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2 mb-4">
          {logId != null && (
            <span className="inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
              LogID: {logId}
            </span>
          )}
          {status ? <span className={statusPill}>{formatStatusText(status)}</span> : null}
          {liveExecutionResult?.value != null ? (
            <span className="inline-flex items-center rounded-full bg-blue-100 px-2 py-0.5 text-xs text-blue-800 dark:bg-blue-950 dark:text-blue-300">
              {(liveExecutionResult.label || '执行结果').toString()}
              {liveExecutionResult.extracted_at ? `（${liveExecutionResult.extracted_at}）` : ''}：
              {String(liveExecutionResult.value).slice(0, 120)}
            </span>
          ) : null}

          {artifacts.trace ? (
            <Button asChild size="sm" variant="outline">
              <a href={withApiKey(toAbsoluteUrl(artifacts.trace))} target="_blank" rel="noreferrer">
                下载 Trace
              </a>
            </Button>
          ) : null}
          {artifacts.screenshot ? (
            <Button asChild size="sm" variant="outline">
              <a
                href={withApiKey(toAbsoluteUrl(artifacts.screenshot))}
                target="_blank"
                rel="noreferrer"
              >
                下载 截图
              </a>
            </Button>
          ) : null}
          {Array.isArray(artifacts.downloads)
            ? artifacts.downloads.map((item: any) => (
                <Button asChild size="sm" variant="outline" key={item.url || item.filename}>
                  <a href={withApiKey(toAbsoluteUrl(item.url))} target="_blank" rel="noreferrer">
                    下载 PDF
                  </a>
                </Button>
              ))
            : null}
        </div>

        {message ? (
          <div className="text-sm text-muted-foreground mb-3">消息：{String(message)}</div>
        ) : null}

        <Separator />

        <div className="mt-4 space-y-2">
          <div className="text-sm font-medium">实时日志</div>
          <ScrollArea className="h-72 rounded-md border p-3">
            <div className="space-y-1 text-sm">
              {pick.logs.length === 0 ? (
                <div className="text-muted-foreground">
                  {pick.isConnected ? '等待日志...' : '暂无日志'}
                </div>
              ) : (
                pick.logs.map((line, idx) => (
                  <div key={idx} className="whitespace-pre-wrap break-all">
                    {line}
                  </div>
                ))
              )}
            </div>
          </ScrollArea>

          {pick.error ? (
            <div className="text-sm text-destructive">连接错误：{pick.error}</div>
          ) : null}
        </div>

        <DialogFooter className="mt-2">
          <Button variant="outline" onClick={() => void endPick({ closeDialog: true })}>
            关闭
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
