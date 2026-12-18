export interface ProxyStatus {
  url: string | null
  configured: boolean
  source: string
  source_label: string
  runtime_direct: boolean
  env_direct: boolean
  forced_direct: boolean
  system_proxy_enabled: boolean
}

export interface SystemConfig {
  port: number
  signer_mode?: string
  signer_ready?: boolean
  signer_running?: boolean
  proxy_configured: boolean
  proxy_url?: string | null
  proxy_source?: string
  proxy_source_label?: string
  proxy?: ProxyStatus
  auth_enabled: boolean
  yaml_content: string
  log_level?: string
  dump_requests?: boolean
  debug_env_active?: boolean
  dump_to_file?: boolean
  dump_dir?: string
}
export interface UpdateLoggingConfigRequest {
  level?: string
  dump_requests?: boolean
  dump_to_file?: boolean
  dump_dir?: string
}
export interface UpdateLoggingConfigResponse {
  ok: boolean
  log_level: string
  dump_requests: boolean
  debug_env_active: boolean
  dump_to_file: boolean
  dump_dir: string
}

export interface HealthCheckResponse {
  status: string
}
export interface ApiKeyModelLimit {
  rpm_limit: number
  daily_limit: number
  total_limit: number
}

export interface ApiKeyModelUsage {
  total: number
  today: number
  rpm_current: number
}

export interface ApiKeyUsageSummary {
  date_key: string
  total_requests: number
  today_requests: number
  rpm_current: number
  models: Record<string, ApiKeyModelUsage>
}

export interface ApiKeyItem {
  name: string
  key: string
  created_at?: string | null
  enabled?: boolean
  allowed_models?: string[]
  rpm_limit?: number
  daily_limit?: number
  total_limit?: number
  model_limits?: Record<string, ApiKeyModelLimit>
  usage?: ApiKeyUsageSummary | null
}

export interface CreateApiKeyRequest {
  name?: string
  key?: string
  enabled?: boolean
  allowed_models?: string[]
  rpm_limit?: number
  daily_limit?: number
  total_limit?: number
  model_limits?: Record<string, ApiKeyModelLimit>
}

export interface UpdateApiKeyRequest {
  name?: string
  enabled?: boolean
  allowed_models?: string[]
  rpm_limit?: number
  daily_limit?: number
  total_limit?: number
  model_limits?: Record<string, ApiKeyModelLimit>
}

export interface LocalVersionInfo {
  app_version?: string
  version_summary?: string
  commit_sha: string
  short_sha: string
  updated_at: string
  updated_ts?: number | null
  source: string
}

export interface RemoteVersionInfo {
  commit_sha: string
  short_sha: string
  date_iso: string
  date_local: string
  message: string
}

export interface UpdateCommitItem {
  sha: string
  date: string
  message: string
}

export interface UpdateChangedFileItem {
  status: string
  filename: string
}

export interface SystemUpdateCheckResponse {
  ok: boolean
  has_update: boolean
  app_version?: string
  version_summary?: string
  repo: string
  branch: string
  repo_url?: string
  local: LocalVersionInfo
  remote?: RemoteVersionInfo
  commits?: UpdateCommitItem[]
  recent_commits?: UpdateCommitItem[]
  changed_files?: UpdateChangedFileItem[]
  error?: string
}

export interface SystemUpdateApplyResponse {
  ok: boolean
  repo: string
  branch: string
  remote?: RemoteVersionInfo
  updated_count: number
  unchanged_count?: number
  skipped_count: number
  updated_files?: string[]
  failed_files: string[]
  extension_updated: boolean
  extension_changed_files?: string[]
  deps_updated: boolean
  deps_changed_files?: string[]
  restarting?: boolean
  error?: string
}
