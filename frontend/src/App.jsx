import { useState, useEffect, useRef, useCallback } from 'react'
import ReactMarkdown from 'react-markdown'

const API_BASE = '/api'

// ── Agent badge config ─────────────────────────────────────────────────────
const AGENT_CONFIG = {
  'Triage Agent':     { icon: '🔍', color: 'account',    label: 'Triage' },
  'Account Agent':    { icon: '🔐', color: 'account',    label: 'Account' },
  'Network Agent':    { icon: '🌐', color: 'network',    label: 'Network' },
  'Permission Agent': { icon: '🔑', color: 'permission', label: 'Permissions' },
  'Escalation Agent': { icon: '🚨', color: 'escalation', label: 'Escalating' },
}

const TOOL_ICONS = {
  tool_search_kb:                  { icon: '📚', label: 'Searching KB' },
  tool_check_system_status:        { icon: '💻', label: 'Checking Status' },
  tool_lookup_user:                { icon: '👤', label: 'Looking Up User' },
  tool_get_user_access:            { icon: '🔑', label: 'Checking Access' },
  tool_search_resolution_history:  { icon: '🗂', label: 'Checking History' },
  tool_execute_action:             { icon: '⚡', label: 'Executing Action' },
}

const QUICK_PROMPTS = [
  "I can't log into Okta. I reset my password but it still doesn't work. I have a client meeting in 30 minutes.",
  "My VPN keeps disconnecting every 10-15 minutes. I'm working remotely from Chicago.",
  "I just joined the Data Engineering team and need access to Snowflake.",
  "I got a new phone and can't get my MFA push notifications anymore.",
  "Multiple teammates in our Chicago office are experiencing VPN issues today.",
]

// ── Helpers ───────────────────────────────────────────────────────────────
function getInitials(name) {
  if (!name) return '?'
  return name.split(' ').map(n => n[0]).join('').slice(0, 2).toUpperCase()
}

function formatTime(date) {
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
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
  const [selectedUserId, setSelectedUserId] = useState('')
  const [selectedUser, setSelectedUser] = useState(null)
  const [messages, setMessages] = useState([])
  const [inputText, setInputText] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [sessionId, setSessionId] = useState(() => localStorage.getItem('it_session_id') || '')
  const [caseId, setCaseId] = useState('')
  const [currentAgent, setCurrentAgent] = useState('Triage Agent')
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

  // ── Send message ─────────────────────────────────────────────────────
  const sendMessage = useCallback(async (text) => {
    if (!text.trim() || isLoading) return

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
          user_id: selectedUserId || undefined,
          user_email: selectedUser?.email || undefined,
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
  }, [isLoading, sessionId, selectedUserId, selectedUser, currentAgent])

  const handleStreamEvent = (evt, assistantMsgId) => {
    switch (evt.type) {
      case 'session':
        if (evt.session_id) {
          setSessionId(evt.session_id)
          localStorage.setItem('it_session_id', evt.session_id)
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
              fromAgent: prev[idx]?.agentName || 'Triage Agent',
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

      case 'token':
        setMessages(prev => prev.map(m =>
          m.id === assistantMsgId
            ? { ...m, content: m.content + evt.content, agentName: evt.agent || m.agentName }
            : m
        ))
        break

      case 'tool_call':
        setMessages(prev => prev.map(m =>
          m.id === assistantMsgId
            ? { ...m, tools: [...(m.tools || []), { name: evt.tool, agent: evt.agent, input: evt.input }] }
            : m
        ))
        break

      case 'done':
        setCurrentAgent(evt.agent || 'Triage Agent')
        break
    }
  }

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      sendMessage(inputText)
    }
  }

  const newSession = () => {
    localStorage.removeItem('it_session_id')
    setSessionId('')
    setCaseId('')
    setMessages([])
    setCurrentAgent('Triage Agent')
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
              {isEscalation && msg.content && (
                <div className="escalation-banner">
                  <div className="escalation-banner-header">
                    🚨 Escalating to Human IT Specialist
                  </div>
                  <div className="escalation-banner-body">
                    A specialist has been notified with full context of our investigation.
                    You won't need to repeat yourself.
                  </div>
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
                {msg.error && <div className="error-msg">{msg.content}</div>}
              </div>
            </>
          )}

          {/* Tool Activity */}
          {hasTools && (
            <div className="tool-activity">
              <div
                className="tool-activity-toggle"
                onClick={() => toggleTools(msg.id)}
              >
                <span>⚙</span>
                <span>{msg.tools.length} tool call{msg.tools.length > 1 ? 's' : ''}</span>
                <span>{showTools[msg.id] ? '▲' : '▼'}</span>
              </div>
              {showTools[msg.id] && (
                <div className="tool-chips">
                  {msg.tools.map((t, i) => {
                    const tc = TOOL_ICONS[t.name] || { icon: '🔧', label: t.name }
                    return (
                      <div key={i} className="tool-chip">
                        <span className="tool-chip-icon">{tc.icon}</span>
                        <span>{tc.label}</span>
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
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
                  onClick={() => sendMessage(p)}
                >
                  {p.length > 60 ? p.slice(0, 60) + '…' : p}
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
