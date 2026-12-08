<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { apiFetch, ApiError } from '../api'
import type { CookiesStatus } from '../types'

const props = defineProps<{
  status: CookiesStatus
}>()

const emit = defineEmits<{
  (e: 'updated', status: CookiesStatus): void
}>()

const dialogEl = ref<HTMLDialogElement | null>(null)
const cookiesText = ref('')
const saving = ref(false)
const deleting = ref(false)
const feedbackMsg = ref('')
const feedbackType = ref<'error' | 'success'>('success')

function open() {
  feedbackMsg.value = ''
  cookiesText.value = ''
  dialogEl.value?.showModal()
}

function close() {
  dialogEl.value?.close()
}

defineExpose({ open })

onMounted(() => {
  const dialog = dialogEl.value
  if (!dialog) return

  // Fallback obligatorio para navegadores sin soporte nativo de closedby="any" (ej. Safari)
  if (typeof HTMLDialogElement !== 'undefined' && !('closedBy' in HTMLDialogElement.prototype)) {
    dialog.addEventListener('click', (event: MouseEvent) => {
      if (event.target !== dialog) return
      const rect = dialog.getBoundingClientRect()
      const isDialogContent =
        rect.top <= event.clientY &&
        event.clientY <= rect.top + rect.height &&
        rect.left <= event.clientX &&
        event.clientX <= rect.left + rect.width
      if (!isDialogContent) {
        dialog.close()
      }
    })
  }
})

async function handleFileSelect(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  try {
    cookiesText.value = await file.text()
    feedbackMsg.value = `Archivo "${file.name}" cargado. Pulsa Guardar cookies para aplicar.`
    feedbackType.value = 'success'
  } catch {
    feedbackMsg.value = 'No se pudo leer el archivo seleccionado.'
    feedbackType.value = 'error'
  } finally {
    input.value = ''
  }
}

async function saveCookies() {
  if (!cookiesText.value.trim()) {
    feedbackMsg.value = 'Pega el contenido de cookies.txt o selecciona el archivo primero.'
    feedbackType.value = 'error'
    return
  }

  saving.value = true
  feedbackMsg.value = ''
  try {
    const updated = await apiFetch<CookiesStatus>('/api/cookies', {
      method: 'POST',
      body: JSON.stringify({ content: cookiesText.value }),
    })
    cookiesText.value = ''
    emit('updated', updated)
    if (updated.has_auth_token && updated.has_ct0) {
      feedbackMsg.value = 'Cookies guardadas correctamente (auth_token y ct0 detectados).'
      feedbackType.value = 'success'
    } else {
      feedbackMsg.value =
        'Cookies guardadas, pero falta auth_token o ct0. Asegúrate de exportarlas tras iniciar sesión en x.com.'
      feedbackType.value = 'error'
    }
  } catch (err) {
    feedbackMsg.value = err instanceof ApiError ? err.message : 'Error al guardar cookies.'
    feedbackType.value = 'error'
  } finally {
    saving.value = false
  }
}

async function removeCookies() {
  deleting.value = true
  feedbackMsg.value = ''
  try {
    const updated = await apiFetch<CookiesStatus>('/api/cookies', {
      method: 'DELETE',
    })
    emit('updated', updated)
    feedbackMsg.value = 'Archivo cookies.txt eliminado del servidor.'
    feedbackType.value = 'success'
  } catch (err) {
    feedbackMsg.value = err instanceof ApiError ? err.message : 'No se pudieron eliminar.'
    feedbackType.value = 'error'
  } finally {
    deleting.value = false
  }
}

function formatDate(iso: string | null): string {
  if (!iso) return ''
  try {
    return new Date(iso).toLocaleString('es-MX', {
      dateStyle: 'medium',
      timeStyle: 'short',
    })
  } catch {
    return iso
  }
}
</script>

