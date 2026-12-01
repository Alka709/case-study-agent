/**
 * Traditional SEO Assessment Panel — Custom 9-Dimension On-Page SEO Engine.
 *
 * Displays:
 * - Overall SEO score out of 100 with letter grade (A–F)
 * - 9 weighted dimension breakdowns with scores, verdicts, and explanations
 * - Concrete examples and lost marks explanations
 * - Good practices identified
 * - Issues requiring attention
 * - Selectable prioritised recommendations with one-click revision
 * - Re-run assessment capability after revisions
 */

import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import type {
  TraditionalSEOAssessment,
  TraditionalDimension,
  TraditionalRecommendation,
  DraftData,
} from '../types'

// ── Visual Helpers ──────────────────────────────────────────────────────────

function gradeColor(grade: string): string {
  switch (grade) {
    case 'A': return '#198754'
    case 'B': return '#20c997'
    case 'C': return '#fd7e14'
    case 'D': return '#dc3545'
    default: return '#6c757d'
  }
}

function scoreColor(score: number): string {
  if (score >= 80) return '#198754'
  if (score >= 65) return '#fd7e14'
  return '#dc3545'
}

function verdictBadge(verdict: string) {
  let bg = '#e9ecef'
  let color = '#495057'
  if (verdict === 'Good') {
    bg = '#d1e7dd'
    color = '#0a3622'
  } else if (verdict === 'Needs Improvement') {
    bg = '#fff3cd'
    color = '#664d03'
  } else if (verdict === 'Critical Issue') {
    bg = '#f8d7da'
    color = '#58151c'
  }

  return (
    <span
      style={{
        display: 'inline-block',
        padding: '2px 8px',
        borderRadius: 4,
        fontSize: '0.725rem',
        fontWeight: 600,
        backgroundColor: bg,
        color,
      }}
    >
      {verdict}
    </span>
  )
}

function priorityBadge(priority: string) {
  const p = priority.toLowerCase()
  const bg = p === 'high' ? '#f8d7da' : p === 'medium' ? '#fff3cd' : '#e2e3e5'
  const color = p === 'high' ? '#842029' : p === 'medium' ? '#664d03' : '#41464b'
  return (
    <span
      style={{
        display: 'inline-block',
        padding: '1px 6px',
        borderRadius: 3,
        fontSize: '0.675rem',
        fontWeight: 700,
        textTransform: 'uppercase',
        backgroundColor: bg,
        color,
        marginRight: 6,
      }}
    >
      {priority}
    </span>
  )
}

// ── Component ───────────────────────────────────────────────────────────────

interface TraditionalSeoPanelProps {
  sessionId: string
  hasDraft: boolean
  initialAssessment?: TraditionalSEOAssessment | null
  onDraftRevised: (draft: DraftData) => void
  onAssessmentUpdated?: (assessment: TraditionalSEOAssessment | null) => void
}

