import { describe, expect, it, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AuthContext } from '@/context/AuthContext'
import { ToastProvider } from '@/context/ToastContext'
import { OnboardingPage } from '@/pages/Onboarding/OnboardingPage'
import { onboardingApi } from '@/lib/onboarding'
import { auth } from '@/lib/api'
import type { UserResponse } from '@/types/api'

const MOCK_DETAILS = {
  ingest_dir: 'C:/ScanScribe/ingest',
  output_dir: 'C:/ScanScribe/audio_storage',
  models_dir: 'C:/ScanScribe/models',
  config_path: 'C:/ScanScribe/config.yml',
  hardware: {
    cuda_available: false,
    gpu_name: null,
    cpu_count: 8,
    recommended_device: 'cpu' as const,
    recommended_workers: 8,
  },
  whisper_catalog: [
    {
      id: 'scanscribe-public-safety-radio-v1.0.0',
      repo_id: 'xxbubziexx/scanscribe-public-safety-radio-v1.0.0',
      label: 'ScanScribe Public Safety Radio v1.0.0',
      description: 'Fine-tuned on public safety radio audio.',
      recommended: true,
      installed_locally: true,
    },
    {
      id: 'whisper-small.en-police-radio',
      repo_id: 'sepiaapps/whisper-small.en-police-radio',
      label: 'Police Radio English (Fine-Tune)',
      description: 'Community police-radio model.',
      recommended: false,
      installed_locally: false,
    },
    {
      id: 'whisper-small.en',
      repo_id: 'openai/whisper-small.en',
      label: 'OpenAI Whisper Small (English)',
      description: 'General English baseline.',
      recommended: false,
      installed_locally: false,
    },
  ],
  ner_catalog: [
    {
      id: 'incident_NER_public-safety_v1.0.0',
      repo_id: 'xxbubziexx/incident_NER_public-safety_v1.0.0',
      local_path: './models/incident_NER_public-safety_v1.0.0',
      label: 'Incident NER Public Safety v1.0.0 (ModernBERT)',
      description: 'Multi-task ModernBERT extractor.',
      recommended: true,
      legacy: false,
      installed_locally: false,
    },
    {
      id: 'incident_ner_v1',
      repo_id: 'xxbubziexx/incident_ner_v1',
      local_path: './models/incident_ner_v1',
      label: 'Incident NER v1 (Legacy BERT)',
      description: 'Original BERT extractor.',
      recommended: false,
      legacy: true,
      installed_locally: true,
    },
  ],
  current_config: {
    whisper_model: 'scanscribe-public-safety-radio-v1.0.0',
    device: 'cpu' as const,
    workers: 4,
    pipeline_mode: 'full' as const,
    ner_model_path: './models/incident_NER_public-safety_v1.0.0',
    openrouter_model: 'google/gemini-2.5-flash',
    openrouter_key_configured: false,
    retention_days: 30,
    allow_public_registration: false,
  },
  metadata_profiles: [],
  saved_onboarding: {},
}

function renderOnboarding({
  user = null,
  token = null,
  login = vi.fn<
    (username: string, password: string, options?: { redirect?: boolean }) => Promise<UserResponse>
  >(),
}: {
  user?: UserResponse | null
  token?: string | null
  login?: (username: string, password: string, options?: { redirect?: boolean }) => Promise<UserResponse>
} = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <MemoryRouter initialEntries={['/onboarding']}>
      <QueryClientProvider client={client}>
        <ToastProvider>
          <AuthContext.Provider value={{ user, token, isLoading: false, login, logout: vi.fn() }}>
            <OnboardingPage />
          </AuthContext.Provider>
        </ToastProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.restoreAllMocks()
})

describe('OnboardingPage wizard', () => {
  it('claims admin account on unclaimed station and auto-advances to Step 2', async () => {
    const user = userEvent.setup()

    vi.spyOn(onboardingApi, 'status').mockResolvedValue({
      claimed: false,
      completed: false,
      needs_onboarding: true,
      min_password_length: 8,
      allow_public_registration: false,
    })
    const regSpy = vi.spyOn(auth, 'register').mockResolvedValue({
      id: 1,
      username: 'chief',
      email: 'chief@example.com',
      is_active: true,
      is_admin: true,
      created_at: new Date().toISOString(),
    })
    const loginMock = vi.fn().mockResolvedValue({
      id: 1,
      username: 'chief',
      email: 'chief@example.com',
      is_active: true,
      is_admin: true,
      created_at: new Date().toISOString(),
    })

    renderOnboarding({ login: loginMock })

    expect(await screen.findByText(/Create Your Station Admin Account/i)).toBeInTheDocument()

    await user.type(screen.getByLabelText(/username/i), 'chief')
    await user.type(screen.getByLabelText(/email/i), 'chief@example.com')
    await user.type(screen.getByLabelText(/password/i), 'SecretPass123!')
    await user.click(screen.getByRole('button', { name: /create admin & continue/i }))

    await waitFor(() => {
      expect(regSpy).toHaveBeenCalledWith('chief', 'chief@example.com', 'SecretPass123!')
      expect(loginMock).toHaveBeenCalledWith('chief', 'SecretPass123!', { redirect: false })
    })
  })

  it('walks authenticated admin through Radio Source, Metadata, Models, and Review steps', async () => {
    const user = userEvent.setup()

    vi.spyOn(onboardingApi, 'status').mockResolvedValue({
      claimed: true,
      completed: false,
      needs_onboarding: true,
      min_password_length: 8,
      allow_public_registration: false,
    })
    vi.spyOn(onboardingApi, 'details').mockResolvedValue(MOCK_DETAILS)

    renderOnboarding({
      token: 'tok-123',
      user: {
        id: 1,
        username: 'admin',
        email: 'admin@example.com',
        is_active: true,
        is_admin: true,
        created_at: new Date().toISOString(),
      },
    })

    // Automatically enters Step 2 for claimed admin needing onboarding
    expect(await screen.findByText(/Scanner Controller \(Uniden Native\)/i)).toBeInTheDocument()
    expect(screen.getAllByText(/C:\/ScanScribe\/ingest/i).length).toBeGreaterThan(0)

    // Switch source to SDRTrunk and proceed to Step 3
    await user.click(screen.getByRole('button', { name: /sdrtrunk/i }))
    await user.click(screen.getByRole('button', { name: /continue to metadata & filenames/i }))
    expect(await screen.findByText(/Live Sample Tester/i)).toBeInTheDocument()

    // Proceed to Step 4 Models & AI and verify canonical Whisper & NER options
    await user.click(screen.getByRole('button', { name: /continue to models & ai/i }))
    expect(await screen.findByText(/ScanScribe Public Safety Radio v1\.0\.0/i)).toBeInTheDocument()
    expect(screen.getByText(/Police Radio English \(Fine-Tune\)/i)).toBeInTheDocument()
    expect(screen.getByText(/OpenAI Whisper Small \(English\)/i)).toBeInTheDocument()
    expect(screen.getByText(/Incident NER Public Safety v1\.0\.0 \(ModernBERT\)/i)).toBeInTheDocument()
    expect(screen.getByText(/Incident NER v1 \(Legacy BERT\)/i)).toBeInTheDocument()

    // Proceed to Step 5 Quick Configuration Overview
    await user.click(screen.getByRole('button', { name: /continue to review/i }))
    expect(await screen.findByText(/Quick Configuration Overview/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /apply & launch scanscribe/i })).toBeInTheDocument()
  })
})
