export type Mode = 'transit' | 'walk' | 'bike' | 'drive'
export type Level = 'low' | 'normal' | 'high'

export interface Commute { place: string; max_minutes: number; mode: Mode }

export interface Filters {
  min_price?: number | null
  max_price?: number | null
  beds?: number[] | null
  min_baths?: number | null
  neighborhoods?: string[] | null
  commute?: Commute | null
  soft?: string | null
  importance?: Record<string, Level>
}

export interface Listing {
  id: string
  source: string
  url?: string | null
  address: string
  unit?: string | null
  neighborhood?: string | null
  lat: number
  lon: number
  price: number
  beds: number
  baths?: number | null
  sqft?: number | null
  description: string
  photos: string[]
  contact_name?: string | null
  contact_phone?: string | null
  contact_email?: string | null
  scam_level: 'low' | 'medium' | 'high'
  scam_reasons: string[]
  injection_flag: boolean
  commute?: { minutes: number; estimate: boolean; place: string; mode: Mode } | null
  building?: { summary: string; evictions_10y: number; complaints_3y: number; crime_12m: number } | null
  deal?: { label: 'good' | 'fair' | 'high' | 'suspicious' | 'unknown'; summary: string; pct_vs_median?: number; median?: number; price_per_sqft?: number } | null
  score?: { total: number; components: Record<string, { score: number; weight: number }> } | null
}

export interface AgentEvent { id: number; ts: string; node: string; summary: string; status: 'ok' | 'warn' | 'error'; ms: number }

export interface ChatResponse {
  reply: string
  filters: Filters
  results: Listing[]
  flagged: Listing[]
  events: AgentEvent[]
  kind: 'answer' | 'clarify' | 'refusal' | 'error'
}

export interface ChatMessage { role: 'user' | 'assistant'; content: string; kind?: ChatResponse['kind'] }

export interface DraftResponse {
  refused: boolean
  reason?: string
  listing_id?: string
  draft?: { subject: string; body: string }
  to?: { name?: string | null; email?: string | null; phone?: string | null }
  events: AgentEvent[]
}

export interface SessionState {
  profile: Filters
  messages: { role: 'user' | 'assistant'; content: string }[]
  results: Listing[]
  flagged: Listing[]
  events: AgentEvent[]
}
