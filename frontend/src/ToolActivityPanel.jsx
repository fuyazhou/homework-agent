import { buildToolTree, getToolVisual } from './toolActivity'

function MetaPills({ meta }) {
  if (!meta || typeof meta !== 'object') return null

  const entries = Object.entries(meta).flatMap(([key, value]) => {
    if (value === null || value === undefined || value === '' || value === false) return []
    if (Array.isArray(value)) {
      if (value.length === 0) return []
      return [[key, value.join(', ')]]
    }
    return [[key, String(value)]]
  })

  if (!entries.length) return null

  return (
    <div className="tool-summary-meta">
      {entries.map(([key, value]) => (
        <span key={`${key}-${value}`} className="tool-meta-pill">
          {key}: {value}
        </span>
      ))}
    </div>
  )
}

function SummaryCard({ summary }) {
  if (!summary) return null

  return (
    <div className="tool-summary-card">
      {summary.headline && <div className="tool-summary-headline">{summary.headline}</div>}
      {summary.items?.length > 0 && (
        <div className="tool-summary-items">
          {summary.items.map((item, index) => (
            <div key={`${item}-${index}`} className="tool-summary-item">{item}</div>
          ))}
        </div>
      )}
      <MetaPills meta={summary.meta} />
    </div>
  )
}

function RawDetails({ tool }) {
  return (
    <details className="tool-raw-details">
      <summary>Raw request and response</summary>
      <div className="tool-raw-grid">
        <div className="tool-timeline-section">
          <span className="tool-section-label">Input</span>
          <code>{tool.input || '—'}</code>
        </div>
        <div className="tool-timeline-section">
          <span className="tool-section-label">Output</span>
          <code>{tool.outputPreview || 'Pending...'}</code>
        </div>
      </div>
    </details>
  )
}

function ToolNode({ tool, depth = 0 }) {
  const visual = getToolVisual(tool)
  const isHandoff = tool.kind === 'agent_handoff'

  if (isHandoff) {
    return (
      <section className={`tool-group-card status-${tool.status || 'started'} tone-${visual.tone}`} data-depth={depth}>
        <div className="tool-group-header">
          <div className="tool-group-title">
            <span className="tool-chip-icon">{visual.icon}</span>
            <div>
              <div className="tool-group-label">{visual.label}</div>
              <div className="tool-group-subtitle">{tool.scopeAgent || tool.agent}</div>
            </div>
          </div>
          <div className="tool-timeline-badges">
            <span className="tool-kind-badge">{visual.badge}</span>
            <span className="tool-status-badge">{tool.status || 'started'}</span>
            <span className="tool-duration">{tool.durationMs === null || tool.durationMs === undefined ? 'Running' : tool.durationMs < 1000 ? `${tool.durationMs} ms` : `${(tool.durationMs / 1000).toFixed(2)} s`}</span>
          </div>
        </div>
        <SummaryCard summary={tool.summary} />
        <RawDetails tool={tool} />
        {tool.children?.length > 0 && (
          <div className="tool-group-children">
            {tool.children.map(child => (
              <ToolNode key={child.toolCallId} tool={child} depth={depth + 1} />
            ))}
          </div>
        )}
      </section>
    )
  }

  return (
    <div className={`tool-timeline-item status-${tool.status || 'started'} tone-${visual.tone}`} data-depth={depth}>
      <div className="tool-timeline-header">
        <div className="tool-timeline-title">
          <span className="tool-chip-icon">{visual.icon}</span>
          <span>{visual.label}</span>
        </div>
        <div className="tool-timeline-badges">
          <span className="tool-kind-badge">{visual.badge}</span>
          <span className="tool-status-badge">{tool.status || 'started'}</span>
        </div>
      </div>
      <div className="tool-timeline-meta">
        <span>{tool.scopeAgent || tool.agent}</span>
        <span>{tool.startedAt ? `Start ${new Date(tool.startedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}` : 'Start —'}</span>
        <span>{tool.endedAt ? `End ${new Date(tool.endedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}` : 'End —'}</span>
      </div>
      <SummaryCard summary={tool.summary} />
      <RawDetails tool={tool} />
      {tool.children?.length > 0 && (
        <div className="tool-group-children">
          {tool.children.map(child => (
            <ToolNode key={child.toolCallId} tool={child} depth={depth + 1} />
          ))}
        </div>
      )}
    </div>
  )
}

export default function ToolActivityPanel({ tools, expanded, onToggle }) {
  if (!tools?.length) return null

  const roots = buildToolTree(tools)
  const handoffs = roots.filter(tool => tool.kind === 'agent_handoff')
  const standalone = roots.filter(tool => tool.kind !== 'agent_handoff')

  return (
    <div className="tool-activity">
      <div className="tool-activity-toggle" onClick={onToggle}>
        <span>⚙</span>
        <span>{tools.length} tool call{tools.length > 1 ? 's' : ''}</span>
        <span>{expanded ? '▲' : '▼'}</span>
      </div>

      {expanded && (
        <div className="tool-timeline">
          {standalone.length > 0 && (
            <section className="tool-inline-section">
              <div className="tool-inline-heading">Main Agent checks</div>
              <div className="tool-inline-list">
                {standalone.map(tool => (
                  <ToolNode key={tool.toolCallId} tool={tool} />
                ))}
              </div>
            </section>
          )}

          {handoffs.map(tool => (
            <ToolNode key={tool.toolCallId} tool={tool} />
          ))}
        </div>
      )}
    </div>
  )
}
