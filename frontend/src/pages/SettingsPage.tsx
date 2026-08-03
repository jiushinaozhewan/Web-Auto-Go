import { useEffect, useMemo, useState } from 'react';
import { Bot, Globe, KeyRound, RefreshCcw, Save, Server, ShieldAlert, Zap } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { useAISettings, useResetAIUsage, useUpdateAISettings } from '@/hooks/use-ai-settings';
import { useAppSettings, useUpdateAppSettings } from '@/hooks/use-app-settings';
import type { AIModelProfile, AIProfileId, BrowserChannel } from '@/types';

const profileIcons: Record<AIProfileId, typeof Server> = {
  local: Server,
  online_light: Zap,
  online_multimodal: Bot,
};

function numberOrNull(value: string): number | null {
  const parsed = parseInt(value, 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

function usagePercent(profile: AIModelProfile): number {
  if (!profile.token_limit_total) return 0;
  return Math.min(100, Math.round((profile.token_used_total / profile.token_limit_total) * 100));
}

export function SettingsPage() {
  const { data, isLoading } = useAISettings();
  const updateSettings = useUpdateAISettings();
  const resetUsage = useResetAIUsage();
  const appSettings = useAppSettings();
  const updateAppSettings = useUpdateAppSettings();
  const [profiles, setProfiles] = useState<AIModelProfile[]>([]);

  useEffect(() => {
    if (data?.profiles) {
      setProfiles(data.profiles.map((profile) => ({ ...profile, api_key: '' })));
    }
  }, [data]);

  const hasProfiles = profiles.length > 0;
  const configuredCount = useMemo(
    () =>
      profiles.filter((profile) => profile.enabled && profile.model_name && profile.api_base_url)
        .length,
    [profiles],
  );

  const updateProfile = (profileId: AIProfileId, patch: Partial<AIModelProfile>) => {
    setProfiles((current) =>
      current.map((profile) => (profile.id === profileId ? { ...profile, ...patch } : profile)),
    );
  };

  const save = () => {
    updateSettings.mutate({
      profiles: profiles.map((profile) => ({
        ...profile,
        token_limit_total: profile.token_limit_total || null,
      })),
    });
  };

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-6 p-4 md:p-6">
      <div className="flex flex-col gap-2 md:flex-row md:items-end md:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-normal">Ai配置</h1>
          <p className="text-sm text-muted-foreground">
            AI 模型档案会被“AI 交互”动作调用，API Key 仅加密保存在本机后端。
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="text-sm text-muted-foreground">已启用 {configuredCount}/3 个档案</div>
          <Button onClick={save} disabled={!hasProfiles || updateSettings.isPending}>
            <Save className="h-4 w-4" />
            保存配置
          </Button>
        </div>
      </div>

      {isLoading && (
        <div className="rounded-md border p-4 text-sm text-muted-foreground">正在加载设置...</div>
      )}

      <Card>
        <CardHeader className="pb-4">
          <div className="flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-amber-500/10 text-amber-600">
                <ShieldAlert className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <div className="font-medium">执行脚本(eval)动作</div>
                <p className="mt-1 text-xs leading-5 text-muted-foreground">
                  允许流程运行页面 JavaScript（只读探测 / 写入执行）。关闭后所有 eval
                  动作将被拒绝执行；写入类脚本仍受风险分档约束。
                </p>
              </div>
            </div>
            <Switch
              checked={appSettings.data?.allow_eval ?? true}
              disabled={appSettings.isLoading || updateAppSettings.isPending}
              onCheckedChange={(checked) => updateAppSettings.mutate({ allow_eval: checked })}
              aria-label="允许执行脚本动作"
            />
          </div>
        </CardHeader>
      </Card>

      <Card>
        <CardHeader className="pb-4">
          <div className="flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-sky-500/10 text-sky-600">
                <Globe className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <div className="font-medium">浏览器通道</div>
                <p className="mt-1 text-xs leading-5 text-muted-foreground">
                  选择自动化使用的浏览器内核。auto 依次尝试 Chrome → Edge → 内置 Chromium；
                  指定通道缺失时自动回退内置 Chromium，不会中断。
                </p>
              </div>
            </div>
            <select
              className="h-9 shrink-0 rounded-md border border-input bg-background px-3 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50"
              value={appSettings.data?.browser_channel ?? 'auto'}
              disabled={appSettings.isLoading || updateAppSettings.isPending}
              onChange={(event) =>
                updateAppSettings.mutate({ browser_channel: event.target.value as BrowserChannel })
              }
              aria-label="浏览器通道"
            >
              <option value="auto">自动（推荐）</option>
              <option value="chrome">Chrome</option>
              <option value="msedge">Edge</option>
              <option value="chromium">内置 Chromium</option>
            </select>
          </div>
        </CardHeader>
      </Card>

      <div className="grid gap-4 lg:grid-cols-3">
        {profiles.map((profile) => {
          const Icon = profileIcons[profile.id];
          const percent = usagePercent(profile);
          return (
            <Card key={profile.id} className="overflow-hidden">
              <CardHeader className="space-y-4 pb-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex min-w-0 items-start gap-3">
                    <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
                      <Icon className="h-5 w-5" />
                    </div>
                    <div className="min-w-0">
                      <div className="font-medium">{profile.label}</div>
                      <p className="mt-1 text-xs leading-5 text-muted-foreground">
                        {profile.description}
                      </p>
                    </div>
                  </div>
                  <Switch
                    checked={profile.enabled}
                    onCheckedChange={(checked) => updateProfile(profile.id, { enabled: checked })}
                    aria-label={`启用${profile.label}`}
                  />
                </div>
              </CardHeader>
              <CardContent className="space-y-4">
                <div className="space-y-2">
                  <Label htmlFor={`${profile.id}-model`}>模型名称</Label>
                  <Input
                    id={`${profile.id}-model`}
                    value={profile.model_name}
                    onChange={(event) =>
                      updateProfile(profile.id, { model_name: event.target.value })
                    }
                    placeholder={profile.id === 'local' ? 'qwen2.5:7b' : 'gpt-4o-mini'}
                  />
                </div>

                <div className="space-y-2">
                  <Label htmlFor={`${profile.id}-api`}>API 地址</Label>
                  <Input
                    id={`${profile.id}-api`}
                    value={profile.api_base_url}
                    onChange={(event) =>
                      updateProfile(profile.id, { api_base_url: event.target.value })
                    }
                    placeholder="https://api.deepseek.com 或 https://api.deepseek.com/anthropic"
                  />
                  <p className="text-xs leading-5 text-muted-foreground">
                    支持 OpenAI-compatible `/chat/completions` 和 Anthropic-compatible
                    `/v1/messages`。
                  </p>
                </div>

                <div className="space-y-2">
                  <Label htmlFor={`${profile.id}-key`}>API Key</Label>
                  <div className="relative">
                    <KeyRound className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                    <Input
                      id={`${profile.id}-key`}
                      type="password"
                      className="pl-9"
                      value={profile.api_key}
                      onChange={(event) =>
                        updateProfile(profile.id, { api_key: event.target.value })
                      }
                      placeholder={
                        profile.has_api_key ? '已保存，留空则不修改' : '可选，本地模型可留空'
                      }
                    />
                  </div>
                </div>

                <div className="space-y-2">
                  <Label htmlFor={`${profile.id}-limit`}>Token 总上限</Label>
                  <Input
                    id={`${profile.id}-limit`}
                    type="number"
                    min={1}
                    value={profile.token_limit_total ?? ''}
                    onChange={(event) =>
                      updateProfile(profile.id, {
                        token_limit_total: numberOrNull(event.target.value),
                      })
                    }
                    placeholder="留空表示不限制"
                  />
                  <div className="space-y-2">
                    <div className="flex items-center justify-between text-xs text-muted-foreground">
                      <span>已用 {profile.token_used_total || 0}</span>
                      <span>{profile.token_limit_total ? `${percent}%` : '未设置总上限'}</span>
                    </div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                      <div className="h-full bg-primary" style={{ width: `${percent}%` }} />
                    </div>
                  </div>
                </div>

                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => resetUsage.mutate(profile.id)}
                  disabled={resetUsage.isPending}
                >
                  <RefreshCcw className="h-3.5 w-3.5" />
                  清零用量
                </Button>
              </CardContent>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
