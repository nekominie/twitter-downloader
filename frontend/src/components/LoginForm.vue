<script setup lang="ts">
import { ref } from 'vue'
import { apiFetch, ApiError } from '../api'
import type { AuthStatus } from '../types'

const emit = defineEmits<{
  (e: 'authenticated', user: AuthStatus): void
}>()

const username = ref('')
const password = ref('')
const remember = ref(true)
const showPassword = ref(false)
const loading = ref(false)
const errorMsg = ref('')

async function submitLogin() {
  errorMsg.value = ''
  loading.value = true
  try {
    const res = await apiFetch<AuthStatus>(
      '/api/auth/login',
      {
        method: 'POST',
        body: JSON.stringify({
          username: username.value,
          password: password.value,
          remember: remember.value,
        }),
      },
      true,
    )
    password.value = ''
    emit('authenticated', res)
  } catch (err) {
    if (err instanceof ApiError) {
      errorMsg.value = err.message
    } else {
      errorMsg.value = 'No se pudo conectar con el servidor.'
    }
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <main class="login-wrapper">
    <section class="card login-card" aria-labelledby="login-heading">
      <div class="brand-header">
        <div class="brand-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="26" height="26" fill="none">
            <path
              d="M12 4v11m0 0l-4.5-4.5M12 15l4.5-4.5M5 20h14"
              stroke="#1d9bf0"
              stroke-width="2.4"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
        </div>
        <div>
          <h1 id="login-heading" class="login-title">X Video Vault</h1>
          <p class="login-subtitle">Acceso privado · Nekomi Systems</p>
        </div>
      </div>

      <form class="login-form" @submit.prevent="submitLogin">
        <div class="field-group">
          <label for="username" class="field-label">Usuario</label>
          <input
            id="username"
            v-model="username"
            name="username"
            type="text"
            class="input-field"
            autocomplete="username"
            spellcheck="false"
            autocorrect="off"
            autocapitalize="none"
            enterkeyhint="next"
            placeholder="Tu usuario"
            required
          />
        </div>

        <div class="field-group">
          <label for="current-password" class="field-label">Contraseña</label>
          <div class="password-box">
            <input
              id="current-password"
              v-model="password"
              name="password"
              :type="showPassword ? 'text' : 'password'"
              class="input-field password-input"
              autocomplete="current-password"
              enterkeyhint="done"
              placeholder="Tu contraseña"
              required
            />
            <button
              type="button"
              class="toggle-pwd-btn"
              :aria-label="showPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'"
              @click="showPassword = !showPassword"
            >
              {{ showPassword ? 'Ocultar' : 'Ver' }}
            </button>
          </div>
        </div>

        <label class="remember-row">
          <input v-model="remember" type="checkbox" name="remember" />
          <span>Mantener sesión en este dispositivo (30 días)</span>
        </label>

        <div v-if="errorMsg" class="alert alert-error" role="alert">
          {{ errorMsg }}
        </div>

        <button type="submit" class="btn btn-primary submit-btn" :disabled="loading">
          <span v-if="loading" class="spinner" aria-hidden="true"></span>
          <span>{{ loading ? 'Verificando...' : 'Iniciar sesión' }}</span>
        </button>
      </form>
    </section>
  </main>
</template>

<style scoped>
.login-wrapper {
  width: 100%;
  max-width: 440px;
  margin: 0 auto;
  padding: 24px 16px;
}

.login-card {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.brand-header {
  display: flex;
  align-items: center;
  gap: 14px;
}

.brand-icon {
  width: 48px;
  height: 48px;
  border-radius: 14px;
  background-color: var(--accent-soft);
  border: 1px solid rgba(29, 155, 240, 0.3);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.login-title {
  margin: 0;
  font-size: 1.35rem;
  font-weight: 800;
  letter-spacing: -0.02em;
}

.login-subtitle {
  margin: 2px 0 0;
  font-size: 0.86rem;
  color: var(--text-secondary);
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.field-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.field-label {
  font-size: 0.88rem;
  font-weight: 600;
  color: var(--text-secondary);
}

.password-box {
  position: relative;
  display: flex;
  align-items: center;
}

.password-input {
  padding-right: 78px;
}

.toggle-pwd-btn {
  position: absolute;
  right: 8px;
  min-height: 36px;
  padding: 0 12px;
  border-radius: 10px;
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: 0.82rem;
  font-weight: 600;
}

.toggle-pwd-btn:hover {
  color: var(--text-primary);
}

.remember-row {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 0.9rem;
  color: var(--text-secondary);
  cursor: pointer;
  user-select: none;
}

.remember-row input[type="checkbox"] {
  width: 18px;
  height: 18px;
  flex-shrink: 0;
}

.submit-btn {
  width: 100%;
  margin-top: 4px;
}
</style>
