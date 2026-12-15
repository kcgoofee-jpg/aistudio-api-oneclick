<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import Sidebar from './Sidebar.vue'
import Topbar from './Topbar.vue'
import TokenSettingsModal from '@/components/modals/TokenSettingsModal.vue'
import UpdateCheckModal from '@/components/modals/UpdateCheckModal.vue'
import ToastContainer from '@/components/ui/ToastContainer.vue'
import { systemApi } from '@/api/system.ts'
import { useAccountsStore } from '@/stores/accounts.ts'
import { useSystemStore } from '@/stores/system.ts'
import { useToastStore } from '@/stores/toast.ts'
import type { SystemUpdateCheckResponse } from '@/types'

const route = useRoute()
const accountsStore = useAccountsStore()
const systemStore = useSystemStore()
const toast = useToastStore()

const sidebarOpen = ref(false)
const tokenModalOpen = ref(false)
const updateModalOpen = ref(false)
const refreshing = ref(false)
const checkingUpdate = ref(false)
const updateInfo = ref<SystemUpdateCheckResponse | null>(null)

const hasUpdate = computed(() => Boolean(updateInfo.value?.ok && updateInfo.value?.has_update))
const versionLabel = computed(() => {
  const info = updateInfo.value
  if (!info) return '检查版本更新'
  const rawVer = info.app_version || info.local?.app_version || '0.1.0'
  const ver = rawVer.startsWith('v') ? rawVer : `v${rawVer}`
  const sha = info.local?.short_sha
  return sha ? `${ver} · ${sha}` : ver
})

async function silentCheckUpdate() {
  checkingUpdate.value = true
  try {
    updateInfo.value = await systemApi.checkUpdate(true)
  } catch {
    // 静默检查失败不打扰用户
  } finally {
    checkingUpdate.value = false
  }
}

onMounted(() => {
  void silentCheckUpdate()
})

const currentTitle = computed(() => {
  const t = route.meta.title
  return typeof t === 'string' ? t.replace(' - AI Studio Proxy', '') : 'AI Studio Proxy'
})

async function handleRefresh() {
  if (refreshing.value) return
  refreshing.value = true
  try {
    await Promise.allSettled([
      accountsStore.fetchAll(),
      systemStore.fetchStats(),
      systemStore.fetchRotation(),
      systemStore.checkHealth(),
    ])
    toast.success('数据已刷新')
  } finally {
    refreshing.value = false
  }
}
</script>

<template>
  <div class="min-h-screen bg-transparent flex">
    <ToastContainer />

    <!-- Sidebar -->
    <Sidebar
      :open="sidebarOpen"
      :version-label="versionLabel"
      :has-update="hasUpdate"
      @update:open="sidebarOpen = $event"
      @open-token-modal="tokenModalOpen = true"
      @open-update-modal="updateModalOpen = true"
    />

    <!-- Main Content Area -->
    <div class="flex-1 lg:pl-64 flex flex-col min-w-0">
      <Topbar
        :title="currentTitle"
        :refreshing="refreshing"
        :has-update="hasUpdate"
        :checking-update="checkingUpdate"
        @toggle-sidebar="sidebarOpen = !sidebarOpen"
        @open-token-modal="tokenModalOpen = true"
        @open-update-modal="updateModalOpen = true"
        @refresh="handleRefresh"
      />

      <main class="flex-1 p-4 sm:p-6 lg:p-8 max-w-[1440px] w-full mx-auto">
        <slot />
      </main>
    </div>

    <!-- Global Token Settings Modal -->
    <TokenSettingsModal v-model="tokenModalOpen" />

    <!-- Global Update Check Modal -->
    <UpdateCheckModal
      v-model="updateModalOpen"
      :initial-data="updateInfo"
      @checked="updateInfo = $event"
    />
  </div>
</template>
