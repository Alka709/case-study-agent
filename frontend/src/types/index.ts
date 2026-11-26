// Core domain types for the Jaarvis Case Study Agent

export type WorkflowState =
  | 'interviewing'
  | 'checkpoint_ready'
  | 'awaiting_confirmation'
  | 'generating'
  | 'draft_ready'
  | 'revision'
  | 'finalised'

export interface SessionSummary {
  id: string
  title: string
  workflow_state: WorkflowState
  created_at: string | null
  updated_at: string | null
}

export interface Message {
  role: 'user' | 'assistant'
  content: string
  timestamp: string
}

export interface CheckpointData {
  verified: Record<string, { value: string; source: string }>
  unverified: Record<string, { value: string; source: string; note: string }>
  missing: Record<string, string>
  declined: Record<string, string>
  seo: {
    primary_keyword: string | null
    secondary_keywords: string[]
    source: string
  }
  permissions: {
    client_naming: string | boolean | null
    public_ready: boolean
  }
  clarifications_needed: string[]
  ready_to_generate: boolean
}

export interface SEOMetadata {
  title_tag: string
  meta_description: string
  url_slug: string
  primary_keyword: string
  h1: string
  internal_links: Array<{ anchor: string; path: string; url: string }>
  canonical_url: string
  schema_markup: Record<string, unknown>
  char_count: { title: number; meta: number }
  audit_notes?: string[]
}

export interface ImageBrief {
  type: 'hero_image' | 'architecture_diagram' | 'ui_showcase'
  title: string
  art_direction?: string
  description?: string
  alt_text: string
  placement: string
  note: string
  format?: string
}

export interface ValidationResult {
  valid: boolean
  warnings: string[]
  errors: string[]
  unconfirmed_claims: string[]
  seo_issues: string[]
}

export interface DraftData {
  content: string
  sections: Record<string, string>
  seo_metadata: SEOMetadata
  image_briefs: ImageBrief[]
  validation: ValidationResult
  word_count: number
  traditional_seo_assessment?: TraditionalSEOAssessment | null
  seo_assessment?: Record<string, unknown> | null
}

export interface SessionDetail {
  session: SessionSummary
  workflow_state: WorkflowState
  project_data: Record<string, string | null>
  conversation_history: Message[]
  checkpoint: CheckpointData | null
  checkpoint_confirmed: boolean
  draft: DraftData | null
  custom_template?: string | null
  traditional_seo_assessment?: TraditionalSEOAssessment | null
  seo_assessment?: Record<string, unknown> | null
  draft_history?: Array<{
    version: number
    timestamp: string
    action: string
    recommendations_addressed?: string[]
  }>
  seo_config: Record<string, unknown>
  uploaded_documents: Array<{ filename: string; type: string }>
  interview_progress: {
    topic_states: Record<string, string>
    last_topic: string | null
    previously_asked: string[]
    completed_dimensions: string[]
  }
}

// ── Traditional SEO Scoring Engine Types ──────────────────────────────────────

export interface TraditionalDimension {
  key: string
  name: string
  weight: number
  score: number
  percentage: number
  verdict: 'Good' | 'Needs Improvement' | 'Critical Issue'
  summary: string
  good_practices: string[]
  issues: string[]
  examples: string[]
  deductions: string[]
}

export interface TraditionalRecommendation {
  priority: 'high' | 'medium' | 'low'
  dimension: string
  recommendation: string
  fix?: string | null
  example?: string | null
}

export interface TraditionalSEOAssessment {
  overall_score: number
  grade: 'A' | 'B' | 'C' | 'D' | 'F'
  dimension_scores: Record<string, TraditionalDimension>
  good_practices: string[]
  issues_requiring_attention: string[]
  prioritised_recommendations: TraditionalRecommendation[]
  metadata: Record<string, unknown>
  assessed_at: string
  primary_keyword: string
  secondary_keywords: string[]
  word_count: number
  source: string
  disclaimer: string
}

export interface KeywordSuggestions {
  primary_keyword: string
  secondary_keywords: string[]
  lsi_keywords: string[]
  rationale: string
  source: string
  note: string
}
