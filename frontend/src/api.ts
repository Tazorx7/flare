export type Decision = 'verified' | 'rejected' | 'needs_information'
export type AssistMode = 'summary' | 'correlate' | 'question'

export interface VoiceStatus {
  enabled: boolean
  voice: string
  tts_model: string
  stt_model: string
}

export interface IncidentSummary {
  id: string
  reference: string
  category: string
  category_label: string
  description: string
  location_text: string
  status: string
  created_at: string | null
}

export interface TranscriptTurn {
  role: 'user' | 'assistant' | string
  text: string
  at?: string
  interrupted?: boolean
}

export interface RelatedIncident {
  id: string
  reference: string
  category_label: string
  description: string
  location_text: string
  status: string
  similarity: number
  relation_type: string
  reviewed: boolean
}

export interface ReviewAction {
  reviewer: string
  decision: string
  note: string | null
  created_at: string | null
}

export interface IncidentDetail extends IncidentSummary {
  observed_at: string | null
  impact_observed: string | null
  ongoing_status: string
  evidence_available: boolean | null
  follow_up_preference: boolean | null
  confidence: number | null
  missing_fields: string[]
  updated_at: string | null
  reviewed_by: string | null
  reviewed_at: string | null
  review_note: string | null
  transcript: TranscriptTurn[]
  review_actions: ReviewAction[]
}

const TOKEN_KEY = 'flare_review_token'
const EMAIL_KEY = 'flare_review_email'

export function storedToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY)
}

export function storedEmail(): string | null {
  return sessionStorage.getItem(EMAIL_KEY)
}

export function storeSession(token: string, email: string): void {
  sessionStorage.setItem(TOKEN_KEY, token)
  sessionStorage.setItem(EMAIL_KEY, email)
}

export function clearSession(): void {
  sessionStorage.removeItem(TOKEN_KEY)
  sessionStorage.removeItem(EMAIL_KEY)
}

export async function logout(): Promise<void> {
  const token = storedToken()
  clearSession()
  if (!token) return
  try {
    await fetch('/api/auth/logout', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
    })
  } catch {
    // best effort; local session is already cleared
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = storedToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(init.headers as Record<string, string> | undefined),
  }
  if (token) headers.Authorization = `Bearer ${token}`
  const response = await fetch(path, { ...init, headers })
  if (response.status === 401) {
    clearSession()
    if (path !== '/api/auth/login') {
      throw new Error('Session expired. Please sign in again.')
    }
  }
  if (!response.ok) {
    let message = `Request failed (${response.status})`
    try {
      const body = await response.json()
      if (typeof body.detail === 'string') message = body.detail
    } catch {
      // ignore non-JSON error bodies
    }
    throw new Error(message)
  }
  return (await response.json()) as T
}

export async function login(email: string, password: string): Promise<void> {
  const result = await request<{ token: string; email: string }>('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  })
  storeSession(result.token, result.email)
}

export async function listIncidents(status: string): Promise<IncidentSummary[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : ''
  const result = await request<{ incidents: IncidentSummary[] }>(`/api/incidents${query}`)
  return result.incidents
}

export async function getIncident(id: string): Promise<IncidentDetail> {
  return request<IncidentDetail>(`/api/incidents/${id}`)
}

export async function getRelated(id: string): Promise<RelatedIncident[]> {
  const result = await request<{ related: RelatedIncident[] }>(`/api/incidents/${id}/related`)
  return result.related
}

export async function submitReview(
  id: string,
  decision: Decision,
  note: string,
): Promise<IncidentDetail> {
  return request<IncidentDetail>(`/api/incidents/${id}/review`, {
    method: 'PATCH',
    body: JSON.stringify({ decision, note: note.trim() ? note.trim() : null }),
  })
}

export async function getVoiceStatus(): Promise<VoiceStatus> {
  return request<VoiceStatus>('/api/voice/status')
}

export async function getScribeToken(): Promise<string> {
  const result = await request<{ token: string }>('/api/voice/scribe-token', { method: 'POST' })
  return result.token
}

export async function askAssist(
  id: string,
  mode: AssistMode,
  question?: string,
): Promise<string> {
  const result = await request<{ mode: AssistMode; answer: string }>(`/api/incidents/${id}/assist`, {
    method: 'POST',
    body: JSON.stringify({ mode, question }),
  })
  return result.answer
}

export async function speakText(text: string): Promise<Blob> {
  const token = storedToken()
  const response = await fetch('/api/voice/speak', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ text }),
  })
  if (!response.ok) {
    let message = `Request failed (${response.status})`
    try {
      const body = await response.json()
      if (typeof body.detail === 'string') message = body.detail
    } catch {
      // ignore non-JSON error bodies
    }
    throw new Error(message)
  }
  return response.blob()
}
