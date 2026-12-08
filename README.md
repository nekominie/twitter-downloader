# X Video Vault (`x-downloader`)

Descargador web **privado** de videos y GIFs de X/Twitter, optimizado para móvil y diseñado para ejecutarse en Docker detrás de **Cloudflare Tunnel** (`nekomisystems.com`).

## Características

- **Acceso privado sin VPN:** Login protegido con `bcrypt`, sesión JWT en cookie `HttpOnly` + `SameSite=Strict`, protección CSRF y bloqueo por IP ante intentos fallidos (`CF-Connecting-IP`).
- **Anti-SSRF:** Solo acepta enlaces válidos de publicaciones en `x.com` / `twitter.com` (y enlaces compartidos tipo `fxtwitter`/`vxtwitter`).
- **Soporte NSFW inteligente:** Intenta extraer primero sin sesión para cuidar tu cuenta secundaria; si X exige sesión (+18 / sensible), reintenta automáticamente con `data/cookies.txt`. Puedes subir o renovar las cookies desde la propia interfaz web.
- **Compatible con Cloudflare Tunnel:** Cola de descarga asíncrona con barra de progreso para evitar errores `524 Timeout` en videos largos, conversión `+faststart` con `FFmpeg` y autolimpieza automática de archivos temporales.
- **Un solo puerto:** Un único contenedor multi-stage sirve tanto la API (FastAPI) como la SPA compilada (Vue 3 + Vite).

---

## 1. Configuración rápida (`.env`)

1. Revisa o edita el archivo `.env` en la raíz del proyecto (`d:\David\Miscelanea\x-downloader\.env`):
   - `APP_PORT=8095` (o el puerto libre que prefieras en tu servidor Windows 11).
   - `BIND_HOST=127.0.0.1` si `cloudflared` corre directamente en Windows (así nadie fuera del propio servidor puede tocar el puerto sin pasar por Cloudflare), o `0.0.0.0` si `cloudflared` corre en otro contenedor o quieres entrar por IP local (`192.168.x.x:8095`).
   - `ADMIN_USERNAME=tu_usuario`
   - `JWT_SECRET=...` (cadena aleatoria larga de al menos 32–64 caracteres).

2. **(Opcional pero recomendado)** Para no dejar tu contraseña en texto plano dentro de `.env`, genera su hash `bcrypt` codificado en Base64 (sin signos `$` para evitar conflictos con Docker Compose):

```powershell
docker compose run --rm x-downloader python -m app.cli hash-password
```

Pega el resultado en `ADMIN_PASSWORD_HASH=b64:...` y deja `ADMIN_PASSWORD=` vacío.

---

## 2. Levantar en Docker (Servidor Windows 11)

```powershell
cd d:\David\Miscelanea\x-downloader
docker compose up -d --build
```

*(Nota: si en Windows usas Docker Desktop con volúmenes montados y el contenedor reporta permisos al escribir cookies en `./data`, Docker Desktop en Windows maneja los permisos automáticamente sobre NTFS).*

---

## 3. Conectar con Cloudflare Tunnel (`nekomisystems.com`)

En tu panel de **Cloudflare Zero Trust → Networks → Tunnels** (o en tu `config.yml` de `cloudflared`), agrega un *Public Hostname*:

- **Subdomain:** por ejemplo `xvault` o `dl` (`dl.nekomisystems.com`)
- **Domain:** `nekomisystems.com`
- **Service Type:** `HTTP`
- **URL:** `localhost:8095` *(o `host.docker.internal:8095` si tu `cloudflared` corre dentro de otro contenedor Docker)*

Al entrar por `https://dl.nekomisystems.com`, el modo `COOKIE_SECURE=auto` detectará HTTPS automáticamente y marcará la cookie de sesión como `Secure`.

---

## 4. Actualizar `yt-dlp` cuando X haga cambios

Cuando X/Twitter cambie su API interna y algún video falle, actualiza a la última versión de `yt-dlp` reconstruyendo sin caché:

```powershell
docker compose build --no-cache
docker compose up -d
```

---

## 5. Uso de Cookies para contenido NSFW (+18)

1. Usa **siempre una cuenta secundaria** de X (nunca tu cuenta personal principal).
2. En esa cuenta secundaria ve a *Configuración y privacidad → Privacidad y seguridad → Contenido que ves* y activa **"Mostrar contenido que pueda ser sensible"**.
3. Exporta las cookies de `x.com` en formato Netscape `.txt` (por ejemplo, con la extensión *Get cookies.txt LOCALLY*).
4. Inicia sesión en tu web, toca el botón **NSFW** arriba a la derecha y sube el `.txt` o pega su contenido.
