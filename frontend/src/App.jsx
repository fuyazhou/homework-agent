import { useState, useEffect, useRef, useCallback } from 'react'
import ReactMarkdown from 'react-markdown'
import ToolActivityPanel from './ToolActivityPanel'
import { mergeToolEvent, normalizeToolEvent } from './toolActivity'

// ── Escalation Ticket Card ────────────────────────────────────────────────
const URGENCY_CONFIG = {
  high:   { label: 'HIGH',   color: '#ef4444', bg: 'rgba(239,68,68,0.12)',   icon: '🔴' },
  medium: { label: 'MEDIUM', color: '#f59e0b', bg: 'rgba(245,158,11,0.12)', icon: '🟡' },
  low:    { label: 'LOW',    color: '#22c55e', bg: 'rgba(34,197,94,0.12)',  icon: '🟢' },
}

function EscalationCard({ esc }) {
  const [expanded, setExpanded] = useState(false)
  const urgency = URGENCY_CONFIG[esc.urgency] || URGENCY_CONFIG.medium
  const profile = esc.user_profile || {}
  const steps = esc.recommended_next_steps_for_human || []
  const findings = esc.findings || []
  const toolsUsed = esc.tools_used || []
  const convSummary = esc.conversation_summary || []
  const actionsAttempted = esc.actions_attempted || []

  return (
    <div className="escalation-card">
      {/* Header */}
      <div className="esc-card-header">
        <div className="esc-card-title">
          <span className="esc-icon">🚨</span>
          <span>Human Specialist Notified</span>
        </div>
        <div className="esc-badges">
          <span className="esc-urgency-badge" style={{ background: urgency.bg, color: urgency.color, borderColor: urgency.color }}>
            {urgency.icon} {urgency.label}
          </span>
          <span className="esc-ticket-id">{esc.handoff_id}</span>
        </div>
      </div>

      {/* Queue + Summary */}
      <div className="esc-card-summary">
        <div className="esc-queue-row">
          <span className="esc-label">Assigned to</span>
          <span className="esc-queue-badge">{esc.assigned_queue || 'IT General Support'}</span>
        </div>
        {esc.user_summary && (
          <div className="esc-summary-text">{esc.user_summary}</div>
        )}
      </div>

      {/* Toggle details */}
      <button className="esc-expand-btn" onClick={() => setExpanded(e => !e)}>
        {expanded ? '▲ Hide handoff details' : '▼ View full handoff package'}
      </button>

      {expanded && (
        <div className="esc-details">

          {/* User Profile */}
          {Object.keys(profile).length > 0 && (
            <div className="esc-section">
              <div className="esc-section-title">👤 User Profile</div>
              <div className="esc-profile-grid">
                {profile.name       && <div className="esc-profile-row"><span>Name</span><span>{profile.name}</span></div>}
                {profile.email      && <div className="esc-profile-row"><span>Email</span><span>{profile.email}</span></div>}
                {profile.department && <div className="esc-profile-row"><span>Department</span><span>{profile.department}</span></div>}
                {profile.role       && <div className="esc-profile-row"><span>Role</span><span>{profile.role}</span></div>}
                {profile.location   && <div className="esc-profile-row"><span>Location</span><span>{profile.location}</span></div>}
              </div>
            </div>
          )}

          {/* Conversation summary */}
          {convSummary.length > 0 && (
            <div className="esc-section">
              <div className="esc-section-title">💬 Conversation Summary</div>
              <ul className="esc-list">
                {convSummary.map((pt, i) => <li key={i}>{pt}</li>)}
              </ul>
            </div>
          )}

          {/* Tools used */}
          {toolsUsed.length > 0 && (
            <div className="esc-section">
              <div className="esc-section-title">🛠️ Tools Used</div>
              <ul className="esc-list mono">
                {toolsUsed.map((t, i) => <li key={i}>{t}</li>)}
              </ul>
            </div>
          )}

          {/* Findings */}
          {findings.length > 0 && (
            <div className="esc-section">
              <div className="esc-section-title">🔍 Findings</div>
              <ul className="esc-list">
                {findings.map((f, i) => <li key={i}>{f}</li>)}
              </ul>
            </div>
          )}

          {/* Actions attempted */}
          {actionsAttempted.length > 0 && (
            <div className="esc-section">
              <div className="esc-section-title">⚡ Actions Attempted</div>
              <ul className="esc-list">
                {actionsAttempted.map((a, i) => <li key={i}>{a}</li>)}
              </ul>
            </div>
          )}

          {/* Why escalated */}
          {esc.why_escalated && (
            <div className="esc-section">
              <div className="esc-section-title">⚠️ Why Escalated</div>
              <div className="esc-why-text">{esc.why_escalated}</div>
            </div>
          )}

          {/* Next steps for human */}
          {steps.length > 0 && (
            <div className="esc-section">
              <div className="esc-section-title">📋 Recommended Next Steps for Specialist</div>
              <ol className="esc-list ordered">
                {steps.map((s, i) => <li key={i}>{s}</li>)}
              </ol>
            </div>
          )}

        </div>
      )}

      <div className="esc-card-footer">
        Ticket created {esc.created_at ? new Date(esc.created_at).toLocaleTimeString() : 'just now'} · You will not need to repeat yourself
      </div>
    </div>
  )
}

