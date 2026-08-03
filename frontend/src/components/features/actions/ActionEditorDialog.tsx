/**
 * 动作编辑器对话框
 *
 * 可视化编辑站点的自动化动作序列。
 */
import { useState, useEffect } from 'react';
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
import {
  Plus,
  Trash2,
  ChevronUp,
  ChevronDown,
  GripVertical,
  MousePointer,
  Navigation,
  Type,
  Clock,
  Database,
  Globe,
  Settings,
  ScanText,
  Move,
} from 'lucide-react';
import { toast } from 'sonner';
import type { Action } from '@/types';
import { ActionFlowEditorDialog } from './ActionFlowEditorDialog';

interface ActionEditorDialogProps {
  open: boolean;
  actions: Action[];
  siteId?: number | null;
  loopCount?: number;
  actionIntervalMs?: number;
  onOpenChange: (open: boolean) => void;
  onSave: (actions: Action[], loopCount: number, actionIntervalMs: number) => Promise<void>;
}

const ACTION_TYPES = [
  { value: 'navigate', label: '导航到 URL', icon: Navigation },
  { value: 'click', label: '点击元素', icon: MousePointer },
  { value: 'fill', label: '填充输入框', icon: Type },
  { value: 'drag', label: '拖动元素', icon: Move },
  { value: 'wait', label: '等待', icon: Clock },
  { value: 'delay', label: '延时', icon: Clock },
  { value: 'extract', label: '提取元素', icon: Database },
  { value: 'extract_storage', label: '提取存储', icon: Database },
  { value: 'set_header', label: '设置请求头', icon: Settings },
  { value: 'api_request', label: 'API 请求', icon: Globe },
  { value: 'pick', label: '元素拾取', icon: MousePointer },
  { value: 'solve_captcha', label: '识别验证码', icon: ScanText },
];

function getActionTypeInfo(type: string) {
  return (
    ACTION_TYPES.find((t) => t.value === type) || {
      value: type,
      label: `未知动作（${type}）`,
      icon: Settings,
    }
  );
}

export function ActionEditorDialog(props: ActionEditorDialogProps) {
  return <ActionFlowEditorDialog {...props} />;
}

