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
  table: ({ node: _node, children, ...props }) => (
    <div style={{ overflowX: 'auto', margin: '1rem 0' }}>
      <table style={{ borderCollapse: 'collapse', width: '100%' }} {...props}>
        {children}
      </table>
    </div>
  ),
}

export function cleanMarkdownContent(raw: string): string {
  if (!raw) return ''
  let content = raw.trim()
  // Normalize escaped newlines if present without actual newlines
  if (content.includes('\\n') && !content.includes('\n')) {
    content = content.replace(/\\n/g, '\n')
  }
  // Strip outer code fences (e.g. ```markdown ... ```, ```md ... ```, ``` ... ```)
  if (/^```(?:markdown|md)?\s*\n?/i.test(content)) {
    content = content.replace(/^```(?:markdown|md)?\s*\n?/i, '')
    if (content.endsWith('```')) {
      content = content.slice(0, -3).trimEnd()
    }
  }
  return content.trim()
}

export function formatSeoMetadata(meta?: import('../types').SEOMetadata | null): string {
  if (!meta) return ''
  return [
    `SEO Title: ${meta.title_tag || 'Not specified'}`,
    `Meta Description: ${meta.meta_description || 'Not specified'}`,
    `URL Slug: ${meta.url_slug || 'Not specified'}`,
    `Primary Keyword: ${meta.primary_keyword || 'Not specified'}`,
  ].join('\n')
}

