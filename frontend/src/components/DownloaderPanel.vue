<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { apiFetch, ApiError } from '../api'
import type {
  CookiesStatus,
  DownloadJobState,
  SystemInfo,
  TweetExtractResult,
  TweetVideoItem,
  VideoQuality,
} from '../types'
import CookiesModal from './CookiesModal.vue'

const props = defineProps<{
  username: string
}>()

const emit = defineEmits<{
  (e: 'logout'): void
}>()

const urlInput = ref('')
const extracting = ref(false)
const extractError = ref('')
const needsCookiesHint = ref(false)
const tweetResult = ref<TweetExtractResult | null>(null)

const cookiesModalRef = ref<InstanceType<typeof CookiesModal> | null>(null)
const systemInfo = ref<SystemInfo>({
  ytdlp_version: '...',
  ffmpeg_available: true,
  cookies: {
    configured: false,
    has_auth_token: false,
    has_ct0: false,
    cookie_count: 0,
    updated_at: null,
  },
})

// Estado de descarga activo por índice de video dentro del tweet (1..N)
const activeJobs = reactive<Record<number, DownloadJobState>>({})
const activeQualityByVideo = reactive<Record<number, string>>({})
const pollTimers = new Map<number, number>()

const cookiesHealthy = computed(
  () =>
    systemInfo.value.cookies.configured &&
    systemInfo.value.cookies.has_auth_token &&
    systemInfo.value.cookies.has_ct0,
)

onMounted(async () => {
  try {
    systemInfo.value = await apiFetch<SystemInfo>('/api/system/info')
  } catch {
    // Si falla se mostrará estado por defecto
  }
})

onBeforeUnmount(() => {
  for (const timerId of pollTimers.values()) {
    window.clearTimeout(timerId)
  }
  pollTimers.clear()
})

function clearAllJobs() {
  for (const timerId of pollTimers.values()) {
    window.clearTimeout(timerId)
  }
  pollTimers.clear()
  for (const key of Object.keys(activeJobs)) {
    delete activeJobs[Number(key)]
  }
  for (const key of Object.keys(activeQualityByVideo)) {
    delete activeQualityByVideo[Number(key)]
  }
}

async function pasteFromClipboard() {
  extractError.value = ''
  try {
    const text = await navigator.clipboard.readText()
    if (!text.trim()) {
      extractError.value = 'El portapapeles está vacío.'
      return
    }
    urlInput.value = text.trim()
    if (/https?:\/\/(?:www\.|mobile\.)?(?:x|twitter|fxtwitter|vxtwitter|fixupx)\.com\//i.test(text)) {
      await fetchVideoInfo()
    }
  } catch {
    extractError.value =
      'Tu navegador pidió permiso o bloqueó la lectura directa. Mantén pulsado el campo de texto y elige "Pegar".'
  }
}

function clearInput() {
  urlInput.value = ''
  extractError.value = ''
  needsCookiesHint.value = false
}

async function fetchVideoInfo() {
  if (!urlInput.value.trim()) return
  extracting.value = true
  extractError.value = ''
  needsCookiesHint.value = false
  tweetResult.value = null
  clearAllJobs()

  try {
    const data = await apiFetch<TweetExtractResult>('/api/video/info', {
      method: 'POST',
      body: JSON.stringify({ url: urlInput.value }),
    })
    tweetResult.value = data
  } catch (err) {
    if (err instanceof ApiError) {
      extractError.value = err.message
      needsCookiesHint.value = err.needsCookies
    } else {
      extractError.value = 'No se pudo consultar el enlace en este momento.'
    }
  } finally {
    extracting.value = false
  }
}

async function startDownload(video: TweetVideoItem, quality: VideoQuality) {
  if (!tweetResult.value) return
  const existing = activeJobs[video.index]
  if (existing && (existing.status === 'queued' || existing.status === 'downloading' || existing.status === 'processing')) {
    return
  }

  const prevTimer = pollTimers.get(video.index)
  if (prevTimer) window.clearTimeout(prevTimer)

  activeQualityByVideo[video.index] = quality.id
  try {
    const job = await apiFetch<DownloadJobState>('/api/video/jobs', {
      method: 'POST',
      body: JSON.stringify({
        url: tweetResult.value.normalized_url,
        playlist_index: video.index,
        quality_id: quality.id,
        format_selector: quality.format_selector,
        is_audio_only: quality.is_audio_only,
        use_cookies: tweetResult.value.used_cookies,
        author_handle: tweetResult.value.author_handle,
      }),
    })
    activeJobs[video.index] = job
    pollJobStatus(video.index, job.job_id)
  } catch (err) {
    activeJobs[video.index] = {
      job_id: '',
      status: 'error',
      progress: 0,
      speed_text: '',
      eta_seconds: null,
      error_message: err instanceof ApiError ? err.message : 'No se pudo iniciar la descarga.',
      filename: null,
      file_size: null,
    }
  }
}

