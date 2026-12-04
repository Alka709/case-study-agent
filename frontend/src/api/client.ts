/**
 * API client for the Jaarvis Case Study Agent backend.
 * All requests go to /api/v1 and are proxied to localhost:8000 in dev.
 */

const BASE_URL = '/api/v1'

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  })

  if (!response.ok) {
    let detail = `HTTP ${response.status}`
    try {
      const json = await response.json()
      detail = json.detail || detail
    } catch {
      // ignore parse error
    }
    throw new Error(detail)
  }

  if (response.status === 204) return undefined as unknown as T
  return response.json() as Promise<T>
}

// Sessions
export const api = {
  // Session management
  createSession: (title: string) =>
    request<{ session: import('../types').SessionSummary; greeting: string }>(
      'POST',
      '/sessions/',
      { title },
    ),

  listSessions: () =>
    request<{ sessions: import('../types').SessionSummary[] }>('GET', '/sessions/'),

  getSession: (id: string) =>
    request<import('../types').SessionDetail>('GET', `/sessions/${id}`),

  deleteSession: (id: string) =>
    request<{ deleted: boolean }>('DELETE', `/sessions/${id}`),

  updateTitle: (id: string, title: string) =>
    request<{ id: string; title: string }>('PATCH', `/sessions/${id}/title`, { title }),

  // Messages
  sendMessage: (sessionId: string, message: string) =>
    request<{
      reply: string
      workflow_state: string
      trigger_generation: boolean
      draft_updated: boolean
      checkpoint_updated?: boolean
    }>('POST', `/sessions/${sessionId}/messages/`, { message }),

  getMessages: (sessionId: string) =>
    request<{ messages: import('../types').Message[] }>('GET', `/sessions/${sessionId}/messages/`),

  // Checkpoint
  getCheckpoint: (sessionId: string) =>
    request<{
      checkpoint: import('../types').CheckpointData
      formatted: string
      workflow_state: string
      checkpoint_confirmed: boolean
    }>('GET', `/sessions/${sessionId}/checkpoint/`),

  // Custom Template
  uploadTemplate: async (sessionId: string, file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    const res = await fetch(`${BASE_URL}/sessions/${sessionId}/template/upload`, {
      method: 'POST',
      body: formData,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: res.statusText }))
      throw new Error(err.detail || 'Failed to upload template')
    }
    return res.json() as Promise<{ message: string; custom_template: string }>
  },

  setTemplate: (sessionId: string, template: string | null) =>
    request<{ message: string; custom_template: string | null }>('POST', `/sessions/${sessionId}/template`, { template }),

  clearTemplate: (sessionId: string) =>
    request<{ message: string; custom_template: null }>('DELETE', `/sessions/${sessionId}/template`),

  confirmCheckpoint: (sessionId: string) =>
    request<{ message: string; workflow_state: string }>('POST', `/sessions/${sessionId}/checkpoint/confirm`),

  correctCheckpoint: (sessionId: string, correction: string) =>
    request<{
      updated_fields: string[]
      checkpoint: import('../types').CheckpointData
      formatted: string
    }>('POST', `/sessions/${sessionId}/checkpoint/correct`, { correction }),

  // Generation
  generate: (sessionId: string, force = false) =>
    request<{ message: string; workflow_state: string; draft: import('../types').DraftData }>(
      'POST',
      `/sessions/${sessionId}/generate${force ? '?force=true' : ''}`,
    ),

  getDraft: (sessionId: string) =>
    request<{ draft: import('../types').DraftData; workflow_state: string }>('GET', `/sessions/${sessionId}/draft`),

  reviseDraft: (sessionId: string, instructions: string) =>
    request<{
      message: string
      draft: import('../types').DraftData
      workflow_state: string
      updated_fields?: string[]
      checkpoint_updated?: boolean
    }>(
      'POST',
      `/sessions/${sessionId}/draft/revise`,
      { instructions },
    ),

  updateDraft: (sessionId: string, content: string) =>
    request<{ draft: import('../types').DraftData }>('PATCH', `/sessions/${sessionId}/draft`, { content }),

  // SEO
  getSEOConfig: (sessionId: string) =>
    request<{ seo_config: Record<string, unknown>; generated_metadata: import('../types').SEOMetadata }>(
      'GET',
      `/sessions/${sessionId}/seo/`,
    ),

  updateSEOConfig: (sessionId: string, updates: Record<string, unknown>) =>
    request<{ seo_config: Record<string, unknown> }>('PATCH', `/sessions/${sessionId}/seo/`, updates),

  getKeywordSuggestions: (sessionId: string) =>
    request<{ suggestions: import('../types').KeywordSuggestions }>('GET', `/sessions/${sessionId}/seo/suggestions`),

  getSEOMetadata: (sessionId: string) =>
    request<{ metadata: import('../types').SEOMetadata }>('GET', `/sessions/${sessionId}/seo/metadata`),

  // Traditional On-Page SEO Scoring Engine
  assessTraditionalSEO: (
    sessionId: string,
    opts?: { text?: string; primary_keyword?: string; secondary_keywords?: string[] },
  ) =>
    request<{ message: string; assessment: import('../types').TraditionalSEOAssessment }>(
      'POST',
      `/sessions/${sessionId}/seo/traditional/assess`,
      opts ?? {},
    ),

  getTraditionalSEOAssessment: (sessionId: string) =>
    request<{
      assessment: import('../types').TraditionalSEOAssessment | null
      draft_history: Array<Record<string, unknown>>
    }>('GET', `/sessions/${sessionId}/seo/traditional/assessment`),

  reviseWithTraditionalSEO: (
    sessionId: string,
    payload: {
      selected_recommendations: string[]
      additional_instructions?: string
    },
  ) =>
    request<{
      message: string
      draft: import('../types').DraftData
      workflow_state: string
      draft_history_count: number
    }>('POST', `/sessions/${sessionId}/seo/traditional/revise`, payload),

  // Documents
  uploadDocument: async (sessionId: string, file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    const response = await fetch(`${BASE_URL}/sessions/${sessionId}/documents/`, {
      method: 'POST',
      body: formData,
    })
    if (!response.ok) {
      const json = await response.json().catch(() => ({}))
      throw new Error(json.detail || `HTTP ${response.status}`)
    }
    return response.json() as Promise<{ message: string; updated_fields: string[] }>
  },

  listDocuments: (sessionId: string) =>
    request<{ documents: Array<{ filename: string; type: string }> }>('GET', `/sessions/${sessionId}/documents/`),
}
