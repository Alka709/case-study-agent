import { useEffect, useRef, useState, useCallback } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Components } from 'react-markdown'

const markdownComponents: Components = {
  a: ({ node: _node, href, children, ...props }) => {
    const isExternal = href?.startsWith('http://') || href?.startsWith('https://') || href?.startsWith('//')
    return (
      <a
        href={href}
        {...props}
        {...(isExternal ? { target: '_blank', rel: 'noopener noreferrer' } : {})}
      >
        {children}
      </a>
    )
  },
}
import { api } from '../api/client'
import type { SessionDetail, Message, DraftData, CheckpointData, TraditionalSEOAssessment } from '../types'
import TraditionalSeoPanel from '../components/TraditionalSeoPanel'

type Panel = 'chat' | 'checkpoint' | 'draft' | 'seo' | 'traditional_seo'

export default function SessionChat() {
  const { sessionId } = useParams<{ sessionId: string }>()
  const navigate = useNavigate()

  const [session, setSession] = useState<SessionDetail | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [activePanel, setActivePanel] = useState<Panel>('chat')
  const [draft, setDraft] = useState<DraftData | null>(null)
  const [checkpoint, setCheckpoint] = useState<CheckpointData | null>(null)
  const [checkpointFormatted, setCheckpointFormatted] = useState<string>('')
  const [uploadingFile, setUploadingFile] = useState(false)
  const [revisionText, setRevisionText] = useState('')
  const [revising, setRevising] = useState(false)
  const [seoData, setSeoData] = useState<import('../types').SEOMetadata | null>(null)
  const [traditionalSeoAssessment, setTraditionalSeoAssessment] = useState<TraditionalSEOAssessment | null>(null)
  const [pollingGeneration, setPollingGeneration] = useState(false)

  const messagesEndRef = useRef<HTMLDivElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const pollingRef = useRef<number | null>(null)

  // Load session on mount
  const loadSession = useCallback(async () => {
    if (!sessionId) return
    try {
      const data = await api.getSession(sessionId)
      setSession(data)
      setMessages(data.conversation_history)
      if (data.draft) setDraft(data.draft)
      if (data.traditional_seo_assessment) {
        setTraditionalSeoAssessment(data.traditional_seo_assessment)
      }
      if (data.checkpoint) {
        setCheckpoint(data.checkpoint)
      }
      // If in generating state, start polling
      if (data.workflow_state === 'generating') {
        startPolling()
      }
    } catch (err: unknown) {
      setError((err as Error).message)
    }
  }, [sessionId])

  useEffect(() => {
    loadSession()
    return () => stopPolling()
  }, [loadSession])

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  // Poll for draft when generating
  const startPolling = () => {
    if (pollingRef.current) return
    setPollingGeneration(true)
    pollingRef.current = window.setInterval(async () => {
      if (!sessionId) return
      try {
        const data = await api.getSession(sessionId)
        setSession(data)
        setMessages(data.conversation_history)
        if (data.workflow_state === 'draft_ready' && data.draft) {
          setDraft(data.draft)
          stopPolling()
          setActivePanel('draft')
        } else if (data.workflow_state !== 'generating') {
          stopPolling()
        }
      } catch {
        stopPolling()
      }
    }, 3000)
  }

  const stopPolling = () => {
    setPollingGeneration(false)
    if (pollingRef.current) {
      clearInterval(pollingRef.current)
      pollingRef.current = null
    }
  }

  const handleSend = async () => {
    if (!input.trim() || sending || !sessionId) return
    const msg = input.trim()
    setInput('')
    setSending(true)
    setError(null)

    // Optimistic UI: add user message immediately
    const userMsg: Message = { role: 'user', content: msg, timestamp: new Date().toISOString() }
    setMessages((prev) => [...prev, userMsg])

    try {
      const result = await api.sendMessage(sessionId, msg)
      const assistantMsg: Message = {
        role: 'assistant',
        content: result.reply,
        timestamp: new Date().toISOString(),
      }
      setMessages((prev) => [...prev, assistantMsg])

      // Update session state
      setSession((prev) => prev ? { ...prev, workflow_state: result.workflow_state as SessionDetail['workflow_state'] } : prev)

      if (result.trigger_generation) {
        startPolling()
      }

      if (result.draft_updated) {
        const draftData = await api.getDraft(sessionId)
        setDraft(draftData.draft)
      }

      // Reload checkpoint if we're in checkpoint state
      if (['checkpoint_ready', 'awaiting_confirmation'].includes(result.workflow_state)) {
        try {
          const cp = await api.getCheckpoint(sessionId)
          setCheckpoint(cp.checkpoint)
          setCheckpointFormatted(cp.formatted)
        } catch {
          // Checkpoint not ready yet
        }
      }
    } catch (err: unknown) {
      setError((err as Error).message)
      // Remove the optimistic user message on failure
      setMessages((prev) => prev.filter((m) => m !== userMsg))
    } finally {
      setSending(false)
    }
  }

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file || !sessionId) return
    setUploadingFile(true)
    setError(null)
    try {
      const result = await api.uploadDocument(sessionId, file)
      const notice: Message = {
        role: 'assistant',
        content: `Document uploaded: ${result.message}`,
        timestamp: new Date().toISOString(),
      }
      setMessages((prev) => [...prev, notice])
    } catch (err: unknown) {
      setError((err as Error).message)
    } finally {
      setUploadingFile(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const handleConfirmCheckpoint = async () => {
    if (!sessionId) return
    try {
      await api.confirmCheckpoint(sessionId)
      setSession((prev) => prev ? { ...prev, workflow_state: 'generating' } : prev)
      startPolling()
      const notice: Message = {
        role: 'assistant',
        content: 'Checkpoint confirmed. Generating your case study — this may take a moment.',
        timestamp: new Date().toISOString(),
      }
      setMessages((prev) => [...prev, notice])
      setActivePanel('chat')
    } catch (err: unknown) {
      setError((err as Error).message)
    }
  }

  const handleLoadCheckpoint = async () => {
    if (!sessionId) return
    try {
      const cp = await api.getCheckpoint(sessionId)
      setCheckpoint(cp.checkpoint)
      setCheckpointFormatted(cp.formatted)
      setActivePanel('checkpoint')
    } catch (err: unknown) {
      setError((err as Error).message)
    }
  }

  const handleLoadSEO = async () => {
    if (!sessionId) return
    try {
      const data = await api.getSEOMetadata(sessionId)
      setSeoData(data.metadata)
      setActivePanel('seo')
    } catch (err: unknown) {
      setError((err as Error).message)
    }
  }

  const handleRevise = async () => {
    if (!revisionText.trim() || !sessionId) return
    setRevising(true)
    setError(null)
    try {
      const result = await api.reviseDraft(sessionId, revisionText.trim())
      setDraft(result.draft)
      setRevisionText('')
    } catch (err: unknown) {
      setError((err as Error).message)
    } finally {
      setRevising(false)
    }
  }

  const workflowState = session?.workflow_state ?? 'interviewing'
  const isGenerating = workflowState === 'generating' || pollingGeneration
  const canShowCheckpoint = ['checkpoint_ready', 'awaiting_confirmation', 'generating', 'draft_ready', 'revision', 'finalised'].includes(workflowState)
  const canShowDraft = !!draft && ['draft_ready', 'revision', 'finalised'].includes(workflowState)

  if (!session && !error) {
    return <div style={styles.loadingPage} aria-live="polite">Loading session…</div>
  }

  return (
    <div style={styles.page}>
      {/* Top bar */}
      <header style={styles.header}>
        <div style={styles.headerLeft}>
          <button style={styles.backBtn} onClick={() => navigate('/')} aria-label="Back to sessions">
            ← Back
          </button>
          <div>
            <div style={styles.brandSmall}>Jaarvis Technologies</div>
            <div style={styles.sessionTitle}>{session?.session.title ?? 'Loading…'}</div>
          </div>
        </div>
        <div style={styles.headerRight}>
          <WorkflowBadge state={workflowState} generating={isGenerating} />
        </div>
      </header>

      {/* Main layout */}
      <div style={styles.layout}>
        {/* Left sidebar */}
        <nav style={styles.sidebar} aria-label="Sections">
          <SidebarBtn active={activePanel === 'chat'} onClick={() => setActivePanel('chat')} label="Chat" icon="💬" />
          {canShowCheckpoint && (
            <SidebarBtn active={activePanel === 'checkpoint'} onClick={handleLoadCheckpoint} label="Checkpoint" icon="✅" />
          )}
          {canShowDraft && (
            <SidebarBtn active={activePanel === 'draft'} onClick={() => setActivePanel('draft')} label="Draft" icon="📄" />
          )}
          {canShowDraft && (
            <SidebarBtn active={activePanel === 'traditional_seo'} onClick={() => setActivePanel('traditional_seo')} label="SEO Score" icon="🎯" />
          )}
          <SidebarBtn active={activePanel === 'seo'} onClick={handleLoadSEO} label="SEO" icon="🔍" />
        </nav>

        {/* Main panel */}
        <main style={styles.main}>
          {error && (
            <div role="alert" style={styles.error} aria-live="assertive">
              {error}
              <button style={styles.dismissBtn} onClick={() => setError(null)} aria-label="Dismiss error">×</button>
            </div>
          )}

          {/* Chat panel */}
          {activePanel === 'chat' && (
            <ChatPanel
              messages={messages}
              input={input}
              sending={sending}
              isGenerating={isGenerating}
              workflowState={workflowState}
              onInputChange={setInput}
              onSend={handleSend}
              onFileUpload={handleFileUpload}
              onViewCheckpoint={handleLoadCheckpoint}
              fileInputRef={fileInputRef}
              uploadingFile={uploadingFile}
              messagesEndRef={messagesEndRef}
              canShowCheckpoint={canShowCheckpoint}
            />
          )}

          {/* Checkpoint panel */}
          {activePanel === 'checkpoint' && checkpoint && (
            <CheckpointPanel
              checkpoint={checkpoint}
              formatted={checkpointFormatted}
              workflowState={workflowState}
              onConfirm={handleConfirmCheckpoint}
              sessionId={sessionId!}
              onCorrect={(correction) => {
                // Send correction as a chat message
                setInput(correction)
                setActivePanel('chat')
              }}
            />
          )}

          {/* Draft panel */}
          {activePanel === 'draft' && draft && (
            <DraftPanel
              draft={draft}
              revisionText={revisionText}
              revising={revising}
              workflowState={workflowState}
              onRevisionChange={setRevisionText}
              onRevise={handleRevise}
              sessionId={sessionId!}
            />
          )}

          {/* SEO panel */}
          {activePanel === 'seo' && (
            <SEOPanel
              metadata={seoData}
              sessionId={sessionId!}
              onUpdate={setSeoData}
            />
          )}

          {/* Traditional SEO Assessment panel */}
          {activePanel === 'traditional_seo' && (
            <TraditionalSeoPanel
              sessionId={sessionId!}
              hasDraft={!!draft}
              initialAssessment={traditionalSeoAssessment}
              onDraftRevised={(revisedDraft) => {
                setDraft(revisedDraft)
                setTraditionalSeoAssessment(null)
              }}
            />
          )}
        </main>
      </div>
    </div>
  )
}

// ----- Sub-components -----

function WorkflowBadge({ state, generating }: { state: string; generating: boolean }) {
  const labels: Record<string, string> = {
    interviewing: 'Interviewing',
    checkpoint_ready: 'Ready for Review',
    awaiting_confirmation: 'Awaiting Confirmation',
    generating: 'Generating…',
    draft_ready: 'Draft Ready',
    revision: 'Revision',
    finalised: 'Finalised',
  }
  const colours: Record<string, string> = {
    interviewing: '#0062cc',
    checkpoint_ready: '#6610f2',
    awaiting_confirmation: '#fd7e14',
    generating: '#20c997',
    draft_ready: '#198754',
    revision: '#dc3545',
    finalised: '#1a2744',
  }
  return (
    <span style={{ ...styles.badge, background: colours[state] ?? '#6c757d' }}>
      {generating ? '⏳ ' : ''}{labels[state] ?? state}
    </span>
  )
}

function SidebarBtn({ active, onClick, label, icon }: { active: boolean; onClick: () => void; label: string; icon: string }) {
  return (
    <button
      style={{ ...styles.sidebarBtn, ...(active ? styles.sidebarBtnActive : {}) }}
      onClick={onClick}
      aria-current={active ? 'page' : undefined}
      aria-label={label}
    >
      <span style={{ fontSize: '1rem' }}>{icon}</span>
      <span style={{ fontSize: '0.75rem' }}>{label}</span>
    </button>
  )
}

function ChatPanel({
  messages, input, sending, isGenerating, workflowState,
  onInputChange, onSend, onFileUpload, onViewCheckpoint,
  fileInputRef, uploadingFile, messagesEndRef, canShowCheckpoint,
}: {
  messages: Message[]
  input: string
  sending: boolean
  isGenerating: boolean
  workflowState: string
  onInputChange: (v: string) => void
  onSend: () => void
  onFileUpload: (e: React.ChangeEvent<HTMLInputElement>) => void
  onViewCheckpoint: () => void
  fileInputRef: React.RefObject<HTMLInputElement>
  uploadingFile: boolean
  messagesEndRef: React.RefObject<HTMLDivElement>
  canShowCheckpoint: boolean
}) {
  return (
    <div style={styles.chatContainer}>
      {/* Progress bar */}
      <InterviewProgress workflowState={workflowState} />

      {/* Messages */}
      <div style={styles.messages} role="log" aria-label="Conversation" aria-live="polite">
        {messages.length === 0 && (
          <div style={styles.emptyChat}>Starting your interview…</div>
        )}
        {messages.map((msg, i) => (
          <ChatMessage key={i} message={msg} />
        ))}
        {(sending || isGenerating) && (
          <div style={styles.typing} aria-label="Assistant is typing">
            <span style={styles.dot} />
            <span style={styles.dot} />
            <span style={styles.dot} />
          </div>
        )}
        <div ref={messagesEndRef} />
      </div>

      {/* Checkpoint CTA */}
      {canShowCheckpoint && workflowState === 'awaiting_confirmation' && (
        <div style={styles.checkpointCta}>
          <span>Your evidence checkpoint is ready.</span>
          <button style={styles.ctaBtn} onClick={onViewCheckpoint}>Review Checkpoint →</button>
        </div>
      )}

      {/* Input area */}
      <div style={styles.inputArea}>
        <label htmlFor="file-upload" style={styles.fileBtn} title="Upload document">
          {uploadingFile ? '⏳' : '📎'}
          <input
            id="file-upload"
            ref={fileInputRef}
            type="file"
            accept=".pdf,.docx,.doc,.txt,.md,.csv"
            onChange={onFileUpload}
            style={{ display: 'none' }}
            aria-label="Upload document"
          />
        </label>
        <textarea
          value={input}
          onChange={(e) => onInputChange(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              onSend()
            }
          }}
          placeholder={isGenerating ? 'Generating case study…' : 'Type your response…'}
          disabled={sending || isGenerating}
          rows={2}
          style={styles.textarea}
          aria-label="Message input"
        />
        <button
          onClick={onSend}
          disabled={sending || isGenerating || !input.trim()}
          style={styles.sendBtn}
          aria-label="Send message"
        >
          Send
        </button>
      </div>
    </div>
  )
}

