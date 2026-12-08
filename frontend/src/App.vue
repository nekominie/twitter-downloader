<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { apiFetch, onUnauthorized } from './api'
import type { AuthStatus } from './types'
import LoginForm from './components/LoginForm.vue'
import DownloaderPanel from './components/DownloaderPanel.vue'

const checkingSession = ref(true)
const authUser = ref<AuthStatus | null>(null)

onUnauthorized(() => {
  authUser.value = null
})

onMounted(async () => {
  try {
    authUser.value = await apiFetch<AuthStatus>('/api/auth/me', {}, true)
  } catch {
    authUser.value = null
  } finally {
    checkingSession.value = false
  }
})

function handleAuthenticated(user: AuthStatus) {
  authUser.value = user
}

function handleLogout() {
  authUser.value = null
}
</script>

<template>
  <div v-if="checkingSession" class="boot-loader" aria-live="polite">
    <span class="spinner" aria-hidden="true"></span>
  </div>
  <DownloaderPanel
    v-else-if="authUser?.authenticated"
    :username="authUser.username"
    @logout="handleLogout"
  />
  <LoginForm v-else @authenticated="handleAuthenticated" />
</template>

<style scoped>
.boot-loader {
  min-height: 60dvh;
  display: grid;
  place-items: center;
  color: var(--accent);
}
</style>
