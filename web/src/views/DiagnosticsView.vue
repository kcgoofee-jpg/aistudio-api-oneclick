<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { poolApi } from '@/api/pool.ts'
import { systemApi } from '@/api/system.ts'
import { useToastStore } from '@/stores/toast.ts'
import { usePolling } from '@/composables/usePolling.ts'
import type { ActivityEntry, BackendLogEntry, ErrorRecord } from '@/types/pool.ts'
import type { ProxyStatus } from '@/types/system.ts'
import Button from '@/components/ui/Button.vue'
import {
  Activity,
  AlertTriangle,
  ChevronDown,
  Copy,
  Globe,
  Pause,
  Play,
  RefreshCw,
  Terminal,
  Trash2,
} from 'lucide-vue-next'

const toast = useToastStore()
const activeTab = ref<'logs' | 'errors' | 'activity'>('logs')

// 0. 当前生效的上游代理（来源与环境变量/系统代理/自动探测）
const proxyStatus = ref<ProxyStatus | null>(null)
const proxySaving = ref(false)

async function loadProxyStatus() {
  try {
    proxyStatus.value = await systemApi.getProxyStatus()
  } catch {
    // 保留上次已知状态
  }
}

async function toggleDirectProxy() {
  proxySaving.value = true
  try {
    const nextMode = proxyStatus.value?.runtime_direct ? 'auto' : 'direct'
    proxyStatus.value = await systemApi.setProxyMode(nextMode)
    toast.success(nextMode === 'direct' ? '已切换为强制直连（本次运行）' : '已恢复自动代理检测')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '切换代理模式失败')
  } finally {
    proxySaving.value = false
  }
}

// 1. 后端实时运行日志
const logs = ref<BackendLogEntry[]>([])
const logLevelFilter = ref<'ALL' | 'INFO' | 'WARNING' | 'ERROR'>('ALL')
const logSearch = ref('')
const autoRefreshLogs = ref(true)
const logsLoading = ref(false)

// 2. 报错记录
const errors = ref<ErrorRecord[]>([])
const errorCapacity = ref(200)
const errorOpen = ref<string | null>(null)
const errorsLoading = ref(false)

// 3. 实时调用记录
const activity = ref<ActivityEntry[]>([])
const activeCount = ref(0)
const activityTotals = ref({ ok: 0, error: 0, avg_ms: 0 })
const activityLoading = ref(false)

const filteredLogs = computed(() => {
  const kw = logSearch.value.trim().toLowerCase()
  return logs.value.filter((item) => {
    if (logLevelFilter.value !== 'ALL' && item.level !== logLevelFilter.value) return false
    if (!kw) return true
    return (
      item.message.toLowerCase().includes(kw) ||
      item.logger.toLowerCase().includes(kw) ||
      item.time.toLowerCase().includes(kw)
    )
  })
})

async function loadLogs() {
  logsLoading.value = true
  try {
    const res = await poolApi.logs(300, logLevelFilter.value)
    logs.value = res.items || []
  } catch {
    // 保留旧日志
  } finally {
    logsLoading.value = false
  }
}

async function clearLogs() {
  try {
    await poolApi.clearLogs()
    logs.value = []
    toast.success('已清空内存日志视图')
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '清空失败')
  }
}

async function loadErrors() {
  errorsLoading.value = true
  try {
    const res = await poolApi.errors(100)
    errors.value = res.items
    errorCapacity.value = res.capacity
  } catch {
    // ignore
  } finally {
    errorsLoading.value = false
  }
}

async function clearErrors() {
  if (!confirm('确定清空全部报错记录吗？（只清列表，不影响账号）')) return
  try {
    const res = await poolApi.clearErrors()
    toast.success(`已清空 ${res.cleared} 条报错记录`)
    await loadErrors()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '清空失败')
  }
}

async function loadActivity() {
  activityLoading.value = true
  try {
    const res = await poolApi.activity(100)
    activity.value = res.items
    activeCount.value = res.active
    activityTotals.value = res.totals
  } catch {
    // ignore
  } finally {
    activityLoading.value = false
  }
}

async function clearActivity() {
  if (!confirm('清空调用记录列表吗？')) return
  try {
    await poolApi.clearActivity()
    await loadActivity()
  } catch (err) {
    toast.error(err instanceof Error ? err.message : '清空失败')
  }
}

