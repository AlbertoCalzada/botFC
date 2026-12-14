# Invis de ForoCoches → Telegram

Vigila la **Newsletter oficial de ForoCoches** y, en cuanto publica un número con
códigos de invitación, te manda un mensaje a **Telegram** con los códigos ya
descifrados y botones para copiarlos y abrir la web de canje.

El canje lo haces tú: `forocoches.com/codigo/` tiene reCAPTCHA y se valida en el
servidor **antes** de mirar el código, así que ningún bot puede canjearlo (ni
comprobar si un código es válido) sin una persona delante.

```
GitHub Actions (cada 5 min)
        │  detecta número nuevo en Substack
        │  decodifica los códigos
        ▼
   Telegram (tu móvil)
   ┌──────────────────────────────────┐
   │ 🔑 Invis · Newsletter 25-nov     │
   │ 9nUPDxzvJ                        │
   │ KYn72bEzf                        │
   │ [Copiar 9nUPDxzvJ]               │
   │ [Copiar KYn72bEzf]               │
   │ [Abrir forocoches.com/codigo]    │
   └──────────────────────────────────┘
```

## Qué hace y qué no hace

| Sí | No |
|---|---|
| Detecta el número nuevo (API pública de Substack) | No canjea códigos |
| Quita la basura según la regla del número | No resuelve captchas |
| Ordena y envía hasta 6 candidatos (ajustable con `MAX_CODES`) | No comprueba si están usados |
| Manda aviso aunque no encuentre códigos | No vigila Telegram ni YouTube (no publican códigos) |
| Revisa ediciones del número durante 48 h y avisa de códigos nuevos | No repite códigos que ya te ha mandado |

## Requisitos

