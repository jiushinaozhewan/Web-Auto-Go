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
    state_status?:
      | 'verified'
      | 'failed'
      | 'unverified'
      | 'unsupported'
      | 'missing'
      | string;
    verification_checked_at?: string;
    method?: string;
    confidence?: 'high' | 'medium' | 'low' | string;
    warnings?: string[];
    evidence?: string[];
    summary?: Record<string, any>;
  };
  actions: Action[];
  loop_count?: number;  // 动作循环次数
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

export interface CustomAction {
  id: number;
  name: string;
  type_key: string;
  description?: string | null;
  actions: Action[];
  enabled: boolean;
  is_system: boolean;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface CustomActionListResponse {
  data: CustomAction[];
  total: number;
}
