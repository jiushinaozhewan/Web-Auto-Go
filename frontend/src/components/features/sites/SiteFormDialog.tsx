/**
 * 站点表单对话框
 *
 * 支持创建和编辑站点配置，包含完整的表单验证。
 */
import { useEffect, useMemo, useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import * as z from 'zod';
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
import { Label } from '@/components/ui/label';
import { toast } from 'sonner';
import type { Site } from '@/types';
import {
  buildCredentialsFromFields,
  COMMON_CREDENTIAL_FIELDS,
  credentialsToFieldValues,
} from '@/lib/credential-fields';
import { useCaptchaStrategies } from '@/hooks/use-captcha';
import { detectAuthCapability, formatAuthMethod } from '@/lib/auth-capability-detector';
import { probeAuthCapabilities } from '@/lib/auth-capability-probe';
import type { AuthProbeEvidence } from '@/lib/auth-capability-detector';

function describeAuthStateStatus(site?: Site | null): string | null {
  if (!site?.keep_logged_in) return null;

  const status = site.auth_state_status;
  if (status?.has_state) return '上次登录态复验通过。';

  const state = status?.state_status || 'missing';
  if (state === 'failed') {
    return status?.warnings?.[0] || status?.evidence?.[0] || '当前登录态已失效，需要重新登录验证。';
  }
  if (state === 'needs_manual_verification') {
    return (
      status?.warnings?.[0]
      || status?.evidence?.[0]
      || '第三方登录复验无法自动确认，请在可见浏览器中确认。'
    );
  }
  if (state === 'unverified') {
    return status?.evidence?.[0] || '检测到登录态信号，但尚未通过复用验证。';
  }
  if (state === 'unsupported') {
    return status?.warnings?.[0] || status?.evidence?.[0] || '该站点未产生可复用登录态。';
  }
  return status?.warnings?.[0] || status?.evidence?.[0] || '尚未保存可复用登录态。';
}

const scheduleIntervalSchema = z.preprocess(
  (value) => (value === '' || value === null ? undefined : value),
  z.coerce.number().int('请输入整数分钟').min(1, '最少 1 分钟').max(1440, '最多 1440 分钟').optional(),
);

const optionalUrlSchema = z.string().optional().refine(
  (value) => {
    const text = (value || '').trim();
    if (!text) return true;
    try {
      new URL(text);
      return true;
    } catch {
      return false;
    }
  },
  { message: '请输入有效的 URL' },
);

// Zod schema for form validation
const siteFormSchema = z.object({
  name: z.string().min(1, '请输入网站名称'),
  url: z.string().url('请输入有效的 URL'),
  login_method: z.string().min(1, '请先填写登录 URL 以检测认证方式'),
  schedule_type: z.enum(['daily', 'interval', 'once']).default('daily'),
  schedule_time: z.string().regex(/^\d{2}:\d{2}$/, '时间格式应为 HH:mm'),
  schedule_interval_minutes: scheduleIntervalSchema,
  schedule_date: z.string().optional(),
  enabled: z.boolean().default(true),
  keep_logged_in: z.boolean().default(false),
  preferred_captcha_strategy_id: z.string().optional(),
  auth_check_url: optionalUrlSchema,
  auth_success_selector: z.string().max(1000, '最多 1000 个字符').optional(),
  auth_failure_selector: z.string().max(1000, '最多 1000 个字符').optional(),
  username: z.string().optional(),
  password: z.string().optional(),
  actions: z.string().refine(
    (val) => {
      try {
        const parsed = JSON.parse(val);
        return Array.isArray(parsed);
      } catch {
        return false;
      }
    },
    { message: '动作序列必须是有效的 JSON 数组' },
  ),
}).superRefine((data, ctx) => {
  if (data.schedule_type === 'interval' && !data.schedule_interval_minutes) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ['schedule_interval_minutes'],
      message: '请输入间隔分钟数',
    });
  }
  if (data.schedule_type === 'once' && !data.schedule_date) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ['schedule_date'],
      message: '请选择执行日期',
    });
  }
});

type SiteFormData = z.infer<typeof siteFormSchema>;

interface SiteFormDialogProps {
  open: boolean;
  site?: Site | null;
  onOpenChange: (open: boolean) => void;
  onSubmit: (data: Partial<Site>) => Promise<Site | void>;
}