<template>
  <dialog
    ref="dialogEl"
    closedby="any"
    aria-labelledby="cookies-dialog-title"
    class="cookies-dialog"
  >
    <div class="dialog-header">
      <h1 id="cookies-dialog-title" class="dialog-title">Cookies NSFW (Cuenta secundaria)</h1>
      <button type="button" class="close-btn" aria-label="Cerrar ventana" @click="close">
        ✕
      </button>
    </div>

    <div class="status-box">
      <div class="status-row">
        <span class="status-label">Estado actual:</span>
        <span
          v-if="props.status.configured && props.status.has_auth_token && props.status.has_ct0"
          class="badge badge-ok"
        >
          ● Activas ({{ props.status.cookie_count }} cookies)
        </span>
        <span v-else-if="props.status.configured" class="badge badge-warn">
          ● Incompletas (falta auth_token/ct0)
        </span>
        <span v-else class="badge badge-warn">
          ○ Sin configurar
        </span>
      </div>
      <p v-if="props.status.updated_at" class="updated-at">
        Última actualización: {{ formatDate(props.status.updated_at) }}
      </p>
    </div>

    <details class="help-details">
      <summary>¿Cómo exportar cookies de forma segura?</summary>
      <ol class="help-steps">
        <li>Crea o abre una <strong>cuenta secundaria</strong> en <code>x.com</code> (no uses tu cuenta personal principal).</li>
        <li>En <em>Configuración → Privacidad y seguridad → Contenido que ves</em>, activa <strong>Mostrar contenido que pueda ser sensible</strong>.</li>
        <li>Usa una extensión como <em>Get cookies.txt LOCALLY</em> para exportar las cookies de <code>x.com</code> en formato Netscape y pégalas abajo.</li>
      </ol>
    </details>

    <div class="upload-row">
      <label class="btn btn-secondary btn-sm file-label">
        <span>Cargar archivo .txt</span>
        <input type="file" accept=".txt,text/plain" hidden @change="handleFileSelect" />
      </label>
      <span class="upload-hint">o pega el contenido Netscape directamente:</span>
    </div>

    <textarea
      v-model="cookiesText"
      class="input-field cookies-textarea"
      rows="6"
      spellcheck="false"
      placeholder="# Netscape HTTP Cookie File&#10;.x.com	TRUE	/	TRUE	...	auth_token	..."
      aria-label="Contenido de cookies.txt en formato Netscape"
    ></textarea>

    <div
      v-if="feedbackMsg"
      class="alert"
      :class="feedbackType === 'error' ? 'alert-error' : 'alert-success'"
      role="status"
    >
      {{ feedbackMsg }}
    </div>

    <div class="dialog-actions">
      <button
        v-if="props.status.configured"
        type="button"
        class="btn btn-danger btn-sm"
        :disabled="deleting || saving"
        @click="removeCookies"
      >
        {{ deleting ? 'Borrando...' : 'Eliminar cookies' }}
      </button>
      <div class="spacer"></div>
      <button type="button" class="btn btn-secondary btn-sm" @click="close">
        Cerrar
      </button>
      <button
        type="button"
        class="btn btn-primary btn-sm"
        :disabled="saving"
        @click="saveCookies"
      >
        {{ saving ? 'Guardando...' : 'Guardar cookies' }}
      </button>
    </div>
  </dialog>
</template>

<style scoped>
.cookies-dialog {
  width: min(94vw, 520px);
  max-height: 88dvh;
  margin: auto;
  padding: 20px;
  border-radius: var(--radius-lg);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-surface);
  color: var(--text-primary);
}

.cookies-dialog[open] {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.dialog-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.dialog-title {
  margin: 0;
  font-size: 1.12rem;
  font-weight: 800;
}

.close-btn {
  width: 36px;
  height: 36px;
  border-radius: 50%;
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.status-box {
  padding: 12px 14px;
  border-radius: var(--radius-md);
  background-color: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}

.status-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}

.status-label {
  font-size: 0.88rem;
  color: var(--text-secondary);
}

.updated-at {
  margin: 6px 0 0;
  font-size: 0.78rem;
  color: var(--text-secondary);
}

.help-details {
  font-size: 0.86rem;
  color: var(--text-secondary);
  background-color: #0b0d10;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 10px 14px;
}

.help-details summary {
  cursor: pointer;
  font-weight: 600;
  color: var(--text-primary);
}

.help-steps {
  margin: 10px 0 2px;
  padding-left: 18px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  line-height: 1.4;
}

.upload-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.file-label {
  cursor: pointer;
}

.upload-hint {
  font-size: 0.82rem;
  color: var(--text-secondary);
}

.cookies-textarea {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 1rem;
  min-height: 120px;
  resize: vertical;
}

.dialog-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 2px;
}

.spacer {
  flex: 1;
}
</style>