const API_BASE = '/api'

// ── Agent badge config ─────────────────────────────────────────────────────
const AGENT_CONFIG = {
  'Main Agent':       { icon: '🔍', color: 'account',    label: 'Main' },
  'Account Agent':    { icon: '🔐', color: 'account',    label: 'Account' },
  'Network Agent':    { icon: '🌐', color: 'network',    label: 'Network' },
  'Permission Agent': { icon: '🔑', color: 'permission', label: 'Permissions' },
  'Escalation Agent': { icon: '🚨', color: 'escalation', label: 'Escalating' },
}

// Quick prompts sourced from eval/evalset.test.json — one per eval scenario
const QUICK_PROMPTS = [
  {
    label: 'Okta Lockout',
    text: "I can't log into Okta. I keep getting an error saying my account is locked. I need to fix this urgently!",
    userId: 'u_002',
  },
  {
    label: 'VPN Disconnect',
    text: "My VPN keeps disconnecting every 10 minutes. I'm in the Chicago office.",
    userId: 'u_001',
  },
  {
    label: 'Grafana Outage?',
    text: "I just came back from vacation and Grafana is showing an error page. Is there an ongoing outage?",
    userId: 'u_007',
  },
  {
    label: 'Snowflake Access',
    text: "I need Snowflake dev access for my data project. Can you set that up?",
    userId: 'u_011',
  },
  {
    label: 'Out of Scope',
    text: "I need a new keyboard for my desk. How do I order one?",
    userId: 'u_003',
  },
]

const DEFAULT_USER_ID = 'u_001'

// ── Helpers ───────────────────────────────────────────────────────────────
function getInitials(name) {
  if (!name) return '?'
  return name.split(' ').map(n => n[0]).join('').slice(0, 2).toUpperCase()
}