export function SiteFormDialog({ open, site, onOpenChange, onSubmit }: SiteFormDialogProps) {
  const [authProbe, setAuthProbe] = useState<AuthProbeEvidence | null>(null);
  const [authProbeStatus, setAuthProbeStatus] = useState<'idle' | 'loading' | 'error'>('idle');
  const { data: captchaStrategies = [] } = useCaptchaStrategies();
  const {
    register,
    handleSubmit,
    reset,
    watch,
    formState: { errors, isSubmitting },
  } = useForm<SiteFormData>({
    resolver: zodResolver(siteFormSchema),
    defaultValues: {
      name: '',
      url: '',
      login_method: 'browser_profile',
      schedule_type: 'daily',
      schedule_time: '06:00',
      schedule_interval_minutes: 30,
      schedule_date: '',
      enabled: true,
      keep_logged_in: false,
      preferred_captcha_strategy_id: '',
      auth_check_url: '',
      auth_success_selector: '',
      auth_failure_selector: '',
      username: '',
      password: '',
      actions: '[]',
    },
  });

  // Reset form when opening with a site to edit
  useEffect(() => {
    if (open && site) {
      reset({
        name: site.name,
        url: site.url,
        login_method: site.login_method,
        schedule_type: site.schedule_type || 'daily',
        schedule_time: site.schedule_time,
        schedule_interval_minutes: site.schedule_interval_minutes || 30,
        schedule_date: site.schedule_date || '',
        enabled: site.enabled,
        keep_logged_in: Boolean(site.keep_logged_in),
        preferred_captcha_strategy_id: site.preferred_captcha_strategy_id || '',
        auth_check_url: site.auth_check_url || '',
        auth_success_selector: site.auth_success_selector || '',
        auth_failure_selector: site.auth_failure_selector || '',
        ...credentialsToFieldValues(site.credentials || {}),
        actions: JSON.stringify(site.actions || [], null, 2),
      });
    } else if (open && !site) {
      reset({
        name: '',
        url: '',
        login_method: 'browser_profile',
        schedule_type: 'daily',
        schedule_time: '06:00',
        schedule_interval_minutes: 30,
        schedule_date: '',
        enabled: true,
        keep_logged_in: false,
        preferred_captcha_strategy_id: '',
        auth_check_url: '',
        auth_success_selector: '',
        auth_failure_selector: '',
        username: '',
        password: '',
        actions: '[]',
      });
    }
  }, [open, site, reset]);

  const watchedUrl = watch('url');
  const watchedKeepLoggedIn = watch('keep_logged_in');
  const watchedScheduleType = watch('schedule_type');
  const watchedUsername = watch('username');
  const watchedPassword = watch('password');

  useEffect(() => {
    setAuthProbe(null);
    setAuthProbeStatus('idle');
  }, [open]);

  useEffect(() => {
    const url = (watchedUrl || site?.url || '').trim();
    if (!open || !watchedKeepLoggedIn || !url) {
      setAuthProbe(null);
      setAuthProbeStatus('idle');
      return;
    }

    try {
      new URL(url);
    } catch {
      setAuthProbe(null);
      setAuthProbeStatus('idle');
      return;
    }

    let cancelled = false;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setAuthProbeStatus('loading');
      probeAuthCapabilities(url, Boolean(watchedKeepLoggedIn), { signal: controller.signal })
        .then((result) => {
          if (cancelled) return;
          setAuthProbe(result);
          setAuthProbeStatus('idle');
        })
        .catch((error) => {
          if (cancelled) return;
          if ((error as any)?.code === 'ERR_CANCELED') return;
          setAuthProbe(null);
          setAuthProbeStatus('error');
        });
    }, 500);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [open, site?.url, watchedKeepLoggedIn, watchedUrl]);

  const detectedAuth = useMemo(
    () =>
      detectAuthCapability({
        url: watchedUrl || site?.url || '',
        keepLoggedIn: Boolean(watchedKeepLoggedIn),
        hasCredentials: Boolean(watchedUsername || watchedPassword || site?.has_credentials),
        probe: authProbe || undefined,
      }),
    [
      authProbe,
      site?.has_credentials,
      site?.url,
      watchedKeepLoggedIn,
      watchedPassword,
      watchedUrl,
      watchedUsername,
    ],
  );
  const authStateDescription = describeAuthStateStatus(site);

  const onFormSubmit = async (data: SiteFormData) => {
    try {
      const hasEnteredCredentials = Boolean(data.username || data.password);
      const authDetection = detectAuthCapability({
        url: data.url,
        keepLoggedIn: data.keep_logged_in,
        hasCredentials: Boolean(hasEnteredCredentials || site?.has_credentials),
        probe: authProbe || undefined,
      });
      const payload: Partial<Site> = {
        name: data.name,
        url: data.url,
        login_method: authDetection.method,
        schedule_type: data.schedule_type,
        schedule_time: data.schedule_time,
        schedule_interval_minutes:
          data.schedule_type === 'interval' ? data.schedule_interval_minutes : null,
        schedule_date: data.schedule_type === 'once' ? data.schedule_date : null,
        enabled: data.enabled,
        keep_logged_in: data.keep_logged_in,
        preferred_captcha_strategy_id: data.preferred_captcha_strategy_id || null,
        auth_check_url: data.keep_logged_in ? data.auth_check_url?.trim() || null : null,
        auth_success_selector: data.keep_logged_in
          ? data.auth_success_selector?.trim() || null
          : null,
        auth_failure_selector: data.keep_logged_in
          ? data.auth_failure_selector?.trim() || null
          : null,
        actions: JSON.parse(data.actions),
      };

      if (!site?.id || hasEnteredCredentials) {
        payload.credentials = buildCredentialsFromFields(
          { username: data.username, password: data.password },
          site?.id ? {} : site?.credentials || {},
        );
      }

      if (site?.id) {
        payload.id = site.id;
      }

      await onSubmit(payload);
      toast.success(site ? '站点更新成功' : '站点创建成功');
      onOpenChange(false);
    } catch (error) {
      toast.error(site ? '站点更新失败' : '站点创建失败');
      console.error('Form submit error:', error);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{site ? '编辑站点' : '添加站点'}</DialogTitle>
          <DialogDescription>
            {site ? '修改站点配置信息' : '创建一个新的自动登录站点'}
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit(onFormSubmit)} className="space-y-4">
          {/* 网站名称 */}
          <div className="space-y-2">
            <Label htmlFor="name">
              网站名称 <span className="text-destructive">*</span>
            </Label>
            <Input id="name" {...register('name')} placeholder="例如：GitHub" />
            {errors.name && <p className="text-sm text-destructive">{errors.name.message}</p>}
          </div>

          {/* 登录 URL */}
          <div className="space-y-2">
            <Label htmlFor="url">
              登录 URL <span className="text-destructive">*</span>
            </Label>
            <Input id="url" {...register('url')} placeholder="https://example.com/login" />
            {errors.url && <p className="text-sm text-destructive">{errors.url.message}</p>}
          </div>

          {/* 推荐认证方式 */}
          <div className="space-y-2">
            <Label htmlFor="login_method">
              推荐认证方式 <span className="text-destructive">*</span>
            </Label>
            <Input
              id="login_method"
              readOnly
              value={watchedUrl ? detectedAuth.label : formatAuthMethod(site?.login_method)}
              className="bg-muted/40"
            />
            <input type="hidden" {...register('login_method')} value={detectedAuth.method} />
            <p className="text-xs text-muted-foreground">
              {authProbeStatus === 'loading'
                ? '正在进行轻量真实探测...'
                : authProbeStatus === 'error'
                  ? `${detectedAuth.reason} 真实探测暂不可用，已使用本地判断。`
                  : detectedAuth.reason}
              {detectedAuth.method === 'storage_state'
                ? ' Storage State 只是保持登录方案，必须经过验证后才表示登录态可复用。'
                : null}
            </p>
            {authStateDescription && (
              <p className="text-xs text-muted-foreground">
                当前登录态状态：{authStateDescription}
              </p>
            )}
            {errors.login_method && (
              <p className="text-sm text-destructive">{errors.login_method.message}</p>
            )}
          </div>

          {/* 定时执行 */}
          <div className="space-y-2">
            <Label>
              定时执行 <span className="text-destructive">*</span>
            </Label>
            <div className="flex flex-wrap items-center gap-2">
              <select
                {...register('schedule_type')}
                className="h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
              >
                <option value="daily">每天</option>
                <option value="interval">每隔</option>
                <option value="once">指定日期</option>
              </select>

              {watchedScheduleType === 'interval' && (
                <>
                  <Input
                    type="number"
                    min={1}
                    max={1440}
                    className="w-24"
                    {...register('schedule_interval_minutes')}
                  />
                  <span className="text-sm text-muted-foreground">分钟，从</span>
                  <Input
                    id="schedule_time"
                    type="time"
                    className="w-32"
                    {...register('schedule_time')}
                  />
                  <span className="text-sm text-muted-foreground">开始</span>
                </>
              )}

              {watchedScheduleType === 'daily' && (
                <Input
                  id="schedule_time"
                  type="time"
                  className="w-32"
                  {...register('schedule_time')}
                />
              )}

              {watchedScheduleType === 'once' && (
                <>
                  <Input
                    type="date"
                    className="w-40"
                    {...register('schedule_date')}
                  />
                  <Input
                    id="schedule_time"
                    type="time"
                    className="w-32"
                    {...register('schedule_time')}
                  />
                </>
              )}
            </div>
            {errors.schedule_time && (
              <p className="text-sm text-destructive">{errors.schedule_time.message}</p>
            )}
            {errors.schedule_interval_minutes && (
              <p className="text-sm text-destructive">
                {errors.schedule_interval_minutes.message}
              </p>
            )}
            {errors.schedule_date && (
              <p className="text-sm text-destructive">{errors.schedule_date.message}</p>
            )}
          </div>

          <div className="space-y-2">
            <Label htmlFor="preferred_captcha_strategy_id">默认验证码识别方案</Label>
            <select
              id="preferred_captcha_strategy_id"
              {...register('preferred_captcha_strategy_id')}
              className="h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            >
              <option value="">不固定，拾取时选择</option>
              {captchaStrategies.map((strategy) => (
                <option key={strategy.id} value={strategy.id}>
                  {strategy.name}
                </option>
              ))}
            </select>
            <p className="text-xs text-muted-foreground">
              拾取验证码动作时会默认带入该方案，也可在动作编辑器中单独切换。
            </p>
          </div>

          {/* 站点开关 */}
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
            <div className="flex items-center space-x-2">
              <input
                id="enabled"
                type="checkbox"
                {...register('enabled')}
                className="h-4 w-4 rounded border-input"
              />
              <Label htmlFor="enabled" className="cursor-pointer">
                启用站点
              </Label>
            </div>
            <div className="flex items-center space-x-2">
              <input
                id="keep_logged_in"
                type="checkbox"
                {...register('keep_logged_in')}
                className="h-4 w-4 rounded border-input"
              />
              <Label htmlFor="keep_logged_in" className="cursor-pointer">
                保持登录
              </Label>
            </div>
          </div>

          {watchedKeepLoggedIn && (
            <div className="space-y-3 rounded-md border border-border bg-muted/20 p-3">
              <div className="space-y-1">
                <Label htmlFor="auth_check_url">登录态复验 URL</Label>
                <Input
                  id="auth_check_url"
                  {...register('auth_check_url')}
                  placeholder={watchedUrl || 'https://example.com/dashboard'}
                />
                {errors.auth_check_url && (
                  <p className="text-sm text-destructive">{errors.auth_check_url.message}</p>
                )}
              </div>
              <div className="grid gap-3 md:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="auth_success_selector">成功断言 selector</Label>
                  <Input
                    id="auth_success_selector"
                    {...register('auth_success_selector')}
                    placeholder="text=收件箱"
                  />
                  {errors.auth_success_selector && (
                    <p className="text-sm text-destructive">
                      {errors.auth_success_selector.message}
                    </p>
                  )}
                </div>
                <div className="space-y-1">
                  <Label htmlFor="auth_failure_selector">失败断言 selector</Label>
                  <Input
                    id="auth_failure_selector"
                    {...register('auth_failure_selector')}
                    placeholder='input[type="password"]'
                  />
                  {errors.auth_failure_selector && (
                    <p className="text-sm text-destructive">
                      {errors.auth_failure_selector.message}
                    </p>
                  )}
                </div>
              </div>
              <p className="text-xs text-muted-foreground">
                成功断言填写后必须命中才算通过；失败断言命中会立即判定登录态失效。
              </p>
            </div>
          )}

          {/* 凭证变量 */}
          <div className="space-y-2">
            <Label>凭证变量</Label>
            <div className="space-y-2">
              {COMMON_CREDENTIAL_FIELDS.map((field) => (
                <div key={field.key} className="grid gap-2 sm:grid-cols-[140px_1fr] sm:items-center">
                  <div>
                    <code className="text-sm">{field.variable}</code>
                    <div className="text-xs text-muted-foreground">{field.label}</div>
                  </div>
                  <Input
                    type={field.type}
                    {...register(field.key)}
                    placeholder={field.placeholder}
                  />
                </div>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">
              {site?.has_credentials
                ? '已保存凭证。编辑时留空表示不修改，填写后会覆盖保存。'
                : '提示：凭证将在后端加密存储'}
            </p>
          </div>

          {/* 动作序列 JSON */}
          <div className="space-y-2">
            <Label htmlFor="actions">动作序列 (JSON)</Label>
            <textarea
              id="actions"
              {...register('actions')}
              rows={8}
              placeholder='[{"type": "navigate", "url": "https://example.com/login"}]'
              className="flex min-h-[60px] w-full rounded-md border border-input bg-transparent px-3 py-2 text-base shadow-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50 md:text-sm font-mono"
            />
            {errors.actions && <p className="text-sm text-destructive">{errors.actions.message}</p>}
            <p className="text-xs text-muted-foreground">
              提示：使用动作编辑器可视化配置（开发中）
            </p>
          </div>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              取消
            </Button>
            <Button type="submit" disabled={isSubmitting}>
              {isSubmitting ? '保存中...' : site ? '更新' : '创建'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
