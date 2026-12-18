<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { systemApi } from '@/api/system.ts'
import { useToastStore } from '@/stores/toast.ts'
import type { ApiKeyItem } from '@/types'
import Button from '@/components/ui/Button.vue'
import Modal from '@/components/ui/Modal.vue'
import ApiKeyPolicyModal from '@/components/modals/ApiKeyPolicyModal.vue'
import { useClipboard } from '@/composables/useClipboard.ts'
import {
  Key,
  Plus,
  Copy,
  Check,
  Eye,
  EyeOff,
  Trash2,
  Sliders,
  ShieldCheck,
  AlertTriangle,
} from 'lucide-vue-next'

const toast = useToastStore()

const apiKeys = ref<ApiKeyItem[]>([])
const loading = ref(false)
const visibleKeys = ref<Set<string>>(new Set())
const { copy, copied } = useClipboard()

// 新建 Key 弹窗
const createModalOpen = ref(false)
const creating = ref(false)
const newKeyName = ref('')
const customKeyValue = ref('')

// 权限与限额编辑弹窗
const policyModalOpen = ref(false)
const editingPolicyKey = ref<ApiKeyItem | null>(null)

async function loadApiKeys() {
  loading.value = true
  try {
    const list = await systemApi.listApiKeys()
    apiKeys.value = list
    if (editingPolicyKey.value) {
      const refreshed = list.find((k) => k.key === editingPolicyKey.value?.key)
      if (refreshed) editingPolicyKey.value = refreshed
    }
  } catch (err: unknown) {
    const msg = err instanceof Error ? err.message : '获取 API Key 列表失败'
    toast.error(msg)
  } finally {
    loading.value = false
  }
}

function hasAnyLimit(item: ApiKeyItem): boolean {
  if (item.enabled === false) return true
  if (item.allowed_models && item.allowed_models.length > 0) return true
  if ((item.rpm_limit ?? 0) > 0 || (item.daily_limit ?? 0) > 0 || (item.total_limit ?? 0) > 0) {
    return true
  }
  return Object.keys(item.model_limits ?? {}).length > 0
}

function openPolicyModal(item: ApiKeyItem) {
  editingPolicyKey.value = item
  policyModalOpen.value = true
}

onMounted(() => {
  loadApiKeys()
})

function toggleVisibility(key: string) {
  if (visibleKeys.value.has(key)) {
    visibleKeys.value.delete(key)
  } else {
    visibleKeys.value.add(key)
  }
}

function maskKey(key: string): string {
  if (key.length <= 12) return '••••••••••••'
  return `${key.slice(0, 8)}••••••••${key.slice(-4)}`
}

function handleCopy(key: string) {
  void copy(key, key, '已复制 API Key 到剪贴板')
}

function openCreateModal() {
  newKeyName.value = ''
  customKeyValue.value = ''
  createModalOpen.value = true
}

async function handleCreateKey() {
  creating.value = true
  try {
    const created = await systemApi.createApiKey({
      name: newKeyName.value.trim() || 'API Key',
      key: customKeyValue.value.trim() || undefined,
    })
    toast.success(`成功创建 API Key: ${created.name}`)
    createModalOpen.value = false
    await loadApiKeys()
  } catch (err: unknown) {
    const msg = err instanceof Error ? err.message : '创建 API Key 失败'
    toast.error(msg)
  } finally {
    creating.value = false
  }
}

async function handleDeleteKey(item: ApiKeyItem) {
  if (confirm(`确定要删除 API Key "${item.name}" 吗？删除后使用该 Key 的客户端将无法访问。`)) {
    try {
      await systemApi.deleteApiKey(item.key)
      toast.success('API Key 已删除')
      await loadApiKeys()
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : '删除失败'
      toast.error(msg)
    }
  }
}
</script>