export function LegacyActionEditorDialog({
  open,
  actions: initialActions,
  loopCount: initialLoopCount,
  actionIntervalMs: initialActionIntervalMs,
  onOpenChange,
  onSave,
}: ActionEditorDialogProps) {
  const [actions, setActions] = useState<Action[]>([]);
  const [loopCount, setLoopCount] = useState<number>(initialLoopCount || 1);
  const [actionIntervalMs, setActionIntervalMs] = useState<number>(initialActionIntervalMs || 0);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (open) {
      // 深拷贝 actions
      setActions(JSON.parse(JSON.stringify(initialActions || [])));
      setLoopCount(initialLoopCount || 1);
      setActionIntervalMs(initialActionIntervalMs || 0);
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

  const addAction = (index?: number) => {
    const newAction: Action = { type: 'click', selector: '' };
    if (index !== undefined) {
      const newActions = [...actions];
      newActions.splice(index + 1, 0, newAction);
      setActions(newActions);
    } else {
      setActions([...actions, newAction]);
    }
  };

  const removeAction = (index: number) => {
    setActions(actions.filter((_, i) => i !== index));
  };

  const moveAction = (index: number, direction: 'up' | 'down') => {
    const newIndex = direction === 'up' ? index - 1 : index + 1;
    if (newIndex < 0 || newIndex >= actions.length) return;

    const newActions = [...actions];
    [newActions[index], newActions[newIndex]] = [newActions[newIndex], newActions[index]];
    setActions(newActions);
  };

  const updateAction = (index: number, field: string, value: any) => {
    const newActions = [...actions];
    newActions[index] = { ...newActions[index], [field]: value };
    setActions(newActions);
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      await onSave(actions, loopCount, actionIntervalMs);
      toast.success('动作序列保存成功');
      onOpenChange(false);
    } catch (error) {
      toast.error('保存失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-4xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>编辑动作序列</DialogTitle>
          <DialogDescription>
            配置自动化登录的操作步骤。提示：使用"元素拾取"功能可快速生成选择器。
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4 py-4">
          {/* 执行设置（放在最上面） */}
          <Card className="border-primary/30">
            <CardHeader className="pb-3">
              <div className="flex items-center gap-2">
                <Settings className="h-4 w-4 text-primary" />
                <span className="font-medium">执行设置</span>
              </div>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-2 gap-6 items-start">
                <div className="space-y-2">
                  <Label>循环次数</Label>
                  <Input
                    type="number"
                    min={1}
                    max={100}
                    value={String(loopCount)}
                    onChange={(e) => setLoopCount(normalizeLoopCount(parseInt(e.target.value) || 1))}
                    className="w-full max-w-[240px]"
                    placeholder="1"
                  />
                  <p className="text-xs text-muted-foreground">
                    设置为 1 表示只执行一次；最大 100。
                  </p>
                </div>

                <div className="space-y-2">
                  <Label>执行间隔时间（毫秒）</Label>
                  <Input
                    type="number"
                    min={0}
                    max={600000}
                    value={String(actionIntervalMs)}
                    onChange={(e) =>
                      setActionIntervalMs(normalizeActionIntervalMs(parseInt(e.target.value) || 0))
                    }
                    className="w-full max-w-[240px]"
                    placeholder="0"
                  />
                  <p className="text-xs text-muted-foreground">每个动作之间的固定等待；0 表示不等待。</p>
                </div>
              </div>
            </CardContent>
          </Card>

          {actions.length === 0 ? (
            <div className="text-center py-8">
              <p className="text-muted-foreground mb-4">暂无动作，点击下方按钮添加</p>
              <Button variant="outline" onClick={() => addAction()}>
                <Plus className="h-4 w-4 mr-2" />
                添加动作
              </Button>
            </div>
          ) : (
            <>
              {actions.map((action, index) => {
                const typeInfo = getActionTypeInfo(action.type);
                const TypeIcon = typeInfo.icon;
                const actionTypeOptions = ACTION_TYPES.some((t) => t.value === action.type)
                  ? ACTION_TYPES
                  : [...ACTION_TYPES, { value: action.type, label: `未知动作（${action.type}）` }];

                return (
                  <Card key={index} className="relative">
                    <CardHeader className="pb-3">
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-3">
                          <div className="flex items-center gap-1 text-muted-foreground">
                            <GripVertical className="h-4 w-4" />
                            <span className="text-sm font-medium">#{index + 1}</span>
                          </div>
                          <div className="flex items-center gap-2">
                            <TypeIcon className="h-4 w-4 text-primary" />
                            <span className="font-medium">{typeInfo.label}</span>
                          </div>
                          {action.action_name && (
                            <span className="text-sm text-muted-foreground">
                              ({action.action_name})
                            </span>
                          )}
                        </div>
                        <div className="flex items-center gap-1">
                          <Button
                            variant="ghost"
                            size="icon"
                            className="h-8 w-8"
                            onClick={() => moveAction(index, 'up')}
                            disabled={index === 0}
                          >
                            <ChevronUp className="h-4 w-4" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="h-8 w-8"
                            onClick={() => moveAction(index, 'down')}
                            disabled={index === actions.length - 1}
                          >
                            <ChevronDown className="h-4 w-4" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="h-8 w-8 text-destructive"
                            onClick={() => removeAction(index)}
                          >
                            <Trash2 className="h-4 w-4" />
                          </Button>
                        </div>
                      </div>
                    </CardHeader>
                    <CardContent className="space-y-4">
                      {/* 动作名称 (可选) */}
                      <div className="grid grid-cols-2 gap-4">
                        <div className="space-y-2">
                          <Label>动作名称（可选）</Label>
                          <Input
                            value={action.action_name || ''}
                            onChange={(e) => updateAction(index, 'action_name', e.target.value)}
                            placeholder="例如：点击登录按钮"
                          />
                        </div>
                        <div className="space-y-2">
                          <Label>动作类型</Label>
                          <select
                            value={action.type}
                            onChange={(e) => updateAction(index, 'type', e.target.value)}
                            className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                          >
                            {actionTypeOptions.map((type) => (
                              <option key={type.value} value={type.value}>
                                {type.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>

                      {/* 根据类型显示不同字段 */}
                      {['click', 'fill', 'wait', 'extract', 'drag'].includes(action.type) && (
                        <div className="space-y-2">
                          <Label>选择器</Label>
                          <Input
                            value={action.selector || ''}
                            onChange={(e) => updateAction(index, 'selector', e.target.value)}
                            placeholder="CSS 选择器，如: button.login, #submit-btn"
                          />
                        </div>
                      )}

                      {action.type === 'drag' && (
                        <div className="space-y-4">
                          <div className="grid grid-cols-3 gap-4">
                            <div className="space-y-2">
                              <Label>水平偏移 (px)</Label>
                              <Input
                                type="number"
                                value={action.offset_x || 0}
                                onChange={(e) =>
                                  updateAction(index, 'offset_x', parseInt(e.target.value) || 0)
                                }
                                placeholder="200"
                              />
                            </div>
                            <div className="space-y-2">
                              <Label>垂直偏移 (px)</Label>
                              <Input
                                type="number"
                                value={action.offset_y || 0}
                                onChange={(e) =>
                                  updateAction(index, 'offset_y', parseInt(e.target.value) || 0)
                                }
                                placeholder="0"
                              />
                            </div>
                            <div className="space-y-2">
                              <Label>拖动步数</Label>
                              <Input
                                type="number"
                                min={1}
                                max={100}
                                value={action.steps || 10}
                                onChange={(e) =>
                                  updateAction(index, 'steps', parseInt(e.target.value) || 10)
                                }
                                placeholder="10"
                              />
                            </div>
                          </div>
                          <div className="space-y-2">
                            <Label>目标元素选择器（可选，优先于偏移量）</Label>
                            <Input
                              value={action.target_selector || ''}
                              onChange={(e) => updateAction(index, 'target_selector', e.target.value)}
                              placeholder="拖动到的目标元素，留空则使用偏移量"
                            />
                          </div>
                          <div className="flex items-center gap-4">
                            <label className="flex items-center gap-2">
                              <input
                                type="checkbox"
                                checked={action.optional || false}
                                onChange={(e) => updateAction(index, 'optional', e.target.checked)}
                                className="h-4 w-4 rounded border-input"
                              />
                              <span className="text-sm">可选（失败不中断）</span>
                            </label>
                          </div>
                          <p className="text-xs text-muted-foreground">
                            提示：使用"拾取模式"按住 Alt 拖动滑块可自动录制拖动动作。
                          </p>
                        </div>
                      )}

                      {action.type === 'solve_captcha' && (
                        <div className="space-y-4">
                          <div className="grid grid-cols-2 gap-4">
                            <div className="space-y-2">
                              <Label>图片来源</Label>
                              <select
                                value={action.source?.mode || 'dom'}
                                onChange={(e) =>
                                  updateAction(index, 'source', {
                                    ...(action.source || {}),
                                    mode: e.target.value,
                                  })
                                }
                                className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                              >
                                <option value="dom">DOM（截图/属性）</option>
                                <option value="url">图片 URL</option>
                                <option value="context">变量（base64）</option>
                              </select>
                            </div>

                            <div className="space-y-2">
                              <Label>主策略 ID</Label>
                              <Input
                                value={action.strategy_id || ''}
                                onChange={(e) => updateAction(index, 'strategy_id', e.target.value)}
                                placeholder="例如：paddle-general / dddocr-text"
                              />
                            </div>
                          </div>

                          {action.source?.mode === 'dom' && (
                            <div className="grid grid-cols-2 gap-4">
                              <div className="space-y-2">
                                <Label>验证码元素选择器</Label>
                                <Input
                                  value={action.source?.selector || ''}
                                  onChange={(e) =>
                                    updateAction(index, 'source', {
                                      ...(action.source || {}),
                                      selector: e.target.value,
                                    })
                                  }
                                  placeholder="例如：img.captcha"
                                />
                              </div>
                              <div className="space-y-2">
                                <Label>读取方式</Label>
                                <select
                                  value={action.source?.attribute || 'screenshot'}
                                  onChange={(e) =>
                                    updateAction(index, 'source', {
                                      ...(action.source || {}),
                                      attribute: e.target.value,
                                    })
                                  }
                                  className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                                >
                                  <option value="screenshot">截图（推荐）</option>
                                  <option value="src">img.src</option>
                                </select>
                              </div>
                            </div>
                          )}

                          {action.source?.mode === 'url' && (
                            <div className="space-y-2">
                              <Label>图片 URL</Label>
                              <Input
                                value={action.source?.url || ''}
                                onChange={(e) =>
                                  updateAction(index, 'source', {
                                    ...(action.source || {}),
                                    url: e.target.value,
                                  })
                                }
                                placeholder="https://example.com/captcha.png（支持 ${token} 变量）"
                              />
                            </div>
                          )}

                          {action.source?.mode === 'context' && (
                            <div className="space-y-2">
                              <Label>变量名（base64）</Label>
                              <Input
                                value={action.source?.context_key || ''}
                                onChange={(e) =>
                                  updateAction(index, 'source', {
                                    ...(action.source || {}),
                                    context_key: e.target.value,
                                  })
                                }
                                placeholder="例如：captcha_base64"
                              />
                            </div>
                          )}

                          <div className="grid grid-cols-2 gap-4">
                            <div className="space-y-2">
                              <Label>备用策略（逗号分隔）</Label>
                              <Input
                                value={(action.fallback_strategies || []).join(', ')}
                                onChange={(e) =>
                                  updateAction(
                                    index,
                                    'fallback_strategies',
                                    e.target.value
                                      .split(',')
                                      .map((item) => item.trim())
                                      .filter(Boolean),
                                  )
                                }
                                placeholder="例如：paddle-general, manual-review"
                              />
                            </div>
                            <div className="space-y-2">
                              <Label>保存变量名</Label>
                              <Input
                                value={action.save_as || 'captcha_text'}
                                onChange={(e) => updateAction(index, 'save_as', e.target.value)}
                                placeholder="默认：captcha_text"
                              />
                            </div>
                          </div>

                          <div className="grid grid-cols-2 gap-4">
                            <div className="space-y-2">
                              <Label>允许人工介入</Label>
                              <select
                                value={action.allow_manual === false ? 'false' : 'true'}
                                onChange={(e) =>
                                  updateAction(index, 'allow_manual', e.target.value !== 'false')
                                }
                                className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                              >
                                <option value="true">是</option>
                                <option value="false">否</option>
                              </select>
                            </div>
                            <div className="space-y-2">
                              <Label>验证码类型（可选）</Label>
                              <Input
                                value={action.source?.captcha_type || ''}
                                onChange={(e) =>
                                  updateAction(index, 'source', {
                                    ...(action.source || {}),
                                    captcha_type: e.target.value,
                                  })
                                }
                                placeholder="例如：text / arithmetic"
                              />
                            </div>
                          </div>
                        </div>
                      )}

                      {action.type === 'fill' && (
                        <div className="space-y-2">
                          <Label>填充值</Label>
                          <Input
                            value={action.value || ''}
                            onChange={(e) => updateAction(index, 'value', e.target.value)}
                            placeholder="可使用变量: ${username}, ${password}"
                          />
                        </div>
                      )}

                      {action.type === 'navigate' && (
                        <div className="space-y-2">
                          <Label>URL</Label>
                          <Input
                            value={action.url || ''}
                            onChange={(e) => updateAction(index, 'url', e.target.value)}
                            placeholder="https://example.com/login"
                          />
                        </div>
                      )}

                      {['delay', 'wait'].includes(action.type) && (
                        <div className="grid grid-cols-2 gap-4">
                          <div className="space-y-2">
                            <Label>时长（毫秒）</Label>
                            <Input
                              type="number"
                              value={action.duration || ''}
                              onChange={(e) =>
                                updateAction(index, 'duration', parseInt(e.target.value) || 0)
                              }
                              placeholder="1000"
                            />
                          </div>
                          {action.type === 'wait' && (
                            <div className="space-y-2">
                              <Label>等待条件</Label>
                              <select
                                value={typeof action.condition === 'string' ? action.condition : 'timeout'}
                                onChange={(e) => updateAction(index, 'condition', e.target.value)}
                                className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                              >
                                <option value="timeout">等待固定时长</option>
                                <option value="selector">等待元素出现</option>
                                <option value="networkidle">等待网络空闲</option>
                              </select>
                            </div>
                          )}
                        </div>
                      )}

                      {['click', 'wait', 'navigate', 'extract', 'drag'].includes(action.type) && (
                        <div className="space-y-2">
                          <Label>超时（毫秒）</Label>
                          <Input
                            type="number"
                            value={action.timeout || ''}
                            onChange={(e) =>
                              updateAction(index, 'timeout', parseInt(e.target.value) || undefined)
                            }
                            placeholder="20000"
                          />
                        </div>
                      )}

                      {action.type === 'click' && (
                        <div className="flex items-center gap-4">
                          <label className="flex items-center gap-2">
                            <input
                              type="checkbox"
                              checked={action.optional || false}
                              onChange={(e) => updateAction(index, 'optional', e.target.checked)}
                              className="h-4 w-4 rounded border-input"
                            />
                            <span className="text-sm">可选（失败不中断）</span>
                          </label>
                          <label className="flex items-center gap-2">
                            <input
                              type="checkbox"
                              checked={action.switch_to_popup || false}
                              onChange={(e) =>
                                updateAction(index, 'switch_to_popup', e.target.checked)
                              }
                              className="h-4 w-4 rounded border-input"
                            />
                            <span className="text-sm">点击后切换到新窗口</span>
                          </label>
                        </div>
                      )}

                      {action.type === 'extract' && (
                        <div className="grid grid-cols-2 gap-4">
                          <div className="space-y-2">
                            <Label>提取内容</Label>
                            <select
                              value={action.extract || 'innerText'}
                              onChange={(e) => updateAction(index, 'extract', e.target.value)}
                              className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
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
                              onChange={(e) => updateAction(index, 'save_as', e.target.value)}
                              placeholder="例如：balance"
                            />
                          </div>
                        </div>
                      )}

                      {action.type === 'extract' && (
                        <div className="flex items-center gap-4">
                          <label className="flex items-center gap-2">
                            <input
                              type="checkbox"
                              checked={action.as_result || false}
                              onChange={(e) => updateAction(index, 'as_result', e.target.checked)}
                              className="h-4 w-4 rounded border-input"
                            />
                            <span className="text-sm">作为"执行结果"显示</span>
                          </label>
                          {action.as_result && (
                            <div className="flex-1">
                              <Input
                                value={action.result_label || ''}
                                onChange={(e) =>
                                  updateAction(index, 'result_label', e.target.value)
                                }
                                placeholder="结果名称，如：余额"
                              />
                            </div>
                          )}
                        </div>
                      )}

                      {action.type === 'api_request' && (
                        <div className="space-y-4">
                          <div className="grid grid-cols-4 gap-4">
                            <div className="space-y-2">
                              <Label>方法</Label>
                              <select
                                value={action.method || 'GET'}
                                onChange={(e) => updateAction(index, 'method', e.target.value)}
                                className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                              >
                                <option value="GET">GET</option>
                                <option value="POST">POST</option>
                                <option value="PUT">PUT</option>
                                <option value="PATCH">PATCH</option>
                                <option value="DELETE">DELETE</option>
                              </select>
                            </div>
                            <div className="col-span-3 space-y-2">
                              <Label>URL</Label>
                              <Input
                                value={action.url || ''}
                                onChange={(e) => updateAction(index, 'url', e.target.value)}
                                placeholder="https://api.example.com/login"
                              />
                            </div>
                          </div>
                          <div className="space-y-2">
                            <Label>Headers (JSON)</Label>
                            <textarea
                              value={
                                typeof action.headers === 'object'
                                  ? JSON.stringify(action.headers, null, 2)
                                  : action.headers || '{}'
                              }
                              onChange={(e) => {
                                try {
                                  const parsed = JSON.parse(e.target.value);
                                  updateAction(index, 'headers', parsed);
                                } catch {
                                  // 保留原始字符串，等用户修复
                                }
                              }}
                              rows={3}
                              className="flex w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring font-mono"
                              placeholder='{"Content-Type": "application/json"}'
                            />
                          </div>
                          <div className="space-y-2">
                            <Label>Body (JSON)</Label>
                            <textarea
                              value={
                                typeof action.body === 'object'
                                  ? JSON.stringify(action.body, null, 2)
                                  : action.body || '{}'
                              }
                              onChange={(e) => {
                                try {
                                  const parsed = JSON.parse(e.target.value);
                                  updateAction(index, 'body', parsed);
                                } catch {
                                  // 保留原始字符串
                                }
                              }}
                              rows={4}
                              className="flex w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring font-mono"
                              placeholder='{"username": "${username}", "password": "${password}"}'
                            />
                          </div>
                        </div>
                      )}

                      {action.type === 'set_header' && (
                        <div className="grid grid-cols-2 gap-4">
                          <div className="space-y-2">
                            <Label>Header 名称</Label>
                            <Input
                              value={action.name || ''}
                              onChange={(e) => updateAction(index, 'name', e.target.value)}
                              placeholder="Authorization"
                            />
                          </div>
                          <div className="space-y-2">
                            <Label>Header 值</Label>
                            <Input
                              value={action.value || ''}
                              onChange={(e) => updateAction(index, 'value', e.target.value)}
                              placeholder="Bearer ${token}"
                            />
                          </div>
                        </div>
                      )}

                      {action.type === 'extract_storage' && (
                        <div className="grid grid-cols-3 gap-4">
                          <div className="space-y-2">
                            <Label>存储类型</Label>
                            <select
                              value={action.storage_type || 'localStorage'}
                              onChange={(e) => updateAction(index, 'storage_type', e.target.value)}
                              className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                            >
                              <option value="localStorage">localStorage</option>
                            </select>
                          </div>
                          <div className="space-y-2">
                            <Label>Key</Label>
                            <Input
                              value={action.key || ''}
                              onChange={(e) => updateAction(index, 'key', e.target.value)}
                              placeholder="auth_token"
                            />
                          </div>
                          <div className="space-y-2">
                            <Label>保存为变量</Label>
                            <Input
                              value={action.save_as || ''}
                              onChange={(e) => updateAction(index, 'save_as', e.target.value)}
                              placeholder="token"
                            />
                          </div>
                        </div>
                      )}

                      {action.type === 'pick' && (
                        <div className="p-4 bg-muted rounded-md text-sm text-muted-foreground">
                          <p>
                            <strong>拾取模式说明：</strong>
                            执行到此步骤后会进入"Alt+点击选择元素"模式， 帮助生成选择器与动作建议。
                          </p>
                        </div>
                      )}
                    </CardContent>

                    {/* 在此动作下方添加按钮 */}
                    <div className="px-6 pb-4">
                      <Button
                        variant="outline"
                        size="sm"
                        className="w-full"
                        onClick={() => addAction(index)}
                      >
                        <Plus className="h-3 w-3 mr-2" />
                        在下方添加动作
                      </Button>
                    </div>
                  </Card>
                );
              })}
            </>
          )}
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
