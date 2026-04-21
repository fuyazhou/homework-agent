const TOOL_NAME_META = {
  consult_account_agent: { kind: 'agent_handoff', icon: '🔐', label: 'Account Specialist', tone: 'account' },
  consult_network_agent: { kind: 'agent_handoff', icon: '🌐', label: 'Network Specialist', tone: 'network' },
  consult_permission_agent: { kind: 'agent_handoff', icon: '🔑', label: 'Permissions Specialist', tone: 'permission' },
  consult_escalation_agent: { kind: 'agent_handoff', icon: '🚨', label: 'Escalation Specialist', tone: 'escalation' },
  tool_search_kb: { kind: 'knowledge_search', icon: '📚', label: 'Knowledge Base Search', tone: 'knowledge' },
  tool_search_resolution_history: { kind: 'history_search', icon: '🗂', label: 'Resolution History Search', tone: 'history' },
  tool_check_system_status: { kind: 'status_check', icon: '💻', label: 'System Status Check', tone: 'status' },
  tool_lookup_user: { kind: 'user_lookup', icon: '👤', label: 'User Directory Lookup', tone: 'lookup' },
  tool_get_user_access: { kind: 'access_lookup', icon: '🔑', label: 'Access Lookup', tone: 'access' },
  tool_execute_action: { kind: 'action', icon: '⚡', label: 'Action Execution', tone: 'action' },
}

const TOOL_KIND_META = {
  agent_handoff: { icon: '🧭', tone: 'handoff', badge: 'Agent Handoff' },
  knowledge_search: { icon: '📚', tone: 'knowledge', badge: 'Knowledge' },
  history_search: { icon: '🗂', tone: 'history', badge: 'History' },
  status_check: { icon: '💻', tone: 'status', badge: 'Status' },
  user_lookup: { icon: '👤', tone: 'lookup', badge: 'User' },
  access_lookup: { icon: '🔑', tone: 'access', badge: 'Access' },
  action: { icon: '⚡', tone: 'action', badge: 'Action' },
  tool: { icon: '🔧', tone: 'generic', badge: 'Tool' },
}

function parseMaybeJson(value) {
  if (!value || typeof value !== 'string') return null
  try {
    return JSON.parse(value)
  } catch {
    return null
  }
}

function titleizeToolName(name) {
  return (name || 'Tool')
    .replace(/^tool_/, '')
    .replace(/^consult_/, '')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, char => char.toUpperCase())
}

export function getToolVisual(tool) {
  const byName = TOOL_NAME_META[tool.name] || {}
  const byKind = TOOL_KIND_META[tool.kind] || TOOL_KIND_META.tool
  return {
    icon: byName.icon || byKind.icon,
    label: tool.displayLabel || byName.label || titleizeToolName(tool.name),
    tone: byName.tone || byKind.tone,
    badge: byKind.badge,
  }
}

export function normalizeToolEvent(tool) {
  const summary = tool.summary || parseMaybeJson(tool.summary_json)
  const byName = TOOL_NAME_META[tool.name] || {}
  const kind = tool.kind || byName.kind || 'tool'

  return {
    toolCallId: tool.toolCallId || tool.tool_call_id,
    name: tool.name || tool.tool,
    agent: tool.agent,
    input: tool.input,
    status: tool.status || 'started',
    startedAt: tool.startedAt || tool.started_at,
    endedAt: tool.endedAt || tool.ended_at || null,
    durationMs: tool.durationMs ?? tool.duration_ms ?? null,
    outputPreview: tool.outputPreview || tool.output_preview || '',
    sequence: tool.sequence,
    kind,
    displayLabel: tool.displayLabel || tool.display_label,
    parentToolCallId: tool.parentToolCallId || tool.parent_tool_call_id || null,
    scopeAgent: tool.scopeAgent || tool.scope_agent || tool.agent || null,
    summary,
  }
}

export function mergeToolEvent(current, patch) {
  return normalizeToolEvent({ ...current, ...patch })
}

export function buildToolTree(tools) {
  const normalized = tools
    .map(normalizeToolEvent)
    .sort((a, b) => (a.sequence || 0) - (b.sequence || 0))

  const nodes = normalized.map(tool => ({ ...tool, children: [] }))
  const byId = new Map(nodes.map(node => [node.toolCallId, node]))
  const roots = []

  for (const node of nodes) {
    if (node.parentToolCallId && byId.has(node.parentToolCallId)) {
      byId.get(node.parentToolCallId).children.push(node)
    } else {
      roots.push(node)
    }
  }

  return roots
}
