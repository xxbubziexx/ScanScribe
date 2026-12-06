import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { ToastProvider } from '@/context/ToastContext'
import { MetadataSettingsPanel } from '@/pages/Settings/MetadataSettingsPanel'
import { settingsApi, type MetadataConfigResponse } from '@/lib/settings'

vi.mock('@/context/AuthContext', () => ({
  useAuth: () => ({
    user: { id: 1, username: 'admin', email: 'admin@localhost', is_admin: true, is_active: true },
    loading: false,
  }),
}))

vi.mock('@/lib/settings', () => ({
  settingsApi: {
    getMetadataConfig: vi.fn(),
    saveMetadataConfig: vi.fn(),
    resetMetadataConfig: vi.fn(),
    testMetadataConfig: vi.fn(),
  },
}))

function makeSampleResponse(): MetadataConfigResponse {
  return {
    config: {
      version: 1,
      profiles: [
        {
          id: 'sdrtrunk',
          name: 'SDRTrunk Digital',
          enabled: true,
          builtin: true,
          match_mode: 'filename_regex',
          match_pattern: '(?:^|_)TO_[^_]+_FROM_[^_]+',
          sources: ['tags', 'filename'],
          filename_template: '{date}_{time}_{system}_{ignore}_TO_{tgid}_FROM_{radio_id}',
          tag_mappings: { artist: 'radio_alias', album: 'system_name' },
          talkgroup_template: '',
        },
      ],
      fields: {
        radio_id: { store: true, show_in_ui: true, export_csv: true, send_to_llm: true },
        scanner_model: { store: false, show_in_ui: false, export_csv: false, send_to_llm: false },
      },
    },
    field_catalog: [
      {
        key: 'radio_id',
        label: 'Radio / Unit ID',
        description: 'Digital subscriber UID',
        core: true,
        pros_key: 'UID#',
        placeholder: '{radio_id}',
        proscan_specs: ['%U1'],
      },
      {
        key: 'scanner_model',
        label: 'Scanner Model',
        description: 'Hardware scanner model',
        core: false,
        pros_key: 'Scanner',
        placeholder: '{scanner_model}',
        proscan_specs: ['%ST'],
      },
    ],
    placeholder_tokens: [
      { token: '{radio_id}', field: 'radio_id', label: 'Radio ID', description: 'Digital UID' },
    ],
    proscan_tokens: [
      { token: '%U1', field: 'radio_id', label: '%U1 (UID 1)', description: 'Primary UID' },
    ],
  }
}

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter>{ui}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  )
}

describe('MetadataSettingsPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders profiles, toggles field policies, saves config, and runs Live Sample Tester', async () => {
    const baseResp = makeSampleResponse()
    vi.mocked(settingsApi.getMetadataConfig).mockResolvedValue(baseResp)
    vi.mocked(settingsApi.saveMetadataConfig).mockResolvedValue(baseResp)
    vi.mocked(settingsApi.testMetadataConfig).mockResolvedValue({
      filename: '20261125_173323_MOSWIN_STE.GEN_T-__TO_3515_FROM_49004.mp3',
      matched_profile_id: 'sdrtrunk',
      matched_profile_name: 'SDRTrunk Digital',
      raw_sources: { pros: {}, tags: {}, filename: { radio_id: '49004', tgid: '3515', system_name: 'MOSWIN' } },
      resolved_fields: { radio_id: '49004', tgid: '3515', system_name: 'MOSWIN' },
      db_preview: {
        talkgroup: '3515',
        radio_id: '49004',
        radio_alias: null,
        system_name: 'MOSWIN',
        tgid: '3515',
        frequency: null,
        extra_metadata: {},
      },
    })

    wrap(<MetadataSettingsPanel />)

    expect(await screen.findByText('SDRTrunk Digital')).toBeInTheDocument()

    // Toggle Scanner Model -> store
    const storeCheckbox = screen.getByLabelText('Scanner Model store') as HTMLInputElement
    expect(storeCheckbox.checked).toBe(false)
    fireEvent.click(storeCheckbox)
    expect(storeCheckbox.checked).toBe(true)

    // Save config
    fireEvent.click(screen.getByRole('button', { name: 'Save Metadata Config' }))
    await waitFor(() => {
      expect(settingsApi.saveMetadataConfig).toHaveBeenCalledWith(
        expect.objectContaining({
          fields: expect.objectContaining({
            scanner_model: expect.objectContaining({ store: true }),
          }),
        }),
      )
    })

    // Add custom profile & run Live Sample Tester
    fireEvent.click(screen.getByRole('button', { name: '+ Add Custom Profile' }))
    expect(screen.getByDisplayValue('Custom Recorder Profile')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Test Extraction' }))
    expect(await screen.findByText('1. Matched Profile')).toBeInTheDocument()
    expect(await screen.findByText('id=sdrtrunk')).toBeInTheDocument()
  })

  it('opens and dismisses information tooltips across metadata settings sections', async () => {
    const baseResp = makeSampleResponse()
    vi.mocked(settingsApi.getMetadataConfig).mockResolvedValue(baseResp)

    wrap(<MetadataSettingsPanel />)
    expect(await screen.findByText('SDRTrunk Digital')).toBeInTheDocument()

    // Hover/click Hot Reload & Storage tooltip
    const hotReloadBtn = screen.getByRole('button', { name: 'Info: Hot Reload & Storage' })
    fireEvent.mouseEnter(hotReloadBtn)
    const tip1 = screen.getByRole('tooltip')
    expect(tip1).toHaveTextContent(/Hot Reload & Read-Only Audio/i)
    expect(tip1).toHaveTextContent(/never modifies audio files/i)

    // Mouse leave closes unpinned hover tooltip
    fireEvent.mouseLeave(hotReloadBtn)
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()

    // Click pins Events LLM tooltip open, Escape dismisses it
    const llmBtn = screen.getByRole('button', { name: 'Info: Events LLM' })
    fireEvent.click(llmBtn)
    const tip2 = screen.getByRole('tooltip')
    expect(tip2).toHaveTextContent(/Radio Metadata: key=value/i)

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument()

    // Focus opens Recorder Profiles tooltip cleanly
    const profilesBtn = screen.getByRole('button', { name: 'Info: Recorder Profiles' })
    fireEvent.focus(profilesBtn)
    expect(screen.getByRole('tooltip')).toHaveTextContent(/evaluated top-to-bottom/i)
  })
})
