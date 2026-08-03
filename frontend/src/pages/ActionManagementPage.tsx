import { useEffect, useMemo, useRef, useState, type ChangeEvent } from 'react';
import { Download, Edit3, Plus, Save, Trash2, Upload, Workflow } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { Textarea } from '@/components/ui/textarea';
import {
  useCreateCustomAction,
  useCustomActions,
  useDeleteCustomAction,
  useExportCustomAction,
  useImportCustomAction,
  useMigrateLegacyCustomActions,
  useUpdateCustomAction,
} from '@/hooks/use-custom-actions';
import { readLegacyCustomActionDefinitions } from '@/lib/custom-action-legacy';
import {
  getCustomActionScopeLabel,
  getCustomActionSourceLabel,
} from '@/lib/custom-action-scope';
import type { Action, CustomAction, CustomActionExportEnvelope, CustomActionParam } from '@/types';

const SYSTEM_ACTIONS = [
  '导航到 URL',
  '点击元素',
  '打印',
  '填充输入框',
  '拖动元素',
  '等待',
  '延时',
  '提取元素',
  '提取存储',
  '设置请求头',
  'API 请求',
  'AI 交互',
  '元素拾取',
  '识别验证码',
  '多点找色',
  '循环列表',
  '步骤循环',
  '条件分支',
  '断言检查',
  '记录失败',
  '记录结果',
];

const EMPTY_ACTIONS_TEXT = '[\n  {\n    "type": "click",\n    "selector": ""\n  }\n]';

function formatActions(actions: Action[]): string {
  return JSON.stringify(actions || [], null, 2);
}

function parseActions(text: string): Action[] {
  const parsed = JSON.parse(text || '[]');
  if (!Array.isArray(parsed)) {
    throw new Error('动作序列必须是数组');
  }
  return parsed as Action[];
}

function getErrorMessage(error: unknown, fallback: string) {
  if (error && typeof error === 'object' && 'response' in error) {
    const data = (error as { response?: { data?: { detail?: string } } }).response?.data;
    if (data?.detail) return data.detail;
  }
  return fallback;
}

// 读取动作时把 params_schema 规整为可编辑的 {key,label,default} 列表
function normalizeParamsSchema(raw: unknown): CustomActionParam[] {
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((item): item is Record<string, any> => Boolean(item) && typeof item === 'object')
    .map((item) => ({
      key: String(item.key ?? ''),
      label: typeof item.label === 'string' ? item.label : '',
      default: item.default === undefined || item.default === null ? '' : String(item.default),
    }));
}

// 保存时清洗：丢弃无 key 的项；空数组转为 null 交给后端（可选字段）
function serializeParamsSchema(items: CustomActionParam[]): CustomActionParam[] | null {
  const cleaned = items
    .map((item) => ({
      key: item.key.trim(),
      label: (item.label || '').trim(),
      default: item.default ?? '',
    }))
    .filter((item) => item.key);
  return cleaned.length > 0 ? cleaned : null;
}

