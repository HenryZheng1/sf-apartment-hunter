import type { AgentEvent, ChatResponse, DraftResponse, Filters, SessionState } from './types'

const BASE = (import.meta.env.VITE_API_URL as string | undefined) ?? 'http://localhost:8000'

async function request<T>(path: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch(BASE + path, body === undefined ? undefined : {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    })
  } catch {
    throw new Error("Can't reach the server. Is the backend running on " + BASE + '?')
  }
  if (!res.ok) {
    const detail = await res.json().catch(() => null)
    const msg = Array.isArray(detail?.detail) ? detail.detail.map((d: { msg: string }) => d.msg).join('; ') : detail?.detail
    throw new Error(msg || `Request failed (${res.status})`)
  }
  return res.json() as Promise<T>
}

export const api = {
  chat: (session_id: string, message: string) => request<ChatResponse>('/api/chat', { session_id, message }),
  search: (session_id: string, filters: Filters) => request<ChatResponse>('/api/search', { session_id, filters }),
  draft: (session_id: string, listing_id: string) => request<DraftResponse>('/api/draft', { session_id, listing_id }),
  session: (id: string) => request<SessionState>(`/api/session/${id}`),
  events: (id: string, after: number) => request<{ events: AgentEvent[] }>(`/api/session/${id}?events_only=true&events_after=${after}`),
  health: () => request<{ status: string; llm: string; travel_times: string; listings?: number }>('/api/health'),
}