export default function TraditionalSeoPanel({
  sessionId,
  hasDraft,
  initialAssessment,
  onDraftRevised,
  onAssessmentUpdated,
}: TraditionalSeoPanelProps) {
  const [assessment, setAssessment] = useState<TraditionalSEOAssessment | null>(
    initialAssessment || null
  )
  const [loading, setLoading] = useState(false)
  const [hydrating, setHydrating] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [expandedDim, setExpandedDim] = useState<string | null>(null)

  // Recommendation selection & revision
  const [selectedRecs, setSelectedRecs] = useState<Set<number>>(new Set())
  const [customInstructions, setCustomInstructions] = useState('')
  const [revising, setRevising] = useState(false)
  const [reviseError, setReviseError] = useState<string | null>(null)
  const [reviseSuccess, setReviseSuccess] = useState(false)

  const onAssessmentUpdatedRef = useRef(onAssessmentUpdated)
  onAssessmentUpdatedRef.current = onAssessmentUpdated

  // Keep local state in sync with parent prop
  useEffect(() => {
    setAssessment(initialAssessment ?? null)
  }, [initialAssessment])

  // Hydrate persisted assessment from backend if not already provided by parent
  useEffect(() => {
    if (!hasDraft || initialAssessment || !sessionId || reviseSuccess) return
    let cancelled = false
    setHydrating(true)
    api.getTraditionalSEOAssessment(sessionId)
      .then((res) => {
        if (!cancelled && res.assessment) {
          setAssessment(res.assessment)
          onAssessmentUpdatedRef.current?.(res.assessment)
        }
      })
      .catch(() => {
        // Ignore fetch failure; user can trigger assessment manually
      })
      .finally(() => {
        if (!cancelled) setHydrating(false)
      })
    return () => {
      cancelled = true
    }
  }, [sessionId, hasDraft, initialAssessment, reviseSuccess])

  const handleRunAssessment = async () => {
    setLoading(true)
    setError(null)
    setReviseSuccess(false)
    try {
      const res = await api.assessTraditionalSEO(sessionId)
      setAssessment(res.assessment)
      onAssessmentUpdated?.(res.assessment)
      setSelectedRecs(new Set())
    } catch (err: unknown) {
      setError((err as Error).message || 'Failed to run traditional SEO assessment.')
    } finally {
      setLoading(false)
    }
  }

  const toggleRecommendation = (idx: number) => {
    setSelectedRecs((prev) => {
      const next = new Set(prev)
      if (next.has(idx)) {
        next.delete(idx)
      } else {
        next.add(idx)
      }
      return next
    })
  }

  const handleApplyRevisions = async () => {
    if (!assessment) return
    const recs = assessment.prioritised_recommendations || []
    const selectedTexts = [...selectedRecs].map((i) => {
      const item = recs[i]
      return item.fix ? `${item.recommendation} (Fix: ${item.fix})` : item.recommendation
    })

    if (selectedTexts.length === 0 && !customInstructions.trim()) return

    setRevising(true)
    setReviseError(null)
    setReviseSuccess(false)
    try {
      const res = await api.reviseWithTraditionalSEO(sessionId, {
        selected_recommendations: selectedTexts,
        additional_instructions: customInstructions.trim() || undefined,
      })
      onDraftRevised(res.draft)
      setSelectedRecs(new Set())
      setCustomInstructions('')
      setAssessment(null) // Prompt re-run on updated draft
      onAssessmentUpdated?.(null)
      setReviseSuccess(true)
    } catch (err: unknown) {
      setReviseError((err as Error).message || 'Failed to revise draft.')
    } finally {
      setRevising(false)
    }
  }

  const dimensionList: TraditionalDimension[] = assessment
    ? Object.values(assessment.dimension_scores || {})
    : []

  return (
    <div style={styles.container}>
      {/* Header */}
      <div style={styles.header}>
        <div>
          <h2 style={styles.title}>Traditional SEO Assessment</h2>
          <p style={styles.subtitle}>
            In-app evaluation across 9 core SEO dimensions: Title, Meta, Keywords, Hierarchy, Search Intent, Quality, Links, Images &amp; Trust.
          </p>
        </div>
        {hasDraft && (
          <button
            style={assessment ? styles.secondaryBtn : styles.primaryBtn}
            onClick={handleRunAssessment}
            disabled={loading || revising || hydrating}
            aria-label="Run SEO Assessment"
          >
            {loading
              ? '⏳ Analysing Draft…'
              : hydrating
              ? '⏳ Loading Assessment…'
              : assessment
              ? '↺ Reassess Draft'
              : '▶ Run SEO Assessment'}
          </button>
        )}
      </div>

      {!hasDraft && (
        <div style={styles.infoBox}>
          Generate a case study draft first to run the traditional SEO evaluation.
        </div>
      )}

      {reviseSuccess && (
        <div style={styles.successBox}>
          ✓ Draft successfully revised based on selected SEO recommendations. Click <strong>Reassess Draft</strong> to evaluate the updated score!
        </div>
      )}

      {error && !loading && (
        <div style={styles.errorBox}>
          <strong>Assessment Error:</strong> {error}
        </div>
      )}

      {(loading || hydrating) && (
        <div style={styles.shimmerContainer}>
          <div style={styles.shimmerLine} />
          <div style={{ ...styles.shimmerLine, width: '80%' }} />
          <div style={{ ...styles.shimmerLine, width: '60%' }} />
        </div>
      )}

      {assessment && !loading && !hydrating && (
        <div style={styles.resultsGrid}>
          {/* Top Score Summary Banner */}
          <div style={styles.scoreBanner}>
            <div
              style={{
                ...styles.scoreCircle,
                borderColor: scoreColor(assessment.overall_score),
              }}
            >
              <span style={{ ...styles.scoreNum, color: scoreColor(assessment.overall_score) }}>
                {assessment.overall_score}
              </span>
              <span style={styles.scoreMax}>/ 100</span>
            </div>

            <div style={styles.scoreDetails}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
                <span
                  style={{
                    ...styles.gradeBadge,
                    backgroundColor: gradeColor(assessment.grade),
                  }}
                >
                  Grade {assessment.grade}
                </span>
                <span style={styles.metaKeywordPill}>
                  Target Keyword: <strong>{assessment.primary_keyword}</strong>
                </span>
              </div>
              <p style={styles.disclaimerText}>{assessment.disclaimer}</p>
            </div>
          </div>

          {/* Dimension Breakdown Table / Cards */}
          <div style={styles.card}>
            <h3 style={styles.sectionHeader}>Dimension Breakdown (100 Points Total)</h3>
            <div style={styles.dimensionList}>
              {dimensionList.map((dim) => {
                const isExpanded = expandedDim === dim.key
                return (
                  <div key={dim.key} style={styles.dimensionItem}>
                    <div
                      style={styles.dimensionHeaderRow}
                      onClick={() => setExpandedDim(isExpanded ? null : dim.key)}
                      role="button"
                      tabIndex={0}
                    >
                      <div style={{ flex: 1 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                          <span style={styles.dimName}>{dim.name}</span>
                          {verdictBadge(dim.verdict)}
                        </div>
                        <div style={styles.dimSummary}>{dim.summary}</div>
                      </div>

                      <div style={styles.dimScoreBox}>
                        <span style={styles.dimScoreText}>
                          <strong>{dim.score}</strong> / {dim.weight} pts
                        </span>
                        <div style={styles.progressBarBg}>
                          <div
                            style={{
                              ...styles.progressBarFill,
                              width: `${Math.min(100, Math.max(0, dim.percentage))}%`,
                              backgroundColor: scoreColor(dim.percentage),
                            }}
                          />
                        </div>
                      </div>

                      <span style={{ marginLeft: 8, fontSize: '0.8rem', color: '#6c757d' }}>
                        {isExpanded ? '▲' : '▼'}
                      </span>
                    </div>

                    {isExpanded && (
                      <div style={styles.dimensionDetailBody}>
                        {dim.good_practices.length > 0 && (
                          <div style={{ marginBottom: 8 }}>
                            <div style={styles.detailSubheaderGreen}>✓ Good Practices</div>
                            {dim.good_practices.map((g, i) => (
                              <div key={i} style={styles.detailRow}>• {g}</div>
                            ))}
                          </div>
                        )}

                        {dim.issues.length > 0 && (
                          <div style={{ marginBottom: 8 }}>
                            <div style={styles.detailSubheaderRed}>⚠ Issues &amp; Deductions</div>
                            {dim.issues.map((iss, i) => (
                              <div key={i} style={styles.detailRow}>• {iss}</div>
                            ))}
                            {dim.deductions.map((ded, i) => (
                              <div key={i} style={{ ...styles.detailRow, color: '#842029', fontStyle: 'italic' }}>
                                Reason: {ded}
                              </div>
                            ))}
                          </div>
                        )}

                        {dim.examples.length > 0 && (
                          <div>
                            <div style={styles.detailSubheaderGray}>Evidence from Draft</div>
                            {dim.examples.map((ex, i) => (
                              <div key={i} style={styles.exampleQuote}>"{ex}"</div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </div>

          {/* Good Practices & Issues Summary Columns */}
          <div style={styles.twoColumnGrid}>
            <div style={styles.card}>
              <h3 style={{ ...styles.sectionHeader, color: '#198754' }}>✓ Strengths &amp; Compliance</h3>
              {assessment.good_practices.length === 0 ? (
                <p style={styles.dimSummary}>No standout strengths detected yet.</p>
              ) : (
                <ul style={styles.bulletList}>
                  {assessment.good_practices.slice(0, 7).map((g, i) => (
                    <li key={i} style={styles.bulletItem}>{g}</li>
                  ))}
                </ul>
              )}
            </div>

            <div style={styles.card}>
              <h3 style={{ ...styles.sectionHeader, color: '#dc3545' }}>⚠ Deductions &amp; Issues</h3>
              {assessment.issues_requiring_attention.length === 0 ? (
                <p style={{ ...styles.dimSummary, color: '#198754' }}>✓ No critical SEO deductions identified!</p>
              ) : (
                <ul style={styles.bulletList}>
                  {assessment.issues_requiring_attention.slice(0, 7).map((iss, i) => (
                    <li key={i} style={{ ...styles.bulletItem, color: '#842029' }}>{iss}</li>
                  ))}
                </ul>
              )}
            </div>
          </div>

          {/* Prioritised Recommendations with Selection */}
          <div style={styles.card}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
              <h3 style={styles.sectionHeader}>Prioritised Action Items ({assessment.prioritised_recommendations.length})</h3>
              <span style={{ fontSize: '0.8rem', color: '#6c757d' }}>Select items to apply in revisions</span>
            </div>

            {assessment.prioritised_recommendations.map((rec: TraditionalRecommendation, idx: number) => {
              const checked = selectedRecs.has(idx)
              return (
                <label
                  key={idx}
                  style={{
                    ...styles.recRow,
                    backgroundColor: checked ? '#f0f7ff' : '#ffffff',
                    borderColor: checked ? '#90caf9' : '#e0e0e0',
                  }}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleRecommendation(idx)}
                    style={{ marginTop: 3, cursor: 'pointer' }}
                  />
                  <div style={{ flex: 1 }}>
                    <div>
                      {priorityBadge(rec.priority)}
                      <strong style={{ fontSize: '0.875rem' }}>{rec.dimension}:</strong>{' '}
                      <span style={{ fontSize: '0.85rem' }}>{rec.recommendation}</span>
                    </div>
                    {rec.fix && (
                      <div style={styles.recFixText}>
                        <strong>Suggested Fix:</strong> {rec.fix}
                      </div>
                    )}
                  </div>
                </label>
              )
            })}

            {/* Custom revision guidance input */}
            <div style={{ marginTop: 16 }}>
              <label style={styles.labelTitle}>Additional Revision Instructions (Optional):</label>
              <textarea
                value={customInstructions}
                onChange={(e) => setCustomInstructions(e.target.value)}
                placeholder="e.g. Ensure Australian spelling of 'optimise' and keep our client's logistics workflow intact."
                rows={2}
                style={styles.textarea}
                disabled={revising}
              />

              <div style={{ display: 'flex', gap: '0.75rem', marginTop: 10, alignItems: 'center' }}>
                <button
                  style={selectedRecs.size === 0 && !customInstructions.trim() ? styles.disabledBtn : styles.primaryBtn}
                  onClick={handleApplyRevisions}
                  disabled={revising || (selectedRecs.size === 0 && !customInstructions.trim())}
                >
                  {revising
                    ? '⏳ Applying Revisions…'
                    : `Apply Selected Improvements (${selectedRecs.size})`}
                </button>

                {selectedRecs.size > 0 && (
                  <button
                    style={styles.ghostBtn}
                    onClick={() => setSelectedRecs(new Set())}
                    disabled={revising}
                  >
                    Clear Selection
                  </button>
                )}
              </div>

              {reviseError && <div style={styles.errorBox}>{reviseError}</div>}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

// ── Styles ──────────────────────────────────────────────────────────────────

const styles: Record<string, React.CSSProperties> = {
  container: {
    padding: '1.25rem 1.5rem',
    overflowY: 'auto',
    height: '100%',
    boxSizing: 'border-box',
    fontFamily: 'inherit',
  },
  header: {
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    marginBottom: '1rem',
    borderBottom: '1px solid #e9ecef',
    paddingBottom: '0.75rem',
  },
  title: {
    margin: 0,
    fontSize: '1.2rem',
    fontWeight: 700,
    color: '#212529',
  },
  subtitle: {
    margin: '0.25rem 0 0',
    fontSize: '0.8rem',
    color: '#6c757d',
    maxWidth: 680,
  },
  primaryBtn: {
    padding: '0.5rem 1rem',
    backgroundColor: '#0d6efd',
    color: '#ffffff',
    border: 'none',
    borderRadius: 6,
    fontSize: '0.825rem',
    fontWeight: 600,
    cursor: 'pointer',
    flexShrink: 0,
  },
  secondaryBtn: {
    padding: '0.5rem 1rem',
    backgroundColor: '#ffffff',
    color: '#0d6efd',
    border: '1px solid #0d6efd',
    borderRadius: 6,
    fontSize: '0.825rem',
    fontWeight: 600,
    cursor: 'pointer',
    flexShrink: 0,
  },
  disabledBtn: {
    padding: '0.5rem 1rem',
    backgroundColor: '#e9ecef',
    color: '#6c757d',
    border: '1px solid #ced4da',
    borderRadius: 6,
    fontSize: '0.825rem',
    fontWeight: 600,
    cursor: 'not-allowed',
    flexShrink: 0,
  },
  ghostBtn: {
    padding: '0.4rem 0.8rem',
    backgroundColor: 'transparent',
    color: '#6c757d',
    border: '1px solid #ced4da',
    borderRadius: 6,
    fontSize: '0.8rem',
    cursor: 'pointer',
  },
  infoBox: {
    backgroundColor: '#e7f1ff',
    border: '1px solid #b6d4fe',
    color: '#084298',
    padding: '0.75rem 1rem',
    borderRadius: 6,
    fontSize: '0.85rem',
  },
  successBox: {
    backgroundColor: '#d1e7dd',
    border: '1px solid #badbcc',
    color: '#0f5132',
    padding: '0.75rem 1rem',
    borderRadius: 6,
    fontSize: '0.85rem',
    marginBottom: '1rem',
  },
  errorBox: {
    backgroundColor: '#f8d7da',
    border: '1px solid #f5c2c7',
    color: '#842029',
    padding: '0.75rem 1rem',
    borderRadius: 6,
    fontSize: '0.85rem',
    marginBottom: '1rem',
  },
  resultsGrid: {
    display: 'flex',
    flexDirection: 'column',
    gap: '1rem',
  },
  scoreBanner: {
    display: 'flex',
    alignItems: 'center',
    gap: '1.5rem',
    backgroundColor: '#ffffff',
    padding: '1.25rem',
    borderRadius: 8,
    border: '1px solid #e9ecef',
    boxShadow: '0 1px 3px rgba(0,0,0,0.05)',
  },
  scoreCircle: {
    width: 90,
    height: 90,
    borderRadius: '50%',
    border: '6px solid #198754',
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
  },
  scoreNum: {
    fontSize: '1.75rem',
    fontWeight: 800,
    lineHeight: 1,
  },
  scoreMax: {
    fontSize: '0.65rem',
    color: '#6c757d',
    marginTop: 2,
  },
  scoreDetails: {
    flex: 1,
  },
  gradeBadge: {
    color: '#ffffff',
    padding: '4px 10px',
    borderRadius: 4,
    fontSize: '0.9rem',
    fontWeight: 800,
  },
  metaKeywordPill: {
    fontSize: '0.8rem',
    color: '#495057',
    backgroundColor: '#f8f9fa',
    padding: '3px 8px',
    borderRadius: 4,
    border: '1px solid #dee2e6',
  },
  disclaimerText: {
    margin: '0.5rem 0 0',
    fontSize: '0.75rem',
    color: '#6c757d',
  },
  card: {
    backgroundColor: '#ffffff',
    border: '1px solid #e9ecef',
    borderRadius: 8,
    padding: '1.25rem',
    boxShadow: '0 1px 3px rgba(0,0,0,0.04)',
  },
  sectionHeader: {
    margin: '0 0 0.75rem',
    fontSize: '0.95rem',
    fontWeight: 700,
    color: '#343a40',
  },
  dimensionList: {
    display: 'flex',
    flexDirection: 'column',
    gap: '0.5rem',
  },
  dimensionItem: {
    border: '1px solid #e9ecef',
    borderRadius: 6,
    overflow: 'hidden',
  },
  dimensionHeaderRow: {
    display: 'flex',
    alignItems: 'center',
    padding: '0.65rem 0.85rem',
    backgroundColor: '#fafbfc',
    cursor: 'pointer',
    userSelect: 'none',
  },
  dimName: {
    fontSize: '0.875rem',
    fontWeight: 600,
    color: '#212529',
  },
  dimSummary: {
    fontSize: '0.75rem',
    color: '#6c757d',
    marginTop: 2,
  },
  dimScoreBox: {
    textAlign: 'right',
    width: 140,
    flexShrink: 0,
  },
  dimScoreText: {
    fontSize: '0.8rem',
    color: '#495057',
  },
  progressBarBg: {
    height: 6,
    backgroundColor: '#e9ecef',
    borderRadius: 3,
    marginTop: 3,
    overflow: 'hidden',
  },
  progressBarFill: {
    height: '100%',
    borderRadius: 3,
    transition: 'width 0.3s ease',
  },
  dimensionDetailBody: {
    padding: '0.75rem 1rem',
    backgroundColor: '#ffffff',
    borderTop: '1px solid #e9ecef',
    fontSize: '0.8rem',
  },
  detailSubheaderGreen: {
    fontWeight: 700,
    color: '#198754',
    marginBottom: 4,
  },
  detailSubheaderRed: {
    fontWeight: 700,
    color: '#dc3545',
    marginBottom: 4,
  },
  detailSubheaderGray: {
    fontWeight: 700,
    color: '#6c757d',
    marginBottom: 4,
  },
  detailRow: {
    marginBottom: 3,
    paddingLeft: 6,
    color: '#343a40',
  },
  exampleQuote: {
    backgroundColor: '#f8f9fa',
    borderLeft: '3px solid #ced4da',
    padding: '4px 8px',
    fontStyle: 'italic',
    fontSize: '0.75rem',
    color: '#495057',
    marginBottom: 4,
  },
  twoColumnGrid: {
    display: 'grid',
    gridTemplateColumns: '1fr 1fr',
    gap: '1rem',
  },
  bulletList: {
    margin: 0,
    paddingLeft: '1.25rem',
    fontSize: '0.825rem',
  },
  bulletItem: {
    marginBottom: 6,
    lineHeight: 1.4,
  },
  recRow: {
    display: 'flex',
    gap: '0.75rem',
    alignItems: 'flex-start',
    padding: '0.75rem',
    border: '1px solid #e0e0e0',
    borderRadius: 6,
    marginBottom: 8,
    cursor: 'pointer',
  },
  recFixText: {
    fontSize: '0.75rem',
    color: '#0d6efd',
    marginTop: 3,
  },
  labelTitle: {
    display: 'block',
    fontSize: '0.8rem',
    fontWeight: 600,
    color: '#495057',
    marginBottom: 4,
  },
  textarea: {
    width: '100%',
    boxSizing: 'border-box',
    border: '1px solid #ced4da',
    borderRadius: 6,
    padding: '0.5rem',
    fontSize: '0.825rem',
    fontFamily: 'inherit',
    resize: 'vertical',
  },
  shimmerContainer: {
    display: 'flex',
    flexDirection: 'column',
    gap: '0.75rem',
    padding: '1.5rem',
  },
  shimmerLine: {
    height: 16,
    borderRadius: 4,
    background: 'linear-gradient(90deg, #f0f0f0 25%, #e0e0e0 50%, #f0f0f0 75%)',
    backgroundSize: '200% 100%',
    animation: 'shimmer 1.5s infinite',
  },
}

