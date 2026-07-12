import { useEffect, useMemo, useState } from 'react';
// 循环次数功能 v2.0 - 强制更新于 2024-12-22
import {
  Button,
  Space,
  Card,
  Form,
  Input,
  Select,
  InputNumber,
  Switch,
  message,
  Alert,
} from 'antd';
import {
  PlusOutlined,
  DeleteOutlined,
  ArrowUpOutlined,
  ArrowDownOutlined,
} from '@ant-design/icons';
import type { Action } from '../types';

interface Props {
  actions: Action[];
  loopCount?: number;
  onSave: (actions: Action[], loopCount: number) => void;
  onCancel: () => void;
}

export default function ActionEditor({ actions: initialActions, loopCount: initialLoopCount, onSave, onCancel }: Props) {
  const cloneActions = (value: Action[] | undefined) => {
    const safe = value || [];
    try {
      return structuredClone(safe);
    } catch {
      return JSON.parse(JSON.stringify(safe)) as Action[];
    }
  };

  const [actions, setActions] = useState<Action[]>(() => cloneActions(initialActions));
  const [loopCount, setLoopCount] = useState<number>(initialLoopCount || 1);
  const [jsonDrafts, setJsonDrafts] = useState<Record<string, string>>({});
  const [jsonErrors, setJsonErrors] = useState<Record<string, string>>({});

  const resetJsonEditors = () => {
    // jsonDraft/jsonErrors 以 index 为 key；插入/删除/移动会导致映射错位，这里统一清空以避免误编辑。
    setJsonDrafts({});
    setJsonErrors({});
  };

  // 切换不同网站时，外部 actions 会变化；这里需要同步到内部编辑态，否则会"所有站点动作都一样"。
  useEffect(() => {
    setActions(cloneActions(initialActions));
    setLoopCount(initialLoopCount || 1);
    resetJsonEditors();
  }, [initialActions, initialLoopCount]);

  const actionTypes = [
    { value: 'navigate', label: '导航到URL' },
    { value: 'click', label: '点击元素' },
    { value: 'fill', label: '填充输入框' },
    { value: 'wait', label: '等待' },
    { value: 'delay', label: '延时' },
    { value: 'extract', label: '提取元素（可作为执行结果）' },
    { value: 'extract_storage', label: '提取存储' },
    { value: 'set_header', label: '设置请求头' },
    { value: 'api_request', label: 'API请求' },
    { value: 'pick', label: '元素拾取（Alt+点击）' },
    { value: 'solve_captcha', label: '识别验证码' },
  ];

  const addAction = () => {
    setActions([...actions, { type: 'click', selector: '' }]);
    resetJsonEditors();
  };

  const addActionAfter = (index: number) => {
    const insertAt = Math.min(Math.max(index + 1, 0), actions.length);
    const next = [
      ...actions.slice(0, insertAt),
      { type: 'click', selector: '' },
      ...actions.slice(insertAt),
    ];
    setActions(next);
    resetJsonEditors();
  };

  const removeAction = (index: number) => {
    setActions(actions.filter((_, i) => i !== index));
    resetJsonEditors();
  };

  const moveAction = (index: number, direction: 'up' | 'down') => {
    const newActions = [...actions];
    const targetIndex = direction === 'up' ? index - 1 : index + 1;
    if (targetIndex < 0 || targetIndex >= actions.length) return;

    [newActions[index], newActions[targetIndex]] = [newActions[targetIndex], newActions[index]];
    setActions(newActions);
    resetJsonEditors();
  };

  const updateAction = (index: number, field: string, value: any) => {
    const newActions = [...actions];
    newActions[index] = { ...newActions[index], [field]: value };
    setActions(newActions);
  };

  const jsonKey = (index: number, field: string) => `${index}:${field}`;

  const getJsonText = (index: number, field: string, fallback: any) => {
    const key = jsonKey(index, field);
    if (key in jsonDrafts) return jsonDrafts[key];
    const value = (actions[index] as any)?.[field];
    try {
      return JSON.stringify(value ?? fallback, null, 2);
    } catch {
      return JSON.stringify(fallback, null, 2);
    }
  };

  const setJsonText = (index: number, field: string, text: string, fallback: any) => {
    const key = jsonKey(index, field);
    setJsonDrafts((prev) => ({ ...prev, [key]: text }));
    try {
      const parsed = text.trim() === '' ? fallback : JSON.parse(text);
      updateAction(index, field, parsed);
      setJsonErrors((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
    } catch (e: any) {
      setJsonErrors((prev) => ({ ...prev, [key]: e?.message || 'JSON 解析失败' }));
    }
  };

  const hasJsonErrors = useMemo(() => Object.keys(jsonErrors).length > 0, [jsonErrors]);

  const handleSave = () => {
    // 验证
    for (const action of actions) {
      if (!action.type) {
        message.error('请选择动作类型');
        return;
      }
    }
    if (hasJsonErrors) {
      message.error('存在 JSON 格式错误，请先修复');
      return;
    }
    onSave(actions, loopCount);
  };

  return (
    <div>
      <Space direction="vertical" style={{ width: '100%' }} size="middle">
        {/* 循环次数设置 - 放在顶部更显眼 v2.0 */}
        <Card size="small" title="⚙️ 执行设置 (v2.0)" style={{ background: '#f0f5ff', borderColor: '#1890ff', borderWidth: 2 }}>
          <Form layout="inline" size="small">
            <Form.Item label="循环次数" tooltip="所有动作将循环执行指定次数">
              <InputNumber
                min={1}
                max={100}
                value={loopCount}
                onChange={(value) => setLoopCount(value || 1)}
                style={{ width: 100 }}
              />
            </Form.Item>
            <span style={{ color: '#666', marginLeft: 8, lineHeight: '32px' }}>
              （设置为 1 表示只执行一次，不循环）
            </span>
          </Form>
        </Card>

        <Alert
          type="info"
          showIcon
          message="小提示：不会写选择器？用“拾取”功能（按住 Alt 点击元素）生成选择器；API/请求头建议先用示例模板再改 URL。"
        />

        {actions.length === 0 ? (
          <>
            <Alert
              type="warning"
              showIcon
              message="暂无动作，请点击下方“添加动作”按钮添加"
            />
            <Button type="dashed" icon={<PlusOutlined />} onClick={addAction}>
              添加动作
            </Button>
          </>
        ) : (
          actions.map((action, index) => (
            <div key={index}>
              <Card
                size="small"
                title={
                  action.action_name
                    ? `动作 ${index + 1}：${action.action_name}`
                    : `动作 ${index + 1}`
                }
                extra={
                  <Space>
                    <Button
                      size="small"
                      icon={<ArrowUpOutlined />}
                      disabled={index === 0}
                      onClick={() => moveAction(index, 'up')}
                    />
                    <Button
                      size="small"
                      icon={<ArrowDownOutlined />}
                      disabled={index === actions.length - 1}
                      onClick={() => moveAction(index, 'down')}
                    />
                    <Button
                      size="small"
                      danger
                      icon={<DeleteOutlined />}
                      onClick={() => removeAction(index)}
                    />
                  </Space>
                }
              >
                <Form layout="vertical" size="small">
                  <Form.Item label="动作名称（可选）">
                    <Input
                      value={action.action_name}
                      onChange={(e) => updateAction(index, 'action_name', e.target.value)}
                      placeholder="例如：打开登录页 / 点击“继续” / 填写账号"
                    />
                  </Form.Item>
                  <Form.Item label="动作类型">
                    <Select
                      value={action.type}
                      onChange={(value) => updateAction(index, 'type', value)}
                      options={actionTypes}
                    />
                  </Form.Item>

                  {['click', 'fill', 'wait', 'extract'].includes(action.type) && (
                    <Form.Item label="选择器">
                      <Input
                        value={action.selector}
                        onChange={(e) => updateAction(index, 'selector', e.target.value)}
                        placeholder="CSS选择器，如: button.login"
                      />
                    </Form.Item>
                  )}

                  {action.type === 'extract' && (
                    <>
                      <Form.Item label="提取内容">
                        <Select
                          value={action.extract || 'innerText'}
                          onChange={(v) => updateAction(index, 'extract', v)}
                          options={[
                            { value: 'innerText', label: 'innerText（可见文本）' },
                            { value: 'textContent', label: 'textContent（原始文本）' },
                            { value: 'value', label: 'value（输入框值）' },
                            { value: 'attribute', label: '属性值（attribute）' },
                          ]}
                        />
                      </Form.Item>

                      {action.extract === 'attribute' && (
                        <Form.Item label="属性名">
                          <Input
                            value={action.attribute_name}
                            onChange={(e) => updateAction(index, 'attribute_name', e.target.value)}
                            placeholder="例如：href / src / data-id"
                          />
                        </Form.Item>
                      )}

                      <Form.Item label="去除首尾空白">
                        <Switch
                          checked={action.trim !== false}
                          onChange={(checked) => updateAction(index, 'trim', checked)}
                        />
                      </Form.Item>

                      <Form.Item label="等待元素可见（更稳）">
                        <Select
                          value={action.wait_state || 'attached'}
                          onChange={(v) => updateAction(index, 'wait_state', v)}
                          options={[
                            { value: 'attached', label: 'attached（存在即可）' },
                            { value: 'visible', label: 'visible（可见后再提取）' },
                          ]}
                        />
                      </Form.Item>

                      <Form.Item label="等待文本非空（适合价格/余额）">
                        <Switch
                          checked={!!action.wait_non_empty}
                          onChange={(checked) => updateAction(index, 'wait_non_empty', checked)}
                        />
                      </Form.Item>

                      <Form.Item label="保存到变量（可选）">
                        <Input
                          value={action.save_as}
                          onChange={(e) => updateAction(index, 'save_as', e.target.value)}
                          placeholder="例如：priceText（后续可用 ${priceText} 引用）"
                        />
                      </Form.Item>

                      <Form.Item label="作为“执行结果”显示">
                        <Switch
                          checked={!!action.as_result}
                          onChange={(checked) => updateAction(index, 'as_result', checked)}
                        />
                      </Form.Item>

                      {action.as_result && (
                        <Form.Item label="结果名称（可选）">
                          <Input
                            value={action.result_label}
                            onChange={(e) => updateAction(index, 'result_label', e.target.value)}
                            placeholder="例如：余额 / 价格 / 剩余次数"
                          />
                        </Form.Item>
                      )}
                    </>
                  )}

                  {action.type === 'fill' && (
                    <Form.Item label="填充值">
                      <Input
                        value={action.value}
                        onChange={(e) => updateAction(index, 'value', e.target.value)}
                        placeholder="可使用变量: ${username}"
                      />
                    </Form.Item>
                  )}

                  {action.type === 'navigate' && (
                    <Form.Item label="URL">
                      <Input
                        value={action.url}
                        onChange={(e) => updateAction(index, 'url', e.target.value)}
                        placeholder="https://example.com"
                      />
                    </Form.Item>
                  )}

                  {['delay', 'wait'].includes(action.type) && (
                    <Form.Item label="时长(毫秒)">
                      <InputNumber
                        value={action.duration}
                        onChange={(value) => updateAction(index, 'duration', value)}
                        min={0}
                        style={{ width: '100%' }}
                      />
                    </Form.Item>
                  )}

                  {['click', 'wait', 'navigate', 'extract'].includes(action.type) && (
                    <Form.Item label="超时(毫秒)">
                      <InputNumber
                        value={action.timeout}
                        onChange={(value) => updateAction(index, 'timeout', value)}
                        min={0}
                        placeholder="例如：20000"
                        style={{ width: '100%' }}
                      />
                    </Form.Item>
                  )}

                  {action.type === 'wait' && (
                    <Form.Item label="等待条件">
                      <Select
                        value={action.condition || 'timeout'}
                        onChange={(value) => updateAction(index, 'condition', value)}
                        options={[
                          { value: 'timeout', label: '等待固定时长' },
                          { value: 'selector', label: '等待元素出现' },
                          { value: 'networkidle', label: '等待网络空闲' },
                        ]}
                      />
                    </Form.Item>
                  )}

                  {action.type === 'click' && (
                    <>
                      <Form.Item label="可选(失败不中断)">
                        <Switch
                          checked={action.optional}
                          onChange={(checked) => updateAction(index, 'optional', checked)}
                        />
                      </Form.Item>

                      <Form.Item label="点击后切换到新窗口/标签页">
                        <Switch
                          checked={action.switch_to_popup}
                          onChange={(checked) => updateAction(index, 'switch_to_popup', checked)}
                        />
                      </Form.Item>

                      {action.switch_to_popup && (
                        <>
                          <Alert
                            type="info"
                            showIcon
                            message="提示：当该点击会打开新窗口/新标签页时开启此项，否则后续动作仍在原窗口执行，导致定位超时。"
                          />
                          <Form.Item label="等待新窗口超时(毫秒)">
                            <InputNumber
                              value={action.popup_timeout}
                              onChange={(value) => updateAction(index, 'popup_timeout', value)}
                              min={0}
                              placeholder="例如：15000"
                              style={{ width: '100%' }}
                            />
                          </Form.Item>
                        </>
                      )}
                    </>
                  )}

                  {action.type === 'extract_storage' && (
                    <>
                      <Form.Item label="存储类型">
                        <Select
                          value={action.storage_type || 'localStorage'}
                          onChange={(value) => updateAction(index, 'storage_type', value)}
                          options={[{ value: 'localStorage', label: 'localStorage' }]}
                        />
                      </Form.Item>
                      <Form.Item label="Key">
                        <Input
                          value={action.key}
                          onChange={(e) => updateAction(index, 'key', e.target.value)}
                          placeholder="例如：auth_token"
                        />
                      </Form.Item>
                      <Form.Item label="保存为变量（可选）">
                        <Input
                          value={action.save_as}
                          onChange={(e) => updateAction(index, 'save_as', e.target.value)}
                          placeholder="例如：token"
                        />
                      </Form.Item>
                    </>
                  )}

                  {action.type === 'set_header' && (
                    <>
                      <Form.Item label="Header 名称">
                        <Input
                          value={action.name}
                          onChange={(e) => updateAction(index, 'name', e.target.value)}
                          placeholder="例如：Authorization"
                        />
                      </Form.Item>
                      <Form.Item label="Header 值">
                        <Input
                          value={action.value}
                          onChange={(e) => updateAction(index, 'value', e.target.value)}
                          placeholder="例如：Bearer ${token}"
                        />
                      </Form.Item>
                      <Alert
                        type="warning"
                        showIcon
                        message="提示：set_header 会影响后续页面请求（导航/资源）。如果要先拿 token，通常先用 api_request 提取变量，再 set_header。"
                      />
                    </>
                  )}

                  {action.type === 'api_request' && (
                    <>
                      <Form.Item label="方法">
                        <Select
                          value={action.method || 'GET'}
                          onChange={(value) => updateAction(index, 'method', value)}
                          options={[
                            { value: 'GET', label: 'GET' },
                            { value: 'POST', label: 'POST' },
                            { value: 'PUT', label: 'PUT' },
                            { value: 'PATCH', label: 'PATCH' },
                            { value: 'DELETE', label: 'DELETE' },
                          ]}
                        />
                      </Form.Item>
                      <Form.Item label="URL">
                        <Input
                          value={action.url}
                          onChange={(e) => updateAction(index, 'url', e.target.value)}
                          placeholder="例如：https://example.com/api/login"
                        />
                      </Form.Item>
                      <Form.Item
                        label="Headers (JSON)"
                        validateStatus={jsonErrors[jsonKey(index, 'headers')] ? 'error' : ''}
                        help={
                          jsonErrors[jsonKey(index, 'headers')] ||
                          '例如：{"Content-Type":"application/json"}'
                        }
                      >
                        <Input.TextArea
                          rows={3}
                          value={getJsonText(index, 'headers', {})}
                          onChange={(e) => setJsonText(index, 'headers', e.target.value, {})}
                        />
                      </Form.Item>
                      <Form.Item
                        label="Body (JSON)"
                        validateStatus={jsonErrors[jsonKey(index, 'body')] ? 'error' : ''}
                        help={
                          jsonErrors[jsonKey(index, 'body')] ||
                          'POST/PUT 等可填，变量用 ${username} 形式'
                        }
                      >
                        <Input.TextArea
                          rows={4}
                          value={getJsonText(index, 'body', {})}
                          onChange={(e) => setJsonText(index, 'body', e.target.value, {})}
                        />
                      </Form.Item>
                      <Form.Item
                        label="Extract (JSON)"
                        validateStatus={jsonErrors[jsonKey(index, 'extract')] ? 'error' : ''}
                        help={
                          jsonErrors[jsonKey(index, 'extract')] ||
                          '例如：{"token":"response.token"}（支持 response.xxx）'
                        }
                      >
                        <Input.TextArea
                          rows={3}
                          value={getJsonText(index, 'extract', {})}
                          onChange={(e) => setJsonText(index, 'extract', e.target.value, {})}
                        />
                      </Form.Item>
                      <Alert
                        type="info"
                        showIcon
                        message="提示：api_request 在页面上下文里用 fetch 请求；extract 会把结果写入变量（后续可用 ${token}）。"
                      />
                    </>
                  )}

                  {action.type === 'solve_captcha' && (
                    <>
                      <Alert
                        type="info"
                        showIcon
                        message="此动作会读取验证码图片并调用指定策略识别，识别结果将写入变量（可在后续填充中使用）。"
                      />
                      <Form.Item label="取值方式">
                        <Select
                          value={action.source?.mode || 'dom'}
                          onChange={(value) =>
                            updateAction(index, 'source', { ...(action.source || {}), mode: value })
                          }
                          options={[
                            { value: 'dom', label: '来自页面元素（推荐）' },
                            { value: 'url', label: '固定图片 URL' },
                            { value: 'context', label: '来自变量' },
                          ]}
                        />
                      </Form.Item>
                      {(action.source?.mode ?? 'dom') === 'dom' && (
                        <>
                          <Form.Item label="选择器">
                            <Input
                              value={action.source?.selector}
                              onChange={(e) =>
                                updateAction(index, 'source', {
                                  ...(action.source || {}),
                                  selector: e.target.value,
                                })
                              }
                              placeholder="例如：img.captcha"
                            />
                          </Form.Item>
                          <Form.Item label="属性">
                            <Input
                              value={action.source?.attribute || 'src'}
                              onChange={(e) =>
                                updateAction(index, 'source', {
                                  ...(action.source || {}),
                                  attribute: e.target.value,
                                })
                              }
                              placeholder="默认：src，可填 screenshot 表示截图"
                            />
                          </Form.Item>
                        </>
                      )}
                      {action.source?.mode === 'url' && (
                        <Form.Item label="图片 URL">
                          <Input
                            value={action.source?.url}
                            onChange={(e) =>
                              updateAction(index, 'source', {
                                ...(action.source || {}),
                                url: e.target.value,
                              })
                            }
                            placeholder="支持 ${token} 变量"
                          />
                        </Form.Item>
                      )}
                      {action.source?.mode === 'context' && (
                        <Form.Item label="变量名">
                          <Input
                            value={action.source?.context_key}
                            onChange={(e) =>
                              updateAction(index, 'source', {
                                ...(action.source || {}),
                                context_key: e.target.value,
                              })
                            }
                            placeholder="例如：captcha_base64"
                          />
                        </Form.Item>
                      )}
                      <Form.Item label="主策略 ID">
                        <Input
                          value={action.strategy_id}
                          onChange={(e) => updateAction(index, 'strategy_id', e.target.value)}
                          placeholder="例如：dddocr-text"
                        />
                      </Form.Item>
                      <Form.Item label="备用策略（逗号分隔）">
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
                      </Form.Item>
                      <Form.Item label="保存变量名">
                        <Input
                          value={action.save_as || 'captcha_text'}
                          onChange={(e) => updateAction(index, 'save_as', e.target.value)}
                          placeholder="默认：captcha_text"
                        />
                      </Form.Item>
                      <Form.Item label="允许人工介入">
                        <Switch
                          checked={action.allow_manual !== false}
                          onChange={(checked) => updateAction(index, 'allow_manual', checked)}
                        />
                      </Form.Item>
                      <Form.Item label="验证码类型（可选）">
                        <Input
                          value={action.source?.captcha_type}
                          onChange={(e) =>
                            updateAction(index, 'source', {
                              ...(action.source || {}),
                              captcha_type: e.target.value,
                            })
                          }
                          placeholder="例如：text / arithmetic"
                        />
                      </Form.Item>
                    </>
                  )}

                  {action.type === 'pick' && (
                    <Alert
                      type="info"
                      showIcon
                      message="拾取模式：执行到此步骤后会进入“Alt+点击选择元素”。该动作主要用于生成选择器与动作建议。"
                    />
                  )}
                </Form>

                <div style={{ marginTop: 12 }}>
                  <Button
                    type="dashed"
                    block
                    icon={<PlusOutlined />}
                    onClick={() => addActionAfter(index)}
                  >
                    在下方添加动作
                  </Button>
                </div>
              </Card>
            </div>
          ))
        )}
      </Space>

      <div style={{ marginTop: 16, textAlign: 'right' }}>
        <Space>
          <Button onClick={onCancel}>取消</Button>
          <Button type="primary" onClick={handleSave}>
            保存
          </Button>
        </Space>
      </div>
    </div>
  );
}
