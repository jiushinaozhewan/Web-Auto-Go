export interface Action {
  type: string;
  action_name?: string;
  selector?: string;
  value?: string;
  url?: string;
  duration?: number;
  condition?: string | Record<string, any>;
  timeout?: number;
  optional?: boolean;
  expect_download?: boolean;
  download_timeout?: number;
  download_save_as?: string;
  download_dir?: string;
  switch_to_popup?: boolean;
  popup_timeout?: number;
  popup_wait_until?: string;
  popup_load_timeout?: number;
  frame_url?: string;
  frame_name?: string;
  frame_index?: number;
  // drag（拖动）
  offset_x?: number;
  offset_y?: number;
  steps?: number;
  target_selector?: string;
  // extract（提取/作为执行结果）
  extract?: 'innerText' | 'textContent' | 'value' | 'attribute';
  attribute_name?: string;
  trim?: boolean;
  save_as?: string;
  as_result?: boolean;
  result_label?: string;
  source?: {
    mode?: 'dom' | 'url' | 'context';
    selector?: string;
    frame_url?: string;
    frame_name?: string;
    frame_index?: number;
    attribute?: string;
    url?: string;
    context_key?: string;
    timeout?: number;
    captcha_type?: string;
    width?: number;
    height?: number;
  };
  strategy_id?: string;
  fallback_strategies?: string[];
  allow_manual?: boolean;
  // M3：open shadow host 选择器链（outermost→innermost），执行端据此逐层进入 shadow
  shadow_path?: string[];
  // 控制流
  actions?: Action[];
  then?: Action[];
  else?: Action[];
  repeat_count?: number;
  items?: any[];
  item_var?: string;
  index_var?: string;
  on_error?: 'continue' | 'stop' | string;
  collect_failures?: boolean;
  max_iterations?: number;
  // eval（执行脚本）：默认 read + 空脚本；write 模式按风险分档需确认
  mode?: 'read' | 'write' | string;
  script?: string;
  message?: string;
  label?: string;
  item?: string;
  reason?: string;
  [key: string]: any;
}

export interface Site {
  id: number;
  name: string;
  url: string;
  enabled: boolean;
  keep_logged_in?: boolean;
  login_method: string;
  schedule_type?: 'daily' | 'interval' | 'once';
  schedule_time: string;
  schedule_interval_minutes?: number | null;
  schedule_date?: string | null;
  preferred_captcha_strategy_id?: string | null;
  auth_check_url?: string | null;
  auth_success_selector?: string | null;
  auth_failure_selector?: string | null;
  credentials: Record<string, any>;
  has_credentials?: boolean;
  auth_state_status?: {
    has_state?: boolean;
    has_state_file?: boolean;
    has_auth_signal?: boolean;
    state_status?: 'verified' | 'failed' | 'needs_manual_verification' | 'unverified' | 'unsupported' | 'missing' | string;
    verification_checked_at?: string;
    method?: string;
    confidence?: 'high' | 'medium' | 'low' | string;
    warnings?: string[];
    evidence?: string[];
    summary?: Record<string, any>;
  };
  actions: Action[];
  loop_count?: number; // 动作循环次数
  action_interval_ms?: number; // 动作执行间隔（毫秒）
  created_at?: string;
  updated_at?: string;
}

export type AuthStateStatus = NonNullable<Site['auth_state_status']>;

export interface SiteScriptExport {
  type: 'auto-login-v2.site-script';
  version: number;
  exported_at?: string;
  site: Omit<Site, 'id' | 'credentials' | 'created_at' | 'updated_at'>;
}

export interface ExecutionLog {
  id: number;
  site_id: number;
  site_name: string;
  status: 'success' | 'error' | 'running';
  message?: string;
  execution_results?: Array<{
    label?: string;
    value?: string;
    extracted_at?: string;
    selector?: string;
    mode?: string;
    page_url?: string;
    type?: string;
    total?: number;
    success_count?: number;
    failure_count?: number;
    failures?: Array<Record<string, any>>;
    [key: string]: any;
  }>;
  duration?: number;
  created_at: string;
  artifacts?: {
    trace?: string;
    screenshot?: string;
    downloads?: Array<{
      filename: string;
      url: string;
      size?: number;
    }>;
  };
}

export interface CaptchaManualTask {
  id: number;
  site_id: number;
  strategies: string[];
  status: string;
  image_base64?: string | null;
  image_url?: string | null;
  result_text?: string | null;
  error_message?: string | null;
  payload?: Record<string, any>;
  created_at: string;
  resolved_at?: string | null;
}

export interface CaptchaMetadataPayload {
  captcha_type?: string;
  width?: number;
  height?: number;
  dom_hints?: Record<string, string>;
  site_id: number;
  action_id?: number | null;
}

export interface CaptchaSolveRequestPayload {
  base64?: string;
  image_url?: string;
  metadata: CaptchaMetadataPayload;
  preferred_strategy?: string;
  fallback_strategies?: string[];
  allow_manual?: boolean;
}

export interface CaptchaSolveResponsePayload {
  success: boolean;
  used_strategy: string;
  result_text?: string;
  click_points?: Array<{ x: number; y: number }>;
  slider_offset?: number;
  error?: string;
}