export function ActionManagementPage() {
  const { data, isLoading } = useCustomActions();
  const createCustomAction = useCreateCustomAction();
  const updateCustomAction = useUpdateCustomAction();
  const deleteCustomAction = useDeleteCustomAction();
  const exportCustomAction = useExportCustomAction();
  const importCustomAction = useImportCustomAction();
  const customActions = data?.data || [];
  useMigrateLegacyCustomActions(data?.data);
  const legacyOnlyActions = useMemo(() => {
    const serverKeys = new Set(customActions.map((item) => item.type_key));
    return readLegacyCustomActionDefinitions().filter(
      (item) => item.id && !serverKeys.has(item.id),
    );
  }, [customActions]);
  const [editing, setEditing] = useState<CustomAction | null>(null);
  const [name, setName] = useState('');
  const [typeKey, setTypeKey] = useState('');
  const [description, setDescription] = useState('');
  const [enabled, setEnabled] = useState(true);
  const [actionsText, setActionsText] = useState(EMPTY_ACTIONS_TEXT);
  const [paramsSchema, setParamsSchema] = useState<CustomActionParam[]>([]);
  const importInputRef = useRef<HTMLInputElement>(null);

  const isEditingSystem = Boolean(editing?.is_system);
  const busy =
    createCustomAction.isPending || updateCustomAction.isPending || deleteCustomAction.isPending;
  const enabledCount = useMemo(
    () => customActions.filter((item) => item.enabled && !item.is_system).length,
    [customActions],
  );

  useEffect(() => {
    if (!editing) return;
    setName(editing.name);
    setTypeKey(editing.type_key);
    setDescription(editing.description || '');
    setEnabled(editing.enabled);
    setActionsText(formatActions(editing.actions));
    setParamsSchema(normalizeParamsSchema(editing.params_schema));
  }, [editing]);

  const resetForm = () => {
    setEditing(null);
    setName('');
    setTypeKey('');
    setDescription('');
    setEnabled(true);
    setActionsText(EMPTY_ACTIONS_TEXT);
    setParamsSchema([]);
  };

  const save = async () => {
    if (!name.trim()) {
      toast.error('请填写动作名称');
      return;
    }
    if (isEditingSystem) {
      toast.error('系统内置动作不能修改');
      return;
    }

    let actions: Action[];
    try {
      actions = parseActions(actionsText);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '动作 JSON 无法解析');
      return;
    }

    const payload = {
      name: name.trim(),
      type_key: typeKey.trim(),
      description: description.trim(),
      enabled,
      actions,
      params_schema: serializeParamsSchema(paramsSchema),
    };

    try {
      if (editing) {
        await updateCustomAction.mutateAsync({ id: editing.id, data: payload });
        toast.success('自定义动作已更新');
      } else {
        await createCustomAction.mutateAsync(payload);
        toast.success('自定义动作已添加');
      }
      resetForm();
    } catch (error) {
      toast.error(getErrorMessage(error, editing ? '更新失败' : '添加失败'));
    }
  };

  const remove = async (item: CustomAction) => {
    if (item.is_system) {
      toast.error('系统内置动作不能删除');
      return;
    }
    if (!window.confirm(`确定删除自定义动作“${item.name}”？`)) return;
    try {
      await deleteCustomAction.mutateAsync(item.id);
      if (editing?.id === item.id) resetForm();
      toast.success('自定义动作已删除');
    } catch (error) {
      toast.error(getErrorMessage(error, '删除失败'));
    }
  };

  const addParam = () => setParamsSchema((prev) => [...prev, { key: '', label: '', default: '' }]);
  const updateParam = (index: number, patch: Partial<CustomActionParam>) =>
    setParamsSchema((prev) => prev.map((item, i) => (i === index ? { ...item, ...patch } : item)));
  const removeParam = (index: number) =>
    setParamsSchema((prev) => prev.filter((_, i) => i !== index));

  const exportAction = async (item: CustomAction) => {
    try {
      const envelope = await exportCustomAction.mutateAsync(item.id);
      const blob = new Blob([JSON.stringify(envelope, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `${item.type_key || 'custom-action'}.json`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      toast.success('已导出为 JSON 文件');
    } catch (error) {
      toast.error(getErrorMessage(error, '导出失败'));
    }
  };

  const triggerImport = () => importInputRef.current?.click();

  const handleImportFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = ''; // 允许再次选择同名文件
    if (!file) return;
    let envelope: CustomActionExportEnvelope;
    try {
      envelope = JSON.parse(await file.text());
    } catch {
      toast.error('文件不是有效的 JSON');
      return;
    }
    try {
      await importCustomAction.mutateAsync(envelope);
      toast.success('自定义动作已导入');
    } catch (error) {
      toast.error(getErrorMessage(error, '导入失败'));
    }
  };

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-6 p-4 md:p-6">
      <div className="flex flex-col gap-2 md:flex-row md:items-end md:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-normal">动作管理</h1>
          <p className="text-sm text-muted-foreground">
            管理可复用的自定义动作模板；插入站点时会保存为步骤快照，后续修改模板不会自动改动已插入的站点。
          </p>
        </div>
        <div className="text-sm text-muted-foreground">已启用 {enabledCount} 个自定义动作</div>
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_420px]">
        <div className="space-y-4">
          {legacyOnlyActions.length > 0 && (
            <Card>
              <CardHeader className="space-y-2">
                <div className="font-medium">待迁移的本机临时动作</div>
                <p className="text-sm text-muted-foreground">
                  这些动作来自旧版本地保存或后端不可用时的临时保存；后端可用后会自动迁移到动作管理。
                </p>
              </CardHeader>
              <CardContent>
                <div className="flex flex-wrap gap-2">
                  {legacyOnlyActions.map((item) => (
                    <span
                      key={item.id}
                      className="rounded-md border bg-muted/30 px-2 py-1 text-xs text-muted-foreground"
                    >
                      {item.label}
                    </span>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader className="space-y-2">
              <div className="flex items-center gap-2 font-medium">
                <Workflow className="h-4 w-4 text-primary" />
                系统内置动作
              </div>
              <p className="text-sm text-muted-foreground">
                这些动作由执行器提供，只能在动作编辑中使用。
              </p>
            </CardHeader>
            <CardContent>
              <div className="flex flex-wrap gap-2">
                {SYSTEM_ACTIONS.map((item) => (
                  <span
                    key={item}
                    className="rounded-md border bg-muted/30 px-2 py-1 text-xs text-muted-foreground"
                  >
                    {item}
                  </span>
                ))}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="space-y-2">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <div className="font-medium">自定义动作</div>
                  <p className="mt-1 text-sm text-muted-foreground">
                    可编辑、删除，并会出现在动作编辑器的动作类型中。
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <input
                    ref={importInputRef}
                    type="file"
                    accept="application/json,.json"
                    className="hidden"
                    onChange={handleImportFile}
                    aria-hidden="true"
                    tabIndex={-1}
                  />
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={triggerImport}
                    disabled={importCustomAction.isPending}
                  >
                    <Upload className="h-4 w-4" />
                    导入
                  </Button>
                  <Button type="button" variant="outline" size="sm" onClick={resetForm}>
                    <Plus className="h-4 w-4" />
                    新建
                  </Button>
                </div>
              </div>
            </CardHeader>
            <CardContent>
              {isLoading ? (
                <div className="rounded-md border p-4 text-sm text-muted-foreground">
                  正在加载动作...
                </div>
              ) : customActions.length === 0 ? (
                <div className="rounded-md border border-dashed p-6 text-center text-sm text-muted-foreground">
                  还没有自定义动作。
                </div>
              ) : (
                <div className="divide-y rounded-md border">
                  {customActions.map((item) => (
                    <div key={item.id} className="flex items-start justify-between gap-3 p-3">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium">{item.name}</span>
                          <span className="rounded-md bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                            custom:{item.type_key}
                          </span>
                          <span className="rounded-md bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                            {getCustomActionScopeLabel(item)}
                          </span>
                          {getCustomActionSourceLabel(item) ? (
                            <span className="rounded-md bg-primary/10 px-2 py-0.5 text-xs text-primary">
                              {getCustomActionSourceLabel(item)}
                            </span>
                          ) : null}
                          {item.is_system && (
                            <span className="rounded-md bg-secondary px-2 py-0.5 text-xs">
                              系统内置
                            </span>
                          )}
                          {!item.enabled && (
                            <span className="rounded-md bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                              已停用
                            </span>
                          )}
                        </div>
                        <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">
                          {item.description || `包含 ${item.actions.length} 个步骤`}
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => setEditing(item)}
                        >
                          <Edit3 className="h-3.5 w-3.5" />
                          编辑
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => exportAction(item)}
                          disabled={exportCustomAction.isPending}
                        >
                          <Download className="h-3.5 w-3.5" />
                          导出
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => remove(item)}
                          disabled={item.is_system || busy}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          删除
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </div>

        <Card className="h-fit">
          <CardHeader className="space-y-2">
            <div className="font-medium">{editing ? '编辑自定义动作' : '添加自定义动作'}</div>
            <p className="text-sm text-muted-foreground">
              保存后可在站点的动作编辑器中选择；选择时复制为快照，删除模板不会破坏已插入步骤。
            </p>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="custom-action-name">动作名称</Label>
              <Input
                id="custom-action-name"
                value={name}
                onChange={(event) => setName(event.target.value)}
                disabled={isEditingSystem}
                placeholder="例如：登录并进入查询页"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="custom-action-key">动作标识</Label>
              <Input
                id="custom-action-key"
                value={typeKey}
                onChange={(event) => setTypeKey(event.target.value)}
                disabled={isEditingSystem}
                placeholder="可选，例如 login_query"
              />
              <p className="text-xs text-muted-foreground">
                使用时会显示为 custom:动作标识；留空会自动生成。
              </p>
            </div>
            <div className="space-y-2">
              <Label htmlFor="custom-action-description">说明</Label>
              <Input
                id="custom-action-description"
                value={description}
                onChange={(event) => setDescription(event.target.value)}
                disabled={isEditingSystem}
                placeholder="可选"
              />
            </div>
            <div className="flex items-center justify-between rounded-md border p-3">
              <div>
                <Label htmlFor="custom-action-enabled">启用</Label>
                <p className="text-xs text-muted-foreground">
                  停用后不会出现在动作编辑器的新增列表中。
                </p>
              </div>
              <Switch
                id="custom-action-enabled"
                checked={enabled}
                onCheckedChange={setEnabled}
                disabled={isEditingSystem}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="custom-action-actions">动作序列 JSON</Label>
              <Textarea
                id="custom-action-actions"
                value={actionsText}
                onChange={(event) => setActionsText(event.target.value)}
                disabled={isEditingSystem}
                className="min-h-[260px] font-mono text-xs"
              />
            </div>
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <Label>参数（引用时填写的变量）</Label>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={addParam}
                  disabled={isEditingSystem}
                >
                  <Plus className="h-3.5 w-3.5" />
                  添加参数
                </Button>
              </div>
              <p className="text-xs text-muted-foreground">
                在动作步骤里用 <code>{'${key}'}</code>{' '}
                占位；引用该动作到站点时会按这里的定义渲染变量输入框。
              </p>
              {paramsSchema.length === 0 ? (
                <div className="rounded-md border border-dashed p-3 text-center text-xs text-muted-foreground">
                  暂无参数。无参数的动作可直接引用。
                </div>
              ) : (
                <div className="space-y-2">
                  {paramsSchema.map((param, index) => (
                    <div
                      key={index}
                      className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)_auto] items-end gap-2 rounded-md border p-2"
                    >
                      <div className="space-y-1">
                        <Label className="text-xs" htmlFor={`param-key-${index}`}>
                          变量名 key
                        </Label>
                        <Input
                          id={`param-key-${index}`}
                          value={param.key}
                          onChange={(event) => updateParam(index, { key: event.target.value })}
                          disabled={isEditingSystem}
                          placeholder="username"
                          className="h-8 font-mono text-xs"
                        />
                      </div>
                      <div className="space-y-1">
                        <Label className="text-xs" htmlFor={`param-label-${index}`}>
                          显示标签
                        </Label>
                        <Input
                          id={`param-label-${index}`}
                          value={param.label || ''}
                          onChange={(event) => updateParam(index, { label: event.target.value })}
                          disabled={isEditingSystem}
                          placeholder="账号"
                          className="h-8 text-xs"
                        />
                      </div>
                      <div className="space-y-1">
                        <Label className="text-xs" htmlFor={`param-default-${index}`}>
                          默认值
                        </Label>
                        <Input
                          id={`param-default-${index}`}
                          value={param.default || ''}
                          onChange={(event) => updateParam(index, { default: event.target.value })}
                          disabled={isEditingSystem}
                          placeholder="可选"
                          className="h-8 text-xs"
                        />
                      </div>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        className="h-8 w-8 text-destructive"
                        onClick={() => removeParam(index)}
                        disabled={isEditingSystem}
                        aria-label={`删除参数 #${index + 1}`}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </div>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={resetForm}>
                取消
              </Button>
              <Button type="button" onClick={save} disabled={busy || isEditingSystem}>
                <Save className="h-4 w-4" />
                保存
              </Button>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