function pollJobStatus(videoIndex: number, jobId: string) {
  const timerId = window.setTimeout(async () => {
    try {
      const updated = await apiFetch<DownloadJobState>(`/api/video/jobs/${jobId}`)
      activeJobs[videoIndex] = updated

      if (updated.status === 'ready') {
        pollTimers.delete(videoIndex)
        triggerBrowserDownload(jobId, updated.filename || 'video.mp4')
      } else if (updated.status === 'error') {
        pollTimers.delete(videoIndex)
      } else {
        pollJobStatus(videoIndex, jobId)
      }
    } catch (err) {
      pollTimers.delete(videoIndex)
      activeJobs[videoIndex] = {
        job_id: jobId,
        status: 'error',
        progress: 0,
        speed_text: '',
        eta_seconds: null,
        error_message: err instanceof ApiError ? err.message : 'Se perdió conexión con la descarga.',
        filename: null,
        file_size: null,
      }
    }
  }, 650)

  pollTimers.set(videoIndex, timerId)
}

function triggerBrowserDownload(jobId: string, filename: string) {
  const link = document.createElement('a')
  link.href = `/api/video/jobs/${jobId}/file`
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
}

async function handleLogout() {
  try {
    await apiFetch('/api/auth/logout', { method: 'POST' }, true)
  } catch {
    // Continuar cerrando vista local
  }
  emit('logout')
}

function onCookiesUpdated(updated: CookiesStatus) {
  systemInfo.value.cookies = updated
}

function formatDuration(seconds: number | null): string {
  if (!seconds || seconds <= 0) return 'GIF / Clip'
  const total = Math.round(seconds)
  const mins = Math.floor(total / 60)
  const secs = total % 60
  return `${mins}:${secs.toString().padStart(2, '0')}`
}

function formatBytes(bytes: number | null): string {
  if (!bytes || bytes <= 0) return ''
  const mb = bytes / (1024 * 1024)
  if (mb >= 1) return `~${mb.toFixed(1)} MB`
  const kb = Math.round(bytes / 1024)
  return `~${kb} KB`
}