function ChatMessage({ message }: { message: Message }) {
  const isUser = message.role === 'user'
  return (
    <div style={{ ...styles.messageRow, justifyContent: isUser ? 'flex-end' : 'flex-start' }}>
      <div style={{ ...styles.bubble, ...(isUser ? styles.userBubble : styles.assistantBubble) }}>
        {isUser ? (
          <p style={{ margin: 0 }}>{message.content}</p>
        ) : (
          <div className="markdown-content">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{message.content}</ReactMarkdown>
          </div>
        )}
      </div>
    </div>
  )
}

function InterviewProgress({ workflowState }: { workflowState: string }) {
  const steps = ['interviewing', 'awaiting_confirmation', 'draft_ready', 'finalised']
  const stepLabels = ['Interview', 'Review', 'Draft', 'Final']
  const currentIdx = steps.indexOf(workflowState)
  const normalised = Math.max(0, currentIdx)

  return (
    <div style={styles.progressBar} role="progressbar" aria-label="Case study progress" aria-valuenow={normalised} aria-valuemax={steps.length - 1}>
      {steps.map((step, i) => (
        <div key={step} style={styles.progressStep}>
          <div style={{
            ...styles.progressDot,
            background: i <= normalised ? 'var(--color-accent)' : 'var(--color-border)',
          }} />
          <span style={{ fontSize: '0.65rem', color: i <= normalised ? 'var(--color-accent)' : 'var(--color-text-muted)' }}>
            {stepLabels[i]}
          </span>
        </div>
      ))}
    </div>
  )
}

