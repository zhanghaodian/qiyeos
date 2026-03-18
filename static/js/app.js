const { createApp, ref, reactive, computed, watch, onMounted, nextTick } = Vue;
const { createRouter, createWebHashHistory } = VueRouter;

/* ── Markdown renderer (lightweight) ── */
function renderMd(text) {
  if (!text) return '';
  return text
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/^### (.+)$/gm, '<h3>$1</h3>')
    .replace(/^## (.+)$/gm, '<h2>$1</h2>')
    .replace(/^---$/gm, '<hr>')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/`(.+?)`/g, '<code>$1</code>')
    .replace(/^[>] ?(.+)$/gm, '<blockquote>$1</blockquote>')
    .replace(/^[-*] (.+)$/gm, '<li>$1</li>')
    .replace(/(<li>.*<\/li>)/gs, '<ul>$1</ul>')
    .replace(/<\/ul>\s*<ul>/g, '')
    .replace(/\n/g, '<br>');
}

function fmtNum(n) {
  if (n >= 1e6) return (n / 1e6).toFixed(1) + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(1) + 'K';
  return String(n);
}

/* ── Agent profile config (icon, description, examples per role) ── */
const AGENT_PROFILES = {
  '': {
    icon: '🤖',
    title: 'QiyeOS Master',
    desc: '企业级多Agent系统，支持任务自动分解、团队协作与共享记忆',
    examples: [
      '分析近7天退款到账延迟的断点环节',
      '生成本周销售数据报告',
      '监控品牌在社交平台的舆情',
      '今天AI领域有什么新闻',
    ],
  },
  'analyst': {
    icon: '📊',
    title: 'AI 经营分析师',
    desc: '跨域数据分析、经营风险识别与决策建议',
    examples: [
      '分析本月各渠道营收占比',
      '对比上季度和本季度的关键指标变化',
      '识别当前经营中的主要风险点',
      '给出降本增效的具体建议',
    ],
  },
  'customer_service': {
    icon: '💬',
    title: 'AI 客服代表',
    desc: '处理客户咨询、投诉和售后问题',
    examples: [
      '查看最近的退款投诉工单',
      '帮客户催一下物流进度',
      '统计本周客户满意度',
      '处理一个配送延迟的投诉',
    ],
  },
  'sales': {
    icon: '💰',
    title: 'AI 销售分析师',
    desc: '销售数据分析、线索评分与趋势洞察',
    examples: [
      '分析本月销售漏斗转化率',
      '评估最近一批销售线索质量',
      '对比各产品线营收趋势',
      '哪些客户的复购率最高',
    ],
  },
  'sentiment': {
    icon: '📡',
    title: 'AI 舆情分析师',
    desc: '品牌舆情监控、负面预警与情感分析',
    examples: [
      '监控品牌在微博上的最新舆情',
      '分析最近的负面评价来源',
      '品牌在各平台的正面提及率如何',
      '有没有需要紧急处理的舆情事件',
    ],
  },
};

/* ── Resolve agent profile by agent_id or role ── */
function getAgentProfile(agentId, agents) {
  if (!agentId) return AGENT_PROFILES[''];
  const agent = agents.find(a => a.agent_id === agentId);
  if (!agent) return AGENT_PROFILES[''];
  // Try matching by role name
  const roleKey = Object.keys(AGENT_PROFILES).find(k => k && agent.role?.includes(k));
  if (roleKey) return AGENT_PROFILES[roleKey];
  // Custom agent fallback
  return {
    icon: '🧩',
    title: agent.name,
    desc: agent.description || agent.role || '自定义 Agent',
    examples: [
      '你好，请介绍一下你能做什么',
      '帮我处理一个任务',
    ],
  };
}

/* ── Global Chat Store (per-agent message history) ── */
const chatStore = reactive({
  messagesByAgent: {},   // { agentId: [messages] }
  loading: false,
  selectedAgent: '',
});

/* Get current agent's messages */
function getCurrentMessages() {
  const key = chatStore.selectedAgent || '__master__';
  if (!chatStore.messagesByAgent[key]) {
    chatStore.messagesByAgent[key] = [];
  }
  return chatStore.messagesByAgent[key];
}

