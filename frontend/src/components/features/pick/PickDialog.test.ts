// @vitest-environment happy-dom
import { describe, expect, it } from 'vitest';

import {
  buildAvailablePickedActionGroups,
  buildAvailablePickedActions,
  buildCaptchaPickedAction,
  buildInlineDiagnosisReport,
  canTestPickedAction,
  parseFallbackStrategies,
  resolveCaptchaImageSource,
  resolveCaptchaStrategySelection,
  type CaptchaStrategySelectionSource,
} from './PickDialog';
import type { CaptchaStrategyInfo, CustomAction } from '@/types';
import { CAPTCHA_ACTION_TIMEOUT_MS } from '@/lib/action-defaults';

const strategies: CaptchaStrategyInfo[] = [
  { id: 'manual-review', name: 'Manual Review', supported_types: [] },
  { id: 'dddocr-text', name: 'DddOCR', supported_types: ['text'] },
  { id: 'paddle-general', name: 'PaddleOCR', supported_types: ['text'] },
];

function resolve(
  currentId: string,
  source: CaptchaStrategySelectionSource,
  preferredId: string,
) {
  return resolveCaptchaStrategySelection({
    currentId,
    source,
    preferredId,
    options: strategies,
  });
}

describe('resolveCaptchaStrategySelection', () => {
  it('lets a site preferred strategy override an automatic fallback', () => {
    expect(resolve('dddocr-text', 'auto', 'paddle-general')).toEqual({
      id: 'paddle-general',
      source: 'site_preferred',
    });
  });

  it('does not override a user-selected strategy', () => {
    expect(resolve('dddocr-text', 'user', 'paddle-general')).toEqual({
      id: 'dddocr-text',
      source: 'user',
    });
  });

  it('falls back to the first non-manual strategy when no site preference exists', () => {
    expect(resolve('', 'none', '')).toEqual({
      id: 'dddocr-text',
      source: 'auto',
    });
  });
});

describe('buildInlineDiagnosisReport', () => {
  it('keeps the current pick site id so AI adoption can default to site scope', () => {
    const report = buildInlineDiagnosisReport({
      responseData: {
        report_id: 42,
        archetype: 'native_video',
        page_url: 'https://v.test/watch',
      },
      siteId: 7,
      fallbackPageUrl: 'https://fallback.test',
    });

    expect(report).toEqual({
      id: 42,
      site_id: 7,
      page_url: 'https://v.test/watch',
      archetype: 'native_video',
      evidence: {},
    });
  });

  it('prefers the backend report site id when present', () => {
    const report = buildInlineDiagnosisReport({
      responseData: {
        report_id: 42,
        site_id: 8,
        page_url: '',
      },
      siteId: 7,
      fallbackPageUrl: 'https://fallback.test',
    });

    expect(report?.site_id).toBe(8);
    expect(report?.page_url).toBe('https://fallback.test');
  });
});

