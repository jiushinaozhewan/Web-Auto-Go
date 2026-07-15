import { useEffect, useState } from 'react';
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
import { Card, CardContent, CardHeader } from '@/components/ui/card';
import { Textarea } from '@/components/ui/textarea';
import {
  ChevronDown,
  ChevronUp,
  Bot,
  Clock,
  Database,
  GitBranch,
  Globe,
  GripVertical,
  ListChecks,
  MousePointer,
  Move,
  Navigation,
  Pencil,
  Plus,
  Printer,
  Repeat2,
  ScanText,
  Settings,
  ShieldCheck,
  Trash2,
  Type,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { toast } from 'sonner';
import type { Action } from '@/types';
import { CAPTCHA_ACTION_TIMEOUT_MS } from '@/lib/action-defaults';
import { useCaptchaStrategies } from '@/hooks/use-captcha';

interface ActionFlowEditorDialogProps {
  open: boolean;
  actions: Action[];
  loopCount?: number;
  actionIntervalMs?: number;
  onOpenChange: (open: boolean) => void;
  onSave: (actions: Action[], loopCount: number, actionIntervalMs: number) => Promise<void>;
}

type ChildKey = 'actions' | 'then' | 'else';
type ActionListPath = Array<number | ChildKey>;

const CHILD_KEYS: ChildKey[] = ['actions', 'then', 'else'];
const SELECT_CLASS =
  'flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring';
const ACTION_ROW_CLASS =
  'group rounded-md border bg-background transition-colors hover:border-primary/40';

interface ActionTypeDefinition {
  value: string;
  label: string;
  icon: LucideIcon;
  custom?: boolean;
}

interface CustomActionDefinition {
  id: string;
  label: string;
  actions: Action[];
}

interface ColorPoint {
  x: number;
  y: number;
  color: string;
  tolerance?: number;
  label?: string;
}

const CUSTOM_ACTION_STORAGE_KEY = 'auto-login-v2.custom-action-types';

const BUILTIN_ACTION_TYPES: ActionTypeDefinition[] = [
  { value: 'navigate', label: '导航到 URL', icon: Navigation },
  { value: 'click', label: '点击元素', icon: MousePointer },
  { value: 'print', label: '打印', icon: Printer },
  { value: 'fill', label: '填充输入框', icon: Type },
  { value: 'drag', label: '拖动元素', icon: Move },
  { value: 'wait', label: '等待', icon: Clock },
  { value: 'delay', label: '延时', icon: Clock },
  { value: 'extract', label: '提取元素', icon: Database },
  { value: 'extract_storage', label: '提取存储', icon: Database },
  { value: 'set_header', label: '设置请求头', icon: Settings },
  { value: 'api_request', label: 'API 请求', icon: Globe },
  { value: 'ai_interaction', label: 'AI 交互', icon: Bot },
  { value: 'pick', label: '元素拾取', icon: MousePointer },
  { value: 'solve_captcha', label: '识别验证码', icon: ScanText },
  { value: 'find_colors', label: '多点找色', icon: ScanText },
  { value: 'for_each', label: '循环列表', icon: Repeat2 },
  { value: 'assert', label: '断言检查', icon: ShieldCheck },
  { value: 'record_failure', label: '记录失败', icon: ListChecks },
  { value: 'record_result', label: '记录结果', icon: Database },
];

const STRUCTURE_ACTION_TYPES: ActionTypeDefinition[] = [
  { value: 'group', label: '步骤循环', icon: Repeat2 },
  { value: 'if', label: '条件分支', icon: GitBranch },
];

const AI_PROFILE_OPTIONS = [
  { value: 'local', label: '本地模型' },
  { value: 'online_light', label: '联网轻量级模型' },
  { value: 'online_multimodal', label: '联网多模态模型' },
];

function isCustomActionType(type: string) {
  return type === 'custom_action' || type.startsWith('custom:');
}

function isStructureActionType(type: string) {
  return STRUCTURE_ACTION_TYPES.some((item) => item.value === type);
}

function cloneActions(actions: Action[]): Action[] {
  return JSON.parse(JSON.stringify(actions || []));
}

function sanitizeCustomActionId(label: string, existing: CustomActionDefinition[]) {
  const ascii = label
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
  const base = ascii || 'custom_action';
  let suffix = 1;
  let id = `${base}_${suffix}`;
  const used = new Set(existing.map((item) => item.id));
  while (used.has(id)) {
    suffix += 1;
    id = `${base}_${suffix}`;
  }
  return id;
}

function loadCustomActionDefinitions(): CustomActionDefinition[] {
  if (typeof window === 'undefined') return [];
  try {
    const raw = window.localStorage.getItem(CUSTOM_ACTION_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (item): item is CustomActionDefinition =>
          item &&
          typeof item.id === 'string' &&
          typeof item.label === 'string' &&
          Array.isArray(item.actions),
      )
      .map((item) => ({
        id: item.id,
        label: item.label,
        actions: cloneActions(item.actions),
      }));
  } catch {
    return [];
  }
}

function saveCustomActionDefinitions(definitions: CustomActionDefinition[]) {
  if (typeof window === 'undefined') return;
  window.localStorage.setItem(CUSTOM_ACTION_STORAGE_KEY, JSON.stringify(definitions));
}

function getActionTypeOptions(customActionTypes: CustomActionDefinition[]): ActionTypeDefinition[] {
  return [
    ...BUILTIN_ACTION_TYPES,
    ...customActionTypes.map((item) => ({
      value: `custom:${item.id}`,
      label: item.label,
      icon: Settings,
      custom: true,
    })),
  ];
}

function getAllActionTypeDefinitions(customActionTypes: CustomActionDefinition[]): ActionTypeDefinition[] {
  return [...getActionTypeOptions(customActionTypes), ...STRUCTURE_ACTION_TYPES];
}

function getActionTypeInfo(type: string, customActionTypes: CustomActionDefinition[] = []) {
  const actionTypes = getAllActionTypeDefinitions(customActionTypes);
  return (
    actionTypes.find((item) => item.value === type) || {
      value: type,
      label: `未知动作（${type}）`,
      icon: Settings,
    }
  );
}

function createAction(type: string = 'click', customActionTypes: CustomActionDefinition[] = []): Action {
  if (isCustomActionType(type)) {
    const customId = type.startsWith('custom:') ? type.slice('custom:'.length) : '';
    const definition = customActionTypes.find((item) => item.id === customId);
    return {
      type,
      action_name: definition?.label || '自定义动作',
      custom_type_label: definition?.label || '自定义动作',
      params: {},
      actions: cloneActions(definition?.actions || []),
    };
  }

  switch (type) {
    case 'navigate':
      return { type, url: '', timeout: 30000 };
    case 'fill':
      return { type, selector: '', value: '' };
    case 'wait':
      return { type, condition: 'timeout', duration: 1000 };
    case 'delay':
      return { type, duration: 1000 };
    case 'drag':
      return { type, selector: '', offset_x: 0, offset_y: 0, steps: 10 };
    case 'print':
      return { type, timeout: 30000 };
    case 'extract':
      return { type, selector: '', extract: 'innerText', trim: true };
    case 'extract_storage':
      return { type, storage_type: 'localStorage', key: '', save_as: '' };
    case 'set_header':
      return { type, name: '', value: '' };
    case 'api_request':
      return { type, method: 'GET', url: '', headers: {}, body: {} };
    case 'ai_interaction':
      return {
        type,
        action_name: 'AI 交互',
        ai_profile: 'online_light',
        prompt: '',
        system_prompt: '',
        save_as: 'ai_response',
        token_limit: 1000,
        timeout: 30000,
        temperature: 0.2,
        as_result: true,
        result_label: 'AI 返回',
        fail_on_empty: true,
      };
    case 'pick':
      return { type, duration: 10 * 60 * 1000 };
    case 'solve_captcha':
      return {
        type,
        source: { mode: 'dom', selector: '', attribute: 'screenshot' },
        timeout: CAPTCHA_ACTION_TIMEOUT_MS,
        save_as: 'captcha_text',
        allow_manual: true,
      };
    case 'find_colors':
      return {
        type,
        action_name: '多点找色',
        points: [{ x: 0, y: 0, color: '#ffffff', tolerance: 10 }],
        match_mode: 'all',
        save_as: 'color_match',
        as_result: true,
      };
    case 'for_each':
      return {
        type,
        action_name: '批量处理',
        items: [],
        item_var: 'item',
        on_error: 'continue',
        collect_failures: true,
        actions: [],
      };
    case 'group':
      return {
        type,
        action_name: '步骤循环',
        repeat_count: 2,
        on_error: 'stop',
        actions: [],
      };
    case 'if':
      return {
        type,
        action_name: '条件判断',
        condition: { kind: 'selector_exists', selector: '', timeout: 1000 },
        then: [],
        else: [],
      };
    case 'assert':
      return {
        type,
        action_name: '断言检查',
        condition: { kind: 'selector_exists', selector: '', timeout: 1000 },
        message: '未满足条件',
      };
    case 'record_failure':
      return { type, label: '失败项', item: '${__loop_item__}', reason: '执行失败' };
    case 'record_result':
      return { type, label: '执行结果', value: '' };
    default:
      return { type, selector: '' };
  }
}

function isChildKey(value: unknown): value is ChildKey {
  return typeof value === 'string' && CHILD_KEYS.includes(value as ChildKey);
}

function coerceItems(value: unknown): unknown[] {
  const source = typeof value === 'string' ? value.split(/\r?\n/) : Array.isArray(value) ? value : [];
  const items: unknown[] = [];
  for (const item of source) {
    if (typeof item === 'string') {
      const trimmed = item.trim();
      if (trimmed) items.push(trimmed);
    } else if (item !== null && item !== undefined) {
      items.push(item);
    }
  }
  return items;
}

function itemsToText(value: unknown): string {
  if (typeof value === 'string') return value;
  if (!Array.isArray(value)) return '';
  return value
    .map((item) => (typeof item === 'string' ? item : JSON.stringify(item)))
    .join('\n');
}

function normalizeColorPoint(point: unknown): ColorPoint {
  const source =
    point && typeof point === 'object' && !Array.isArray(point)
      ? (point as Record<string, unknown>)
      : {};
  return {
    x: Number(source.x) || 0,
    y: Number(source.y) || 0,
    color: String(source.color || '#ffffff'),
    tolerance: Number(source.tolerance ?? 10) || 0,
    label: typeof source.label === 'string' ? source.label : '',
  };
}

function coerceColorPoints(value: unknown): ColorPoint[] {
  if (!Array.isArray(value)) return [normalizeColorPoint({})];
  const points = value.map(normalizeColorPoint);
  return points.length > 0 ? points : [normalizeColorPoint({})];
}

function normalizeActionTree(actions: Action[]): Action[] {
  return actions.map((action) => {
    const next: Action = { ...action };
    if (next.type === 'for_each') {
      next.items = coerceItems(next.items);
    }
    if (next.type === 'find_colors') {
      next.points = coerceColorPoints(next.points);
    }
    if (next.type === 'solve_captcha' && !Number.isFinite(Number(next.timeout))) {
      next.timeout = CAPTCHA_ACTION_TIMEOUT_MS;
    }
    for (const key of CHILD_KEYS) {
      if (Array.isArray(next[key])) {
        next[key] = normalizeActionTree(next[key]);
      }
    }
    return next;
  });
}

function updateListAtPath(
  current: Action[],
  path: ActionListPath,
  updater: (items: Action[]) => Action[],
): Action[] {
  if (path.length === 0) return updater(current);

  const [rawIndex, rawKey, ...rest] = path;
  if (typeof rawIndex !== 'number' || !isChildKey(rawKey)) return current;

  return current.map((action, index) => {
    if (index !== rawIndex) return action;
    const childActions = Array.isArray(action[rawKey]) ? action[rawKey] : [];
    return {
      ...action,
      [rawKey]: updateListAtPath(childActions, rest, updater),
    };
  });
}

function getListAtPath(current: Action[], path: ActionListPath): Action[] {
  if (path.length === 0) return current;
  const [rawIndex, rawKey, ...rest] = path;
  if (typeof rawIndex !== 'number' || !isChildKey(rawKey)) return [];
  const action = current[rawIndex];
  if (!action || !Array.isArray(action[rawKey])) return [];
  return getListAtPath(action[rawKey], rest);
}

function getListLengthAtPath(current: Action[], path: ActionListPath): number {
  return getListAtPath(current, path).length;
}

function defaultCondition(kind: string) {
  if (kind === 'context_equals' || kind === 'context_not_equals') {
    return { kind, name: '', value: '' };
  }
  if (kind === 'template_equals' || kind === 'template_not_equals') {
    return { kind, left: '', right: '' };
  }
  if (kind === 'text_contains') {
    return { kind, selector: '', text: '', timeout: 1000 };
  }
  return { kind, selector: '', timeout: 1000 };
}

function actionPathKey(path: ActionListPath, index?: number): string {
  const parts = [...path];
  if (typeof index === 'number') parts.push(index);
  return parts.length ? parts.join('.') : 'root';
}

function compactValue(value: unknown, fallback = '未设置'): string {
  if (value === null || value === undefined || value === '') return fallback;
  if (Array.isArray(value)) return `${value.length} 项`;
  if (typeof value === 'object') return '已配置';
  return String(value);
}

function conditionSummary(condition: unknown): string {
  if (!condition || typeof condition !== 'object' || Array.isArray(condition)) return '未配置条件';
  const current = condition as Record<string, unknown>;
  const kind = String(current.kind || 'selector_exists');

  if (kind === 'selector_exists') return `元素存在 ${compactValue(current.selector)}`;
  if (kind === 'selector_not_exists') return `元素不存在 ${compactValue(current.selector)}`;
  if (kind === 'text_contains') {
    return `${compactValue(current.selector)} 包含 ${compactValue(current.text)}`;
  }
  if (kind === 'context_equals') return `${compactValue(current.name)} = ${compactValue(current.value)}`;
  if (kind === 'context_not_equals') return `${compactValue(current.name)} != ${compactValue(current.value)}`;
  if (kind === 'template_equals') return `${compactValue(current.left)} = ${compactValue(current.right)}`;
  if (kind === 'template_not_equals') return `${compactValue(current.left)} != ${compactValue(current.right)}`;
  return kind;
}

function actionSummary(action: Action): string {
  switch (action.type) {
    case 'navigate':
      return compactValue(action.url, '未设置 URL');
    case 'click':
      return action.expect_download
        ? `${compactValue(action.selector, '未设置选择器')} → 下载文件`
        : compactValue(action.selector, '未设置选择器');
    case 'print':
      return action.expect_download ? '等待下载文件' : '记录打印动作';
    case 'fill':
      return `${compactValue(action.selector, '未设置选择器')} ← ${compactValue(action.value, '未设置填充值')}`;
    case 'wait':
      return typeof action.condition === 'string'
        ? `${action.condition}${action.selector ? ` ${action.selector}` : ''}`
        : conditionSummary(action.condition);
    case 'delay':
      return `${compactValue(action.duration || 1000)} ms`;
    case 'drag':
      return `${compactValue(action.selector, '未设置选择器')} → ${action.target_selector || `${action.offset_x || 0}, ${action.offset_y || 0}`}`;
    case 'extract':
      return `${compactValue(action.selector, '未设置选择器')} → ${action.save_as || action.result_label || '变量/结果'}`;
    case 'extract_storage':
      return `${action.storage_type || 'localStorage'}:${compactValue(action.key, '未设置 Key')}`;
    case 'set_header':
      return `${compactValue(action.name, '未设置 Header')} = ${compactValue(action.value, '未设置值')}`;
    case 'api_request':
      return `${action.method || 'GET'} ${compactValue(action.url, '未设置 URL')}`;
    case 'ai_interaction':
      return `${action.ai_profile || 'online_light'} → ${action.save_as || 'ai_response'}`;
    case 'solve_captcha':
      return `${action.strategy_id || '自动选择'} / ${action.source?.mode || 'dom'} → ${action.save_as || 'captcha_text'}`;
    case 'find_colors':
      return `${coerceColorPoints(action.points).length} 点，${action.match_mode === 'any' ? '任一点匹配' : '全部匹配'} → ${action.save_as || 'color_match'}`;
    case 'for_each':
      return `${coerceItems(action.items).length} 项，变量 ${action.item_var || 'item'}，失败${action.on_error === 'stop' ? '停止' : '继续'}`;
    case 'group':
      return `循环 ${action.repeat_count || 1} 次，${childCount(action)} 个步骤`;
    case 'if':
      return conditionSummary(action.condition);
    case 'assert':
      return `${conditionSummary(action.condition)}，失败：${action.message || '断言失败'}`;
    case 'record_failure':
      return `${action.item || '${__loop_item__}'}：${action.reason || '执行失败'}`;
    case 'record_result':
      return `${action.label || '执行结果'} = ${compactValue(action.value, '未设置值')}`;
    default:
      return action.selector || action.url || action.action_name || '未配置摘要';
  }
}

function childCount(action: Action): number {
  return (
    (Array.isArray(action.actions) ? action.actions.length : 0) +
    (Array.isArray(action.then) ? action.then.length : 0) +
    (Array.isArray(action.else) ? action.else.length : 0)
  );
}

export function ActionFlowEditorDialog({
  open,
  actions: initialActions,
  loopCount: initialLoopCount,
  actionIntervalMs: initialActionIntervalMs,
  onOpenChange,
  onSave,
}: ActionFlowEditorDialogProps) {
  const [actions, setActions] = useState<Action[]>([]);
  const [loopCount, setLoopCount] = useState<number>(initialLoopCount || 1);
  const [actionIntervalMs, setActionIntervalMs] = useState<number>(initialActionIntervalMs || 0);
  const [expandedActions, setExpandedActions] = useState<Record<string, boolean>>({});
  const [customActionTypes, setCustomActionTypes] = useState<CustomActionDefinition[]>([]);
  const [customActionName, setCustomActionName] = useState('');
  const [saving, setSaving] = useState(false);
  const { data: captchaStrategies = [], isLoading: captchaStrategiesLoading } = useCaptchaStrategies();

  useEffect(() => {
    if (open) {
      setActions(normalizeActionTree(JSON.parse(JSON.stringify(initialActions || []))));
      setLoopCount(initialLoopCount || 1);
      setActionIntervalMs(initialActionIntervalMs || 0);
      setExpandedActions({});
      setCustomActionTypes(loadCustomActionDefinitions());
      setCustomActionName('');
    }
  }, [open, initialActions, initialLoopCount, initialActionIntervalMs]);

  const normalizeLoopCount = (value: number) => {
    if (!Number.isFinite(value)) return 1;
    const intValue = Math.trunc(value);
    if (intValue < 1) return 1;
    if (intValue > 100) return 100;
    return intValue;
  };

  const normalizeActionIntervalMs = (value: number) => {
    if (!Number.isFinite(value)) return 0;
    const intValue = Math.trunc(value);
    if (intValue < 0) return 0;
    if (intValue > 600000) return 600000;
    return intValue;
  };

  const setActionList = (path: ActionListPath, updater: (items: Action[]) => Action[]) => {
    setActions((current) => updateListAtPath(current, path, updater));
  };

  const addAction = (path: ActionListPath, index?: number, type: string = 'click') => {
    const insertAt = index === undefined ? undefined : index + 1;
    setActionList(path, (items) => {
      const next = [...items];
      const resolvedIndex = insertAt === undefined ? next.length : insertAt;
      next.splice(resolvedIndex, 0, createAction(type, customActionTypes));
      return next;
    });
    const resolvedIndex = insertAt === undefined ? getListLengthAtPath(actions, path) : insertAt;
    setExpandedActions((current) => ({ ...current, [actionPathKey(path, resolvedIndex)]: true }));
  };

  const removeAction = (path: ActionListPath, index: number) => {
    setActionList(path, (items) => items.filter((_, itemIndex) => itemIndex !== index));
  };

  const moveAction = (path: ActionListPath, index: number, direction: 'up' | 'down') => {
    setActionList(path, (items) => {
      const nextIndex = direction === 'up' ? index - 1 : index + 1;
      if (nextIndex < 0 || nextIndex >= items.length) return items;
      const next = [...items];
      [next[index], next[nextIndex]] = [next[nextIndex], next[index]];
      return next;
    });
  };

  const updateAction = (path: ActionListPath, index: number, field: string, value: unknown) => {
    setActionList(path, (items) =>
      items.map((action, itemIndex) =>
        itemIndex === index ? { ...action, [field]: value } : action,
      ),
    );
  };

  const changeActionType = (path: ActionListPath, index: number, type: string) => {
    setActionList(path, (items) =>
      items.map((action, itemIndex) => {
        if (itemIndex !== index) return action;
        const next = createAction(type, customActionTypes);
        if (action.action_name) next.action_name = action.action_name;
        if (action.selector && ['click', 'fill', 'wait', 'extract', 'drag'].includes(type)) {
          next.selector = action.selector;
        }
        return next;
      }),
    );
  };

  const persistCustomActionTypes = (definitions: CustomActionDefinition[]) => {
    setCustomActionTypes(definitions);
    saveCustomActionDefinitions(definitions);
  };

  const saveCurrentSequenceAsCustomAction = () => {
    const label = customActionName.trim();
    if (!label) {
      toast.error('请先填写自定义类型名称');
      return;
    }
    if (actions.length === 0) {
      toast.error('当前没有可保存的动作');
      return;
    }

    const definition: CustomActionDefinition = {
      id: sanitizeCustomActionId(label, customActionTypes),
      label,
      actions: normalizeActionTree(cloneActions(actions)),
    };
    persistCustomActionTypes([...customActionTypes, definition]);
    setCustomActionName('');
    toast.success('自定义动作类型已保存');
  };

  const removeCustomActionType = (id: string) => {
    persistCustomActionTypes(customActionTypes.filter((item) => item.id !== id));
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      await onSave(normalizeActionTree(actions), loopCount, actionIntervalMs);
      toast.success('动作序列保存成功');
      onOpenChange(false);
    } catch {
      toast.error('保存失败');
    } finally {
      setSaving(false);
    }
  };

  const renderAddButtons = (path: ActionListPath, index?: number) => {
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="outline" size="sm" className="h-8" onClick={() => addAction(path, index, 'click')}>
          <Plus className="h-3 w-3" />
          添加动作
        </Button>
        <Button variant="outline" size="sm" className="h-8" onClick={() => addAction(path, index, 'group')}>
          <Repeat2 className="h-3 w-3" />
          添加循环
        </Button>
        <Button variant="outline" size="sm" className="h-8" onClick={() => addAction(path, index, 'if')}>
          <GitBranch className="h-3 w-3" />
          添加条件
        </Button>
        <Button variant="outline" size="sm" className="h-8" onClick={() => addAction(path, index, 'assert')}>
          <ShieldCheck className="h-3 w-3" />
          添加断言
        </Button>
      </div>
    );
  };

  const renderConditionEditor = (
    condition: unknown,
    onChange: (condition: Record<string, unknown>) => void,
    idPrefix: string,
  ) => {
    const current =
      condition && typeof condition === 'object' && !Array.isArray(condition)
        ? (condition as Record<string, unknown>)
        : defaultCondition('selector_exists');
    const kind = String(current.kind || 'selector_exists');
    const updateCondition = (patch: Record<string, unknown>) => onChange({ ...current, ...patch });

    return (
      <div className="space-y-3 rounded-md border border-dashed p-3">
        <div className="grid gap-3 sm:grid-cols-3">
          <div className="space-y-2">
            <Label htmlFor={`${idPrefix}-condition-kind`}>判断方式</Label>
            <select
              id={`${idPrefix}-condition-kind`}
              className={SELECT_CLASS}
              value={kind}
              onChange={(event) => onChange(defaultCondition(event.target.value))}
            >
              <option value="selector_exists">元素存在</option>
              <option value="selector_not_exists">元素不存在</option>
              <option value="text_contains">元素文本包含</option>
              <option value="context_equals">变量等于</option>
              <option value="context_not_equals">变量不等于</option>
              <option value="template_equals">表达式等于</option>
              <option value="template_not_equals">表达式不等于</option>
            </select>
          </div>

          {['selector_exists', 'selector_not_exists', 'text_contains'].includes(kind) && (
            <>
              <div className="space-y-2">
                <Label htmlFor={`${idPrefix}-condition-selector`}>选择器</Label>
                <Input
                  id={`${idPrefix}-condition-selector`}
                  value={String(current.selector || '')}
                  onChange={(event) => updateCondition({ selector: event.target.value })}
                  placeholder=".result.success"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor={`${idPrefix}-condition-timeout`}>超时（毫秒）</Label>
                <Input
                  id={`${idPrefix}-condition-timeout`}
                  type="number"
                  value={String(current.timeout || '')}
                  onChange={(event) =>
                    updateCondition({ timeout: parseInt(event.target.value) || undefined })
                  }
                  placeholder="1000"
                />
              </div>
            </>
          )}

          {kind === 'text_contains' && (
            <div className="space-y-2 sm:col-span-3">
              <Label htmlFor={`${idPrefix}-condition-text`}>包含文本</Label>
              <Input
                id={`${idPrefix}-condition-text`}
                value={String(current.text || '')}
                onChange={(event) => updateCondition({ text: event.target.value })}
                placeholder="查询成功"
              />
            </div>
          )}

          {['context_equals', 'context_not_equals'].includes(kind) && (
            <>
              <div className="space-y-2">
                <Label htmlFor={`${idPrefix}-condition-name`}>变量名</Label>
                <Input
                  id={`${idPrefix}-condition-name`}
                  value={String(current.name || '')}
                  onChange={(event) => updateCondition({ name: event.target.value })}
                  placeholder="query"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor={`${idPrefix}-condition-value`}>期望值</Label>
                <Input
                  id={`${idPrefix}-condition-value`}
                  value={String(current.value || '')}
                  onChange={(event) => updateCondition({ value: event.target.value })}
                  placeholder="A001"
                />
              </div>
            </>
          )}

          {['template_equals', 'template_not_equals'].includes(kind) && (
            <>
              <div className="space-y-2">
                <Label htmlFor={`${idPrefix}-condition-left`}>左侧表达式</Label>
                <Input
                  id={`${idPrefix}-condition-left`}
                  value={String(current.left || '')}
                  onChange={(event) => updateCondition({ left: event.target.value })}
                  placeholder="${query}"
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor={`${idPrefix}-condition-right`}>右侧表达式</Label>
                <Input
                  id={`${idPrefix}-condition-right`}
                  value={String(current.right || '')}
                  onChange={(event) => updateCondition({ right: event.target.value })}
                  placeholder="A001"
                />
              </div>
            </>
          )}
        </div>
      </div>
    );
  };

  const renderControlFields = (action: Action, index: number, path: ActionListPath) => {
    const pathKey = [...path, index].join('-') || 'root';
    if (isCustomActionType(action.type)) {
      const childPath: ActionListPath = [...path, index, 'actions'];
      return (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor={`${pathKey}-custom-label`}>自定义类型</Label>
              <Input
                id={`${pathKey}-custom-label`}
                value={action.custom_type_label || action.action_name || ''}
                onChange={(event) => updateAction(path, index, 'custom_type_label', event.target.value)}
                placeholder="例如：多步骤登录"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor={`${pathKey}-custom-params`}>参数（JSON，可选）</Label>
              <Textarea
                id={`${pathKey}-custom-params`}
                value={
                  action.params && typeof action.params === 'object'
                    ? JSON.stringify(action.params, null, 2)
                    : action.params || '{}'
                }
                onChange={(event) => {
                  try {
                    updateAction(path, index, 'params', JSON.parse(event.target.value || '{}'));
                  } catch {
                    updateAction(path, index, 'params', event.target.value);
                  }
                }}
                rows={3}
                className="font-mono"
              />
            </div>
          </div>

          <div className="space-y-3 border-l-2 border-primary/30 pl-4">
            <div className="text-sm font-medium">自定义动作内容</div>
            {renderActionList(Array.isArray(action.actions) ? action.actions : [], childPath)}
          </div>
        </div>
      );
    }

    if (action.type === 'group') {
      const childPath: ActionListPath = [...path, index, 'actions'];
      return (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor={`${pathKey}-repeat-count`}>循环次数</Label>
              <Input
                id={`${pathKey}-repeat-count`}
                type="number"
                min={1}
                max={100}
                value={String(action.repeat_count || 1)}
                onChange={(event) =>
                  updateAction(path, index, 'repeat_count', normalizeLoopCount(parseInt(event.target.value)))
                }
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor={`${pathKey}-group-on-error`}>失败策略</Label>
              <select
                id={`${pathKey}-group-on-error`}
                className={SELECT_CLASS}
                value={action.on_error || 'stop'}
                onChange={(event) => updateAction(path, index, 'on_error', event.target.value)}
              >
                <option value="stop">失败后停止</option>
                <option value="continue">失败后继续下一轮</option>
              </select>
            </div>
          </div>

          <div className="space-y-3 border-l-2 border-primary/30 pl-4">
            <div className="text-sm font-medium">循环步骤</div>
            {renderActionList(Array.isArray(action.actions) ? action.actions : [], childPath)}
          </div>
        </div>
      );
    }

    if (action.type === 'for_each') {
      const childPath: ActionListPath = [...path, index, 'actions'];
      return (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-2">
              <Label htmlFor={`${pathKey}-item-var`}>当前项变量名</Label>
              <Input
                id={`${pathKey}-item-var`}
                value={action.item_var || 'item'}
                onChange={(event) => updateAction(path, index, 'item_var', event.target.value)}
                placeholder="item"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor={`${pathKey}-on-error`}>失败策略</Label>
              <select
                id={`${pathKey}-on-error`}
                className={SELECT_CLASS}
                value={action.on_error || 'continue'}
                onChange={(event) => updateAction(path, index, 'on_error', event.target.value)}
              >
                <option value="continue">失败后继续</option>
                <option value="stop">失败后停止</option>
              </select>
            </div>
            <div className="space-y-2">
              <Label htmlFor={`${pathKey}-max-iterations`}>最大循环次数</Label>
              <Input
                id={`${pathKey}-max-iterations`}
                type="number"
                min={1}
                max={1000}
                value={String(action.max_iterations || 1000)}
                onChange={(event) =>
                  updateAction(path, index, 'max_iterations', parseInt(event.target.value) || 1000)
                }
              />
            </div>
          </div>

          <div className="space-y-2">
            <Label htmlFor={`${pathKey}-items`}>列表内容</Label>
            <Textarea
              id={`${pathKey}-items`}
              value={itemsToText(action.items)}
              onChange={(event) => updateAction(path, index, 'items', coerceItems(event.target.value))}
              rows={5}
              placeholder="每行一个值，例如：&#10;A001&#10;A002&#10;A003"
              className="font-mono"
            />
          </div>

          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={action.collect_failures !== false}
              onChange={(event) => updateAction(path, index, 'collect_failures', event.target.checked)}
              className="h-4 w-4 rounded border-input"
            />
            汇总失败项到执行结果
          </label>

          <div className="space-y-3 border-l-2 border-primary/30 pl-4">
            <div className="text-sm font-medium">循环内动作</div>
            {renderActionList(Array.isArray(action.actions) ? action.actions : [], childPath)}
          </div>
        </div>
      );
    }

    if (action.type === 'if') {
      const thenPath: ActionListPath = [...path, index, 'then'];
      const elsePath: ActionListPath = [...path, index, 'else'];
      return (
        <div className="space-y-4">
          {renderConditionEditor(action.condition, (condition) => updateAction(path, index, 'condition', condition), `${pathKey}-if`)}
          <div className="grid gap-4 lg:grid-cols-2">
            <div className="space-y-3 border-l-2 border-emerald-500/40 pl-4">
              <div className="text-sm font-medium">满足条件时</div>
              {renderActionList(Array.isArray(action.then) ? action.then : [], thenPath)}
            </div>
            <div className="space-y-3 border-l-2 border-amber-500/40 pl-4">
              <div className="text-sm font-medium">不满足条件时</div>
              {renderActionList(Array.isArray(action.else) ? action.else : [], elsePath)}
            </div>
          </div>
        </div>
      );
    }

    if (action.type === 'assert') {
      return (
        <div className="space-y-4">
          {renderConditionEditor(
            action.condition,
            (condition) => updateAction(path, index, 'condition', condition),
            `${pathKey}-assert`,
          )}
          <div className="space-y-2">
            <Label htmlFor={`${pathKey}-assert-message`}>失败原因</Label>
            <Input
              id={`${pathKey}-assert-message`}
              value={action.message || ''}
              onChange={(event) => updateAction(path, index, 'message', event.target.value)}
              placeholder="例如：未查询到结果"
            />
          </div>
        </div>
      );
    }

    if (action.type === 'record_failure') {
      return (
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="space-y-2">
            <Label>失败项</Label>
            <Input
              value={action.item || ''}
              onChange={(event) => updateAction(path, index, 'item', event.target.value)}
              placeholder="${__loop_item__}"
            />
          </div>
          <div className="space-y-2">
            <Label>失败原因</Label>
            <Input
              value={action.reason || ''}
              onChange={(event) => updateAction(path, index, 'reason', event.target.value)}
              placeholder="未查询到结果"
            />
          </div>
          <div className="space-y-2">
            <Label>结果名称</Label>
            <Input
              value={action.label || ''}
              onChange={(event) => updateAction(path, index, 'label', event.target.value)}
              placeholder="失败项"
            />
          </div>
        </div>
      );
    }

    if (action.type === 'record_result') {
      return (
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label>结果名称</Label>
            <Input
              value={action.label || ''}
              onChange={(event) => updateAction(path, index, 'label', event.target.value)}
              placeholder="执行结果"
            />
          </div>
          <div className="space-y-2">
            <Label>结果值</Label>
            <Input
              value={action.value || ''}
              onChange={(event) => updateAction(path, index, 'value', event.target.value)}
              placeholder="${query}"
            />
          </div>
        </div>
      );
    }

    return null;
  };

  const renderNormalFields = (action: Action, index: number, path: ActionListPath) => {
    const setField = (field: string, value: unknown) => updateAction(path, index, field, value);
    const pathKey = actionPathKey(path, index);
    const needsSelector = ['click', 'fill', 'wait', 'extract', 'drag'].includes(action.type);
    const needsTimeout = ['click', 'wait', 'navigate', 'extract', 'drag', 'print'].includes(action.type);
    const colorPoints = coerceColorPoints(action.points);
    const setColorPoint = (pointIndex: number, patch: Partial<ColorPoint>) => {
      setField(
        'points',
        colorPoints.map((point, currentIndex) =>
          currentIndex === pointIndex ? { ...point, ...patch } : point,
        ),
      );
    };

    return (
      <div className="space-y-4">
        {needsSelector && (
          <div className="space-y-2">
            <Label>选择器</Label>
            <Input
              value={action.selector || ''}
              onChange={(event) => setField('selector', event.target.value)}
              placeholder="CSS 选择器，如: button.login, #submit-btn"
            />
          </div>
        )}

        {action.type === 'fill' && (
          <div className="space-y-2">
            <Label>填充值</Label>
            <Input
              value={action.value || ''}
              onChange={(event) => setField('value', event.target.value)}
              placeholder="可使用变量: ${username}, ${password}, ${item}"
            />
          </div>
        )}

        {action.type === 'navigate' && (
          <div className="space-y-2">
            <Label>URL</Label>
            <Input
              value={action.url || ''}
              onChange={(event) => setField('url', event.target.value)}
              placeholder="https://example.com/login"
            />
          </div>
        )}

        {action.type === 'ai_interaction' && (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="space-y-2">
                <Label>使用模型档案</Label>
                <select
                  value={action.ai_profile || 'online_light'}
                  onChange={(event) => setField('ai_profile', event.target.value)}
                  className={SELECT_CLASS}
                >
                  {AI_PROFILE_OPTIONS.map((item) => (
                    <option key={item.value} value={item.value}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-2">
                <Label>保存返回到变量</Label>
                <Input
                  value={action.save_as || 'ai_response'}
                  onChange={(event) => setField('save_as', event.target.value)}
                  placeholder="ai_response"
                />
              </div>
              <div className="space-y-2">
                <Label>结果名称</Label>
                <Input
                  value={action.result_label || ''}
                  onChange={(event) => setField('result_label', event.target.value)}
                  placeholder="AI 返回"
                />
              </div>
            </div>

            <div className="space-y-2">
              <Label>提示词</Label>
              <Textarea
                value={action.prompt || ''}
                onChange={(event) => setField('prompt', event.target.value)}
                rows={7}
                className="font-mono"
                placeholder={'可以使用变量，例如：请根据 ${username} 和 ${captcha_text} 生成下一步操作建议。'}
              />
            </div>

            <div className="space-y-2">
              <Label>系统提示词（可选）</Label>
              <Textarea
                value={action.system_prompt || ''}
                onChange={(event) => setField('system_prompt', event.target.value)}
                rows={3}
                className="font-mono"
                placeholder="例如：你是一个只返回 JSON 的网页自动化助手。"
              />
            </div>

            <div className="grid gap-4 sm:grid-cols-3">
              <div className="space-y-2">
                <Label>本动作 Token 上限</Label>
                <Input
                  type="number"
                  min={1}
                  value={action.token_limit || ''}
                  onChange={(event) => setField('token_limit', parseInt(event.target.value) || undefined)}
                  placeholder="1000"
                />
              </div>
              <div className="space-y-2">
                <Label>超时（毫秒）</Label>
                <Input
                  type="number"
                  min={1000}
                  step={1000}
                  value={action.timeout || ''}
                  onChange={(event) => setField('timeout', parseInt(event.target.value) || undefined)}
                  placeholder="30000"
                />
              </div>
              <div className="space-y-2">
                <Label>温度</Label>
                <Input
                  type="number"
                  min={0}
                  max={2}
                  step={0.1}
                  value={action.temperature ?? ''}
                  onChange={(event) =>
                    setField(
                      'temperature',
                      event.target.value === '' ? undefined : Number(event.target.value),
                    )
                  }
                  placeholder="0.2"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-4">
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={action.as_result !== false}
                  onChange={(event) => setField('as_result', event.target.checked)}
                  className="h-4 w-4 rounded border-input"
                />
                写入执行结果
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={action.fail_on_empty !== false}
                  onChange={(event) => setField('fail_on_empty', event.target.checked)}
                  className="h-4 w-4 rounded border-input"
                />
                空响应视为失败
              </label>
            </div>
          </div>
        )}

        {action.type === 'find_colors' && (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="space-y-2">
                <Label>匹配方式</Label>
                <select
                  value={action.match_mode || 'all'}
                  onChange={(event) => setField('match_mode', event.target.value)}
                  className={SELECT_CLASS}
                >
                  <option value="all">全部点都匹配</option>
                  <option value="any">任意一点匹配</option>
                </select>
              </div>
              <div className="space-y-2">
                <Label>保存变量名</Label>
                <Input
                  value={action.save_as || 'color_match'}
                  onChange={(event) => setField('save_as', event.target.value)}
                  placeholder="color_match"
                />
              </div>
              <div className="space-y-2">
                <Label>结果名称</Label>
                <Input
                  value={action.result_label || ''}
                  onChange={(event) => setField('result_label', event.target.value)}
                  placeholder="多点找色"
                />
              </div>
            </div>

            <div className="space-y-3">
              {colorPoints.map((point, pointIndex) => (
                <div
                  key={pointIndex}
                  className="grid gap-3 rounded-md border border-dashed p-3 sm:grid-cols-[90px_90px_120px_90px_minmax(0,1fr)_auto]"
                >
                  <div className="space-y-2">
                    <Label htmlFor={`${path.join('-')}-${index}-color-${pointIndex}-x`}>
                      点 #{pointIndex + 1} X坐标
                    </Label>
                    <Input
                      id={`${path.join('-')}-${index}-color-${pointIndex}-x`}
                      type="number"
                      value={String(point.x)}
                      onChange={(event) =>
                        setColorPoint(pointIndex, { x: parseInt(event.target.value) || 0 })
                      }
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor={`${path.join('-')}-${index}-color-${pointIndex}-y`}>
                      点 #{pointIndex + 1} Y坐标
                    </Label>
                    <Input
                      id={`${path.join('-')}-${index}-color-${pointIndex}-y`}
                      type="number"
                      value={String(point.y)}
                      onChange={(event) =>
                        setColorPoint(pointIndex, { y: parseInt(event.target.value) || 0 })
                      }
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor={`${path.join('-')}-${index}-color-${pointIndex}-color`}>
                      点 #{pointIndex + 1} 颜色
                    </Label>
                    <Input
                      id={`${path.join('-')}-${index}-color-${pointIndex}-color`}
                      value={point.color}
                      onChange={(event) => setColorPoint(pointIndex, { color: event.target.value })}
                      placeholder="#ff0000"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor={`${path.join('-')}-${index}-color-${pointIndex}-tolerance`}>
                      点 #{pointIndex + 1} 容差
                    </Label>
                    <Input
                      id={`${path.join('-')}-${index}-color-${pointIndex}-tolerance`}
                      type="number"
                      min={0}
                      max={255}
                      value={String(point.tolerance ?? 10)}
                      onChange={(event) =>
                        setColorPoint(pointIndex, { tolerance: parseInt(event.target.value) || 0 })
                      }
                    />
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor={`${path.join('-')}-${index}-color-${pointIndex}-label`}>
                      点 #{pointIndex + 1} 名称
                    </Label>
                    <Input
                      id={`${path.join('-')}-${index}-color-${pointIndex}-label`}
                      value={point.label || ''}
                      onChange={(event) => setColorPoint(pointIndex, { label: event.target.value })}
                      placeholder="状态灯"
                    />
                  </div>
                  <div className="flex items-end">
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      className="h-9 w-9 text-destructive"
                      onClick={() =>
                        setField(
                          'points',
                          colorPoints.filter((_, currentIndex) => currentIndex !== pointIndex),
                        )
                      }
                      disabled={colorPoints.length <= 1}
                      aria-label={`删除颜色点 #${pointIndex + 1}`}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                </div>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-4">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() =>
                  setField('points', [
                    ...colorPoints,
                    { x: 0, y: 0, color: '#ffffff', tolerance: 10 },
                  ])
                }
              >
                <Plus className="h-3 w-3" />
                添加颜色点
              </Button>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={action.as_result !== false}
                  onChange={(event) => setField('as_result', event.target.checked)}
                  className="h-4 w-4 rounded border-input"
                />
                写入执行结果
              </label>
            </div>
          </div>
        )}

        {['delay', 'wait'].includes(action.type) && (
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label>时长（毫秒）</Label>
              <Input
                type="number"
                value={action.duration || ''}
                onChange={(event) => setField('duration', parseInt(event.target.value) || 0)}
                placeholder="1000"
              />
            </div>
            {action.type === 'wait' && (
              <div className="space-y-2">
                <Label>等待条件</Label>
                <select
                  value={typeof action.condition === 'string' ? action.condition : 'timeout'}
                  onChange={(event) => setField('condition', event.target.value)}
                  className={SELECT_CLASS}
                >
                  <option value="timeout">等待固定时长</option>
                  <option value="selector">等待元素出现</option>
                  <option value="networkidle">等待网络空闲</option>
                </select>
              </div>
            )}
          </div>
        )}

        {action.type === 'drag' && (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="space-y-2">
                <Label>水平偏移 (px)</Label>
                <Input
                  type="number"
                  value={action.offset_x || 0}
                  onChange={(event) => setField('offset_x', parseInt(event.target.value) || 0)}
                />
              </div>
              <div className="space-y-2">
                <Label>垂直偏移 (px)</Label>
                <Input
                  type="number"
                  value={action.offset_y || 0}
                  onChange={(event) => setField('offset_y', parseInt(event.target.value) || 0)}
                />
              </div>
              <div className="space-y-2">
                <Label>拖动步数</Label>
                <Input
                  type="number"
                  min={1}
                  max={100}
                  value={action.steps || 10}
                  onChange={(event) => setField('steps', parseInt(event.target.value) || 10)}
                />
              </div>
            </div>
            <div className="space-y-2">
              <Label>目标元素选择器（可选）</Label>
              <Input
                value={action.target_selector || ''}
                onChange={(event) => setField('target_selector', event.target.value)}
                placeholder="拖动到的目标元素，留空则使用偏移量"
              />
            </div>
          </div>
        )}

        {needsTimeout && (
          <div className="space-y-2">
            <Label>超时（毫秒）</Label>
            <Input
              type="number"
              value={action.timeout || ''}
              onChange={(event) => setField('timeout', parseInt(event.target.value) || undefined)}
              placeholder="20000"
            />
          </div>
        )}

        {(action.type === 'click' || action.type === 'print') && (
          <div className="space-y-4">
            {action.type === 'click' && (
              <div className="flex flex-wrap items-center gap-4">
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={action.switch_to_popup || false}
                    onChange={(event) => setField('switch_to_popup', event.target.checked)}
                    className="h-4 w-4 rounded border-input"
                  />
                  点击后切换到新窗口
                </label>
              </div>
            )}
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={action.expect_download || false}
                onChange={(event) => setField('expect_download', event.target.checked)}
                className="h-4 w-4 rounded border-input"
              />
              自定义文件下载位置
            </label>
            {action.expect_download && (
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-2 sm:col-span-2">
                  <Label>下载目录</Label>
                  <Input
                    value={action.download_dir || ''}
                    onChange={(event) => setField('download_dir', event.target.value)}
                    placeholder="D:/downloads/reports"
                  />
                </div>
                <div className="space-y-2">
                  <Label>下载超时（毫秒）</Label>
                  <Input
                    type="number"
                    value={action.download_timeout || ''}
                    onChange={(event) => setField('download_timeout', parseInt(event.target.value) || undefined)}
                    placeholder="30000"
                  />
                </div>
                <div className="space-y-2">
                  <Label>保存文件名（可选）</Label>
                  <Input
                    value={action.download_save_as || ''}
                    onChange={(event) => setField('download_save_as', event.target.value)}
                    placeholder="report.pdf"
                  />
                </div>
              </div>
            )}
          </div>
        )}

        {action.type === 'extract' && (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label>提取内容</Label>
                <select
                  value={action.extract || 'innerText'}
                  onChange={(event) => setField('extract', event.target.value)}
                  className={SELECT_CLASS}
                >
                  <option value="innerText">innerText（可见文本）</option>
                  <option value="textContent">textContent（原始文本）</option>
                  <option value="value">value（输入框值）</option>
                  <option value="attribute">属性值</option>
                </select>
              </div>
              <div className="space-y-2">
                <Label>保存到变量</Label>
                <Input
                  value={action.save_as || ''}
                  onChange={(event) => setField('save_as', event.target.value)}
                  placeholder="例如：balance"
                />
              </div>
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={action.as_result || false}
                onChange={(event) => setField('as_result', event.target.checked)}
                className="h-4 w-4 rounded border-input"
              />
              作为"执行结果"显示
            </label>
            {action.as_result && (
              <Input
                value={action.result_label || ''}
                onChange={(event) => setField('result_label', event.target.value)}
                placeholder="结果名称，如：余额"
              />
            )}
          </div>
        )}

        {action.type === 'api_request' && (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-4">
              <div className="space-y-2">
                <Label>方法</Label>
                <select
                  value={action.method || 'GET'}
                  onChange={(event) => setField('method', event.target.value)}
                  className={SELECT_CLASS}
                >
                  <option value="GET">GET</option>
                  <option value="POST">POST</option>
                  <option value="PUT">PUT</option>
                  <option value="PATCH">PATCH</option>
                  <option value="DELETE">DELETE</option>
                </select>
              </div>
              <div className="space-y-2 sm:col-span-3">
                <Label>URL</Label>
                <Input
                  value={action.url || ''}
                  onChange={(event) => setField('url', event.target.value)}
                  placeholder="https://api.example.com/login"
                />
              </div>
            </div>
            <div className="space-y-2">
              <Label>Headers (JSON)</Label>
              <Textarea
                value={
                  typeof action.headers === 'object'
                    ? JSON.stringify(action.headers, null, 2)
                    : action.headers || '{}'
                }
                onChange={(event) => {
                  try {
                    setField('headers', JSON.parse(event.target.value));
                  } catch {
                    setField('headers', event.target.value);
                  }
                }}
                rows={3}
                className="font-mono"
              />
            </div>
            <div className="space-y-2">
              <Label>Body (JSON)</Label>
              <Textarea
                value={
                  typeof action.body === 'object'
                    ? JSON.stringify(action.body, null, 2)
                    : action.body || '{}'
                }
                onChange={(event) => {
                  try {
                    setField('body', JSON.parse(event.target.value));
                  } catch {
                    setField('body', event.target.value);
                  }
                }}
                rows={4}
                className="font-mono"
              />
            </div>
          </div>
        )}

        {action.type === 'set_header' && (
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-2">
              <Label>Header 名称</Label>
              <Input
                value={action.name || ''}
                onChange={(event) => setField('name', event.target.value)}
                placeholder="Authorization"
              />
            </div>
            <div className="space-y-2">
              <Label>Header 值</Label>
              <Input
                value={action.value || ''}
                onChange={(event) => setField('value', event.target.value)}
                placeholder="Bearer ${token}"
              />
            </div>
          </div>
        )}

        {action.type === 'extract_storage' && (
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-2">
              <Label>存储类型</Label>
              <select
                value={action.storage_type || 'localStorage'}
                onChange={(event) => setField('storage_type', event.target.value)}
                className={SELECT_CLASS}
              >
                <option value="localStorage">localStorage</option>
              </select>
            </div>
            <div className="space-y-2">
              <Label>Key</Label>
              <Input
                value={action.key || ''}
                onChange={(event) => setField('key', event.target.value)}
                placeholder="auth_token"
              />
            </div>
            <div className="space-y-2">
              <Label>保存为变量</Label>
              <Input
                value={action.save_as || ''}
                onChange={(event) => setField('save_as', event.target.value)}
                placeholder="token"
              />
            </div>
          </div>
        )}

        {action.type === 'solve_captcha' && (
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-2">
                <Label>主识别方案</Label>
                <select
                  value={action.strategy_id || ''}
                  onChange={(event) => setField('strategy_id', event.target.value || undefined)}
                  className={SELECT_CLASS}
                >
                  <option value="">自动选择</option>
                  {captchaStrategies.map((strategy) => (
                    <option key={strategy.id} value={strategy.id}>
                      {strategy.name}
                    </option>
                  ))}
                </select>
                <p className="text-xs text-muted-foreground">
                  {captchaStrategiesLoading
                    ? '识别方案加载中...'
                    : action.strategy_id
                      ? `当前动作固定使用：${captchaStrategies.find((item) => item.id === action.strategy_id)?.name || action.strategy_id}`
                      : '未固定时会按后端策略顺序尝试。'}
                </p>
              </div>
              <div className="space-y-2">
                <Label>备用方案（逗号分隔）</Label>
                <Input
                  value={(action.fallback_strategies || []).join(', ')}
                  onChange={(event) =>
                    setField(
                      'fallback_strategies',
                      event.target.value
                        .split(',')
                        .map((id) => id.trim())
                        .filter(Boolean),
                    )
                  }
                  placeholder="例如：dddocr-text, manual-review"
                />
              </div>
              <div className="space-y-2">
                <Label>图片来源</Label>
                <select
                  value={action.source?.mode || 'dom'}
                  onChange={(event) =>
                    setField('source', { ...(action.source || {}), mode: event.target.value })
                  }
                  className={SELECT_CLASS}
                >
                  <option value="dom">DOM（截图/属性）</option>
                  <option value="url">图片 URL</option>
                  <option value="context">变量（base64）</option>
                </select>
              </div>
              <div className="space-y-2">
                <Label>保存变量名</Label>
                <Input
                  value={action.save_as || 'captcha_text'}
                  onChange={(event) => setField('save_as', event.target.value)}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor={`${pathKey}-captcha-timeout`}>等待超时（毫秒）</Label>
                <Input
                  id={`${pathKey}-captcha-timeout`}
                  type="number"
                  min={1000}
                  max={300000}
                  step={1000}
                  value={action.timeout ?? ''}
                  onChange={(event) => setField('timeout', parseInt(event.target.value) || undefined)}
                  placeholder={String(CAPTCHA_ACTION_TIMEOUT_MS)}
                />
                <p className="text-xs text-muted-foreground">
                  默认 {CAPTCHA_ACTION_TIMEOUT_MS}ms。验证码元素出现慢时可调大，用于排查是否真实超时。
                </p>
              </div>
            </div>
            {action.source?.mode !== 'context' && (
              <div className="space-y-2">
                <Label>{action.source?.mode === 'url' ? '图片 URL' : '验证码元素选择器'}</Label>
                <Input
                  value={action.source?.mode === 'url' ? action.source?.url || '' : action.source?.selector || ''}
                  onChange={(event) =>
                    setField('source', {
                      ...(action.source || {}),
                      [action.source?.mode === 'url' ? 'url' : 'selector']: event.target.value,
                    })
                  }
                  placeholder={action.source?.mode === 'url' ? 'https://example.com/captcha.png' : 'img.captcha'}
                />
              </div>
            )}
            {action.source?.mode === 'context' && (
              <div className="space-y-2">
                <Label>变量名（base64）</Label>
                <Input
                  value={action.source?.context_key || ''}
                  onChange={(event) =>
                    setField('source', { ...(action.source || {}), context_key: event.target.value })
                  }
                  placeholder="captcha_base64"
                />
              </div>
            )}
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={action.allow_manual !== false}
                onChange={(event) => setField('allow_manual', event.target.checked)}
                className="h-4 w-4 rounded border-input"
              />
              允许人工复核
            </label>
          </div>
        )}

        {action.type === 'pick' && (
          <div className="rounded-md bg-muted p-4 text-sm text-muted-foreground">
            执行到此步骤后会进入"Alt+点击选择元素"模式，帮助生成选择器与动作建议。
          </div>
        )}
      </div>
    );
  };

  const renderActionCard = (action: Action, index: number, path: ActionListPath) => {
    const typeInfo = getActionTypeInfo(action.type, customActionTypes);
    const TypeIcon = typeInfo.icon;
    const actionTypeOptions = getActionTypeOptions(customActionTypes).some((item) => item.value === action.type)
      ? getActionTypeOptions(customActionTypes)
      : [
          ...getActionTypeOptions(customActionTypes),
          { value: action.type, label: `未知动作（${action.type}）`, icon: Settings },
        ];
    const isStructure = isStructureActionType(action.type);
    const usesSpecialFields =
      isCustomActionType(action.type) ||
      isStructure ||
      ['for_each', 'assert', 'record_failure', 'record_result'].includes(action.type);
    const depth = Math.floor(path.length / 2);
    const key = actionPathKey(path, index);
    const isExpanded = Boolean(expandedActions[key]);
    const children = childCount(action);
    const summary = actionSummary(action);

    return (
      <div
        key={key}
        className={`${ACTION_ROW_CLASS} ${isExpanded ? 'border-primary/50 shadow-sm' : ''} ${
          depth > 0 ? 'bg-muted/10' : ''
        }`}
      >
        <div className="flex items-center gap-3 px-3 py-2">
          <div className="flex w-12 shrink-0 items-center gap-1 text-muted-foreground">
            <GripVertical className="h-4 w-4" />
            <span className="text-xs font-medium">#{index + 1}</span>
          </div>

          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-muted text-primary">
            <TypeIcon className="h-4 w-4" />
          </div>

          <button
            type="button"
            className="min-w-0 flex-1 text-left"
            onClick={() =>
              setExpandedActions((current) => ({ ...current, [key]: !current[key] }))
            }
            aria-label={`切换动作 #${index + 1} 详情`}
          >
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <span className="font-medium leading-6">{action.action_name || typeInfo.label}</span>
              {action.action_name && (
                <span className="rounded-sm bg-muted px-1.5 py-0.5 text-xs text-muted-foreground">
                  {typeInfo.label}
                </span>
              )}
              {children > 0 && (
                <span className="rounded-sm bg-primary/10 px-1.5 py-0.5 text-xs text-primary">
                  {children} 个子动作
                </span>
              )}
            </div>
            <div className="mt-0.5 truncate text-sm text-muted-foreground">{summary}</div>
          </button>

          <div className="flex shrink-0 items-center gap-1">
            <Button
              variant="ghost"
              size="sm"
              className="h-8 px-2"
              onClick={() => setExpandedActions((current) => ({ ...current, [key]: !current[key] }))}
              aria-label={`编辑动作 #${index + 1}`}
            >
              {isExpanded ? <ChevronUp className="h-4 w-4" /> : <Pencil className="h-4 w-4" />}
              <span className="hidden sm:inline">{isExpanded ? '收起' : '编辑'}</span>
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="h-8 w-8"
              onClick={() => moveAction(path, index, 'up')}
              disabled={index === 0}
              aria-label="上移"
            >
              <ChevronUp className="h-4 w-4" />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="h-8 w-8"
              onClick={() => moveAction(path, index, 'down')}
              aria-label="下移"
            >
              <ChevronDown className="h-4 w-4" />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="h-8 w-8 text-destructive"
              onClick={() => removeAction(path, index)}
              aria-label="删除"
            >
              <Trash2 className="h-4 w-4" />
            </Button>
          </div>
        </div>

        {isExpanded && (
          <div className="border-t bg-muted/20 p-4">
            <div className="space-y-4 rounded-md bg-background p-4">
              <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_220px]">
                <div className="space-y-2">
                  <Label>动作名称（可选）</Label>
                  <Input
                    value={action.action_name || ''}
                    onChange={(event) => updateAction(path, index, 'action_name', event.target.value)}
                    placeholder="例如：点击登录按钮"
                  />
                </div>
                {isStructure ? (
                  <div className="space-y-2">
                    <Label htmlFor={`${key}-structure-type`}>编排结构</Label>
                    <Input
                      id={`${key}-structure-type`}
                      value={typeInfo.label}
                      readOnly
                      className="bg-muted/50"
                    />
                  </div>
                ) : (
                  <div className="space-y-2">
                    <Label htmlFor={`${key}-action-type`}>动作类型</Label>
                    <select
                      id={`${key}-action-type`}
                      value={action.type}
                      onChange={(event) => changeActionType(path, index, event.target.value)}
                      className={SELECT_CLASS}
                    >
                      {actionTypeOptions.map((type) => (
                        <option key={type.value} value={type.value}>
                          {type.label}
                        </option>
                      ))}
                    </select>
                  </div>
                )}
              </div>

              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={action.optional || false}
                  onChange={(event) => updateAction(path, index, 'optional', event.target.checked)}
                  className="h-4 w-4 rounded border-input"
                />
                可选（失败不中断）
              </label>

              {usesSpecialFields
                ? renderControlFields(action, index, path)
                : renderNormalFields(action, index, path)}

              <div className="border-t pt-3">
                <div className="mb-2 text-xs font-medium text-muted-foreground">插入到下方</div>
                {renderAddButtons(path, index)}
              </div>
            </div>
          </div>
        )}
      </div>
    );
  };

  const renderActionList = (items: Action[], path: ActionListPath) => {
    if (items.length === 0) {
      return (
        <div className="rounded-md border border-dashed bg-muted/20 p-4">
          <p className="mb-3 text-sm text-muted-foreground">暂无动作</p>
          {renderAddButtons(path)}
        </div>
      );
    }

    return (
      <div className="space-y-3">
        {items.map((action, index) => renderActionCard(action, index, path))}
        <div className="rounded-md border border-dashed bg-muted/20 p-3">
          {renderAddButtons(path)}
        </div>
      </div>
    );
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-5xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>编辑动作序列</DialogTitle>
          <DialogDescription>
            配置自动化登录的操作步骤。提示：使用"元素拾取"功能可快速生成选择器。
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4 py-4">
          <Card className="border-primary/30">
            <CardHeader className="pb-3">
              <div className="flex items-center gap-2">
                <Settings className="h-4 w-4 text-primary" />
                <span className="font-medium">执行设置</span>
              </div>
            </CardHeader>
            <CardContent>
              <div className="grid gap-6 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label>循环次数</Label>
                  <Input
                    type="number"
                    min={1}
                    max={100}
                    value={String(loopCount)}
                    onChange={(event) => setLoopCount(normalizeLoopCount(parseInt(event.target.value) || 1))}
                    className="w-full max-w-[240px]"
                    placeholder="1"
                  />
                  <p className="text-xs text-muted-foreground">设置为 1 表示只执行一次；最大 100。</p>
                </div>
                <div className="space-y-2">
                  <Label>执行间隔时间（毫秒）</Label>
                  <Input
                    type="number"
                    min={0}
                    max={600000}
                    value={String(actionIntervalMs)}
                    onChange={(event) =>
                      setActionIntervalMs(normalizeActionIntervalMs(parseInt(event.target.value) || 0))
                    }
                    className="w-full max-w-[240px]"
                    placeholder="0"
                  />
                  <p className="text-xs text-muted-foreground">每个动作之间的固定等待；0 表示不等待。</p>
                </div>
              </div>
            </CardContent>
          </Card>

          <div className="rounded-md border bg-muted/10 p-4">
            <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
              <div className="grid flex-1 gap-3 sm:grid-cols-[minmax(0,1fr)_auto]">
                <div className="space-y-2">
                  <Label htmlFor="custom-action-name">自定义类型名称</Label>
                  <Input
                    id="custom-action-name"
                    value={customActionName}
                    onChange={(event) => setCustomActionName(event.target.value)}
                    placeholder="例如：登录宏、查询并记录"
                  />
                </div>
                <Button
                  type="button"
                  variant="outline"
                  className="self-end"
                  onClick={saveCurrentSequenceAsCustomAction}
                >
                  <Plus className="h-4 w-4" />
                  保存为动作类型
                </Button>
              </div>
            </div>
            {customActionTypes.length > 0 && (
              <div className="mt-3 flex flex-wrap gap-2">
                {customActionTypes.map((item) => (
                  <span
                    key={item.id}
                    className="inline-flex items-center gap-2 rounded-md border bg-background px-2 py-1 text-xs"
                  >
                    {item.label}
                    <button
                      type="button"
                      className="text-muted-foreground hover:text-destructive"
                      onClick={() => removeCustomActionType(item.id)}
                      aria-label={`删除自定义动作类型 ${item.label}`}
                    >
                      ×
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>

          {renderActionList(actions, [])}
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            取消
          </Button>
          <Button onClick={handleSave} disabled={saving}>
            {saving ? '保存中...' : '保存'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
