/**
 * 新版站点管理页面
 *
 * 使用 shadcn/ui + TanStack Query 重构的站点管理页面。
 */
import { useEffect, useRef, useState, type ChangeEvent } from 'react';
import {
  Download,
  Edit,
  Globe,
  Plus,
  Play,
  Power,
  RefreshCw,
  Settings,
  Trash2,
  Upload,
  Clock,
} from 'lucide-react';
import { Header } from '@/components/layout/Header';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { ScrollArea } from '@/components/ui/scroll-area';
import {
  useSites,
  useDeleteSite,
  useToggleSite,
  useCreateSite,
  useUpdateSite,
  useImportSiteScript,
  useExportSiteScript,
  useVerifySiteAuthState,
} from '@/hooks/use-sites';
import { useExecuteSite, useExecuteStream } from '@/hooks/use-execution';
import { SiteFormDialog } from '@/components/features/sites/SiteFormDialog';
import { ActionEditorDialog } from '@/components/features/actions/ActionEditorDialog';
import { PickDialog } from '@/components/features/pick/PickDialog';
import { cn } from '@/lib/utils';
import apiClient from '@/lib/api-client';
import { formatAuthMethod } from '@/lib/auth-capability-detector';
import { toast } from 'sonner';
import type { AuthStateStatus, Site, SiteScriptExport } from '@/types';

interface TestExecutionLogDialogProps {
  open: boolean;
  site: Site | null;
  runKey: number;
  onOpenChange: (open: boolean) => void;
}

function getAuthStateDisplay(site: Site) {
  if (!site.keep_logged_in) {
    return {
      label: '未启用保持登录',
      className: 'bg-muted text-muted-foreground',
      title: '该站点未勾选保持登录。',
    };
  }

  const status = site.auth_state_status;
  const state = status?.state_status || 'missing';
  if (status?.has_state) {
    return {
      label: '上次验证通过',
      className: 'bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-300',
      title: status.verification_checked_at
        ? `上次验证时间：${status.verification_checked_at}`
        : status.evidence?.[0] || '已通过登录态复用验证。',
    };
  }

  if (state === 'failed') {
    return {
      label: '登录态失效',
      className: 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300',
      title: status?.warnings?.[0] || status?.evidence?.[0] || '已保存的登录态复用失败。',
    };
  }

  if (state === 'needs_manual_verification') {
    return {
      label: '需人工确认',
      className: 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300',
      title:
        status?.warnings?.[0]
        || status?.evidence?.[0]
        || '第三方登录复验无法自动确认，请在可见浏览器中确认。',
    };
  }

  if (state === 'unverified') {
    return {
      label: '登录态未验证',
      className: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-950 dark:text-yellow-300',
      title: status?.evidence?.[0] || '检测到登录态信号，但尚未通过复用验证。',
    };
  }

  if (state === 'unsupported') {
    return {
      label: '未保存登录态',
      className: 'bg-orange-100 text-orange-800 dark:bg-orange-950 dark:text-orange-300',
      title: status?.warnings?.[0] || status?.evidence?.[0] || '该站点未产生可复用登录态。',
    };
  }

  return {
    label: '未保存登录态',
    className: 'bg-muted text-muted-foreground',
    title: status?.warnings?.[0] || status?.evidence?.[0] || '未检测到可复用登录态。',
  };
}