function jobStatusText(job: DownloadJobState): string {
  if (job.status === 'queued') return 'En cola...'
  if (job.status === 'downloading') {
    const speed = job.speed_text ? ` · ${job.speed_text}` : ''
    return `Descargando ${job.progress.toFixed(0)}%${speed}`
  }
  if (job.status === 'processing') return 'Procesando MP4 con FFmpeg...'
  if (job.status === 'ready') {
    const size = formatBytes(job.file_size)
    return `Listo para guardar ${size ? `(${size})` : ''}`
  }
  return job.error_message || 'Error en la descarga'
}
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <div class="brand-mini">
        <div class="brand-dot" aria-hidden="true">↓</div>
        <div>
          <span class="brand-name">X Vault</span>
          <span class="user-chip">@{{ props.username }}</span>
        </div>
      </div>

      <div class="topbar-actions">
        <button
          type="button"
          class="btn btn-secondary btn-sm cookies-pill"
          @click="cookiesModalRef?.open()"
        >
          <span
            class="status-led"
            :class="cookiesHealthy ? 'led-ok' : 'led-off'"
            aria-hidden="true"
          ></span>
          <span>NSFW</span>
        </button>

        <button type="button" class="btn btn-secondary btn-sm" @click="handleLogout">
          Salir
        </button>
      </div>
    </header>

    <main class="main-stack">
      <section class="card search-card" aria-label="Extractor de video">
        <form class="url-form" @submit.prevent="fetchVideoInfo">
          <div class="url-input-wrap">
            <input
              v-model="urlInput"
              type="url"
              inputmode="url"
              enterkeyhint="go"
              class="input-field url-input"
              placeholder="Pega el enlace de x.com o twitter.com..."
              aria-label="Enlace del tweet con video"
              required
            />
            <button
              v-if="urlInput"
              type="button"
              class="clear-input-btn"
              aria-label="Limpiar enlace"
              @click="clearInput"
            >
              ✕
            </button>
          </div>

          <div class="action-buttons">
            <button
              type="button"
              class="btn btn-secondary paste-btn"
              :disabled="extracting"
              @click="pasteFromClipboard"
            >
              Pegar enlace
            </button>
            <button
              type="submit"
              class="btn btn-primary extract-btn"
              :disabled="extracting || !urlInput.trim()"
            >
              <span v-if="extracting" class="spinner" aria-hidden="true"></span>
              <span>{{ extracting ? 'Analizando...' : 'Buscar video' }}</span>
            </button>
          </div>
        </form>

        <div v-if="extractError" class="alert alert-error error-box" role="alert">
          <p class="error-text">{{ extractError }}</p>
          <button
            v-if="needsCookiesHint"
            type="button"
            class="btn btn-secondary btn-sm"
            @click="cookiesModalRef?.open()"
          >
            Configurar Cookies NSFW
          </button>
        </div>
      </section>

      <section v-if="tweetResult" class="card result-card" aria-label="Videos encontrados">
        <div class="tweet-meta">
          <div class="author-row">
            <div>
              <strong class="author-name">{{ tweetResult.author_name }}</strong>
              <span class="author-handle">@{{ tweetResult.author_handle }}</span>
            </div>
            <span v-if="tweetResult.used_cookies" class="badge badge-warn">
              NSFW · Cookies
            </span>
          </div>
          <p v-if="tweetResult.text" class="tweet-text">{{ tweetResult.text }}</p>
        </div>

        <div class="videos-list">
          <article
            v-for="video in tweetResult.videos"
            :key="video.video_id"
            class="video-item"
          >
            <div class="thumb-wrap">
              <img
                v-if="video.thumbnail"
                :src="video.thumbnail"
                :alt="`Miniatura del video ${video.index}`"
                class="thumb-img"
                referrerpolicy="no-referrer"
                loading="lazy"
              />
              <div v-else class="thumb-placeholder">Sin vista previa</div>
              <span class="duration-chip">{{ formatDuration(video.duration) }}</span>
              <span v-if="tweetResult.video_count > 1" class="index-chip">
                Video {{ video.index }} de {{ tweetResult.video_count }}
              </span>
            </div>

            <div class="qualities-grid">
              <button
                v-for="q in video.qualities"
                :key="q.id"
                type="button"
                class="quality-btn"
                :class="{
                  'quality-audio': q.is_audio_only,
                  'quality-active': activeQualityByVideo[video.index] === q.id,
                }"
                :disabled="
                  activeJobs[video.index] &&
                  ['queued', 'downloading', 'processing'].includes(activeJobs[video.index].status)
                "
                @click="startDownload(video, q)"
              >
                <span class="q-main">{{ q.label }}</span>
                <span class="q-sub">
                  {{ q.resolution }}
                  <template v-if="q.filesize_approx"> · {{ formatBytes(q.filesize_approx) }}</template>
                </span>
              </button>
            </div>

            <div
              v-if="activeJobs[video.index]"
              class="job-panel"
              :class="`job-${activeJobs[video.index].status}`"
              role="status"
            >
              <div class="job-header">
                <span class="job-status-label">{{ jobStatusText(activeJobs[video.index]) }}</span>
                <a
                  v-if="activeJobs[video.index].status === 'ready'"
                  :href="`/api/video/jobs/${activeJobs[video.index].job_id}/file`"
                  :download="activeJobs[video.index].filename || undefined"
                  class="btn btn-primary btn-sm"
                >
                  Guardar archivo
                </a>
              </div>

              <div
                v-if="['queued', 'downloading', 'processing'].includes(activeJobs[video.index].status)"
                class="progress-track"
                aria-hidden="true"
              >
                <div
                  class="progress-fill"
                  :class="{ indeterminate: activeJobs[video.index].status === 'processing' }"
                  :style="{ width: `${Math.max(6, activeJobs[video.index].progress)}%` }"
                ></div>
              </div>
            </div>
          </article>
        </div>
      </section>
    </main>

    <footer class="footer-info">
      <span>yt-dlp {{ systemInfo.ytdlp_version }}</span>
      <span>·</span>
      <span :class="systemInfo.ffmpeg_available ? 'ok-text' : 'warn-text'">
        {{ systemInfo.ffmpeg_available ? 'FFmpeg activo' : 'FFmpeg no detectado' }}
      </span>
    </footer>

    <CookiesModal
      ref="cookiesModalRef"
      :status="systemInfo.cookies"
      @updated="onCookiesUpdated"
    />
  </div>
</template>

<style scoped>
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 6px 0 18px;
}

.brand-mini {
  display: flex;
  align-items: center;
  gap: 10px;
}

.brand-dot {
  width: 36px;
  height: 36px;
  border-radius: 11px;
  background-color: var(--accent-soft);
  border: 1px solid rgba(29, 155, 240, 0.35);
  color: var(--accent);
  font-weight: 900;
  display: grid;
  place-items: center;
}