function formatTime(date) {
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function formatTimestamp(value) {
  if (!value) return '—'
  return new Date(value).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

function formatDuration(durationMs) {
  if (durationMs === null || durationMs === undefined) return 'Running'
  if (durationMs < 1000) return `${durationMs} ms`
  return `${(durationMs / 1000).toFixed(2)} s`
}

function getAgentBadgeClass(agentName) {
  const cfg = AGENT_CONFIG[agentName]
  return cfg ? `msg-agent-badge ${cfg.color}` : 'msg-agent-badge'
}

function StatusDot({ services }) {
  if (!services) return <span className="info-dot yellow" />
  const degraded = services.filter(s => s.status !== 'healthy')
  if (degraded.length === 0) return <span className="info-dot green" />
  return <span className="info-dot yellow" />
}

// ── Main App ──────────────────────────────────────────────────────────────
export default function App() {
  const [users, setUsers] = useState([])
  const [selectedUserId, setSelectedUserId] = useState(DEFAULT_USER_ID)
  const [selectedUser, setSelectedUser] = useState(null)
  const [messages, setMessages] = useState([])
  const [inputText, setInputText] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [sessionId, setSessionId] = useState('')
  const [caseId, setCaseId] = useState('')
  const [currentAgent, setCurrentAgent] = useState('Main Agent')
  const [systemStatus, setSystemStatus] = useState(null)
  const [phoenixUrl, setPhoenixUrl] = useState(null)
  const [showTools, setShowTools] = useState({})  // messageId -> bool
  const [streamingMsgId, setStreamingMsgId] = useState(null)

  const messagesEndRef = useRef(null)
  const inputRef = useRef(null)
  const abortRef = useRef(null)

  // ── Load users and status ────────────────────────────────────────────
  useEffect(() => {
    fetch(`${API_BASE}/users`)
      .then(r => r.json())
      .then(d => setUsers(d.users || []))
      .catch(() => {})

    fetch(`${API_BASE}/health`)
      .then(r => r.json())
      .then(d => {
        if (d.phoenix_url) setPhoenixUrl(d.phoenix_url)
      })
      .catch(() => {})
  }, [])

  // ── Auto-scroll ──────────────────────────────────────────────────────
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  // ── User selection ───────────────────────────────────────────────────
  useEffect(() => {
    if (!selectedUserId) { setSelectedUser(null); return }
    const u = users.find(u => u.user_id === selectedUserId)
    setSelectedUser(u || null)
  }, [selectedUserId, users])

  const fetchSessionTimeline = useCallback(async (targetSessionId, assistantMsgId) => {
    if (!targetSessionId || !assistantMsgId) return
    try {
      const resp = await fetch(`${API_BASE}/session/${targetSessionId}/timeline`)
      if (!resp.ok) return
      const data = await resp.json()
      const toolEvents = data.tool_events || []
      setMessages(prev => prev.map(msg => {
        if (msg.id !== assistantMsgId || !msg.tools?.length) return msg
        const tools = msg.tools.map(tool => {
          const matched = toolEvents.find(event => event.tool_call_id === tool.toolCallId)
          if (!matched) return tool
          return mergeToolEvent(tool, matched)
        })
        return { ...msg, tools }
      }))
    } catch {
      // Timeline refresh is best-effort; streaming state is the primary source.
    }
  }, [])

  // ── Send message ─────────────────────────────────────────────────────
  const sendMessage = useCallback(async (text, overrideUserId) => {
    if (!text.trim() || isLoading) return
    const effectiveUserId = overrideUserId || selectedUserId
    const effectiveUser = overrideUserId ? users.find(u => u.user_id === overrideUserId) : selectedUser

    const userMsg = {
      id: `user_${Date.now()}`,
      role: 'user',
      content: text.trim(),
      time: new Date(),
      tools: [],
    }
    setMessages(prev => [...prev, userMsg])
    setInputText('')
    setIsLoading(true)

    // Streaming assistant placeholder
    const assistantMsgId = `asst_${Date.now()}`
    setStreamingMsgId(assistantMsgId)
    setMessages(prev => [...prev, {
      id: assistantMsgId,
      role: 'assistant',
      content: '',
      agentName: currentAgent,
      time: new Date(),
      tools: [],
      streaming: true,
    }])

    try {
      const controller = new AbortController()
      abortRef.current = controller

      const resp = await fetch(`${API_BASE}/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message: text.trim(),
          session_id: sessionId || undefined,
          user_id: effectiveUserId || undefined,
          user_email: effectiveUser?.email || undefined,
        }),
        signal: controller.signal,
      })

      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)

      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          const raw = line.slice(6).trim()
          if (!raw) continue

          try {
            const evt = JSON.parse(raw)
            handleStreamEvent(evt, assistantMsgId)
          } catch {}
        }
      }
    } catch (err) {
      if (err.name !== 'AbortError') {
        setMessages(prev => prev.map(m =>
          m.id === assistantMsgId
            ? { ...m, streaming: false, error: true, content: 'Sorry, something went wrong. Please try again.' }
            : m
        ))
      }
    } finally {
      setIsLoading(false)
      setStreamingMsgId(null)
      setMessages(prev => prev.map(m =>
        m.id === assistantMsgId ? { ...m, streaming: false } : m
      ))
      inputRef.current?.focus()
    }
  }, [isLoading, sessionId, selectedUserId, selectedUser, users, currentAgent, fetchSessionTimeline])

  const handleStreamEvent = useCallback((evt, assistantMsgId) => {
    switch (evt.type) {
      case 'session':
        if (evt.session_id) {
          setSessionId(evt.session_id)
          fetchSessionTimeline(evt.session_id, assistantMsgId)
        }
        if (evt.case_id) setCaseId(evt.case_id)
        break

      case 'agent_change':
        setCurrentAgent(evt.agent)
        setMessages(prev => prev.map(m =>
          m.id === assistantMsgId ? { ...m, agentName: evt.agent } : m
        ))
        // Insert agent change indicator
        setMessages(prev => {
          const idx = prev.findIndex(m => m.id === assistantMsgId)
          if (idx > 0 && prev[idx - 1]?.agentName !== evt.agent) {
            const changeMsg = {
              id: `change_${Date.now()}`,
              role: 'agent_change',
              fromAgent: prev[idx]?.agentName || 'Main Agent',
              toAgent: evt.agent,
              time: new Date(),
            }
            const newMsgs = [...prev]
            newMsgs.splice(idx, 0, changeMsg)
            return newMsgs
          }
          return prev
        })
        break

      case 'thinking':
        setMessages(prev => prev.map(m =>
          m.id === assistantMsgId
            ? {
                ...m,
                thinkingAgent: evt.agent,
                thinkingContent: (m.thinkingContent || '') + evt.content,
              }
            : m
        ))
        break

      case 'token':
        setMessages(prev => prev.map(m =>
          m.id === assistantMsgId
            ? {
                ...m,
                content: m.content + evt.content,
                agentName: evt.agent || m.agentName,
                thinkingContent: undefined,
                thinkingAgent: undefined,
              }
            : m
        ))
        break

      case 'tool_call':
        setMessages(prev => prev.map(m =>
          m.id === assistantMsgId
            ? {
                ...m,
                tools: [
                  ...(m.tools || []),
                  {
                    ...normalizeToolEvent(evt),
                  },
                ],
              }
            : m
        ))
        break

      case 'tool_result':
        setMessages(prev => prev.map(m =>
          m.id === assistantMsgId
            ? {
                ...m,
                tools: (m.tools || []).map(tool =>
                  tool.toolCallId === evt.tool_call_id
                    ? mergeToolEvent(tool, evt)
                    : tool
                ),
              }
            : m
        ))
        break

      case 'escalation':
        // Attach the structured handoff data to the current assistant message
        setMessages(prev => prev.map(m =>
          m.id === assistantMsgId
            ? { ...m, escalation: evt }
            : m
        ))
        break

      case 'guardrail':
        // Replace the empty assistant bubble with the safe fallback message
        setMessages(prev => prev.map(m =>
          m.id === assistantMsgId
            ? {
                ...m,
                content: evt.message || m.content,
                guardrail: { stage: evt.stage, action: evt.action, reason: evt.reason },
              }
            : m
        ))
        break

      case 'done':
        setCurrentAgent(evt.agent || 'Main Agent')
        fetchSessionTimeline(evt.session_id || sessionId, assistantMsgId)
        break
    }
  }, [fetchSessionTimeline, sessionId])

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      sendMessage(inputText)
    }
  }

  const newSession = () => {
    setSessionId('')
    setCaseId('')
    setMessages([])
    setCurrentAgent('Main Agent')
    inputRef.current?.focus()
  }

  const toggleTools = (msgId) => {
    setShowTools(prev => ({ ...prev, [msgId]: !prev[msgId] }))
  }

  // ── Render helpers ────────────────────────────────────────────────────
  const renderMessage = (msg) => {
    if (msg.role === 'agent_change') {
      const fromCfg = AGENT_CONFIG[msg.fromAgent] || { label: msg.fromAgent }
      const toCfg = AGENT_CONFIG[msg.toAgent] || { label: msg.toAgent, icon: '🤖' }
      return (
        <div key={msg.id} className="agent-change-pill">
          <span>{fromCfg.label}</span>
          <span className="agent-change-arrow">→</span>
          <span>{toCfg.icon} {toCfg.label}</span>
        </div>
      )
    }

    const isUser = msg.role === 'user'
    const agentCfg = AGENT_CONFIG[msg.agentName] || { icon: '🤖', label: msg.agentName }
    const isEscalation = msg.agentName === 'Escalation Agent'
    const hasTools = msg.tools && msg.tools.length > 0

    return (
      <div key={msg.id} className={`message ${isUser ? 'user' : 'assistant'}`}>
        <div className="msg-avatar">
          {isUser
            ? (selectedUser ? getInitials(selectedUser.full_name) : '👤')
            : agentCfg.icon
          }
        </div>
        <div className="msg-content-wrap">
          <div className="msg-meta">
            <span className="msg-author">
              {isUser ? (selectedUser?.full_name || 'You') : 'IT Support Agent'}
            </span>
            {!isUser && msg.agentName && (
              <span className={getAgentBadgeClass(msg.agentName)}>
                {agentCfg.label}
              </span>
            )}
            <span className="msg-time">{formatTime(msg.time)}</span>
          </div>

          {isUser ? (
            <div className="msg-bubble">{msg.content}</div>
          ) : (
            <>
              {msg.escalation && (
                <EscalationCard esc={msg.escalation} />
              )}
              {msg.guardrail && (
                <div className="guardrail-badge">
                  🛡️ {msg.guardrail.stage === 'input' ? 'Input policy' : 'Output policy'} · {msg.guardrail.reason}
                </div>
              )}
              <div className="msg-bubble">
                {msg.content ? (
                  <>
                    <ReactMarkdown>{msg.content}</ReactMarkdown>
                    {msg.streaming && <span className="streaming-cursor" />}
                  </>
                ) : (
                  msg.streaming && (
                    <div className="typing-dots">
                      <div className="typing-dot" />
                      <div className="typing-dot" />
                      <div className="typing-dot" />
                    </div>
                  )
                )}
                {msg.streaming && msg.thinkingContent && (
                  <div className="thinking-stream">
                    <span className="thinking-agent-label">
                      {(AGENT_CONFIG[msg.thinkingAgent] || {}).icon || '🤖'}{' '}
                      {msg.thinkingAgent || 'Agent'} thinking…
                    </span>
                    <span className="thinking-text">{msg.thinkingContent}</span>
                  </div>
                )}
                {msg.error && <div className="error-msg">{msg.content}</div>}
              </div>
            </>
          )}

          {/* Tool Activity */}
          {hasTools && (
            <ToolActivityPanel
              tools={msg.tools}
              expanded={!!showTools[msg.id]}
              onToggle={() => toggleTools(msg.id)}
            />
          )}
        </div>
      </div>
    )
  }

  const activeAgentCfg = AGENT_CONFIG[currentAgent] || { icon: '🤖', label: currentAgent }

  return (
    <div className="app-layout">
      {/* Background decoration */}
      <div className="bg-decoration bg-circle-1" />
      <div className="bg-decoration bg-circle-2" />

      {/* ── Sidebar ── */}
      <aside className="sidebar">
        <div className="sidebar-header">
          <div className="logo">
            <div className="logo-icon">🛡️</div>
            <span className="logo-text">IT Support</span>
          </div>
          <div className="logo-sub">AI-Powered Helpdesk Agent</div>
        </div>

        {/* User Selector */}
        <div className="user-selector">
          <div className="user-selector-label">Demo Employee</div>
          <select
            id="user-select"
            className="user-select"
            value={selectedUserId}
            onChange={e => setSelectedUserId(e.target.value)}
          >
            <option value="">— Select an employee —</option>
            {users.map(u => (
              <option key={u.user_id} value={u.user_id}>
                {u.full_name} ({u.department.replace(/_/g,' ')})
              </option>
            ))}
          </select>

          {selectedUser && (
            <div className="user-card">
              <div className="user-avatar">{getInitials(selectedUser.full_name)}</div>
              <div className="user-info">
                <div className="user-name">{selectedUser.full_name}</div>
                <div className="user-meta">{selectedUser.role} · {selectedUser.location}</div>
              </div>
              <span className={`user-status-badge status-${
                selectedUser.okta_status === 'ACTIVE' ? 'active' :
                selectedUser.okta_status === 'LOCKED_OUT' ? 'locked' : 'expired'
              }`}>
                {selectedUser.okta_status === 'ACTIVE' ? 'Active' :
                 selectedUser.okta_status === 'LOCKED_OUT' ? 'Locked' : 'Expired'}
              </span>
            </div>
          )}
        </div>

        {/* Agent Info */}
        <div className="sidebar-info">
          <div className="sidebar-info-label">Current Agent</div>
          <div className="info-item">
            <span className="info-icon">{activeAgentCfg.icon}</span>
            <span>{currentAgent}</span>
          </div>
          {sessionId && (
            <div className="info-item">
              <span className="info-icon">🔗</span>
              <span style={{ fontFamily: 'monospace', fontSize: '10px', color: 'var(--text-muted)' }}>
                {sessionId.slice(0, 20)}…
              </span>
            </div>
          )}
          {caseId && (
            <div className="info-item">
              <span className="info-icon">📋</span>
              <span style={{ fontFamily: 'monospace', fontSize: '10px', color: 'var(--text-muted)' }}>
                {caseId}
              </span>
            </div>
          )}
        </div>

        {/* System Status */}
        <div className="sidebar-info">
          <div className="sidebar-info-label">Service Status</div>
          {[
            { name: 'Okta SSO', dot: 'green' },
            { name: 'VPN (Chicago)', dot: 'yellow' },
            { name: 'Snowflake', dot: 'green' },
            { name: 'Grafana', dot: 'green' },
          ].map(s => (
            <div key={s.name} className="info-item">
              <span className={`info-dot ${s.dot}`} />
              <span>{s.name}</span>
            </div>
          ))}
        </div>

        {/* Phoenix Tracing */}
        {phoenixUrl && (
          <div className="phoenix-link">
            <a href={phoenixUrl} target="_blank" rel="noopener noreferrer" className="phoenix-btn">
              <span>🔭</span>
              <span>Open Phoenix Traces</span>
              <span style={{ marginLeft: 'auto', fontSize: '9px' }}>↗</span>
            </a>
          </div>
        )}

        <div className="sidebar-footer">
          IT Support Agent v1.0 · Powered by OpenAI
        </div>
      </aside>

      {/* ── Main Chat ── */}
      <main className="main-area">
        {/* Header */}
        <header className="chat-header">
          <div className="agent-indicator">
            <div className={`agent-orb ${isLoading ? 'thinking' : ''}`}>
              {activeAgentCfg.icon}
            </div>
            <div>
              <div className="agent-title">{currentAgent}</div>
              <div className="agent-subtitle">
                {isLoading ? 'Investigating your issue…' : 'Ready to help'}
              </div>
            </div>
          </div>

          <div className="header-actions">
            {sessionId && (
              <div className="session-meta">
                Session active
              </div>
            )}
            <button
              id="new-session-btn"
              className="new-session-btn"
              onClick={newSession}
              title="Start a new session"
            >
              ＋ New Session
            </button>
          </div>
        </header>

        {/* Messages */}
        {messages.length === 0 ? (
          <div className="welcome-screen">
            <div className="welcome-orb">🛡️</div>
            <h1 className="welcome-title">How can I help you today?</h1>
            <p className="welcome-subtitle">
              I'm your AI IT support specialist. Describe your issue and I'll investigate,
              diagnose, and resolve it — no ticket queue needed.
            </p>
            <div className="quick-prompts">
              {QUICK_PROMPTS.map((p, i) => (
                <button
                  key={i}
                  id={`quick-prompt-${i}`}
                  className="quick-prompt-btn"
                  onClick={() => {
                    setSelectedUserId(p.userId)
                    sendMessage(p.text, p.userId)
                  }}
                >
                  <span className="quick-prompt-label">{p.label}</span>
                  <span className="quick-prompt-text">
                    {p.text.length > 72 ? p.text.slice(0, 72) + '…' : p.text}
                  </span>
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="messages-container" id="messages-container">
            {messages.map(renderMessage)}
            {isLoading && streamingMsgId === null && (
              <div className="typing-indicator">
                <div style={{ width: 32, height: 32, borderRadius: '50%',
                  background: 'linear-gradient(135deg, var(--accent), var(--purple))',
                  display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 14 }}>
                  {activeAgentCfg.icon}
                </div>
                <div className="typing-dots">
                  <div className="typing-dot" />
                  <div className="typing-dot" />
                  <div className="typing-dot" />
                </div>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>
        )}

        {/* Input */}
        <div className="input-area">
          <div className="input-wrapper">
            <textarea
              ref={inputRef}
              id="message-input"
              className="msg-input"
              placeholder={
                isLoading
                  ? 'Agent is responding…'
                  : selectedUser
                  ? `Describe your IT issue, ${selectedUser.full_name.split(' ')[0]}…`
                  : 'Select an employee above, then describe your IT issue…'
              }
              value={inputText}
              onChange={e => setInputText(e.target.value)}
              onKeyDown={handleKeyDown}
              rows={1}
              disabled={isLoading}
              onInput={e => {
                e.target.style.height = 'auto'
                e.target.style.height = Math.min(e.target.scrollHeight, 160) + 'px'
              }}
            />
            <button
              id="send-btn"
              className={`send-btn ${isLoading ? 'loading' : ''}`}
              onClick={() => sendMessage(inputText)}
              disabled={isLoading || !inputText.trim()}
            >
              {isLoading ? <div className="spinner" /> : '↑'}
            </button>
          </div>
          <div className="input-hint">
            Press Enter to send · Shift+Enter for new line · Agent uses real tool calls to investigate
          </div>
        </div>
      </main>
    </div>
  )
}