function TestExecutionLogDialog({ open, site, runKey, onOpenChange }: TestExecutionLogDialogProps) {
  const stream = useExecuteStream(site?.id ?? 0, true);
  const startedRunRef = useRef(0);
  const logEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open || !site?.id || runKey === 0 || startedRunRef.current === runKey) return;
    startedRunRef.current = runKey;
    stream.connect();
  }, [open, runKey, site?.id, stream]);

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ block: 'end' });
  }, [stream.logs.length]);

  const handleOpenChange = (nextOpen: boolean) => {
    if (!nextOpen) stream.disconnect();
    onOpenChange(nextOpen);
  };

  const statusLabel = stream.isConnected
    ? '运行中'
    : stream.error
      ? '连接异常'
      : stream.result?.status === 'success'
        ? '成功'
        : stream.result?.status === 'cancelled'
          ? '已取消'
          : stream.result?.status === 'error'
            ? '失败'
            : '等待开始';

  const statusClass = stream.isConnected
    ? 'bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300'
    : stream.result?.status === 'success'
      ? 'bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-300'
      : stream.error || stream.result?.status === 'error'
        ? 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300'
        : 'bg-muted text-muted-foreground';

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="max-h-[88vh] max-w-4xl">
        <DialogHeader>
          <div className="flex flex-wrap items-center gap-2">
            <DialogTitle>测试日志</DialogTitle>
            <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${statusClass}`}>
              {statusLabel}
            </span>
          </div>
          <DialogDescription>
            {site?.name || '未选择站点'}
          </DialogDescription>
        </DialogHeader>

        <div className="rounded-md border bg-muted/20">
          <ScrollArea className="h-[52vh] min-h-[320px]">
            <div className="space-y-1 p-3 font-mono text-xs leading-5">
              {stream.logs.length === 0 ? (
                <div className="text-muted-foreground">等待实时日志...</div>
              ) : (
                stream.logs.map((line, index) => (
                  <div key={`${index}-${line}`} className="whitespace-pre-wrap break-words">
                    <span className="mr-2 select-none text-muted-foreground">
                      {String(index + 1).padStart(3, '0')}
                    </span>
                    {line}
                  </div>
                ))
              )}
              <div ref={logEndRef} />
            </div>
          </ScrollArea>
        </div>

        {(stream.error || stream.result?.message) && (
          <div className="rounded-md border bg-background p-3 text-sm">
            <div className="font-medium">结果</div>
            <div className="mt-1 text-muted-foreground">
              {stream.error || stream.result?.message}
            </div>
          </div>
        )}

        <DialogFooter>
          <Button
            type="button"
            variant="outline"
            onClick={() => stream.connect()}
            disabled={!site?.id || stream.isConnected}
          >
            <Play className="mr-2 h-4 w-4" />
            重新测试
          </Button>
          <Button type="button" onClick={() => handleOpenChange(false)}>
            关闭
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function formatScheduleLabel(site: Site) {
  const scheduleType = site.schedule_type || 'daily';
  if (scheduleType === 'interval') {
    return `每隔 ${site.schedule_interval_minutes || 30} 分钟，从 ${site.schedule_time} 开始`;
  }
  if (scheduleType === 'once') {
    return `${site.schedule_date || '未选日期'} ${site.schedule_time} 执行一次`;
  }
  return `每天 ${site.schedule_time}`;
}

export function SitesPageNew() {
  const { data: sitesData, isLoading, error } = useSites();
  const deleteSite = useDeleteSite();
  const toggleSite = useToggleSite();
  const executeSite = useExecuteSite();
  const createSite = useCreateSite();
  const updateSite = useUpdateSite();
  const importSiteScript = useImportSiteScript();
  const exportSiteScript = useExportSiteScript();
  const verifySiteAuthState = useVerifySiteAuthState();
  const [executingId, setExecutingId] = useState<number | null>(null);
  const [verifyingAuthSiteId, setVerifyingAuthSiteId] = useState<number | null>(null);
  const [selectedExportSiteId, setSelectedExportSiteId] = useState<number | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingSite, setEditingSite] = useState<Site | null>(null);
  const [actionDialogOpen, setActionDialogOpen] = useState(false);
  const [editingActionsSite, setEditingActionsSite] = useState<Site | null>(null);
  const [pickDialogOpen, setPickDialogOpen] = useState(false);
  const [pickingSite, setPickingSite] = useState<Site | null>(null);
  const [pendingPersistenceSite, setPendingPersistenceSite] = useState<Site | null>(null);
  const [testLogOpen, setTestLogOpen] = useState(false);
  const [testingSite, setTestingSite] = useState<Site | null>(null);
  const [testRunKey, setTestRunKey] = useState(0);
  const importInputRef = useRef<HTMLInputElement | null>(null);

  const handleExecute = async (site: Site, testMode = false) => {
    const siteId = site.id;
    if (testMode) {
      setTestingSite(site);
      setTestLogOpen(true);
      setTestRunKey((current) => current + 1);
      return;
    }

    setExecutingId(siteId);
    try {
      await executeSite.mutateAsync({ siteId, testMode });
      toast.success(testMode ? '测试执行完成' : '执行完成');
    } catch (error) {
      toast.error('执行失败');
    } finally {
      setExecutingId(null);
    }
  };

  const handleToggle = (siteId: number) => {
    toggleSite.mutate(siteId, {
      onSuccess: () => toast.success('状态切换成功'),
      onError: () => toast.error('状态切换失败'),
    });
  };

  const handleDelete = (siteId: number) => {
    if (confirm('确定要删除这个站点吗？')) {
      deleteSite.mutate(siteId, {
        onSuccess: () => toast.success('站点删除成功'),
        onError: () => toast.error('站点删除失败'),
      });
    }
  };

  const handleAdd = () => {
    setEditingSite(null);
    setDialogOpen(true);
  };

  const buildScriptFileName = (siteName: string) => {
    const safeName = siteName.replace(/[\\/:*?"<>|]+/g, '_').trim() || 'site-script';
    return `${safeName}.site-script.json`;
  };

  const handleImportScriptFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;

    try {
      const text = await file.text();
      const payload = JSON.parse(text) as SiteScriptExport;
      const site = await importSiteScript.mutateAsync(payload);
      toast.success(`导入成功：${site.name}`);
    } catch (error: any) {
      const detail = error?.response?.data?.detail;
      toast.error(detail || '导入失败，请确认选择的是本站导出的脚本 JSON');
    }
  };

  const handleExportSelectedSite = async () => {
    const site = sitesData?.data?.find((item) => item.id === selectedExportSiteId);
    if (!site) {
      toast.warning('请先选择一个要导出的站点');
      return;
    }

    try {
      const payload = await exportSiteScript.mutateAsync(site.id);
      const blob = new Blob([JSON.stringify(payload, null, 2)], {
        type: 'application/json;charset=utf-8',
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = buildScriptFileName(site.name);
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      toast.success('站点脚本已导出');
    } catch (error: any) {
      const detail = error?.response?.data?.detail;
      toast.error(detail || '导出失败');
    }
  };

  const handleEdit = (site: Site) => {
    setEditingSite(site);
    setDialogOpen(true);
  };

  const handleFormSubmit = async (data: Partial<Site>) => {
    if (editingSite?.id) {
      // Update existing site
      const wasKeepingLoggedIn = Boolean(editingSite.keep_logged_in);
      const wantsKeepingLoggedIn = Boolean(data.keep_logged_in);
      const updatedSite = await updateSite.mutateAsync({ id: editingSite.id, data });
      if (!wasKeepingLoggedIn && wantsKeepingLoggedIn) {
        setPendingPersistenceSite(updatedSite);
      }
      return updatedSite;
    }

    // Create new site. If login persistence was requested, ask before opening a browser.
    const createdSite = await createSite.mutateAsync(data as any);
    if (createdSite.keep_logged_in) {
      setPendingPersistenceSite(createdSite);
    }
    return createdSite;
  };

  const handleStartPersistenceSetup = () => {
    if (!pendingPersistenceSite) return;
    setPickingSite(pendingPersistenceSite);
    setPickDialogOpen(true);
    setPendingPersistenceSite(null);
    toast.message('请在打开的浏览器中手动登录一次，系统会尝试保存登录状态。');
  };

  const handleSkipPersistenceSetup = async () => {
    const site = pendingPersistenceSite;
    setPendingPersistenceSite(null);
    if (!site?.id) return;

    try {
      await updateSite.mutateAsync({
        id: site.id,
        data: { keep_logged_in: false, login_method: 'no_persistence' },
      });
      toast.message('已保存站点，暂不设置保持登录。');
    } catch (error: any) {
      const detail = error?.response?.data?.detail;
      toast.error(detail || '站点已保存，但关闭保持登录失败');
    }
  };

  const waitForAuthStateStatus = async (
    siteId: number,
    attempts = 8,
    delayMs = 750,
  ): Promise<AuthStateStatus | null> => {
    let lastStatus: AuthStateStatus | null = null;
    for (let index = 0; index < attempts; index += 1) {
      const response = await apiClient.get<AuthStateStatus>(
        `/sites/${siteId}/auth-state/status`,
      );
      lastStatus = response.data;
      if (response.data.has_state) return response.data;
      if (index < attempts - 1) {
        await new Promise((resolve) => window.setTimeout(resolve, delayMs));
      }
    }
    return lastStatus;
  };

  const handlePickDialogClosed = async (site: Site | null) => {
    if (!site?.id || !site.keep_logged_in) return;

    try {
      const status = await waitForAuthStateStatus(site.id);
      if (status?.has_state) {
        const method = status.method || 'storage_state';
        if (site.login_method !== method) {
          await updateSite.mutateAsync({
            id: site.id,
            data: { keep_logged_in: true, login_method: method },
          });
        }
        toast.success('已检测到有效登录态，后续会优先使用保持登录。');
        return;
      }

      const state = status?.state_status || 'missing';
      const warning = status?.warnings?.[0] || status?.evidence?.[0];
      const shouldDisableKeepLogin =
        state === 'missing'
        || state === 'unsupported'
        || (!status?.has_state_file && !status?.has_auth_signal);

      if (shouldDisableKeepLogin) {
        await updateSite.mutateAsync({
          id: site.id,
          data: { keep_logged_in: false, login_method: 'no_persistence' },
        });
        toast.message(warning || '未检测到可复用登录态，已自动关闭该站点的保持登录。');
        return;
      }

      const method = status?.method && status.method !== 'no_persistence'
        ? status.method
        : 'storage_state';
      if (site.login_method !== method) {
        await updateSite.mutateAsync({
          id: site.id,
          data: { keep_logged_in: true, login_method: method },
        });
      }
      toast.message(warning || '已保存登录态信号，但自动复验无法确认，已保留保持登录设置。');
    } catch (error: any) {
      const detail = error?.response?.data?.detail;
      toast.error(detail || '无法确认登录态，已保留当前设置');
    }
  };

  const handleVerifyAuthState = async (site: Site) => {
    if (!site.id || !site.keep_logged_in) return;

    setVerifyingAuthSiteId(site.id);
    try {
      const status = await verifySiteAuthState.mutateAsync({ id: site.id });
      if (status.has_state) {
        toast.success('登录态验证通过');
      } else if (status.state_status === 'failed') {
        toast.error(status.warnings?.[0] || status.evidence?.[0] || '登录态已失效');
      } else if (status.state_status === 'needs_manual_verification') {
        toast.message(
          status.warnings?.[0]
          || status.evidence?.[0]
          || '第三方登录复验无法自动确认，请在可见浏览器中确认',
        );
      } else if (status.state_status === 'unverified') {
        toast.message(status.evidence?.[0] || '登录态尚未完成验证');
      } else {
        toast.message(status.warnings?.[0] || status.evidence?.[0] || '未检测到可复用登录态');
      }
    } catch (error: any) {
      const detail = error?.response?.data?.detail;
      toast.error(detail || '登录态验证失败');
    } finally {
      setVerifyingAuthSiteId(null);
    }
  };

  const handleEditActions = (site: Site) => {
    setEditingActionsSite(site);
    setActionDialogOpen(true);
  };

  const handlePick = (site: Site) => {
    setPickingSite(site);
    setPickDialogOpen(true);
  };

  const handleSaveActions = async (
    actions: any[],
    loopCount: number,
    actionIntervalMs: number,
  ) => {
    if (!editingActionsSite?.id) return;
    await updateSite.mutateAsync({
      id: editingActionsSite.id,
      data: { actions, loop_count: loopCount, action_interval_ms: actionIntervalMs },
    });
  };

  return (
    <div>
      <Header
        title="站点管理"
        description="管理自动化登录站点配置"
        actions={
          <>
            <Button className="shrink-0" onClick={handleAdd}>
              <Plus className="h-4 w-4 mr-2" />
              添加站点
            </Button>
            <Button
              variant="outline"
              className="shrink-0"
              onClick={() => importInputRef.current?.click()}
              disabled={importSiteScript.isPending}
            >
              <Upload className="h-4 w-4 mr-2" />
              导入站点
            </Button>
            <Button
              variant="outline"
              className="shrink-0"
              onClick={handleExportSelectedSite}
              disabled={exportSiteScript.isPending}
            >
              <Download className="h-4 w-4 mr-2" />
              导出站点
            </Button>
            <input
              ref={importInputRef}
              type="file"
              accept="application/json,.json"
              className="hidden"
              onChange={handleImportScriptFile}
            />
          </>
        }
      />

      <div className="p-4 sm:p-6">
        {isLoading && (
          <div className="text-center py-12">
            <p className="text-muted-foreground">加载中...</p>
          </div>
        )}

        {error && (
          <Card className="border-destructive">
            <CardHeader>
              <CardTitle className="text-destructive">加载失败</CardTitle>
              <CardDescription>
                {error instanceof Error ? error.message : '未知错误'}
              </CardDescription>
            </CardHeader>
          </Card>
        )}

        {!isLoading && !error && sitesData?.data?.length === 0 && (
          <Card>
            <CardContent className="pt-6 text-center text-muted-foreground">
              暂无站点，点击右上角"添加站点"按钮开始
            </CardContent>
          </Card>
        )}

        {sitesData?.data && sitesData.data.length > 0 && (
          <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,22rem),1fr))] gap-4">
            {sitesData.data.map((site) => (
              <Card
                key={site.id}
                onClick={() => setSelectedExportSiteId(site.id)}
                className={cn(
                  'cursor-pointer transition-all hover:shadow-md',
                  selectedExportSiteId === site.id && 'ring-2 ring-primary',
                  !site.enabled && 'opacity-60',
                )}
              >
                <CardHeader className="pb-3">
                  <div className="flex items-start justify-between">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <CardTitle className="min-w-0 break-words text-lg">{site.name}</CardTitle>
                        <span
                          className={cn(
                            'inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium',
                            site.enabled
                              ? 'bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-300'
                              : 'bg-gray-100 text-gray-800 dark:bg-gray-950 dark:text-gray-300',
                          )}
                        >
                          {site.enabled ? '启用' : '禁用'}
                        </span>
                      </div>
                      <CardDescription className="mt-1 line-clamp-1">{site.url}</CardDescription>
                    </div>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => handleToggle(site.id)}
                      title={site.enabled ? '点击禁用' : '点击启用'}
                    >
                      <Power
                        className={cn(
                          'h-4 w-4',
                          site.enabled ? 'text-green-500' : 'text-muted-foreground',
                        )}
                      />
                    </Button>
                  </div>
                  {/* 站点信息标签 */}
                  <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
                    <span className="inline-flex items-center gap-1">
                      <Globe className="h-3 w-3" />
                      {formatAuthMethod(site.login_method)}
                    </span>
                    {site.keep_logged_in &&
                      (() => {
                        const authDisplay = getAuthStateDisplay(site);
                        return (
                          <span className="inline-flex items-center gap-1">
                            <span
                              className={cn(
                                'inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium',
                                authDisplay.className,
                              )}
                              title={authDisplay.title}
                            >
                              {authDisplay.label}
                            </span>
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon"
                              className="h-6 w-6"
                              onClick={(event) => {
                                event.stopPropagation();
                                handleVerifyAuthState(site);
                              }}
                              disabled={verifyingAuthSiteId === site.id}
                              title="验证登录态"
                              aria-label="验证登录态"
                            >
                              <RefreshCw
                                className={cn(
                                  'h-3 w-3',
                                  verifyingAuthSiteId === site.id && 'animate-spin',
                                )}
                              />
                            </Button>
                          </span>
                        );
                      })()}
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3 w-3" />
                      {formatScheduleLabel(site)}
                    </span>
                  </div>
                </CardHeader>
                <CardContent>
                  <div className="grid grid-cols-[minmax(7.5rem,1fr)_repeat(2,minmax(4.25rem,auto))_repeat(3,2.25rem)] items-center gap-2 max-[520px]:grid-cols-3">
                    <Button
                      size="sm"
                      className="min-w-0 max-[520px]:col-span-3"
                      onClick={() => handleExecute(site, false)}
                      disabled={executingId === site.id || !site.enabled}
                    >
                      <Play className="h-3 w-3 mr-1" />
                      {executingId === site.id ? '执行中...' : '立即执行'}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      className="max-[520px]:w-full"
                      onClick={() => handleExecute(site, true)}
                      disabled={executingId === site.id || !site.enabled}
                    >
                      测试
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      className="max-[520px]:w-full"
                      onClick={() => handlePick(site)}
                      title="打开浏览器进入元素拾取（Alt+点击）"
                    >
                      拾取
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="px-2 max-[520px]:w-full"
                      onClick={() => handleEditActions(site)}
                      title="编辑动作"
                    >
                      <Settings className="h-3 w-3" />
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="px-2 max-[520px]:w-full"
                      onClick={() => handleEdit(site)}
                      title="编辑站点"
                    >
                      <Edit className="h-3 w-3" />
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="px-2 text-destructive max-[520px]:w-full"
                      onClick={() => handleDelete(site.id)}
                    >
                      <Trash2 className="h-3 w-3" />
                    </Button>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>

      {/* Site Form Dialog */}
      <SiteFormDialog
        open={dialogOpen}
        site={editingSite}
        onOpenChange={setDialogOpen}
        onSubmit={handleFormSubmit}
      />

      <Dialog
        open={Boolean(pendingPersistenceSite)}
        onOpenChange={(nextOpen) => {
          if (!nextOpen && pendingPersistenceSite) {
            void handleSkipPersistenceSetup();
          }
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>是否现在设置保持登录？</DialogTitle>
            <DialogDescription>
              站点已创建成功。接下来可以打开浏览器进入该站点，请你手动登录一次。
              登录完成后，系统会尝试保存这个站点的登录状态，后续执行时尽量不再重复登录。
            </DialogDescription>
          </DialogHeader>
          <div className="rounded-md border bg-muted/30 p-3 text-sm text-muted-foreground">
            如果你现在不想登录，也可以跳过；站点信息会保留，但不会进行登录持久化检测和保存。
          </div>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => void handleSkipPersistenceSetup()}
              disabled={updateSite.isPending}
            >
              暂不设置
            </Button>
            <Button type="button" onClick={handleStartPersistenceSetup}>
              继续，打开登录页面
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Action Editor Dialog */}
      <ActionEditorDialog
        open={actionDialogOpen}
        actions={editingActionsSite?.actions || []}
        siteId={editingActionsSite?.id ?? null}
        loopCount={editingActionsSite?.loop_count}
        actionIntervalMs={editingActionsSite?.action_interval_ms}
        onOpenChange={setActionDialogOpen}
        onSave={handleSaveActions}
      />

      <PickDialog
        open={pickDialogOpen}
        site={pickingSite}
        onOpenChange={(next) => {
          const closingSite = pickingSite;
          setPickDialogOpen(next);
          if (!next) {
            setPickingSite(null);
            void handlePickDialogClosed(closingSite);
          }
        }}
        onAppendAction={async (siteId, action) => {
          const target = sitesData?.data?.find((s) => s.id === siteId) || pickingSite;
          const current = (target?.actions || []) as any[];
          await updateSite.mutateAsync({ id: siteId, data: { actions: [...current, action] } });
        }}
      />

      <TestExecutionLogDialog
        open={testLogOpen}
        site={testingSite}
        runKey={testRunKey}
        onOpenChange={(next) => {
          setTestLogOpen(next);
          if (!next) setTestingSite(null);
        }}
      />
    </div>
  );
}