- Python 3.10 o superior (probado con 3.12).
- Un bot de Telegram creado con [@BotFather](https://t.me/BotFather).
- Tu `chat_id` de Telegram.
- Para 24/7 gratis: cuenta de GitHub + una base Redis gratuita de Upstash.

## 1. Crear el bot y obtener el chat_id

1. En Telegram, habla con **@BotFather** → `/newbot` → guarda el token
   (`123456:ABC...`).
2. Abre tu bot y mándale cualquier mensaje (así puedes recibir avisos).
3. Abre en el navegador:

   ```
   https://api.telegram.org/bot<TOKEN>/getUpdates
   ```

   Busca `"chat":{"id":123456789,...}`. Ese número es tu `TG_CHAT`.
   Si no aparece nada, manda otro mensaje al bot y recarga.

> Si el token se ha filtrado alguna vez (chat, captura, repo), revócalo en
> BotFather con `/revoke` y usa el nuevo. El token es la contraseña del bot.

## 2. Probarlo en tu PC

```powershell
cd C:\ruta\al\proyecto
py -m pip install -r requirements.txt

copy .env.example .env
notepad .env       # rellena TG_TOKEN y TG_CHAT
```

`.env` se lee automáticamente. Nunca se sube al repo (está en `.gitignore`).

```powershell
py bot.py --test       # mensaje de prueba a Telegram
py bot.py --preview    # enseña cómo quedaría el mensaje del último número
py bot.py --preview --send   # lo envía de verdad
py bot.py --once       # una pasada, como en el cron
py bot.py --loop       # vigila en bucle (~45 s). Rápido, pero exige PC encendido
```

`--preview` no toca el estado: puedes repetirlo sin miedo.

## 3. 24/7 gratis con GitHub Actions

### 3.1. Subir el proyecto

Crea un repo **público** (recomendado: los minutos de Actions son ilimitados;
en uno privado, un cron cada 5 min consume ~8.600 de los 2.000 minutos
gratuitos al mes). Los secretos de Actions están cifrados y no se ven aunque el
repo sea público.

```powershell
git init
git add .
git commit -m "vigilante de invis"
git branch -M main
git remote add origin https://github.com/TU_USUARIO/botFC.git
git push -u origin main
```

Comprueba que `.env` **no** está en el repo: `git status` no debe listarlo.

### 3.2. Estado persistente con Upstash

GitHub Actions arranca una máquina limpia en cada pasada. Sin estado, avisaría
del mismo número cada 5 minutos. Upstash Redis lo guarda por REST y su plan
gratuito sobra (unas 600 órdenes al día de 10.000).

1. Crea una base en [console.upstash.com](https://console.upstash.com).
2. Copia **UPSTASH_REDIS_REST_URL** y **UPSTASH_REDIS_REST_TOKEN**.

### 3.3. Secretos del repo

En GitHub: **Settings → Secrets and variables → Actions → New repository
secret**. Crea estos cuatro:

| Secreto | Valor |
|---|---|
| `TG_TOKEN` | token de BotFather |
| `TG_CHAT` | tu chat_id |
| `UPSTASH_URL` | URL REST de Upstash (sin `/` final) |
| `UPSTASH_TOKEN` | token REST de Upstash |

Opcional: cuántos códigos se muestran como máximo por aviso. Por defecto 6.
Para cambiarlo en la nube, crea una **repository variable** (pestaña
*Variables*, no *Secrets*) llamada `MAX_CODES` con el número. En local se pone
en `.env`.

### 3.4. Listo

El workflow `.github/workflows/watch.yml` corre cada 5 minutos, ejecuta los
tests del decodificador y llama a `bot.py --once`. También puedes lanzarlo a
mano desde **Actions → vigilar-newsletter → Run workflow**:

- **Sin marcar nada**: una pasada normal (como el cron).
- **Marcando “Enviar solo un mensaje de prueba a Telegram”**: manda un
  `✅ Prueba` usando los secretos del repo. Sirve para verificar la cadena
  GitHub → Telegram sin esperar a que salga un número nuevo.

Los números se editan a veces justo después de publicarse. El bot guarda un
hash del cuerpo de los dos últimos números y, durante 48 h, si cambian y
aparecen códigos nuevos, te manda otro aviso solo con los añadidos. Se puede
ajustar con `RECHECK_HOURS` y `RECHECK_POSTS`.

### 3.5. Reloj externo (importante desde 2026)

GitHub degradó los cron programados: desde finales de agosto de 2026 la
mayoría de workflows `*/5` corren **1-3 veces al día** en vez de 288, también
en repos nuevos. El workflow sigue siendo válido; lo que falla es el reloj.

La solución es disparar `workflow_dispatch` desde fuera. `qstash_setup.py`
crea un schedule de **Upstash QStash** (la misma cuenta que ya usas para el
estado) que pulsa ese botón **cada 2 minutos**. El plan gratuito de QStash da
1.000 mensajes/día y esto gasta 720.

1. Crea un token **fine-grained** de GitHub:
   [github.com/settings/personal-access-tokens/new](https://github.com/settings/personal-access-tokens/new)
   - Nombre: `botfc-dispatch`
   - Expiración: 1 año
   - Repository access: **Only select repositories → botFC**
   - Permissions → Repository permissions → **Actions: Read and write**
     (Metadata se marca sola).
2. Copia el **QSTASH_TOKEN** de la consola: [console.upstash.com/qstash](https://console.upstash.com/qstash)
   → parte superior, sección **Quickstart**.
3. En el proyecto:

   ```powershell
   py qstash_setup.py
   ```

   Pide los dos tokens sin mostrarlos, comprueba el de GitHub disparando el
   workflow una vez y crea el schedule. No los guarda en ningún archivo.

Comprobación:

- **QStash → Schedules**: el schedule `botfc-dispatch` con entregas en 204.
- **GitHub → Actions**: una ejecución nueva cada 2 minutos, disparador
  `workflow_dispatch`.

El cron de GitHub se deja como respaldo (si algún día vuelve a funcionar,
simplemente coincidirán dos pasadas; el estado evita duplicados). Para borrar
el schedule: `py qstash_setup.py --delete`.

Notas honestas sobre GitHub Actions:

- El cron **no es fiable** desde 2026: GitHub lo ejecuta en barridos y puede
  tardar horas. Para eso está el reloj externo de QStash (sección 3.5). Si el
  PC está encendido, `bot.py --loop` es aún más rápido.
- GitHub **desactiva los cron tras 60 días sin actividad** en el repo. Por eso
  hay un workflow `keepalive.yml` que hace un commit mensual. Si aun así se
  desactiva, entra en Actions y pulsa *Enable workflow*.
- En un repo privado, cambia el cron a `*/15` o usa un repo público.

## Cómo se decodifican los códigos

La newsletter no usa aritmética: publica el código con basura incrustada y la
frase siguiente dice qué quitar. Formatos reales soportados:

| Publicado | Regla | Código |
|---|---|---|
| `9nUPD87xzvJ` | Quita los 87 de cada número | `9nUPDxzvJ` |
| `SEXV11114j4st` | quitarles el 1111 | `SEXV4j4st` |
| `pPxxpddAC7` | quitar **una** x minúscula | `pPxpddAC7` |
| `U2WSb20bXnk` | quitar el número que va después del 19 | `U2WSbbXnk` |
| `g.3.q.B.v.D.z.Y.8.j.q` | quitar las Bs, los 3s y los puntos | `gqvDzY8jq` |
| `e.C.3.u.D.G.z.7.H.q` | (sin regla: se quitan puntos) | `eC3uDGz7Hq` |

Los tests usan fragmentos reales de la newsletter:

```powershell
py tests/test_decode.py
```

## Límites conocidos

- **Hasta 6 candidatos** por aviso. Cada intento cuesta un captcha; mandar 10
  solo quema intentos. El decodificador puntúa las variantes y muestra las
  mejores. En números antiguos con 6-8 códigos se muestran 6; si quieres subir
  el tope, define `MAX_CODES` (por ejemplo `MAX_CODES=8`).
- Semanas con `?`: no se sabe si el `?` sobra o sustituye a un carácter. Se
  ofrecen ambas variantes y se ordenan por probabilidad.
- El número del 28-nov-2025 cambió las reglas (modelos de TV Samsung): el bot
  avisa de que hay número nuevo pero no encuentra códigos clásicos.
- Cadencia irregular, más o menos mensual. No hay número todos los meses.

## Estructura

```
botFC/
├── bot.py                     # vigilante + envío a Telegram
├── decode.py                  # decodificador (texto → códigos)
├── qstash_setup.py            # reloj externo (QStash → workflow_dispatch)
├── tests/test_decode.py       # 14 casos reales
├── requirements.txt
├── .env.example
├── .github/workflows/
│   ├── watch.yml              # cron cada 5 min
│   └── keepalive.yml          # evita que GitHub desactive el cron
└── botForocoches.py           # script antiguo, obsoleto (solo referencia)
```

## Problemas típicos

| Síntoma | Causa / solución |
|---|---|
| `--test` no envía nada | `TG_TOKEN`/`TG_CHAT` vacíos o mal copiados en `.env` |
| Telegram 400 `can't parse entities` | Carácter raro en el título; revisa el log |
| Telegram 403 | No has hablado antes con el bot, o `TG_CHAT` no es tu chat |
| `copy_text` no aparece | Tu Telegram es antiguo; el texto en `<code>` también copia al tocarlo. El bot reintenta sin esos botones |
| Avisa del mismo número siempre | Falta Upstash en GitHub Actions (el workflow exige las dos variables) |
| Sale número nuevo y no avisa | Mira QStash → Schedules/Logs: schedule borrado, entregas en 401/403 (token caducado) o límite diario |
| El workflow solo corre al pulsar Run | El cron de GitHub está degradado; monta el reloj externo (sección 3.5) |
| No avisa en semanas | Es normal: la newsletter es irregular |