describe('buildAvailablePickedActions', () => {
  it('keeps picked action tests available until the pick session actually finishes', () => {
    expect(
      canTestPickedAction({
        siteId: 7,
        pickResult: { selector: 'img.captcha' },
        pickFinished: false,
        testingActionIndex: null,
        actionIndex: 0,
      }),
    ).toBe(true);

    expect(
      canTestPickedAction({
        siteId: 7,
        pickResult: { selector: 'img.captcha' },
        pickFinished: true,
        testingActionIndex: null,
        actionIndex: 0,
      }),
    ).toBe(false);

    expect(
      canTestPickedAction({
        siteId: 7,
        pickResult: { selector: 'img.captcha' },
        pickFinished: false,
        testingActionIndex: 0,
        actionIndex: 0,
      }),
    ).toBe(false);
  });

  it('builds a captcha recognition action from the picked captcha element', () => {
    const action = buildCaptchaPickedAction({
      pickResult: {
        selector: 'img.captcha',
        frame_url: 'https://frame.test/captcha',
        frame_index: 0,
      },
      strategyId: 'dddocr-text',
      fallbackStrategies: ['manual-review'],
      saveAs: 'captcha_code',
      allowManual: true,
    });

    expect(action).toEqual({
      type: 'solve_captcha',
      timeout: CAPTCHA_ACTION_TIMEOUT_MS,
      source: {
        mode: 'dom',
        selector: 'img.captcha',
        frame_url: 'https://frame.test/captcha',
        frame_index: 0,
        attribute: 'screenshot',
        captcha_type: 'text',
      },
      strategy_id: 'dddocr-text',
      fallback_strategies: ['manual-review'],
      save_as: 'captcha_code',
      allow_manual: true,
    });
  });

  it('keeps captcha recognition out of generic available actions so users choose a concrete strategy directly', () => {
    const groups = buildAvailablePickedActionGroups(
      { selector: 'img.captcha', suggested_actions: [] },
      [],
      null,
      7,
    );

    expect(groups.map((group) => group.title)).not.toContain('验证码识别');
    expect(buildAvailablePickedActions({ selector: 'img.captcha' }, [], null, 7)).toEqual([]);
  });

  it('does not create a captcha action before a selector and strategy are available', () => {
    expect(buildCaptchaPickedAction({ pickResult: { selector: 'img.captcha' }, strategyId: '' })).toBeNull();
    expect(buildCaptchaPickedAction({ pickResult: {}, strategyId: 'dddocr-text' })).toBeNull();
  });

  it('filters the selected primary strategy out of fallback strategies', () => {
    expect(parseFallbackStrategies('dddocr-text, manual-review, paddle-general', 'dddocr-text')).toEqual([
      'manual-review',
      'paddle-general',
    ]);
  });

  it('resolves captcha test image source as base64 or image_url', () => {
    expect(resolveCaptchaImageSource('data:image/png;base64,abc')).toEqual({
      base64: 'data:image/png;base64,abc',
    });
    expect(resolveCaptchaImageSource('https://static.test/captcha.png')).toEqual({
      image_url: 'https://static.test/captcha.png',
    });
    expect(resolveCaptchaImageSource('')).toBeNull();
  });

  it('includes enabled custom actions from the action library for pick-mode testing', () => {
    const customActions: CustomAction[] = [
      {
        id: 11,
        name: 'AI 播放视频',
        type_key: 'ai_play_video',
        description: null,
        enabled: true,
        is_system: false,
        params_schema: [{ key: 'speed', label: '速度', default: '1' }],
        actions: [{ type: 'eval', mode: 'write', script: 'document.querySelector("video")?.play()' }],
      },
      {
        id: 12,
        name: '已停用动作',
        type_key: 'disabled_action',
        enabled: false,
        is_system: false,
        actions: [{ type: 'click', selector: '#disabled' }],
      },
    ];

    const actions = buildAvailablePickedActions(
      { selector: '#play', suggested_actions: [{ type: 'click', selector: '#play' }] },
      customActions,
    );

    expect(actions).toEqual([
      { type: 'click', selector: '#play' },
      {
        type: 'custom:ai_play_video',
        action_name: 'AI 播放视频',
        custom_type_label: 'AI 播放视频',
        params: { speed: '1' },
        actions: [{ type: 'eval', mode: 'write', script: 'document.querySelector("video")?.play()' }],
      },
    ]);
  });

  it('puts the newly adopted custom action before other library actions', () => {
    const customActions: CustomAction[] = [
      {
        id: 11,
        name: '普通动作',
        type_key: 'normal_action',
        enabled: true,
        is_system: false,
        actions: [{ type: 'click', selector: '#normal' }],
      },
      {
        id: 12,
        name: '新采纳动作',
        type_key: 'new_action',
        enabled: true,
        is_system: false,
        actions: [{ type: 'eval', mode: 'write', script: 'go()' }],
      },
    ];

    const actions = buildAvailablePickedActions(
      { selector: '#play', suggested_actions: [] },
      customActions,
      'new_action',
    );

    expect(actions.map((item) => item.type)).toEqual(['custom:new_action', 'custom:normal_action']);
  });

  it('only includes current-site and global custom actions when a site id is provided', () => {
    const customActions: CustomAction[] = [
      {
        id: 11,
        name: '站点 7 动作',
        type_key: 'site_7_action',
        scope: 'site',
        site_id: 7,
        enabled: true,
        is_system: false,
        actions: [{ type: 'eval', mode: 'read', script: 'site7()' }],
      },
      {
        id: 12,
        name: '站点 8 动作',
        type_key: 'site_8_action',
        scope: 'site',
        site_id: 8,
        enabled: true,
        is_system: false,
        actions: [{ type: 'eval', mode: 'read', script: 'site8()' }],
      },
      {
        id: 13,
        name: '全局动作',
        type_key: 'global_action',
        scope: 'global',
        enabled: true,
        is_system: false,
        actions: [{ type: 'wait', condition: 'timeout', duration: 1 }],
      },
    ];

    const actions = buildAvailablePickedActions(
      { selector: '#play', suggested_actions: [] },
      customActions,
      null,
      7,
    );

    expect(actions.map((item) => item.type)).toEqual([
      'custom:site_7_action',
      'custom:global_action',
    ]);
  });

  it('groups picked suggestions, newly adopted, current-site, and global actions', () => {
    const groups = buildAvailablePickedActionGroups(
      { selector: '#play', suggested_actions: [{ type: 'click', selector: '#play' }] },
      [
        {
          id: 11,
          name: '新采纳动作',
          type_key: 'new_site_action',
          scope: 'site',
          site_id: 7,
          enabled: true,
          is_system: false,
          actions: [{ type: 'eval', mode: 'write', script: 'play()' }],
        },
        {
          id: 12,
          name: '全局动作',
          type_key: 'global_action',
          scope: 'global',
          enabled: true,
          is_system: false,
          actions: [{ type: 'wait', condition: 'timeout', duration: 1 }],
        },
      ],
      'new_site_action',
      7,
    );

    expect(groups.map((group) => group.title)).toEqual(['拾取推荐', '新采纳动作', '全局常用']);
    expect(groups.flatMap((group) => group.items.map((item) => item.index))).toEqual([0, 1, 2]);
  });
});