function levelColor(level: string) {
  if (level === 'ERROR' || level === 'CRITICAL') return 'text-rose-400'
  if (level === 'WARNING') return 'text-amber-300'
  if (level === 'DEBUG') return 'text-cyan-300'
  return 'text-emerald-400'
}

function errorStatusClass(status: number) {
  if (status >= 500) return 'bg-rose-50 text-rose-700 border-rose-200'
  if (status === 429) return 'bg-amber-50 text-amber-700 border-amber-200'
  if (status >= 400) return 'bg-sky-50 text-sky-700 border-sky-200'
  return 'bg-slate-100 text-slate-600 border-slate-200'
}

function activityStatusOf(entry: ActivityEntry) {
  if (entry.status === 'active') return { label: '进行中', cls: 'bg-sky-50 text-sky-700 border-sky-200' }
  if (entry.status === 'ok') return { label: '成功', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' }
  if (entry.status === 'aborted') return { label: '中断', cls: 'bg-slate-100 text-slate-600 border-slate-200' }
  return { label: '失败', cls: 'bg-rose-50 text-rose-700 border-rose-200' }
}

function thinkingBadgeOf(entry: ActivityEntry) {
  const raw = (entry.thinking || '').trim()
  if (!raw) return { label: '-', cls: 'bg-slate-100 text-slate-500 border-slate-200' }
  const norm = raw.toLowerCase()
  if (norm === 'extra_high' || norm === 'xhigh') {
    return { label: 'extra high', cls: 'bg-rose-50 text-rose-700 border-rose-200' }
  }
  if (norm === 'high') {
    return { label: 'high', cls: 'bg-brand-50 text-brand-700 border-brand-200' }
  }
  if (norm === 'medium') {
    return { label: 'medium', cls: 'bg-sky-50 text-sky-700 border-sky-200' }
  }
  if (norm === 'low') {
    return { label: 'low', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' }
  }
  if (norm === 'minimal') {
    return { label: 'minimal', cls: 'bg-amber-50 text-amber-700 border-amber-200' }
  }
  if (norm === 'none' || norm === 'off' || norm === 'disabled') {
    return { label: 'none', cls: 'bg-slate-100 text-slate-500 border-slate-200' }
  }
  if (norm === 'auto') {
    return { label: 'auto', cls: 'bg-slate-100 text-slate-600 border-slate-200' }
  }
  if (norm.startsWith('budget:')) {
    const budget = raw.slice('budget:'.length).trim()
    return { label: budget ? `${budget} tok` : raw, cls: 'bg-sky-50 text-sky-700 border-sky-200' }
  }
  return { label: raw, cls: 'bg-slate-100 text-slate-600 border-slate-200' }
}

function fmtMs(ms: number | null) {
  if (ms === null || ms === undefined) return '-'
  if (ms < 1000) return `${Math.round(ms)} ms`
  return `${(ms / 1000).toFixed(2)} s`
}

async function copyError(item: ErrorRecord) {
  try {
    await navigator.clipboard.writeText(JSON.stringify(item, null, 2))
    toast.success('已复制完整报错详情')
  } catch {
    toast.error('复制失败')
  }
}

async function copyLogsText() {
  const txt = filteredLogs.value
    .map((l) => `${l.time} [${l.level}] [${l.logger}] ${l.message}`)
    .join('\n')
  try {
    await navigator.clipboard.writeText(txt)
    toast.success('已复制当前日志内容')
  } catch {
    toast.error('复制失败')
  }
}

onMounted(() => {
  void loadProxyStatus()
  void loadLogs()
  void loadErrors()
  void loadActivity()
})

usePolling(() => {
  void loadProxyStatus()
  if (autoRefreshLogs.value) void loadLogs()
  void loadActivity()
  void loadErrors()
}, 4000)
</script>

<template>
  <div class="space-y-4">
    <!-- 上游代理与来源 -->
    <div class="rounded-2xl border border-slate-200/80 bg-white px-4 py-3 shadow-2xs flex flex-wrap items-center justify-between gap-3">
      <div class="flex flex-wrap items-center gap-2 text-xs text-slate-600">
        <Globe class="w-4 h-4 text-brand-600" />
        <span class="font-semibold text-slate-800">上游代理</span>
        <code class="rounded-lg bg-slate-100 px-2 py-1 font-mono text-[11px] text-slate-800 break-all">
          {{ proxyStatus?.url || '直连 / TUN' }}
        </code>
        <span class="text-slate-400">·</span>
        <span>来源：{{ proxyStatus?.source_label || '读取中…' }}</span>
        <span
          v-if="proxyStatus?.runtime_direct"
          class="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-700"
        >
          强制直连中
        </span>
        <span
          v-else-if="proxyStatus?.env_direct"
          class="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-semibold text-slate-600"
        >
          环境变量直连
        </span>
      </div>
      <Button
        variant="outline"
        size="sm"
        :loading="proxySaving"
        title="仅本次运行生效；重启后恢复环境变量/系统代理自动检测"
        @click="toggleDirectProxy"
      >
        {{ proxyStatus?.runtime_direct ? '恢复自动检测' : '强制直连' }}
      </Button>
    </div>

    <!-- 顶部切换栏 -->
    <div class="rounded-2xl border border-slate-200/80 bg-white p-3.5 sm:p-4 shadow-2xs flex flex-wrap items-center justify-between gap-2.5 sm:gap-3">
      <div class="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          class="inline-flex items-center gap-1.5 px-3 sm:px-3.5 py-2 rounded-xl text-xs font-semibold whitespace-nowrap transition-all cursor-pointer"
          :class="activeTab === 'logs' ? 'bg-brand-600 text-white shadow-2xs' : 'bg-slate-100 text-slate-600 hover:bg-slate-200/70'"
          @click="activeTab = 'logs'"
        >
          <Terminal class="w-3.5 h-3.5 shrink-0" />
          <span>后端实时运行日志 ({{ logs.length }})</span>
        </button>

        <button
          type="button"
          class="inline-flex items-center gap-1.5 px-3 sm:px-3.5 py-2 rounded-xl text-xs font-semibold whitespace-nowrap transition-all cursor-pointer"
          :class="activeTab === 'errors' ? 'bg-brand-600 text-white shadow-2xs' : 'bg-slate-100 text-slate-600 hover:bg-slate-200/70'"
          @click="activeTab = 'errors'"
        >
          <AlertTriangle class="w-3.5 h-3.5 shrink-0" />
          <span>报错排查记录 ({{ errors.length }})</span>
        </button>

        <button
          type="button"
          class="inline-flex items-center gap-1.5 px-3 sm:px-3.5 py-2 rounded-xl text-xs font-semibold whitespace-nowrap transition-all cursor-pointer"
          :class="activeTab === 'activity' ? 'bg-brand-600 text-white shadow-2xs' : 'bg-slate-100 text-slate-600 hover:bg-slate-200/70'"
          @click="activeTab = 'activity'"
        >
          <Activity class="w-3.5 h-3.5 shrink-0" />
          <span>实时调用记录 ({{ activity.length }})</span>
        </button>
      </div>

      <span class="text-[11px] text-slate-400 font-mono break-all">
        持久化日志文件: data/gateway.log · 报错文件: data/errors.jsonl
      </span>
    </div>

    <!-- 分页 1：后端实时日志 -->
    <div v-show="activeTab === 'logs'" class="rounded-2xl border border-slate-200/80 bg-white p-3.5 sm:p-4 shadow-2xs space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2 w-full sm:w-auto">
          <input
            v-model="logSearch"
            type="text"
            placeholder="过滤日志关键词（如 401 / sync / error / model）"
            class="w-full sm:w-64 rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-mono outline-none focus:bg-white focus:border-brand-500"
          >
          <div class="inline-flex rounded-xl bg-slate-100 p-0.5 text-xs">
            <button
              v-for="lvl in (['ALL', 'INFO', 'WARNING', 'ERROR'] as const)"
              :key="lvl"
              type="button"
              class="px-2.5 py-1 rounded-lg transition-all cursor-pointer font-mono whitespace-nowrap"
              :class="logLevelFilter === lvl ? 'bg-white text-slate-900 font-semibold shadow-2xs' : 'text-slate-500'"
              @click="logLevelFilter = lvl; loadLogs()"
            >
              {{ lvl }}
            </button>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-1.5">
          <Button variant="outline" size="sm" @click="autoRefreshLogs = !autoRefreshLogs">
            <Pause v-if="autoRefreshLogs" class="w-3.5 h-3.5" />
            <Play v-else class="w-3.5 h-3.5" />
            <span>{{ autoRefreshLogs ? '暂停自动刷新' : '恢复自动刷新' }}</span>
          </Button>
          <Button variant="outline" size="sm" :loading="logsLoading" @click="loadLogs">
            <RefreshCw class="w-3.5 h-3.5" /><span>刷新</span>
          </Button>
          <Button variant="outline" size="sm" @click="copyLogsText">
            <Copy class="w-3.5 h-3.5" /><span>复制</span>
          </Button>
          <Button variant="danger" size="sm" @click="clearLogs">
            <Trash2 class="w-3.5 h-3.5" /><span>清空</span>
          </Button>
        </div>
      </div>

      <div class="rounded-xl bg-slate-950 text-slate-200 p-3 sm:p-3.5 font-mono text-[11px] leading-relaxed h-[62vh] overflow-y-auto space-y-1.5 sm:space-y-1">
        <div v-if="!filteredLogs.length" class="text-slate-500 py-10 text-center">
          暂无匹配的后端日志。
        </div>
        <div
          v-for="entry in filteredLogs"
          :key="entry.id"
          class="flex flex-col sm:flex-row sm:items-start gap-0.5 sm:gap-2 border-b border-slate-800/60 pb-1.5 sm:pb-1 last:border-0"
        >
          <div class="flex items-center gap-1.5 sm:contents text-[10px] sm:text-[11px]">
            <span class="text-slate-500 shrink-0">{{ entry.time }}</span>
            <span class="font-semibold shrink-0 sm:w-16" :class="levelColor(entry.level)">[{{ entry.level }}]</span>
            <span class="text-sky-400 shrink-0 max-w-[160px] sm:max-w-[180px] truncate" :title="entry.logger">[{{ entry.logger }}]</span>
          </div>
          <span class="whitespace-pre-wrap break-all text-slate-100">{{ entry.message }}</span>
        </div>
      </div>
    </div>

    <!-- 分页 2：报错记录 -->
    <div v-show="activeTab === 'errors'" class="rounded-2xl border border-slate-200/80 bg-white p-3.5 sm:p-4 shadow-2xs space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="text-xs text-slate-500">
          保留最近 {{ errorCapacity }} 条调用报错与上游原始错误内容，点击条目可展开堆栈并一键复制。
        </div>
        <div class="flex items-center gap-1.5">
          <Button variant="outline" size="sm" :loading="errorsLoading" @click="loadErrors">
            <RefreshCw class="w-3.5 h-3.5" /><span>刷新</span>
          </Button>
          <Button variant="danger" size="sm" :disabled="!errors.length" @click="clearErrors">
            <Trash2 class="w-3.5 h-3.5" /><span>清空</span>
          </Button>
        </div>
      </div>

      <div v-if="!errors.length" class="rounded-xl border border-dashed border-slate-200 p-10 text-center text-xs text-slate-400">
        目前没有报错记录。
      </div>

      <div v-else class="space-y-2">
        <div
          v-for="err in errors"
          :key="err.id"
          class="rounded-xl border border-slate-200 bg-slate-50/40 overflow-hidden"
        >
          <button
            type="button"
            class="w-full px-3 sm:px-3.5 py-2.5 flex flex-wrap items-center gap-2 text-left text-xs hover:bg-slate-50 cursor-pointer"
            @click="errorOpen = errorOpen === err.id ? null : err.id"
          >
            <span class="inline-flex items-center whitespace-nowrap shrink-0 rounded border px-1.5 py-0.5 font-mono font-semibold" :class="errorStatusClass(err.status)">
              HTTP {{ err.status }}
            </span>
            <span class="font-mono text-slate-400 whitespace-nowrap shrink-0">{{ err.time }}</span>
            <span class="font-mono text-slate-700 font-medium break-all sm:break-normal">{{ err.model || err.path }}</span>
            <span class="basis-full sm:basis-auto sm:flex-1 min-w-0 truncate text-slate-700">{{ err.message }}</span>
            <ChevronDown
              class="w-4 h-4 text-slate-400 shrink-0 ml-auto transition-transform"
              :class="{ 'rotate-180': errorOpen === err.id }"
            />
          </button>

          <div v-if="errorOpen === err.id" class="border-t border-slate-200 bg-white p-3.5 space-y-2 text-xs">
            <div class="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
              <span>错误编号: <code class="font-mono text-slate-700">{{ err.id }}</code> · 账号: {{ err.account_email || err.account_id || '-' }}</span>
              <Button variant="outline" size="sm" @click="copyError(err)">
                <Copy class="w-3 h-3" /><span>复制完整报错</span>
              </Button>
            </div>
            <pre v-if="err.upstream_body" class="rounded-lg bg-slate-950 text-rose-200 p-2.5 text-[11px] overflow-x-auto max-h-48">{{ err.upstream_body }}</pre>
            <pre v-if="err.traceback" class="rounded-lg bg-slate-100 text-slate-700 p-2.5 text-[11px] overflow-x-auto max-h-48">{{ err.traceback }}</pre>
          </div>
        </div>
      </div>
    </div>

    <!-- 分页 3：实时调用活动 -->
    <div v-show="activeTab === 'activity'" class="rounded-2xl border border-slate-200/80 bg-white p-3.5 sm:p-4 shadow-2xs space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2 text-xs">
          <span
            class="inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-semibold whitespace-nowrap shrink-0"
            :class="activeCount > 0 ? 'border-sky-300 bg-sky-50 text-sky-700' : 'border-slate-200 bg-slate-50 text-slate-500'"
          >
            <span class="h-1.5 w-1.5 rounded-full" :class="activeCount > 0 ? 'animate-pulse bg-sky-500' : 'bg-slate-400'" />
            进行中 {{ activeCount }}
          </span>
          <span class="text-slate-500 whitespace-nowrap">
            成功 {{ activityTotals.ok }} · 失败 {{ activityTotals.error }} · 平均 {{ fmtMs(activityTotals.avg_ms) }}
          </span>
        </div>

        <div class="flex items-center gap-1.5">
          <Button variant="outline" size="sm" :loading="activityLoading" @click="loadActivity">
            <RefreshCw class="w-3.5 h-3.5" /><span>刷新</span>
          </Button>
          <Button variant="danger" size="sm" :disabled="!activity.length" @click="clearActivity">
            <Trash2 class="w-3.5 h-3.5" /><span>清空</span>
          </Button>
        </div>
      </div>

      <div v-if="!activity.length" class="rounded-xl border border-dashed border-slate-200 p-10 text-center text-xs text-slate-400">
        还没有调用记录。
      </div>

      <template v-else>
        <!-- 手机小屏卡片列表：避免 10 列表格被挤压成竖排断字 -->
        <div class="md:hidden space-y-2.5">
          <div
            v-for="item in activity"
            :key="`m-${item.id}`"
            class="rounded-xl border border-slate-200/90 bg-slate-50/40 p-3 space-y-2 text-xs"
          >
            <div class="flex items-start justify-between gap-2">
              <div class="min-w-0 flex-1">
                <div class="font-mono font-semibold text-slate-800 truncate" :title="item.model || '-'">
                  {{ (item.model || '-').replace(/^models\//, '') }}
                </div>
                <div class="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-[11px] text-slate-400">
                  <span class="whitespace-nowrap">{{ item.time }}</span>
                  <span class="text-slate-300">·</span>
                  <span class="whitespace-nowrap text-slate-500">{{ item.protocol }} · {{ item.mode }}</span>
                  <span class="text-slate-300">·</span>
                  <span class="whitespace-nowrap text-slate-500">{{ fmtMs(item.duration_ms) }}</span>
                </div>
              </div>
              <div class="flex items-center gap-1.5 shrink-0">
                <span
                  class="inline-flex items-center whitespace-nowrap rounded border px-1.5 py-0.5 font-mono text-[11px] font-semibold leading-none"
                  :class="thinkingBadgeOf(item).cls"
                >
                  {{ thinkingBadgeOf(item).label }}
                </span>
                <span
                  class="inline-flex items-center whitespace-nowrap rounded border px-1.5 py-0.5 text-[11px] font-semibold leading-none"
                  :class="activityStatusOf(item).cls"
                >
                  {{ activityStatusOf(item).label }}
                </span>
              </div>
            </div>

            <div class="grid grid-cols-3 gap-1.5 rounded-lg bg-white/80 border border-slate-200/70 px-2.5 py-1.5 font-mono text-[11px]">
              <div class="min-w-0">
                <div class="text-[10px] text-slate-400">上行</div>
                <div class="text-slate-700 font-medium tabular-nums truncate">
                  {{ item.prompt_tokens ? item.prompt_tokens.toLocaleString() : '-' }}
                </div>
              </div>
              <div class="min-w-0 text-center">
                <div class="text-[10px] text-slate-400">下行</div>
                <div class="text-slate-700 font-medium tabular-nums truncate">
                  {{ item.completion_tokens ? item.completion_tokens.toLocaleString() : '-' }}
                </div>
              </div>
              <div class="min-w-0 text-right">
                <div class="text-[10px] text-slate-400">总 Token</div>
                <div class="text-slate-600 tabular-nums truncate">
                  {{ item.total_tokens ? item.total_tokens.toLocaleString() : '-' }}
                </div>
              </div>
            </div>

            <div class="flex items-center justify-between gap-2 text-[11px] text-slate-500 font-mono">
              <span class="truncate" :title="item.account_email || item.account_id || '-'">
                账号: {{ item.account_email || item.account_id || '-' }}
              </span>
            </div>
          </div>
        </div>

        <!-- 平板 / 桌面完整表格 -->
        <div class="hidden md:block overflow-x-auto rounded-xl border border-slate-200">
          <table class="w-full min-w-[820px] text-left text-xs">
            <thead class="bg-slate-50 text-slate-500 border-b border-slate-100">
              <tr>
                <th class="px-3 py-2 font-medium whitespace-nowrap">时间</th>
                <th class="px-3 py-2 font-medium whitespace-nowrap">模型</th>
                <th class="px-3 py-2 font-medium whitespace-nowrap">协议</th>
                <th class="px-3 py-2 font-medium whitespace-nowrap">思考强度</th>
                <th class="px-3 py-2 font-medium whitespace-nowrap">结果</th>
                <th class="px-3 py-2 font-medium text-right whitespace-nowrap">上行 Token</th>
                <th class="px-3 py-2 font-medium text-right whitespace-nowrap">下行 Token</th>
                <th class="px-3 py-2 font-medium text-right whitespace-nowrap">总 Token</th>
                <th class="px-3 py-2 font-medium text-right whitespace-nowrap">耗时</th>
                <th class="px-3 py-2 font-medium whitespace-nowrap">账号</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-100 font-mono text-[11px]">
              <tr v-for="item in activity" :key="item.id" class="hover:bg-slate-50/70">
                <td class="px-3 py-2 text-slate-400 whitespace-nowrap">{{ item.time }}</td>
                <td class="px-3 py-2 text-slate-800 max-w-[220px] truncate" :title="item.model || '-'">{{ (item.model || '-').replace(/^models\//, '') }}</td>
                <td class="px-3 py-2 text-slate-500 whitespace-nowrap">{{ item.protocol }} · {{ item.mode }}</td>
                <td class="px-3 py-2 whitespace-nowrap">
                  <span class="inline-flex items-center whitespace-nowrap rounded border px-1.5 py-0.5 font-semibold" :class="thinkingBadgeOf(item).cls">
                    {{ thinkingBadgeOf(item).label }}
                  </span>
                </td>
                <td class="px-3 py-2 whitespace-nowrap">
                  <span class="inline-flex items-center whitespace-nowrap rounded border px-1.5 py-0.5 font-semibold" :class="activityStatusOf(item).cls">
                    {{ activityStatusOf(item).label }}
                  </span>
                </td>
                <td class="px-3 py-2 text-right text-slate-600 whitespace-nowrap tabular-nums">{{ item.prompt_tokens ? item.prompt_tokens.toLocaleString() : '-' }}</td>
                <td class="px-3 py-2 text-right text-slate-600 whitespace-nowrap tabular-nums">{{ item.completion_tokens ? item.completion_tokens.toLocaleString() : '-' }}</td>
                <td class="px-3 py-2 text-right text-slate-500 whitespace-nowrap tabular-nums">{{ item.total_tokens ? item.total_tokens.toLocaleString() : '-' }}</td>
                <td class="px-3 py-2 text-right text-slate-500 whitespace-nowrap tabular-nums">{{ fmtMs(item.duration_ms) }}</td>
                <td class="px-3 py-2 text-slate-600 truncate max-w-[180px]" :title="item.account_email || item.account_id || '-'">{{ item.account_email || item.account_id || '-' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
    </div>
  </div>
</template>