<template>
  <div class="bg-white border border-gray-200/80 rounded-2xl p-6 shadow-xs space-y-5">
    <!-- Header -->
    <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-gray-100 pb-4">
      <div class="flex items-center gap-2">
        <Key class="w-4 h-4 text-brand-600" />
        <div>
          <h3 class="font-semibold text-gray-900 text-sm">
            客户端 API 密钥 (API Keys)
          </h3>
        </div>
      </div>

      <div>
        <Button
          variant="primary"
          size="sm"
          @click="openCreateModal"
        >
          <Plus class="w-3.5 h-3.5" />
          <span>创建 API Key</span>
        </Button>
      </div>
    </div>

    <!-- Status Banner -->
    <div
      v-if="!apiKeys.length"
      class="p-4 bg-amber-50/70 border border-amber-200/80 rounded-xl text-xs text-amber-900 flex items-start gap-3"
    >
      <AlertTriangle class="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
      <div>
        未配置 API Key 时接口开放访问。添加密钥后将对入站请求进行校验。
      </div>
    </div>
    <!-- Key List Table -->
    <div
      v-if="apiKeys.length"
      class="overflow-x-auto border border-gray-100 rounded-xl"
    >
      <table class="w-full text-left border-collapse text-xs">
        <thead>
          <tr class="bg-gray-50 text-gray-500 font-semibold border-b border-gray-100">
            <th class="py-3 px-4 whitespace-nowrap">
              备注名称
            </th>
            <th class="py-3 px-4 whitespace-nowrap">
              API 密钥 (Token)
            </th>
            <th class="py-3 px-4 whitespace-nowrap">
              权限与限额 / 已用
            </th>
            <th class="py-3 px-4 whitespace-nowrap">
              创建时间
            </th>
            <th class="py-3 px-4 text-right whitespace-nowrap">
              操作
            </th>
          </tr>
        </thead>
        <tbody class="divide-y divide-gray-100">
          <tr
            v-for="item in apiKeys"
            :key="item.key"
            class="hover:bg-gray-50/60 transition-colors"
          >
            <!-- Name / Memo -->
            <td class="py-3.5 px-4 whitespace-nowrap">
              <div class="flex items-center gap-1.5 font-semibold text-gray-900">
                <span>{{ item.name }}</span>
                <span
                  v-if="item.enabled === false"
                  class="rounded-full bg-rose-100 text-rose-700 px-1.5 py-0.5 text-[10px] font-semibold"
                >
                  已禁用
                </span>
              </div>
            </td>

            <!-- Secret Key with Visibility -->
            <td class="py-3.5 px-4 font-mono whitespace-nowrap">
              <div class="flex items-center gap-2">
                <span class="text-gray-800 bg-gray-50 px-2 py-0.5 rounded border border-gray-200/60">
                  {{ visibleKeys.has(item.key) ? item.key : maskKey(item.key) }}
                </span>

                <button
                  type="button"
                  class="text-gray-400 hover:text-gray-700 p-1 rounded hover:bg-gray-100 cursor-pointer"
                  :title="visibleKeys.has(item.key) ? '隐藏密钥' : '显示完整密钥'"
                  @click="toggleVisibility(item.key)"
                >
                  <EyeOff
                    v-if="visibleKeys.has(item.key)"
                    class="w-3.5 h-3.5"
                  />
                  <Eye
                    v-else
                    class="w-3.5 h-3.5"
                  />
                </button>

                <button
                  type="button"
                  class="text-gray-400 hover:text-brand-600 p-1 rounded hover:bg-brand-50 cursor-pointer"
                  title="复制密钥"
                  @click="handleCopy(item.key)"
                >
                  <Check
                    v-if="copied === item.key"
                    class="w-3.5 h-3.5 text-emerald-500"
                  />
                  <Copy
                    v-else
                    class="w-3.5 h-3.5"
                  />
                </button>
              </div>
            </td>

            <!-- Policy & Usage Summary -->
            <td class="py-3.5 px-4">
              <div class="flex flex-wrap items-center gap-1.5">
                <span
                  v-if="!hasAnyLimit(item)"
                  class="rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200/70 px-2 py-0.5 text-[10px] font-semibold whitespace-nowrap"
                >
                  不限制
                </span>
                <template v-else>
                  <span
                    v-if="item.allowed_models && item.allowed_models.length > 0"
                    class="rounded-full bg-brand-50 text-brand-700 border border-brand-200/70 px-2 py-0.5 text-[10px] font-medium whitespace-nowrap"
                    :title="item.allowed_models.join(', ')"
                  >
                    限 {{ item.allowed_models.length }} 模型
                  </span>
                  <span
                    v-if="(item.rpm_limit ?? 0) > 0"
                    class="rounded-full bg-amber-50 text-amber-800 border border-amber-200/70 px-2 py-0.5 text-[10px] font-mono whitespace-nowrap"
                  >
                    {{ item.rpm_limit }} 条/分
                  </span>
                  <span
                    v-if="(item.daily_limit ?? 0) > 0"
                    class="rounded-full bg-sky-50 text-sky-800 border border-sky-200/70 px-2 py-0.5 text-[10px] font-mono whitespace-nowrap"
                  >
                    今日 {{ item.usage?.today_requests ?? 0 }}/{{ item.daily_limit }}
                  </span>
                  <span
                    v-if="(item.total_limit ?? 0) > 0"
                    class="rounded-full bg-purple-50 text-purple-800 border border-purple-200/70 px-2 py-0.5 text-[10px] font-mono whitespace-nowrap"
                  >
                    总计 {{ item.usage?.total_requests ?? 0 }}/{{ item.total_limit }}
                  </span>
                  <span
                    v-if="Object.keys(item.model_limits ?? {}).length > 0"
                    class="rounded-full bg-slate-100 text-slate-700 border border-slate-200 px-2 py-0.5 text-[10px] font-medium whitespace-nowrap"
                  >
                    单模型限额 {{ Object.keys(item.model_limits ?? {}).length }} 项
                  </span>
                </template>
                <span
                  v-if="item.usage && (item.usage.today_requests > 0 || item.usage.total_requests > 0)"
                  class="text-[10px] text-slate-400 font-mono whitespace-nowrap"
                >
                  已用 {{ item.usage.today_requests }}次/日 · {{ item.usage.total_requests }}总
                </span>
              </div>
            </td>

            <!-- Created At -->
            <td class="py-3.5 px-4 text-gray-400 font-mono whitespace-nowrap">
              {{ item.created_at || '配置文件导入' }}
            </td>

            <!-- Actions -->
            <td class="py-3.5 px-4 text-right whitespace-nowrap">
              <div class="inline-flex items-center gap-1">
                <button
                  type="button"
                  class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 bg-white text-slate-700 hover:border-brand-400 hover:text-brand-600 text-[11px] font-medium transition-colors cursor-pointer"
                  title="编辑该 Key 允许使用的模型、次数与每分钟频率"
                  @click="openPolicyModal(item)"
                >
                  <Sliders class="w-3.5 h-3.5" />
                  <span>权限/限额</span>
                </button>
                <button
                  type="button"
                  class="text-gray-400 hover:text-rose-600 p-1.5 rounded-lg hover:bg-rose-50 transition-colors cursor-pointer"
                  title="删除 API Key"
                  @click="handleDeleteKey(item)"
                >
                  <Trash2 class="w-4 h-4" />
                </button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Create Modal -->
    <Modal
      v-model="createModalOpen"
      title="创建新 API Key"
    >
      <div class="space-y-4">
        <div class="space-y-1.5">
          <label class="block text-xs font-semibold text-gray-700 uppercase tracking-wider">
            备注名称 / 标识
          </label>
          <input
            v-model="newKeyName"
            type="text"
            placeholder="例如: dev-client、prod-backend"
            class="w-full px-3.5 py-2.5 bg-gray-50 border border-gray-200 rounded-xl text-xs outline-none focus:bg-white focus:border-brand-500 focus:ring-2 focus:ring-brand-500/20 transition-all"
          >
        </div>

        <div class="space-y-1.5">
          <label class="block text-xs font-semibold text-gray-700 uppercase tracking-wider">
            自定义密钥 <span class="text-gray-400 font-normal">(留空将自动生成)</span>
          </label>
          <input
            v-model="customKeyValue"
            type="text"
            placeholder="sk-..."
            class="w-full px-3.5 py-2.5 bg-gray-50 border border-gray-200 rounded-xl text-xs font-mono outline-none focus:bg-white focus:border-brand-500 focus:ring-2 focus:ring-brand-500/20 transition-all"
          >
        </div>
      </div>

      <template #footer>
        <Button
          variant="ghost"
          size="sm"
          :disabled="creating"
          @click="createModalOpen = false"
        >
          取消
        </Button>
        <Button
          variant="primary"
          size="sm"
          :loading="creating"
          @click="handleCreateKey"
        >
          <ShieldCheck class="w-3.5 h-3.5" />
          <span>确认创建</span>
        </Button>
      </template>
    </Modal>

    <!-- Policy & Rate-Limit Edit Modal -->
    <ApiKeyPolicyModal
      v-model="policyModalOpen"
      :item="editingPolicyKey"
      @saved="loadApiKeys"
    />
  </div>
</template>
