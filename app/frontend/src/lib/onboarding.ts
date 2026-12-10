import { request } from '@/lib/api'

export interface OnboardingStatus {
  claimed: boolean
  completed: boolean
  needs_onboarding: boolean
  min_password_length: number
  allow_public_registration: boolean
}

export interface WhisperModelOption {
  id: string
  repo_id: string
  label: string
  description: string
  recommended: boolean
  installed_locally: boolean
}

export interface NerModelOption {
  id: string
  repo_id: string
  local_path: string
  label: string
  description: string
  recommended: boolean
  legacy: boolean
  installed_locally: boolean
}

export interface HardwareSummary {
  cuda_available: boolean
  gpu_name: string | null
  cpu_count: number
  recommended_device: 'cpu' | 'cuda'
  recommended_workers: number
}

export interface OnboardingProfileSummary {
  id: string
  name: string
  enabled: boolean
  builtin: boolean
  match_mode: string
  sources: string[]
  filename_template: string
  talkgroup_template: string
}

export interface OnboardingDetails {
  ingest_dir: string
  output_dir: string
  models_dir: string
  config_path: string
  hardware: HardwareSummary
  whisper_catalog: WhisperModelOption[]
  ner_catalog: NerModelOption[]
  current_config: {
    whisper_model: string
    device: 'cpu' | 'cuda'
    workers: number
    pipeline_mode: 'full' | 'ner_only' | 'transcription_only'
    ner_model_path: string
    openrouter_model: string
    openrouter_key_configured: boolean
    retention_days: number
    allow_public_registration: boolean
  }
  metadata_profiles: OnboardingProfileSummary[]
  saved_onboarding: Record<string, unknown>
}

export type SourceMode = 'scanner_controller' | 'sdrtrunk' | 'proscan_uniden' | 'custom'

export interface ScannerControllerProbeResponse {
  reachable: boolean
  base_url: string
  health: {
    status?: string
    uptime_seconds?: number
    scanner_a?: { connected?: boolean; model?: string; status_line?: string }
    scanner_b?: { connected?: boolean; model?: string; status_line?: string }
  } | null
  config: Record<string, unknown> | null
  error: string | null
}

export interface ScannerControllerDiscoverResponse {
  reachable: boolean
  base_url: string
  ports: Array<Record<string, unknown>>
  lan_scanners: Array<Record<string, unknown>>
  audio_devices: Array<Record<string, unknown>>
  models_catalog: Array<{ model: string; allowed_baud_rates: number[] }>
  error: string | null
}

export interface ScannerControllerConfigureResponse {
  ok: boolean
  config: Record<string, unknown>
  test_dispatch_result: Record<string, unknown> | null
  error: string | null
}

export interface OnboardingApplyPayload {
  source_mode: SourceMode
  scanner_controller_url?: string
  custom_filename_template?: string
  custom_title_template?: string
  whisper_model: string
  device: 'cpu' | 'cuda'
  workers: number
  pipeline_mode: 'full' | 'ner_only' | 'transcription_only'
  ner_model_path?: string
  openrouter_api_key?: string
  openrouter_model?: string
  retention_days?: number
  allow_public_registration: boolean
  restart_if_needed: boolean
}

export interface OnboardingApplyResponse {
  ok: boolean
  requires_restart: boolean
  restart_reasons: string[]
  restarting: boolean
  message: string
}

export const onboardingApi = {
  status: () => request<OnboardingStatus>('/api/onboarding/status', { auth: false }),

  details: () => request<OnboardingDetails>('/api/onboarding/details'),

  probeScannerController: (baseUrl: string) =>
    request<ScannerControllerProbeResponse>('/api/onboarding/scanner-controller/probe', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ base_url: baseUrl }),
    }),

  discoverScannerController: (baseUrl: string) =>
    request<ScannerControllerDiscoverResponse>('/api/onboarding/scanner-controller/discover', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ base_url: baseUrl }),
    }),

  configureScannerController: (payload: {
    base_url: string
    scanner_a?: Record<string, unknown>
    feeder?: Record<string, unknown>
    auto_link_ingest?: boolean
    test_dispatch?: boolean
  }) =>
    request<ScannerControllerConfigureResponse>('/api/onboarding/scanner-controller/configure', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  apply: (payload: OnboardingApplyPayload) =>
    request<OnboardingApplyResponse>('/api/onboarding/apply', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  skip: () =>
    request<{ ok: boolean }>('/api/onboarding/skip', {
      method: 'POST',
    }),
}