export async function copyToClipboard(text: string): Promise<boolean> {
  if (!text) return false
  try {
    if (navigator?.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch (err) {
    console.warn('navigator.clipboard failed, attempting fallback', err)
  }

  try {
    const textarea = document.createElement('textarea')
    textarea.value = text
    textarea.style.position = 'fixed'
    textarea.style.left = '-9999px'
    textarea.style.top = '-9999px'
    textarea.setAttribute('readonly', '')
    document.body.appendChild(textarea)
    textarea.select()
    const success = document.execCommand('copy')
    document.body.removeChild(textarea)
    return success
  } catch (err) {
    console.error('Copy fallback failed', err)
    return false
  }
}
import { api } from '../api/client'
import type { SessionDetail, Message, DraftData, CheckpointData, TraditionalSEOAssessment } from '../types'
import TraditionalSeoPanel from '../components/TraditionalSeoPanel'

type Panel = 'chat' | 'checkpoint' | 'draft' | 'traditional_seo'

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
  const [revisionText, setRevisionText] = useState('')
  const [revising, setRevising] = useState(false)
  const [revisionNotice, setRevisionNotice] = useState<{ type: 'success' | 'error'; text: string } | null>(null)
  const [regenerating, setRegenerating] = useState(false)
  const [regenerateNotice, setRegenerateNotice] = useState<{ type: 'success' | 'error'; text: string } | null>(null)
  const [traditionalSeoAssessment, setTraditionalSeoAssessment] = useState<TraditionalSEOAssessment | null>(null)
  const [pollingGeneration, setPollingGeneration] = useState(false)

  const messagesEndRef = useRef<HTMLDivElement>(null)
  const pollingRef = useRef<number | null>(null)

  // Load session on mount
  const loadSession = useCallback(async () => {
    if (!sessionId) return
    try {
      const data = await api.getSession(sessionId)
      setSession(data)
      setMessages(data.conversation_history)
      if (data.draft) setDraft(data.draft)
      setTraditionalSeoAssessment(data.traditional_seo_assessment ?? null)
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
          setTraditionalSeoAssessment(data.traditional_seo_assessment ?? null)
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
        setTraditionalSeoAssessment(draftData.draft.traditional_seo_assessment ?? null)
      }

      // Reload checkpoint if we're in checkpoint state or a revision updated project fields
      if (['checkpoint_ready', 'awaiting_confirmation'].includes(result.workflow_state) || result.checkpoint_updated) {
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

  const handleRevise = async () => {
    if (!revisionText.trim() || !sessionId) return
    setRevising(true)
    setError(null)
    setRevisionNotice(null)
    try {
      const result = await api.reviseDraft(sessionId, revisionText.trim())
      setDraft(result.draft)
      setTraditionalSeoAssessment(result.draft.traditional_seo_assessment ?? null)
      setRevisionText('')
      if (result.checkpoint_updated) {
        try {
          const cp = await api.getCheckpoint(sessionId)
          setCheckpoint(cp.checkpoint)
          setCheckpointFormatted(cp.formatted)
        } catch {
          // Ignore if checkpoint fetch fails
        }
      }
      const synced = result.updated_fields && result.updated_fields.length > 0
        ? ` (checkpoint synced: ${result.updated_fields.join(', ')})`
        : ''
      setRevisionNotice({ type: 'success', text: `Revision applied to draft${synced}.` })
    } catch (err: unknown) {
      const msg = (err as Error).message || 'Failed to apply revision.'
      setError(msg)
      setRevisionNotice({ type: 'error', text: msg })
    } finally {
      setRevising(false)
    }
  }

  const handleTemplateChange = (tpl: string | null) => {
    setSession((prev) => prev ? { ...prev, custom_template: tpl } : prev)
    setRegenerateNotice(null)
  }

  const handleRegenerateDraft = async () => {
    if (!sessionId || regenerating) return
    setRegenerating(true)
    setError(null)
    setRegenerateNotice(null)
    try {
      const res = await api.generate(sessionId, true)
      setDraft(res.draft)
      setTraditionalSeoAssessment(res.draft.traditional_seo_assessment ?? null)
      setSession((prev) =>
        prev
          ? {
              ...prev,
              workflow_state: res.workflow_state as SessionDetail['workflow_state'],
              draft: res.draft,
            }
          : prev,
      )
      setRegenerateNotice({
        type: 'success',
        text: session?.custom_template
          ? 'Draft regenerated using your custom template.'
          : 'Draft regenerated using the default template.',
      })
    } catch (err: unknown) {
      const msg = (err as Error).message || 'Failed to regenerate draft.'
      setError(msg)
      setRegenerateNotice({ type: 'error', text: msg })
    } finally {
      setRegenerating(false)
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
              onViewCheckpoint={handleLoadCheckpoint}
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
              customTemplate={session?.custom_template ?? null}
              onConfirm={handleConfirmCheckpoint}
              sessionId={sessionId!}
              onTemplateChange={handleTemplateChange}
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
              revisionNotice={revisionNotice}
              workflowState={workflowState}
              customTemplate={session?.custom_template ?? null}
              regenerating={regenerating}
              regenerateNotice={regenerateNotice}
              onRevisionChange={setRevisionText}
              onRevise={handleRevise}
              onDraftUpdate={(updatedDraft) => setDraft(updatedDraft)}
              onTemplateChange={handleTemplateChange}
              onRegenerate={handleRegenerateDraft}
              sessionId={sessionId!}
            />
          )}

          {/* Traditional SEO Assessment panel */}
          {activePanel === 'traditional_seo' && (
            <TraditionalSeoPanel
              sessionId={sessionId!}
              hasDraft={!!draft}
              initialAssessment={traditionalSeoAssessment}
              onAssessmentUpdated={setTraditionalSeoAssessment}
              onDraftRevised={async (revisedDraft) => {
                setDraft(revisedDraft)
                setTraditionalSeoAssessment(null)
                if (sessionId) {
                  try {
                    const cp = await api.getCheckpoint(sessionId)
                    setCheckpoint(cp.checkpoint)
                    setCheckpointFormatted(cp.formatted)
                  } catch {
                    // Ignore if checkpoint fetch fails
                  }
                }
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
  onInputChange, onSend, onViewCheckpoint,
  messagesEndRef, canShowCheckpoint,
}: {
  messages: Message[]
  input: string
  sending: boolean
  isGenerating: boolean
  workflowState: string
  onInputChange: (v: string) => void
  onSend: () => void
  onViewCheckpoint: () => void
  messagesEndRef: React.RefObject<HTMLDivElement>
  canShowCheckpoint: boolean
}) {
  return (
    <div style={styles.chatContainer}>
      {/* Progress bar */}
      <InterviewProgress workflowState={workflowState} />

      {/* Editorial guidance strip */}
      <div style={styles.chatRecommendation} role="note" aria-label="Interview recommendation">
        <svg
          width="14"
          height="14"
          viewBox="0 0 16 16"
          fill="none"
          aria-hidden="true"
          style={{ flexShrink: 0, color: 'var(--color-accent)', marginTop: 1 }}
        >
          <circle cx="8" cy="8" r="6.75" stroke="currentColor" strokeWidth="1.4" />
          <path d="M8 7.25V11.25" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          <circle cx="8" cy="4.9" r="0.85" fill="currentColor" />
        </svg>
        <p style={styles.chatRecommendationText}>
          <strong style={styles.chatRecommendationLead}>Recommendation:</strong>{' '}
          Provide detailed project information in response to each question to generate a more comprehensive, SEO-rich case study draft.
        </p>
      </div>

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

function TemplateSelector({
  sessionId,
  customTemplate,
  onTemplateChange,
  disabled = false,
  actionSlot,
  notice,
}: {
  sessionId: string
  customTemplate: string | null
  onTemplateChange: (tpl: string | null) => void
  disabled?: boolean
  actionSlot?: React.ReactNode
  notice?: { type: 'success' | 'error'; text: string } | null
}) {
  const [uploadingTemplate, setUploadingTemplate] = useState(false)
  const [templateError, setTemplateError] = useState<string | null>(null)
  const templateInputRef = useRef<HTMLInputElement>(null)
  const isLocked = disabled || uploadingTemplate

  const handleTemplateUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file || !sessionId) return
    setUploadingTemplate(true)
    setTemplateError(null)
    try {
      const res = await api.uploadTemplate(sessionId, file)
      onTemplateChange(res.custom_template)
    } catch (err: unknown) {
      setTemplateError((err as Error).message)
    } finally {
      setUploadingTemplate(false)
      if (templateInputRef.current) templateInputRef.current.value = ''
    }
  }

  const handleClearTemplate = async () => {
    if (!sessionId || isLocked) return
    setTemplateError(null)
    try {
      await api.clearTemplate(sessionId)
      onTemplateChange(null)
    } catch (err: unknown) {
      setTemplateError((err as Error).message)
    }
  }

  return (
    <div style={{
      margin: '0.75rem 0 1rem 0',
      padding: '0.85rem 1rem',
      borderRadius: 'var(--radius)',
      background: 'var(--color-surface)',
      border: '1px solid var(--color-border)',
      display: 'flex',
      flexDirection: 'column',
      gap: '0.5rem',
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }}>
        <div>
          <span style={{ fontWeight: 600, fontSize: '0.875rem' }}>Case Study Template: </span>
          <span style={{
            fontSize: '0.8rem',
            fontWeight: 600,
            color: customTemplate ? 'var(--color-brand)' : 'var(--color-success)',
            background: customTemplate ? 'rgba(0,98,204,0.1)' : 'rgba(25,135,84,0.1)',
            padding: '0.2rem 0.5rem',
            borderRadius: 4,
            marginLeft: 6,
          }}>
            {customTemplate ? 'Custom Blueprint (Active)' : 'Default (Jaarvis Standard)'}
          </span>
        </div>

        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
          <label style={{
            fontSize: '0.8rem',
            padding: '0.35rem 0.75rem',
            background: 'var(--color-brand)',
            color: '#fff',
            borderRadius: 'var(--radius)',
            cursor: isLocked ? 'not-allowed' : 'pointer',
            opacity: isLocked ? 0.65 : 1,
            display: 'inline-flex',
            alignItems: 'center',
            gap: 4,
          }}>
            {uploadingTemplate ? 'Uploading…' : '📎 Upload Custom Template'}
            <input
              ref={templateInputRef}
              type="file"
              accept=".md,.markdown,.txt,.docx,.pdf"
              onChange={handleTemplateUpload}
              disabled={isLocked}
              style={{ display: 'none' }}
            />
          </label>
          {customTemplate && (
            <button
              onClick={handleClearTemplate}
              disabled={isLocked}
              style={{
                fontSize: '0.8rem',
                padding: '0.35rem 0.65rem',
                background: 'transparent',
                color: 'var(--color-danger)',
                border: '1px solid var(--color-danger)',
                borderRadius: 'var(--radius)',
                cursor: isLocked ? 'not-allowed' : 'pointer',
                opacity: isLocked ? 0.65 : 1,
              }}
            >
              Reset to Default
            </button>
          )}
          {actionSlot}
        </div>
      </div>

      {templateError && (
        <div style={{ color: 'var(--color-danger)', fontSize: '0.8rem' }}>{templateError}</div>
      )}

      {notice && (
        <div
          role="status"
          style={{
            fontSize: '0.8rem',
            padding: '0.4rem 0.65rem',
            borderRadius: 4,
            background: notice.type === 'success' ? 'rgba(25,135,84,0.1)' : 'rgba(220,53,69,0.1)',
            color: notice.type === 'success' ? 'var(--color-success)' : 'var(--color-danger)',
          }}
        >
          {notice.text}
        </div>
      )}

      {customTemplate && (
        <details style={{ marginTop: '0.25rem' }}>
          <summary style={{ cursor: 'pointer', fontSize: '0.775rem', color: 'var(--color-text-muted)' }}>
            Preview custom template blueprint ({customTemplate.length} characters)
          </summary>
          <pre style={{
            fontSize: '0.75rem',
            background: 'var(--color-bg)',
            padding: '0.5rem',
            borderRadius: 4,
            marginTop: 4,
            maxHeight: 120,
            overflowY: 'auto',
            whiteSpace: 'pre-wrap',
          }}>
            {customTemplate}
          </pre>
        </details>
      )}
    </div>
  )
}

function CheckpointPanel({
  checkpoint, formatted, workflowState, customTemplate, onConfirm, sessionId, onTemplateChange, onCorrect,
}: {
  checkpoint: CheckpointData
  formatted: string
  workflowState: string
  customTemplate: string | null
  onConfirm: () => void
  sessionId: string
  onTemplateChange: (tpl: string | null) => void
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

      <TemplateSelector
        sessionId={sessionId}
        customTemplate={customTemplate}
        onTemplateChange={onTemplateChange}
        disabled={workflowState === 'finalised'}
      />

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
  draft,
  revisionText,
  revising,
  revisionNotice,
  workflowState,
  customTemplate,
  regenerating,
  regenerateNotice,
  onRevisionChange,
  onRevise,
  onDraftUpdate,
  onTemplateChange,
  onRegenerate,
  sessionId,
}: {
  draft: DraftData
  revisionText: string
  revising: boolean
  revisionNotice: { type: 'success' | 'error'; text: string } | null
  workflowState: string
  customTemplate: string | null
  regenerating: boolean
  regenerateNotice: { type: 'success' | 'error'; text: string } | null
  onRevisionChange: (v: string) => void
  onRevise: () => void
  onDraftUpdate?: (draft: DraftData) => void
  onTemplateChange: (tpl: string | null) => void
  onRegenerate: () => void
  sessionId: string
}) {
  const [showValidation, setShowValidation] = useState(false)
  const [copiedMarkdown, setCopiedMarkdown] = useState(false)
  const [copiedSeo, setCopiedSeo] = useState(false)
  const [isEditing, setIsEditing] = useState(false)
  const [editedContent, setEditedContent] = useState('')
  const [savingEdit, setSavingEdit] = useState(false)

  const warnings = draft.validation?.warnings ?? []
  const errors = draft.validation?.errors ?? []
  const unconfirmed = draft.validation?.unconfirmed_claims ?? []

  const cleanContent = cleanMarkdownContent(draft.content)

  const handleCopyMarkdown = async () => {
    const textToCopy = isEditing ? cleanMarkdownContent(editedContent) : cleanContent
    const ok = await copyToClipboard(textToCopy)
    if (ok) {
      setCopiedMarkdown(true)
      setTimeout(() => setCopiedMarkdown(false), 2200)
    }
  }

  const handleCopySeo = async () => {
    const seoText = formatSeoMetadata(draft.seo_metadata)
    const ok = await copyToClipboard(seoText)
    if (ok) {
      setCopiedSeo(true)
      setTimeout(() => setCopiedSeo(false), 2200)
    }
  }

  const handleStartEdit = () => {
    setEditedContent(cleanContent)
    setIsEditing(true)
  }

  const handleCancelEdit = () => {
    setIsEditing(false)
    setEditedContent('')
  }

  const handleSaveEdit = async () => {
    if (!sessionId) return
    setSavingEdit(true)
    try {
      const res = await api.updateDraft(sessionId, editedContent)
      onDraftUpdate?.(res.draft)
      setIsEditing(false)
    } catch (err: unknown) {
      alert((err as Error).message || 'Failed to save edits')
    } finally {
      setSavingEdit(false)
    }
  }

  return (
    <div style={styles.panelContainer}>
      <div style={styles.draftHeader}>
        <div>
          <h2 style={styles.panelTitle}>Case Study Draft</h2>
          <span style={styles.wordCount}>{draft.word_count} words</span>
        </div>
        <div style={styles.draftActions}>
          <button
            style={{
              ...styles.actionBtn,
              ...(copiedMarkdown ? styles.copiedBtn : {}),
            }}
            onClick={handleCopyMarkdown}
            title="Copy complete case study as clean Markdown to clipboard"
          >
            {copiedMarkdown ? '✓ Copied Markdown!' : '📋 Copy Markdown'}
          </button>
          <button
            style={{
              ...styles.actionBtn,
              ...(copiedSeo ? styles.copiedBtn : {}),
            }}
            onClick={handleCopySeo}
            disabled={!draft.seo_metadata}
            title={draft.seo_metadata ? 'Copy SEO metadata (Title, Meta, Slug, Keyword) to clipboard' : 'No SEO metadata available'}
          >
            {copiedSeo ? '✓ Copied SEO Metadata!' : '🏷️ Copy SEO Metadata'}
          </button>
          {workflowState !== 'finalised' && (
            isEditing ? (
              <div style={{ display: 'inline-flex', gap: '0.4rem' }}>
                <button
                  style={{ ...styles.primaryBtn, padding: '0.45rem 0.85rem', fontSize: '0.8rem' }}
                  onClick={handleSaveEdit}
                  disabled={savingEdit}
                >
                  {savingEdit ? 'Saving…' : '💾 Save Changes'}
                </button>
                <button
                  style={{ ...styles.secondaryBtn, color: 'var(--color-danger)' }}
                  onClick={handleCancelEdit}
                  disabled={savingEdit}
                >
                  Cancel
                </button>
              </div>
            ) : (
              <button
                style={styles.secondaryBtn}
                onClick={handleStartEdit}
                disabled={regenerating || revising}
                title="Directly edit draft content"
              >
                ✏️ Edit Content
              </button>
            )
          )}
          <button
            style={styles.secondaryBtn}
            onClick={() => setShowValidation(!showValidation)}
            aria-expanded={showValidation}
          >
            {errors.length + warnings.length > 0 ? `⚠ ${errors.length + warnings.length} issues` : '✓ No issues'}
          </button>
        </div>
      </div>

      {workflowState !== 'finalised' && (
        <TemplateSelector
          sessionId={sessionId}
          customTemplate={customTemplate}
          onTemplateChange={onTemplateChange}
          disabled={regenerating || revising || isEditing}
          notice={regenerateNotice}
          actionSlot={(
            <button
              style={{
                ...styles.primaryBtn,
                padding: '0.35rem 0.75rem',
                fontSize: '0.8rem',
                opacity: regenerating || revising || isEditing ? 0.65 : 1,
                cursor: regenerating || revising || isEditing ? 'not-allowed' : 'pointer',
              }}
              onClick={onRegenerate}
              disabled={regenerating || revising || isEditing}
              title={
                customTemplate
                  ? 'Generate a fresh draft using the active custom template'
                  : 'Generate a fresh draft using the default template'
              }
            >
              {regenerating ? 'Regenerating…' : '🔄 Regenerate Draft'}
            </button>
          )}
        />
      )}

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

      {isEditing ? (
        <div style={styles.editorBox}>
          <div style={styles.editorToolbar}>
            <span style={{ fontSize: '0.8rem', fontWeight: 600, color: 'var(--color-brand)' }}>
              Editing Case Study Content
            </span>
            <span style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)' }}>
              Clean Markdown (# H1, ## H2, **bold**, lists, tables)
            </span>
          </div>
          <textarea
            value={editedContent}
            onChange={(e) => setEditedContent(e.target.value)}
            style={styles.editorTextarea}
            rows={22}
            aria-label="Edit case study content"
          />
        </div>
      ) : (
        <div style={styles.draftContent} className="markdown-content">
          <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{cleanContent}</ReactMarkdown>
        </div>
      )}

      {/* SEO metadata */}
      {draft.seo_metadata && (
        <div style={styles.seoSummary}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
            <div style={styles.seoLabel}>SEO Metadata</div>
            <button
              style={{
                ...styles.miniCopyBtn,
                ...(copiedSeo ? styles.copiedBtn : {}),
              }}
              onClick={handleCopySeo}
              title="Copy SEO metadata to clipboard"
            >
              {copiedSeo ? '✓ Copied' : '📋 Copy SEO Metadata'}
            </button>
          </div>
          <div style={styles.seoRow}>
            <strong>Primary Keyword:</strong>{' '}
            <span style={{ color: 'var(--color-brand)', fontWeight: 600 }}>
              {draft.seo_metadata.primary_keyword || 'Not specified'}
            </span>
          </div>
          <div style={styles.seoRow}>
            <strong>Title:</strong> {draft.seo_metadata.title_tag}{' '}
            <MetaLen len={draft.seo_metadata.char_count?.title ?? draft.seo_metadata.title_tag?.length ?? 0} min={50} max={65} />
          </div>
          <div style={styles.seoRow}>
            <strong>Meta:</strong> {draft.seo_metadata.meta_description}{' '}
            <MetaLen len={draft.seo_metadata.char_count?.meta ?? draft.seo_metadata.meta_description?.length ?? 0} min={130} max={155} />
          </div>
          <div style={styles.seoRow}>
            <strong>Slug:</strong> <code>{draft.seo_metadata.url_slug}</code>
          </div>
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
      {workflowState !== 'finalised' && !isEditing && (
        <div style={styles.revisionArea}>
          <label style={styles.revisionLabel} htmlFor="revision-input">Request revisions</label>
          {revisionNotice && (
            <div
              role="status"
              style={{
                fontSize: '0.825rem',
                marginBottom: '0.5rem',
                padding: '0.5rem 0.75rem',
                borderRadius: 4,
                background: revisionNotice.type === 'success' ? 'rgba(25,135,84,0.1)' : 'rgba(220,53,69,0.1)',
                color: revisionNotice.type === 'success' ? 'var(--color-success)' : 'var(--color-danger)',
              }}
            >
              {revisionNotice.text}
            </div>
          )}
          <div style={styles.revisionRow}>
            <textarea
              id="revision-input"
              value={revisionText}
              onChange={(e) => onRevisionChange(e.target.value)}
              placeholder="Describe what you'd like changed (e.g. 'Make the challenge section more specific')"
              rows={2}
              style={{ ...styles.textarea, flex: 1 }}
              disabled={revising || regenerating}
              aria-label="Revision instructions"
            />
            <button
              style={styles.primaryBtn}
              onClick={onRevise}
              disabled={revising || regenerating || !revisionText.trim()}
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
  chatRecommendation: {
    display: 'flex',
    alignItems: 'flex-start',
    gap: '0.5rem',
    padding: '0.5rem 1rem',
    background: '#f3f6fa',
    borderBottom: '1px solid var(--color-border)',
    borderLeft: '3px solid var(--color-accent)',
  },
  chatRecommendationText: {
    margin: 0,
    fontSize: '0.79rem',
    lineHeight: 1.45,
    color: 'var(--color-text)',
  },
  chatRecommendationLead: {
    color: 'var(--color-brand)',
    fontWeight: 600,
  },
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
  draftHeader: { display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '0.85rem', flexWrap: 'wrap', gap: '0.5rem' },
  draftActions: { display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center' },
  wordCount: { fontSize: '0.75rem', color: 'var(--color-text-muted)' },
  actionBtn: {
    background: '#f1f3f8',
    color: 'var(--color-brand)',
    border: '1px solid var(--color-border)',
    padding: '0.45rem 0.85rem',
    borderRadius: 'var(--radius)',
    fontSize: '0.8rem',
    fontWeight: 600,
    display: 'inline-flex',
    alignItems: 'center',
    gap: '0.35rem',
    cursor: 'pointer',
    transition: 'all 0.15s ease',
    flexShrink: 0,
  },
  copiedBtn: {
    background: '#d1e7dd',
    borderColor: '#badbcc',
    color: '#0f5132',
  },
  miniCopyBtn: {
    background: 'transparent',
    border: '1px solid var(--color-border)',
    borderRadius: 4,
    padding: '0.2rem 0.5rem',
    fontSize: '0.725rem',
    fontWeight: 500,
    color: 'var(--color-text-muted)',
    cursor: 'pointer',
    display: 'inline-flex',
    alignItems: 'center',
    gap: '0.3rem',
    transition: 'all 0.15s ease',
  },
  draftContent: {
    background: 'var(--color-surface)',
    border: '1px solid var(--color-border)',
    borderRadius: 'var(--radius)',
    padding: '2rem',
    marginBottom: '1rem',
    fontSize: '0.925rem',
    lineHeight: 1.7,
    boxShadow: 'var(--shadow)',
  },
  editorBox: {
    background: 'var(--color-surface)',
    border: '1px solid var(--color-border)',
    borderRadius: 'var(--radius)',
    padding: '1rem',
    marginBottom: '1rem',
    display: 'flex',
    flexDirection: 'column',
    gap: '0.5rem',
  },
  editorToolbar: {
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center',
    paddingBottom: '0.5rem',
    borderBottom: '1px solid var(--color-border)',
  },
  editorTextarea: {
    width: '100%',
    fontFamily: 'SFMono-Regular, Menlo, Monaco, Consolas, monospace',
    fontSize: '0.875rem',
    lineHeight: 1.6,
    padding: '0.85rem',
    border: '1px solid var(--color-border)',
    borderRadius: 'var(--radius)',
    resize: 'vertical',
    outline: 'none',
  },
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