/* ── Global Agent list store ── */
const agentListStore = reactive({
  agents: [],
  loaded: false,
});

async function refreshAgentList() {
  try {
    agentListStore.agents = await fetch('/api/agents').then(r => r.json());
    agentListStore.loaded = true;
  } catch (e) { /* ignore */ }
}


/* ── Chat Page Component ── */
const ChatPage = {
  template: `
    <div class="chat-page">
      <div class="chat-header">
        <div class="chat-header-left">
          <span class="chat-header-icon">{{ currentProfile.icon }}</span>
          <div>
            <h2 class="chat-header-title">{{ currentProfile.title }}</h2>
            <span class="chat-header-desc">{{ currentProfile.desc }}</span>
          </div>
        </div>
        <select class="chat-agent-select" v-model="chatStore.selectedAgent">
          <option value="">Master (自动分发)</option>
          <option v-for="a in availableAgents" :key="a.agent_id" :value="a.agent_id">
            {{ a.name }}{{ a.is_custom ? ' *' : '' }}
          </option>
        </select>
      </div>

      <div class="chat-messages" ref="chatBox">
        <!-- Welcome -->
        <div v-if="messages.length === 0 && !chatStore.loading" class="chat-welcome">
          <div class="logo-big">{{ currentProfile.icon }}</div>
          <h2>{{ currentProfile.title }}</h2>
          <p>{{ currentProfile.desc }}</p>
          <div class="quick-actions">
            <button class="quick-btn" v-for="ex in currentProfile.examples" @click="sendQuick(ex)">{{ ex }}</button>
          </div>
        </div>

        <!-- Messages -->
        <template v-for="(msg, i) in messages" :key="i">
          <div :class="['msg-group', msg.role]">
            <div class="msg-bubble">
              <div v-if="msg.role === 'assistant'" class="md-render" v-html="renderMd(msg.content)"></div>
              <template v-else>{{ msg.content }}</template>
            </div>
            <!-- Agent detail panels -->
            <template v-if="msg.details && msg.details.length">
              <div class="agent-detail" v-for="(d, j) in msg.details" :key="j">
                <div class="agent-detail-header" @click="d._open = !d._open">
                  <span>📋</span> {{ d.agent }}
                  <span style="margin-left:auto;font-size:10px;color:var(--text-muted)">{{ d._open ? '▲' : '▼' }}</span>
                </div>
                <div v-show="d._open" class="agent-detail-body">
                  <div class="md-render" v-html="renderMd(d.content)"></div>
                </div>
              </div>
            </template>
            <div class="msg-meta" v-if="msg.meta">{{ msg.meta }}</div>
          </div>
        </template>

        <!-- Loading -->
        <div v-if="chatStore.loading" class="msg-group assistant">
          <div class="loading-dots"><span></span><span></span><span></span></div>
        </div>
      </div>

      <div class="chat-input-area">
        <div class="chat-input-row">
          <textarea class="chat-input" v-model="input" placeholder="输入消息... (Ctrl+Enter 发送)" rows="1"
            @keydown.ctrl.enter.prevent="send" @input="autoGrow" ref="inputEl"></textarea>
          <button class="send-btn" @click="send" :disabled="chatStore.loading || !input.trim()" title="Ctrl+Enter">发送 ⏎</button>
        </div>
      </div>
    </div>
  `,
  setup() {
    const input = ref('');
    const chatBox = ref(null);
    const inputEl = ref(null);

    const availableAgents = computed(() => {
      return agentListStore.agents.filter(a => a.agent_id !== 'master-001');
    });

    const currentProfile = computed(() => {
      return getAgentProfile(chatStore.selectedAgent, agentListStore.agents);
    });

    const messages = computed(() => getCurrentMessages());

    function scrollBottom() {
      nextTick(() => { if (chatBox.value) chatBox.value.scrollTop = chatBox.value.scrollHeight; });
    }

    // Scroll to bottom when agent changes
    watch(() => chatStore.selectedAgent, () => {
      nextTick(scrollBottom);
    });

    onMounted(() => {
      scrollBottom();
      if (!agentListStore.loaded) refreshAgentList();
    });

    function autoGrow(e) {
      const el = e.target;
      el.style.height = 'auto';
      el.style.height = Math.min(el.scrollHeight, 120) + 'px';
    }

    async function send() {
      const msg = input.value.trim();
      if (!msg || chatStore.loading) return;

      const msgs = getCurrentMessages();
      msgs.push({ role: 'user', content: msg });
      input.value = '';
      if (inputEl.value) inputEl.value.style.height = 'auto';
      chatStore.loading = true;
      scrollBottom();

      try {
        const res = await fetch('/api/chat', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ message: msg, agent: chatStore.selectedAgent || null }),
        });

        if (!res.ok) {
          const err = await res.json();
          msgs.push({ role: 'assistant', content: 'Error: ' + (err.detail?.error || err.detail || res.statusText) });
        } else {
          const data = await res.json();
          const meta_parts = [`${data.elapsed}s`];
          if (data.subtasks > 0) meta_parts.push(`${data.subtasks} 子任务`);
          if (data.agents_used?.length) meta_parts.push(data.agents_used.join(', '));

          const details = (data.details || []).map(d => ({ ...d, _open: false }));
          msgs.push({
            role: 'assistant',
            content: data.reply,
            details,
            meta: meta_parts.join(' · '),
          });
        }
      } catch (e) {
        msgs.push({ role: 'assistant', content: 'Network error: ' + e.message });
      } finally {
        chatStore.loading = false;
        scrollBottom();
        nextTick(() => { if (inputEl.value) inputEl.value.focus(); });
      }
    }

    function sendQuick(text) {
      input.value = text;
      send();
    }

    return { chatStore, input, chatBox, inputEl, availableAgents, currentProfile, messages, send, sendQuick, autoGrow, renderMd };
  },
};