function CheckpointPanel({
  checkpoint, formatted, workflowState, onConfirm, onCorrect,
}: {
  checkpoint: CheckpointData
  formatted: string
  workflowState: string
  onConfirm: () => void
  sessionId: string
  onCorrect: (correction: string) => void
}) {
  const [correctionText, setCorrectionText] = useState('')
  const canConfirm = checkpoint.ready_to_generate && workflowState === 'awaiting_confirmation'

  return (
    <div style={styles.panelContainer}>
      <h2 style={styles.panelTitle}>Evidence Checkpoint</h2>
      <p style={styles.panelSubtitle}>
        Review the information collected. Confirm it is correct or tell me what needs updating.
      </p>

      <div style={styles.checkpointContent} className="markdown-content">
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{formatted}</ReactMarkdown>
      </div>

      <div style={styles.checkpointActions}>
        {canConfirm && (
          <button style={styles.primaryBtn} onClick={onConfirm} aria-label="Confirm checkpoint and generate case study">
            ✓ Confirm and Generate Case Study
          </button>
        )}
        <div style={styles.correctionRow}>
          <textarea
            value={correctionText}
            onChange={(e) => setCorrectionText(e.target.value)}
            placeholder="Describe what needs correcting (e.g. 'The client name should be Bapcor')"
            rows={2}
            style={{ ...styles.textarea, flex: 1 }}
            aria-label="Correction text"
          />
          <button
            style={styles.secondaryBtn}
            onClick={() => { onCorrect(correctionText); setCorrectionText('') }}
            disabled={!correctionText.trim()}
            aria-label="Send correction"
          >
            Send Correction
          </button>
        </div>
      </div>
    </div>
  )
}