.brand-name {
  font-weight: 800;
  font-size: 1.05rem;
  display: block;
  line-height: 1.1;
}

.user-chip {
  font-size: 0.78rem;
  color: var(--text-secondary);
}

.topbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.cookies-pill {
  gap: 7px;
}

.status-led {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.led-ok {
  background-color: var(--success);
  box-shadow: 0 0 8px var(--success);
}

.led-off {
  background-color: #6e767d;
}

.main-stack {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.url-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.url-input-wrap {
  position: relative;
  display: flex;
  align-items: center;
}

.url-input {
  padding-right: 44px;
}

.clear-input-btn {
  position: absolute;
  right: 8px;
  width: 32px;
  height: 32px;
  border-radius: 50%;
  border: none;
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  display: grid;
  place-items: center;
}

.action-buttons {
  display: grid;
  grid-template-columns: 1fr 1.35fr;
  gap: 10px;
}

.error-box {
  margin-top: 14px;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
}

.error-text {
  margin: 0;
}

.result-card {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.tweet-meta {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.author-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.author-name {
  font-size: 1rem;
  margin-right: 6px;
}

.author-handle {
  font-size: 0.88rem;
  color: var(--text-secondary);
}

.tweet-text {
  margin: 0;
  font-size: 0.92rem;
  color: #cfd9de;
  line-height: 1.45;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  white-space: pre-line;
}

.videos-list {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.video-item {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-top: 14px;
  border-top: 1px solid var(--border-subtle);
}

.thumb-wrap {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  max-height: 260px;
  border-radius: var(--radius-md);
  overflow: hidden;
  background-color: #060709;
  border: 1px solid var(--border-subtle);
}

.thumb-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}

.thumb-placeholder {
  width: 100%;
  height: 100%;
  display: grid;
  place-items: center;
  color: var(--text-secondary);
  font-size: 0.88rem;
}

.duration-chip,
.index-chip {
  position: absolute;
  bottom: 10px;
  padding: 4px 9px;
  border-radius: 8px;
  background-color: rgba(0, 0, 0, 0.78);
  color: #ffffff;
  font-size: 0.78rem;
  font-weight: 700;
  backdrop-filter: blur(4px);
}

.duration-chip {
  right: 10px;
}

.index-chip {
  left: 10px;
}

.qualities-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(155px, 1fr));
  gap: 10px;
}

.quality-btn {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  gap: 3px;
  min-height: 58px;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  text-align: left;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}

.quality-btn:hover:not(:disabled) {
  border-color: var(--accent);
  background-color: var(--bg-hover);
}

.quality-active {
  border-color: var(--accent);
  background-color: var(--accent-soft);
}

.quality-audio {
  border-style: dashed;
}

.q-main {
  font-weight: 700;
  font-size: 0.92rem;
  color: var(--text-primary);
}

.q-sub {
  font-size: 0.77rem;
  color: var(--text-secondary);
}

.job-panel {
  padding: 12px 14px;
  border-radius: var(--radius-md);
  background-color: #0a0c10;
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.job-ready {
  border-color: rgba(0, 186, 124, 0.45);
  background-color: rgba(0, 186, 124, 0.08);
}

.job-error {
  border-color: rgba(244, 33, 46, 0.45);
  background-color: var(--danger-soft);
}

.job-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.job-status-label {
  font-size: 0.88rem;
  font-weight: 600;
}

.progress-track {
  width: 100%;
  height: 7px;
  border-radius: var(--radius-pill);
  background-color: var(--bg-elevated);
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  background-color: var(--accent);
  border-radius: var(--radius-pill);
  transition: width 0.3s ease;
}

.progress-fill.indeterminate {
  width: 100% !important;
  background: linear-gradient(90deg, var(--accent) 25%, #6bc2ff 50%, var(--accent) 75%);
  background-size: 200% 100%;
  animation: shimmer 1.2s linear infinite;
}

@keyframes shimmer {
  from {
    background-position: 200% 0;
  }
  to {
    background-position: -200% 0;
  }
}

.footer-info {
  margin-top: 24px;
  display: flex;
  justify-content: center;
  gap: 8px;
  font-size: 0.76rem;
  color: var(--text-secondary);
}

.ok-text {
  color: #3be0a8;
}

.warn-text {
  color: var(--warning);
}

@media (max-width: 400px) {
  .action-buttons {
    grid-template-columns: 1fr;
  }
  .qualities-grid {
    grid-template-columns: 1fr;
  }
}
</style>