/* ── Agent Management Page Component ── */
const AgentsPage = {
  template: `
    <div class="dash-page">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:20px">
        <h2>Agent 管理</h2>
        <button class="btn-primary" @click="showCreateForm = true" v-if="!showCreateForm">+ 创建 Agent</button>
      </div>

      <!-- Create / Edit Form -->
      <div v-if="showCreateForm" class="agent-form-card">
        <div class="agent-form-title">{{ editingId ? '编辑 Agent' : '创建自定义 Agent' }}</div>

        <div class="form-group">
          <label class="form-label">Agent 名称</label>
          <input class="form-input" v-model="form.name" placeholder="例如：AI法务助手" />
        </div>

        <div class="form-group">
          <label class="form-label">角色标识</label>
          <input class="form-input" v-model="form.role_name" placeholder="例如：法务顾问、HR助手" />
          <div class="form-hint">自定义显示名称，用于在界面上展示</div>
        </div>

        <div class="form-group">
          <label class="form-label">权限角色</label>
          <div class="role-selector">
            <div v-for="r in roles" :key="r.name"
              :class="['role-option', form.system_role === r.name ? 'role-option-active' : '']"
              @click="form.system_role = r.name">
              <div class="role-option-header">
                <span class="role-option-name">{{ r.name }}</span>
                <span v-if="form.system_role === r.name" class="role-check">&#10003;</span>
              </div>
              <div class="role-option-desc">{{ r.description }}</div>
            </div>
          </div>

          <!-- Permission details for selected role -->
          <div v-if="selectedRolePerms" class="perm-detail">
            <div class="perm-detail-title">「{{ form.system_role }}」角色权限明细</div>
            <div v-for="(perms, cat) in permCategories" :key="cat" class="perm-category">
              <div class="perm-category-name">{{ cat }}</div>
              <div class="perm-tags">
                <span v-for="p in perms" :key="p"
                  :class="['perm-tag', selectedRolePerms.includes(p) ? 'perm-tag-on' : 'perm-tag-off']">
                  {{ permLabels[p] || p }}
                </span>
              </div>
            </div>
          </div>
        </div>

        <div class="form-group">
          <label class="form-label">场景描述</label>
          <textarea class="form-textarea" v-model="form.description" rows="3"
            placeholder="描述这个Agent的工作场景，例如：负责审核合同条款、识别法律风险、提供合规建议..."></textarea>
          <div class="form-hint">详细描述场景，系统会用AI自动生成专业的System Prompt</div>
        </div>

        <div class="form-group">
          <label class="form-label">
            System Prompt
            <button class="btn-small btn-generate" @click="generatePrompt" :disabled="generating">
              {{ generating ? '生成中...' : 'AI 生成' }}
            </button>
          </label>
          <textarea class="form-textarea form-textarea-lg" v-model="form.system_prompt" rows="10"
            placeholder="留空则由AI根据场景描述自动生成；也可以手动编写或在AI生成后修改"></textarea>
          <div class="form-hint">可以留空让AI自动生成，也可以手动编写。AI生成后你仍可修改。</div>
        </div>

        <div class="form-actions">
          <button class="btn-secondary" @click="cancelForm">取消</button>
          <button class="btn-primary" @click="submitForm" :disabled="!form.name || !form.role_name || !form.description || submitting">
            {{ submitting ? '提交中...' : (editingId ? '保存修改' : '创建 Agent') }}
          </button>
        </div>
      </div>

      <!-- Agent Cards -->
      <div class="agent-cards">
        <div v-for="a in agents" :key="a.agent_id" :class="['agent-card', a.is_custom ? 'agent-card-custom' : '']">
          <div class="agent-card-header">
            <div class="agent-card-name">
              {{ a.name }}
              <span v-if="a.is_custom" class="badge badge-custom">自定义</span>
              <span v-else class="badge badge-system">内置</span>
            </div>
            <span :class="['pill', 'pill-' + a.status]">{{ a.status }}</span>
          </div>

          <div class="agent-card-meta">
            <span class="agent-card-id">{{ a.agent_id }}</span>
            <span class="agent-card-role">{{ a.role }}</span>
            <span v-if="a.is_custom && a.system_role" class="agent-card-sysrole">{{ a.system_role }}</span>
          </div>

          <div v-if="a.description" class="agent-card-desc">{{ a.description }}</div>

          <!-- Permission summary on card -->
          <div v-if="a.is_custom && a.system_role" class="agent-card-perms">
            <span v-for="p in getTopPerms(a.system_role)" :key="p" class="perm-tag perm-tag-on perm-tag-sm">
              {{ permLabels[p] || p }}
            </span>
            <span v-if="getRolePermCount(a.system_role) > 5" class="perm-tag perm-tag-more">
              +{{ getRolePermCount(a.system_role) - 5 }}
            </span>
          </div>

          <!-- Expandable system prompt -->
          <div v-if="a.is_custom" class="agent-card-prompt-section">
            <div class="agent-card-prompt-toggle" @click="a._showPrompt = !a._showPrompt">
              System Prompt {{ a._showPrompt ? '▲' : '▼' }}
            </div>
            <div v-show="a._showPrompt" class="agent-card-prompt">{{ a.system_prompt }}</div>
          </div>

          <div class="agent-card-stats">
            <span>任务: {{ a.active_tasks || 0 }} / {{ a.total_tasks || 0 }}</span>
          </div>

          <div v-if="a.is_custom" class="agent-card-actions">
            <button class="btn-small btn-edit" @click="startEdit(a)">编辑</button>
            <button class="btn-small btn-delete" @click="deleteAgent(a)">删除</button>
          </div>
        </div>
      </div>

      <!-- Empty state -->
      <div v-if="agents.length === 0" class="empty-state">加载中...</div>
    </div>
  `,
  setup() {
    const agents = ref([]);
    const showCreateForm = ref(false);
    const editingId = ref(null);
    const generating = ref(false);
    const submitting = ref(false);
    const roles = ref([]);
    const permLabels = ref({});
    const permCategories = ref({});

    const form = reactive({
      name: '',
      role_name: '',
      description: '',
      system_prompt: '',
      system_role: 'worker',
    });

    const selectedRolePerms = computed(() => {
      const role = roles.value.find(r => r.name === form.system_role);
      return role ? role.permissions : null;
    });

    function getTopPerms(roleName) {
      const role = roles.value.find(r => r.name === roleName);
      return role ? role.permissions.slice(0, 5) : [];
    }

    function getRolePermCount(roleName) {
      const role = roles.value.find(r => r.name === roleName);
      return role ? role.permissions.length : 0;
    }

    async function loadRoles() {
      try {
        const data = await fetch('/api/roles').then(r => r.json());
        roles.value = data.roles;
        permLabels.value = data.perm_labels;
        permCategories.value = data.perm_categories;
      } catch (e) { /* ignore */ }
    }

    async function loadAgents() {
      const data = await fetch('/api/agents').then(r => r.json());
      agents.value = data.map(a => ({ ...a, _showPrompt: false }));
      agentListStore.agents = data;
      agentListStore.loaded = true;
    }

    function resetForm() {
      form.name = '';
      form.role_name = '';
      form.description = '';
      form.system_prompt = '';
      form.system_role = 'worker';
      editingId.value = null;
    }

    function cancelForm() {
      showCreateForm.value = false;
      resetForm();
    }

    function startEdit(agent) {
      editingId.value = agent.agent_id;
      form.name = agent.name;
      form.role_name = agent.role;
      form.description = agent.description || '';
      form.system_prompt = agent.system_prompt || '';
      form.system_role = agent.system_role || 'worker';
      showCreateForm.value = true;
    }

    async function generatePrompt() {
      if (!form.name || !form.description) {
        alert('请先填写名称和场景描述');
        return;
      }
      generating.value = true;
      try {
        const res = await fetch('/api/agents/generate-prompt', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: form.name,
            role_name: form.role_name || 'assistant',
            description: form.description,
          }),
        });
        const data = await res.json();
        form.system_prompt = data.system_prompt;
      } catch (e) {
        alert('生成失败: ' + e.message);
      } finally {
        generating.value = false;
      }
    }

    async function submitForm() {
      submitting.value = true;
      try {
        const url = editingId.value
          ? `/api/agents/${editingId.value}`
          : '/api/agents/create';
        const method = editingId.value ? 'PUT' : 'POST';

        const res = await fetch(url, {
          method,
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: form.name,
            role_name: form.role_name,
            description: form.description,
            system_prompt: form.system_prompt || null,
            system_role: form.system_role,
          }),
        });

        if (!res.ok) {
          const err = await res.json();
          alert('操作失败: ' + (err.detail || JSON.stringify(err)));
          return;
        }

        showCreateForm.value = false;
        resetForm();
        await loadAgents();
      } catch (e) {
        alert('请求失败: ' + e.message);
      } finally {
        submitting.value = false;
      }
    }

    async function deleteAgent(agent) {
      if (!confirm(`确定要删除 "${agent.name}" 吗？此操作不可恢复。`)) return;

      try {
        const res = await fetch(`/api/agents/${agent.agent_id}`, { method: 'DELETE' });
        if (!res.ok) {
          const err = await res.json();
          alert('删除失败: ' + (err.detail || ''));
          return;
        }
        await loadAgents();
      } catch (e) {
        alert('删除失败: ' + e.message);
      }
    }

    onMounted(() => { loadRoles(); loadAgents(); });

    return {
      agents, showCreateForm, editingId, generating, submitting, form,
      roles, permLabels, permCategories, selectedRolePerms,
      getTopPerms, getRolePermCount,
      cancelForm, startEdit, generatePrompt, submitForm, deleteAgent,
    };
  },
};