export interface CaptchaStrategyInfo {
  id: string;
  name: string;
  description?: string | null;
  supported_types: string[];
}

export type AIProfileId = 'local' | 'online_light' | 'online_multimodal';

export interface AIModelProfile {
  id: AIProfileId;
  label: string;
  description: string;
  enabled: boolean;
  model_name: string;
  api_base_url: string;
  api_key: string;
  has_api_key: boolean;
  token_limit_total?: number | null;
  token_used_total: number;
}

export interface AISettings {
  profiles: AIModelProfile[];
}

export type BrowserChannel = 'auto' | 'chrome' | 'msedge' | 'chromium';

export interface AppSettings {
  allow_eval: boolean;
  browser_channel: BrowserChannel;
}

export interface CustomAction {
  id: number;
  name: string;
  type_key: string;
  description?: string | null;
  scope?: 'global' | 'site' | string;
  site_id?: number | null;
  source?: string | null;
  origin_report_id?: number | null;
  actions: Action[];
  // 变量占位定义（引用该自定义动作时按此渲染变量输入）；M4b 提供编辑 UI
  params_schema?: Array<Record<string, any>> | null;
  enabled: boolean;
  is_system: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface CustomActionListResponse {
  data: CustomAction[];
  total: number;
}

// 自定义动作变量占位项：引用该动作时按此渲染变量输入（key 为 ${key} 占位名）
export interface CustomActionParam {
  key: string;
  label?: string;
  default?: string;
  [key: string]: any;
}

// 导入/导出信封（与后端 custom_actions.py 的 CustomActionExport 对齐）
export interface CustomActionExportEnvelope {
  type: 'auto-login-v2.custom-action';
  version: number;
  exported_at?: string | null;
  action: {
    name: string;
    type_key: string;
    description?: string | null;
    scope?: 'global' | 'site' | string;
    site_id?: number | null;
    source?: string | null;
    origin_report_id?: number | null;
    actions: Action[];
    enabled: boolean;
    params_schema?: Array<Record<string, any>> | null;
  };
}

export interface CustomActionImportResponse {
  imported: number;
  data: CustomAction;
}

// 诊断报告（Phase 1 · §6）；与后端 schemas/diagnosis_report.py 对齐
export type DiagnosisArchetype =
  | 'native_video'
  | 'shadow_dom'
  | 'overlay'
  | 'iframe'
  | 'canvas'
  | 'spa'
  | 'unknown';

export interface DiagnosisReport {
  id: number;
  site_id?: number | null;
  execution_log_id?: number | null;
  page_url?: string | null;
  archetype?: DiagnosisArchetype | string | null;
  // 证据包（皇冠资产）：只读展示，结构见后端 DiagnosisEvidence
  evidence: Record<string, any>;
  screenshot_path?: string | null;
  created_at?: string | null;
}

export interface DiagnosisReportListResponse {
  data: DiagnosisReport[];
  total: number;
}

// AI 建议候选（Phase 2 · §7）；与后端 schemas/ai_suggestion.py 对齐。
// 关键不变量：risk_tier 由后端 action_risk 派生，前端只读展示、绝不据 AI 自报判风险。
export type AICandidateKind = 'selector' | 'eval' | 'action';

export interface AICandidate {
  kind: AICandidateKind | string;
  reason?: string;
  confidence?: number; // 0..1
  risk_tier?: string; // 后端派生填充，不信任 AI 自报
  // kind=selector
  selector?: string | null;
  shadow_path?: string[] | null;
  // kind=eval
  script?: string | null;
  mode?: string | null; // read | write
  // kind=action
  action?: Record<string, any> | null;
}

export interface AISuggestion {
  id: number;
  report_id?: number | null;
  profile_id: string;
  model_name: string;
  candidates: AICandidate[];
  used_tokens: number;
  created_at?: string | null;
}

export interface AISuggestionListResponse {
  data: AISuggestion[];
  total: number;
}

// dry-run 单候选结果（映射后端 DryRunCandidateResult）
export type DryRunStatus =
  | 'unconvertible'
  | 'requires_approval'
  | 'blocked'
  | 'passed'
  | 'failed';

export interface DryRunCandidateResult {
  index: number;
  kind: string;
  tier: string;
  status: DryRunStatus | string;
  ran: boolean;
  requires_approval: boolean;
  value?: any;
  console_errors: string[];
  error: string;
  duration_ms: number;
}

export interface SuggestionDryRunResponse {
  suggestion_id: number;
  report_id?: number | null;
  url: string;
  results: DryRunCandidateResult[];
}

// 触发批量 dry-run 的入参：approved_indices 列出用户已确认的 execute 档候选序号（§7 人在回路）
export interface DryRunRequest {
  approved_indices: number[];
  headless: boolean;
}

// 一键采纳单个候选为动作库条目的入参；execute 档需 approved=true 才放行
export interface AdoptCandidateRequest {
  index: number;
  name: string;
  description?: string | null;
  approved: boolean;
  scope?: 'global' | 'site' | string;
}