function DraftPanel({
  draft, revisionText, revising, workflowState, onRevisionChange, onRevise,
}: {
  draft: DraftData
  revisionText: string
  revising: boolean
  workflowState: string
  onRevisionChange: (v: string) => void
  onRevise: () => void
  sessionId: string
}) {
  const [showValidation, setShowValidation] = useState(false)
  const warnings = draft.validation?.warnings ?? []
  const errors = draft.validation?.errors ?? []
  const unconfirmed = draft.validation?.unconfirmed_claims ?? []

  return (
    <div style={styles.panelContainer}>
      <div style={styles.draftHeader}>
        <div>
          <h2 style={styles.panelTitle}>Case Study Draft</h2>
          <span style={styles.wordCount}>{draft.word_count} words</span>
        </div>
        <div style={styles.draftActions}>
          <button
            style={styles.secondaryBtn}
            onClick={() => setShowValidation(!showValidation)}
            aria-expanded={showValidation}
          >
            {errors.length + warnings.length > 0 ? `⚠ ${errors.length + warnings.length} issues` : '✓ No issues'}
          </button>
        </div>
      </div>

      {showValidation && (errors.length > 0 || warnings.length > 0 || unconfirmed.length > 0) && (
        <div style={styles.validationPanel} role="region" aria-label="Validation issues">
          {errors.map((e, i) => (
            <div key={i} style={{ color: 'var(--color-danger)', fontSize: '0.825rem', marginBottom: 4 }}>❌ {e}</div>
          ))}
          {warnings.map((w, i) => (
            <div key={i} style={{ color: '#856404', fontSize: '0.825rem', marginBottom: 4 }}>⚠ {w}</div>
          ))}
          {unconfirmed.map((c, i) => (
            <div key={i} style={{ color: 'var(--color-info)', fontSize: '0.825rem', marginBottom: 4 }}>ℹ {c}</div>
          ))}
        </div>
      )}

      <div style={styles.draftContent} className="markdown-content">
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{draft.content}</ReactMarkdown>
      </div>

      {/* SEO metadata */}
      {draft.seo_metadata && (
        <div style={styles.seoSummary}>
          <div style={styles.seoLabel}>SEO Metadata</div>
          <div style={styles.seoRow}><strong>Title:</strong> {draft.seo_metadata.title_tag} <MetaLen len={draft.seo_metadata.char_count.title} min={50} max={65} /></div>
          <div style={styles.seoRow}><strong>Meta:</strong> {draft.seo_metadata.meta_description} <MetaLen len={draft.seo_metadata.char_count.meta} min={130} max={155} /></div>
          <div style={styles.seoRow}><strong>Slug:</strong> <code>{draft.seo_metadata.url_slug}</code></div>
        </div>
      )}

      {/* Image briefs */}
      {draft.image_briefs?.length > 0 && (
        <details style={styles.imageBriefs}>
          <summary style={{ cursor: 'pointer', fontWeight: 600, fontSize: '0.875rem', marginBottom: '0.5rem' }}>
            Image & Diagram Briefs ({draft.image_briefs.length})
          </summary>
          {draft.image_briefs.map((brief, i) => (
            <div key={i} style={styles.briefCard}>
              <strong>{brief.title}</strong>
              <div style={{ fontSize: '0.8rem', color: 'var(--color-text-muted)', marginTop: 4 }}>
                {brief.art_direction || brief.description}
              </div>
              <div style={{ fontSize: '0.775rem', marginTop: 4 }}>Alt text: <em>{brief.alt_text}</em></div>
              <div style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)' }}>{brief.note}</div>
            </div>
          ))}
        </details>
      )}

      {/* Revision input */}
      {workflowState !== 'finalised' && (
        <div style={styles.revisionArea}>
          <label style={styles.revisionLabel} htmlFor="revision-input">Request revisions</label>
          <div style={styles.revisionRow}>
            <textarea
              id="revision-input"
              value={revisionText}
              onChange={(e) => onRevisionChange(e.target.value)}
              placeholder="Describe what you'd like changed (e.g. 'Make the challenge section more specific')"
              rows={2}
              style={{ ...styles.textarea, flex: 1 }}
              disabled={revising}
              aria-label="Revision instructions"
            />
            <button
              style={styles.primaryBtn}
              onClick={onRevise}
              disabled={revising || !revisionText.trim()}
              aria-label="Submit revision request"
            >
              {revising ? 'Revising…' : 'Revise Draft'}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

function MetaLen({ len, min, max }: { len: number; min: number; max: number }) {
  const ok = len >= min && len <= max
  return (
    <span style={{ fontSize: '0.7rem', marginLeft: '0.4rem', color: ok ? 'var(--color-success)' : 'var(--color-danger)' }}>
      ({len} chars)
    </span>
  )
}

function SEOPanel({
  metadata, sessionId, onUpdate,
}: {
  metadata: import('../types').SEOMetadata | null
  sessionId: string
  onUpdate: (m: import('../types').SEOMetadata) => void
}) {
  const [primaryKw, setPrimaryKw] = useState(metadata?.primary_keyword ?? '')
  const [saving, setSaving] = useState(false)
  const [suggestions, setSuggestions] = useState<import('../types').KeywordSuggestions | null>(null)
  const [loadingSuggestions, setLoadingSuggestions] = useState(false)

  const handleSave = async () => {
    setSaving(true)
    try {
      await api.updateSEOConfig(sessionId, { primary_keyword: primaryKw })
      const updated = await api.getSEOMetadata(sessionId)
      onUpdate(updated.metadata)
    } finally {
      setSaving(false)
    }
  }

  const handleSuggest = async () => {
    setLoadingSuggestions(true)
    try {
      const data = await api.getKeywordSuggestions(sessionId)
      setSuggestions(data.suggestions)
    } finally {
      setLoadingSuggestions(false)
    }
  }

  return (
    <div style={styles.panelContainer}>
      <h2 style={styles.panelTitle}>SEO Configuration</h2>

      <div style={styles.seoForm}>
        <label htmlFor="primary-kw" style={styles.fieldLabel}>Primary keyword</label>
        <div style={{ display: 'flex', gap: '0.5rem' }}>
          <input
            id="primary-kw"
            value={primaryKw}
            onChange={(e) => setPrimaryKw(e.target.value)}
            placeholder="e.g. custom software development melbourne"
            style={{ flex: 1 }}
          />
          <button style={styles.primaryBtn} onClick={handleSave} disabled={saving} aria-label="Save SEO keyword">
            {saving ? 'Saving…' : 'Save'}
          </button>
        </div>

        <button
          style={{ ...styles.secondaryBtn, marginTop: '0.5rem' }}
          onClick={handleSuggest}
          disabled={loadingSuggestions}
          aria-label="Get keyword suggestions"
        >
          {loadingSuggestions ? 'Fetching suggestions…' : '✨ Suggest keywords'}
        </button>

        {suggestions && (
          <div style={styles.suggestionsBox}>
            <div style={{ fontWeight: 600, marginBottom: '0.5rem', fontSize: '0.875rem' }}>Keyword suggestions</div>
            <div><strong>Primary:</strong> <button style={styles.kwPill} onClick={() => setPrimaryKw(suggestions.primary_keyword)}>{suggestions.primary_keyword}</button></div>
            <div style={{ marginTop: '0.4rem' }}><strong>Secondary:</strong> {suggestions.secondary_keywords.map((kw) => (
              <span key={kw} style={styles.kwTag}>{kw}</span>
            ))}</div>
            <div style={{ marginTop: '0.4rem', fontSize: '0.775rem', color: 'var(--color-text-muted)' }}>{suggestions.note}</div>
          </div>
        )}
      </div>

      {metadata && (
        <div style={styles.metadataPreview}>
          <div style={styles.seoLabel}>Generated Metadata Preview</div>
          <table style={{ width: '100%', fontSize: '0.825rem', borderCollapse: 'collapse' }}>
            <tbody>
              {[
                ['Title tag', `${metadata.title_tag} (${metadata.char_count.title} chars)`],
                ['Meta description', `${metadata.meta_description} (${metadata.char_count.meta} chars)`],
                ['URL slug', metadata.url_slug],
                ['H1', metadata.h1],
                ['Canonical', metadata.canonical_url],
              ].map(([label, value]) => (
                <tr key={label}>
                  <td style={{ padding: '0.3rem 0.5rem', fontWeight: 600, whiteSpace: 'nowrap', color: 'var(--color-text-muted)', width: 140 }}>{label}</td>
                  <td style={{ padding: '0.3rem 0.5rem', wordBreak: 'break-word' }}>{value}</td>
                </tr>
              ))}
            </tbody>
          </table>

          {metadata.internal_links?.length > 0 && (
            <div style={{ marginTop: '0.75rem' }}>
              <div style={{ fontWeight: 600, fontSize: '0.825rem', marginBottom: '0.4rem' }}>Suggested internal links</div>
              {metadata.internal_links.map((link, i) => (
                <div key={i} style={{ fontSize: '0.8rem', marginBottom: '0.25rem' }}>
                  <strong>{link.anchor}</strong> → <code>{link.path}</code>
                </div>
              ))}
            </div>
          )}

          {metadata.audit_notes && metadata.audit_notes.length > 0 && (
            <div style={{ marginTop: '0.75rem' }}>
              <div style={{ fontWeight: 600, fontSize: '0.825rem', marginBottom: '0.4rem', color: 'var(--color-warning)' }}>⚠ Audit recommendations</div>
              {metadata.audit_notes.map((note, i) => (
                <div key={i} style={{ fontSize: '0.8rem', color: '#856404' }}>{note}</div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ---- Styles ----

const styles: Record<string, React.CSSProperties> = {
  page: { height: '100vh', display: 'flex', flexDirection: 'column', overflow: 'hidden' },
  loadingPage: { display: 'flex', alignItems: 'center', justifyContent: 'center', height: '100vh', color: 'var(--color-text-muted)' },
  header: {
    background: 'var(--color-brand)',
    color: '#fff',
    padding: '0.75rem 1.25rem',
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center',
    flexShrink: 0,
  },
  headerLeft: { display: 'flex', alignItems: 'center', gap: '1rem' },
  headerRight: { display: 'flex', alignItems: 'center', gap: '0.75rem' },
  backBtn: { background: 'rgba(255,255,255,0.15)', color: '#fff', padding: '0.4rem 0.75rem', borderRadius: 'var(--radius)', fontSize: '0.8rem' },
  brandSmall: { fontSize: '0.65rem', textTransform: 'uppercase', letterSpacing: '0.08em', opacity: 0.65 },
  sessionTitle: { fontSize: '0.95rem', fontWeight: 600 },
  badge: { fontSize: '0.7rem', fontWeight: 700, color: '#fff', padding: '0.25em 0.75em', borderRadius: 20 },
  layout: { flex: 1, display: 'flex', overflow: 'hidden' },
  sidebar: {
    width: 68,
    background: 'var(--color-brand)',
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    padding: '0.5rem 0',
    gap: '0.25rem',
    flexShrink: 0,
  },
  sidebarBtn: {
    display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '0.2rem',
    color: 'rgba(255,255,255,0.65)', background: 'transparent',
    padding: '0.5rem 0.3rem', borderRadius: 6, width: 56, border: 'none',
  },
  sidebarBtnActive: { background: 'rgba(255,255,255,0.15)', color: '#fff' },
  main: { flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden', background: 'var(--color-bg)' },
  error: {
    background: '#fff3cd', border: '1px solid #ffc107', borderRadius: 'var(--radius)',
    padding: '0.6rem 1rem', margin: '0.75rem', fontSize: '0.825rem', color: '#856404',
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
  },
  dismissBtn: { background: 'transparent', color: '#856404', fontSize: '1.1rem', padding: '0 0.25rem', border: 'none' },

  // Chat
  chatContainer: { flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden' },
  progressBar: { display: 'flex', gap: '0', padding: '0.5rem 1rem', borderBottom: '1px solid var(--color-border)', background: 'var(--color-surface)', justifyContent: 'space-around' },
  progressStep: { display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '0.2rem' },
  progressDot: { width: 10, height: 10, borderRadius: '50%', transition: 'background 0.3s' },
  messages: { flex: 1, overflowY: 'auto', padding: '1rem', display: 'flex', flexDirection: 'column', gap: '0.75rem' },
  emptyChat: { color: 'var(--color-text-muted)', textAlign: 'center', margin: '2rem auto', fontSize: '0.875rem' },
  messageRow: { display: 'flex' },
  bubble: { maxWidth: '80%', padding: '0.6rem 0.9rem', borderRadius: 12, fontSize: '0.875rem', lineHeight: 1.5 },
  userBubble: { background: 'var(--color-accent)', color: '#fff', borderBottomRightRadius: 4 },
  assistantBubble: { background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderBottomLeftRadius: 4 },
  typing: { display: 'flex', gap: '0.3rem', padding: '0.5rem', alignItems: 'center' },
  dot: {
    width: 7, height: 7, borderRadius: '50%', background: 'var(--color-text-muted)',
    animation: 'pulse 1.4s ease-in-out infinite',
  },
  checkpointCta: {
    background: '#e7f3ff', border: '1px solid #b6d4fe', borderRadius: 'var(--radius)',
    padding: '0.6rem 1rem', margin: '0 1rem 0.5rem', display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    fontSize: '0.825rem', color: '#084298',
  },
  ctaBtn: { background: 'var(--color-accent)', color: '#fff', padding: '0.3rem 0.75rem', borderRadius: 'var(--radius)', fontSize: '0.8rem', border: 'none' },
  inputArea: {
    display: 'flex', gap: '0.5rem', padding: '0.75rem 1rem',
    borderTop: '1px solid var(--color-border)', background: 'var(--color-surface)',
    alignItems: 'flex-end',
  },
  fileBtn: { fontSize: '1.3rem', cursor: 'pointer', padding: '0.3rem', lineHeight: 1 },
  textarea: { flex: 1, resize: 'none', fontSize: '0.875rem', padding: '0.5rem 0.75rem', border: '1px solid var(--color-border)', borderRadius: 'var(--radius)', fontFamily: 'inherit' },
  sendBtn: { background: 'var(--color-accent)', color: '#fff', padding: '0.5rem 1rem', borderRadius: 'var(--radius)', alignSelf: 'flex-end', flexShrink: 0, border: 'none' },

  // Panel common
  panelContainer: { flex: 1, overflowY: 'auto', padding: '1.25rem' },
  panelTitle: { fontSize: '1.1rem', fontWeight: 700, color: 'var(--color-brand)', marginBottom: '0.25rem' },
  panelSubtitle: { fontSize: '0.85rem', color: 'var(--color-text-muted)', marginBottom: '1rem' },
  primaryBtn: { background: 'var(--color-accent)', color: '#fff', padding: '0.5rem 1.25rem', borderRadius: 'var(--radius)', border: 'none', flexShrink: 0 },
  secondaryBtn: { background: '#f1f3f5', color: 'var(--color-text)', padding: '0.5rem 1rem', borderRadius: 'var(--radius)', border: '1px solid var(--color-border)', flexShrink: 0 },

  // Checkpoint
  checkpointContent: { background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius)', padding: '1rem', marginBottom: '1rem', fontSize: '0.875rem' },
  checkpointActions: { display: 'flex', flexDirection: 'column', gap: '0.75rem' },
  correctionRow: { display: 'flex', gap: '0.5rem', alignItems: 'flex-end' },

  // Draft
  draftHeader: { display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '0.75rem' },
  draftActions: { display: 'flex', gap: '0.5rem' },
  wordCount: { fontSize: '0.75rem', color: 'var(--color-text-muted)' },
  draftContent: { background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius)', padding: '1.5rem', marginBottom: '1rem', fontSize: '0.875rem' },
  validationPanel: { background: '#fff3cd', border: '1px solid #ffc107', borderRadius: 'var(--radius)', padding: '0.75rem 1rem', marginBottom: '0.75rem' },
  seoSummary: { background: '#f8f9fa', border: '1px solid var(--color-border)', borderRadius: 'var(--radius)', padding: '0.75rem 1rem', marginBottom: '0.75rem', fontSize: '0.8rem' },
  seoLabel: { fontWeight: 700, fontSize: '0.75rem', textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--color-text-muted)', marginBottom: '0.5rem' },
  seoRow: { marginBottom: '0.3rem', fontSize: '0.8rem' },
  imageBriefs: { background: '#f8f9fa', border: '1px solid var(--color-border)', borderRadius: 'var(--radius)', padding: '0.75rem 1rem', marginBottom: '0.75rem' },
  briefCard: { background: '#fff', border: '1px solid var(--color-border)', borderRadius: 6, padding: '0.75rem', marginBottom: '0.5rem', fontSize: '0.825rem' },
  revisionArea: { background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius)', padding: '1rem' },
  revisionLabel: { display: 'block', fontWeight: 600, fontSize: '0.875rem', marginBottom: '0.5rem' },
  revisionRow: { display: 'flex', gap: '0.5rem', alignItems: 'flex-end' },

  // SEO panel
  seoForm: { background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius)', padding: '1rem', marginBottom: '1rem' },
  fieldLabel: { display: 'block', fontWeight: 600, fontSize: '0.825rem', marginBottom: '0.4rem' },
  suggestionsBox: { background: '#f1f3f5', borderRadius: 6, padding: '0.75rem', marginTop: '0.75rem', fontSize: '0.825rem' },
  kwPill: { background: 'var(--color-accent)', color: '#fff', padding: '0.15em 0.6em', borderRadius: 20, fontSize: '0.775rem', cursor: 'pointer', border: 'none' },
  kwTag: { display: 'inline-block', background: '#dee2e6', borderRadius: 20, padding: '0.15em 0.6em', fontSize: '0.775rem', margin: '0.1em', color: 'var(--color-text)' },
  metadataPreview: { background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius)', padding: '1rem', fontSize: '0.825rem' },
}