/* ── Dashboard Page Component ── */
const DashboardPage = {
  template: `
    <div class="dash-page">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:20px">
        <h2>Dashboard</h2>
        <button @click="refresh" style="background:var(--bg-card);border:1px solid var(--border);color:var(--text-secondary);
          padding:7px 14px;border-radius:var(--radius);font-size:12px;cursor:pointer;font-family:var(--font)">
          🔄 刷新
        </button>
      </div>

      <!-- Metrics -->
      <div class="metric-grid">
        <div class="metric-card">
          <div class="metric-label">Agent 数量</div>
          <div class="metric-value">{{ agents.length }}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">Total Tokens</div>
          <div class="metric-value">{{ fmtNum(globalUsage.total_tokens || 0) }}</div>
          <div class="metric-sub">Prompt {{ fmtNum(globalUsage.prompt_tokens || 0) }} / Completion {{ fmtNum(globalUsage.completion_tokens || 0) }}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">API 调用</div>
          <div class="metric-value">{{ globalUsage.call_count || 0 }}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">共享记忆</div>
          <div class="metric-value">{{ sharedMemory.length }}</div>
        </div>
      </div>

      <!-- Agent Status + Token Usage -->
      <div class="two-col">
        <div class="dash-section">
          <div class="dash-section-title">🤖 Agent 状态</div>
          <table class="data-table">
            <thead><tr><th>Agent</th><th>角色</th><th>状态</th><th>任务</th></tr></thead>
            <tbody>
              <tr v-for="a in agents" :key="a.agent_id">
                <td><strong>{{ a.name }}</strong><br><span style="font-size:11px;color:var(--text-muted)">{{ a.agent_id }}</span></td>
                <td>{{ a.role }}</td>
                <td><span :class="['pill', 'pill-' + a.status]">{{ a.status }}</span></td>
                <td>{{ a.active_tasks }} / {{ a.total_tasks }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="dash-section">
          <div class="dash-section-title">📊 Token 消耗</div>
          <table class="data-table" v-if="tokenRows.length">
            <thead><tr><th>Agent</th><th>Prompt</th><th>Completion</th><th>Total</th><th>Calls</th></tr></thead>
            <tbody>
              <tr v-for="t in tokenRows" :key="t.id">
                <td>{{ t.name }}</td>
                <td>{{ fmtNum(t.prompt) }}</td>
                <td>{{ fmtNum(t.completion) }}</td>
                <td>
                  {{ fmtNum(t.total) }}
                  <div class="token-bar-wrap" style="margin-top:4px">
                    <div class="token-bar-track"><div class="token-bar-fill" :style="{width: t.pct + '%'}"></div></div>
                  </div>
                </td>
                <td>{{ t.calls }}</td>
              </tr>
            </tbody>
          </table>
          <div v-else class="empty-state">暂无 Token 消耗数据</div>
        </div>
      </div>

      <!-- Shared Memory -->
      <div class="dash-section">
        <div class="dash-section-title">
          🧠 共享记忆
          <span class="badge">{{ sharedMemory.length }} 条</span>
        </div>
        <template v-if="sharedMemory.length">
          <div class="mem-item" v-for="m in sharedMemory" :key="m.key">
            <div class="mem-header">
              <span class="mem-agent-tag">{{ m.agent_id }}</span>
              <span class="mem-key">{{ m.key }}</span>
            </div>
            <div class="mem-value">{{ m.value }}</div>
            <div class="mem-tags" v-if="m.tags?.length">
              <span class="mem-tag" v-for="t in m.tags">{{ t }}</span>
            </div>
          </div>
        </template>
        <div v-else class="empty-state">暂无共享记忆。Agent 完成任务后会自动判断是否写入。</div>
      </div>

      <!-- Agent Memory -->
      <div class="dash-section">
        <div class="dash-section-title">🔒 Agent 私有记忆</div>
        <div class="tabs">
          <button v-for="a in agents" :key="a.agent_id"
            :class="['tab-btn', selectedAgentTab === a.agent_id ? 'active' : '']"
            @click="loadAgentMem(a.agent_id)">{{ a.name }}</button>
        </div>
        <template v-if="agentMemory.length">
          <div class="mem-item" v-for="m in agentMemory" :key="m.key">
            <div class="mem-header">
              <span class="mem-key">{{ m.key }}</span>
              <span class="pill pill-idle">{{ m.scope }}</span>
            </div>
            <div class="mem-value">{{ m.value }}</div>
            <div class="mem-tags" v-if="m.tags?.length">
              <span class="mem-tag" v-for="t in m.tags">{{ t }}</span>
            </div>
          </div>
        </template>
        <div v-else class="empty-state">{{ selectedAgentTab ? '该 Agent 暂无私有记忆' : '选择 Agent 查看' }}</div>
      </div>

      <!-- Task History -->
      <div class="dash-section">
        <div class="dash-section-title">
          📜 任务历史
          <span class="badge">{{ tasks.length }}</span>
        </div>
        <table class="data-table" v-if="tasks.length">
          <thead><tr><th>Task ID</th><th>Agent</th><th>状态</th><th>描述</th></tr></thead>
          <tbody>
            <tr v-for="t in tasks.slice(0, 20)" :key="t.task_id">
              <td style="font-family:var(--font-mono);font-size:11px">{{ t.task_id }}</td>
              <td>{{ t.agent_id }}</td>
              <td><span :class="['pill', 'pill-' + t.status]">{{ t.status }}</span></td>
              <td>{{ (t.description || '').slice(0, 80) }}</td>
            </tr>
          </tbody>
        </table>
        <div v-else class="empty-state">暂无任务历史</div>
      </div>
    </div>
  `,
  setup() {
    const agents = ref([]);
    const tokens = ref({});
    const sharedMemory = ref([]);
    const agentMemory = ref([]);
    const tasks = ref([]);
    const selectedAgentTab = ref('');

    const globalUsage = computed(() => tokens.value.global || {});

    const tokenRows = computed(() => {
      const maxTotal = Math.max(1, ...agents.value.map(a => (tokens.value[a.agent_id] || {}).total_tokens || 0));
      return agents.value
        .map(a => {
          const u = tokens.value[a.agent_id] || {};
          return {
            id: a.agent_id,
            name: a.name,
            prompt: u.prompt_tokens || 0,
            completion: u.completion_tokens || 0,
            total: u.total_tokens || 0,
            calls: u.call_count || 0,
            pct: Math.round(((u.total_tokens || 0) / maxTotal) * 100),
          };
        })
        .filter(r => r.total > 0 || r.calls > 0);
    });

    async function refresh() {
      const [a, t, m, tk] = await Promise.all([
        fetch('/api/agents').then(r => r.json()),
        fetch('/api/tokens').then(r => r.json()),
        fetch('/api/memory/shared').then(r => r.json()),
        fetch('/api/tasks').then(r => r.json()),
      ]);
      agents.value = a;
      tokens.value = t;
      sharedMemory.value = m;
      tasks.value = tk;
      if (selectedAgentTab.value) loadAgentMem(selectedAgentTab.value);
    }

    async function loadAgentMem(agentId) {
      selectedAgentTab.value = agentId;
      agentMemory.value = await fetch(`/api/memory/agent/${agentId}`).then(r => r.json());
    }

    onMounted(() => { refresh(); });

    return { agents, tokens, sharedMemory, agentMemory, tasks, selectedAgentTab,
             globalUsage, tokenRows, refresh, loadAgentMem, fmtNum };
  },
};

/* ── Router ── */
const routes = [
  { path: '/', component: ChatPage },
  { path: '/agents', component: AgentsPage },
  { path: '/dashboard', component: DashboardPage },
];

const router = createRouter({
  history: createWebHashHistory(),
  routes,
});

/* ── Root App ── */
const app = createApp({
  template: `
    <div class="app-shell">
      <aside class="sidebar">
        <div class="sidebar-logo"><span>Qiye</span>OS</div>
        <div class="sidebar-sub">Enterprise Agent OS</div>
        <nav class="sidebar-nav">
          <router-link to="/" class="nav-item" active-class="active" exact>
            <span class="icon">💬</span> Chat
          </router-link>
          <router-link to="/agents" class="nav-item" active-class="active">
            <span class="icon">🤖</span> Agents
          </router-link>
          <router-link to="/dashboard" class="nav-item" active-class="active">
            <span class="icon">📊</span> Dashboard
          </router-link>
        </nav>
        <div class="sidebar-footer">
          Powered by LLM<br>
          <span class="model-tag">{{ model }}</span>
        </div>
      </aside>
      <main class="main-content">
        <router-view></router-view>
      </main>
    </div>
  `,
  setup() {
    const model = ref(document.querySelector('meta[name="llm-model"]')?.content || 'qwen-plus');
    return { model };
  },
});

app.use(router);
app.mount('#app');
