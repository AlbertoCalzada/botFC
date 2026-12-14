"""
Vigilante de invis de ForoCoches -> Telegram.

Fuente: la Newsletter oficial (Substack público), que es la única que publica
códigos de invitación de verdad. El canal de Telegram es un bot de "temas
trending" diario y YouTube lleva años sin publicar, así que no se vigilan.

Flujo: detecta el número nuevo -> decodifica los códigos -> te manda un mensaje
a Telegram con botones para copiar el código y abrir forocoches.com/codigo/.
El captcha y el canje los haces tú.

Uso:
    python bot.py --test        # mensaje de prueba
    python bot.py --preview     # enseña el último número decodificado, sin enviar
    python bot.py --preview --send
    python bot.py --once        # una pasada (para cron / GitHub Actions)
    python bot.py --loop        # vigila en bucle (útil con el PC encendido)
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import json
import os
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import aiohttp
from bs4 import BeautifulSoup

from decode import Decoded, decode_blocks


# ----------------------------- Configuración ------------------------------

def _load_dotenv(path: Path) -> None:
    """Lee un .env sencillo sin dependencias externas."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(Path(__file__).with_name(".env"))

TG_TOKEN = os.getenv("TG_TOKEN", "").strip()
TG_CHAT = os.getenv("TG_CHAT", "").strip()
UPSTASH_URL = os.getenv("UPSTASH_URL", "").strip().rstrip("/")
UPSTASH_TOKEN = os.getenv("UPSTASH_TOKEN", "").strip()

SUBSTACK_API = os.getenv(
    "SUBSTACK_API", "https://newsletter.forocoches.com/api/v1/posts?limit=5"
).strip()
EXCHANGE_URL = os.getenv("EXCHANGE_URL", "https://forocoches.com/codigo/").strip()
POLL_SECONDS = float(os.getenv("POLL_SECONDS", "45"))
FIRST_RUN_HOURS = float(os.getenv("FIRST_RUN_HOURS", "12"))
MAX_POSTS_PER_RUN = int(os.getenv("MAX_POSTS_PER_RUN", "3"))
# Cuántos códigos como máximo se muestran por aviso (los mejores puntuados).
MAX_CODES = max(1, int(os.getenv("MAX_CODES") or "6"))
# Los números se editan a menudo justo después de publicarse (códigos añadidos
# o corregidos). Se revisan las últimas ediciones durante unas horas.
RECHECK_HOURS = float(os.getenv("RECHECK_HOURS", "48"))
RECHECK_POSTS = int(os.getenv("RECHECK_POSTS", "2"))
STATE_KEY = "fc:last_id"

_default_state = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "botFC" / "state.json"
STATE_PATH = Path(os.getenv("STATE_PATH") or _default_state)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120 Safari/537.36",
    "Accept-Language": "es-ES,es;q=0.9",
}


# --------------------------------- Log ------------------------------------

def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def _dt(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def age_hours(post: dict) -> float:
    published = _dt(post.get("post_date", ""))
    if not published:
        return 1e9
    return (datetime.now(timezone.utc) - published).total_seconds() / 3600


# -------------------------------- Estado ----------------------------------

class JsonState:
    """Estado en un JSON local (en %LOCALAPPDATA% por defecto)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    async def get(self, key: str) -> str | None:
        return self._read().get(key)

    async def set(self, key: str, value: str) -> None:
        data = self._read()
        data[key] = value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)


class UpstashState:
    """Estado en Upstash Redis por REST (gratis y sin tarjeta)."""

    def __init__(self, session: aiohttp.ClientSession, base: str, token: str) -> None:
        self.session = session
        self.base = base
        self.headers = {"Authorization": f"Bearer {token}"}

    async def get(self, key: str) -> str | None:
        async with self.session.get(f"{self.base}/get/{key}", headers=self.headers) as resp:
            if resp.status != 200:
                log(f"Upstash GET {resp.status}: {await resp.text()}")
                return None
            data = await resp.json(content_type=None)
        return data.get("result")

    async def set(self, key: str, value: str) -> None:
        async with self.session.post(
            f"{self.base}/set/{key}", data=value.encode(), headers=self.headers
        ) as resp:
            if resp.status != 200:
                log(f"Upstash SET {resp.status}: {await resp.text()}")


def has_upstash() -> bool:
    return bool(UPSTASH_URL and UPSTASH_TOKEN)


# -------------------------------- Telegram --------------------------------

def build_keyboard(codes: list[str]) -> dict:
    rows = [[{"text": f"Copiar  {c}", "copy_text": {"text": c}}] for c in codes]
    rows.append([{"text": "Abrir forocoches.com/codigo", "url": EXCHANGE_URL}])
    return {"inline_keyboard": rows}


def _strip_copy_buttons(keyboard: dict) -> dict:
    rows = [
        [b for b in row if "copy_text" not in b]
        for row in keyboard.get("inline_keyboard", [])
    ]
    return {"inline_keyboard": [row for row in rows if row]}


async def tg_send(
    session: aiohttp.ClientSession, text: str, keyboard: dict | None = None
) -> bool:
    if not (TG_TOKEN and TG_CHAT):
        log("(sin TG_TOKEN/TG_CHAT: no se envía)")
        print(text)
        if keyboard:
            print(json.dumps(keyboard, ensure_ascii=False))
        return False

    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    payload: dict = {
        "chat_id": TG_CHAT,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }

    for _ in range(2):
        if keyboard:
            payload["reply_markup"] = json.dumps(keyboard, ensure_ascii=False)
        try:
            async with session.post(url, json=payload) as resp:
                body = await resp.text()
                if resp.status == 200:
                    return True
                if resp.status == 429:
                    retry = 3
                    try:
                        retry = int(json.loads(body)["parameters"]["retry_after"])
                    except (ValueError, KeyError, TypeError):
                        pass
                    log(f"Telegram 429, espero {retry}s")
                    await asyncio.sleep(min(retry, 30))
                    continue
                log(f"Telegram {resp.status}: {body[:300]}")
                if keyboard and "copy_text" in body:
                    log("copy_text no soportado, reintento sin esos botones")
                    keyboard = _strip_copy_buttons(keyboard)
                    continue
                return False
        except aiohttp.ClientError as exc:
            log(f"error de red hablando con Telegram: {exc}")
            return False
    return False


def message_for(
    post: dict,
    decoded: Decoded,
    *,
    updated: bool = False,
    codes_override: list[str] | None = None,
) -> tuple[str, dict | None]:
    title = html.escape(post.get("title") or "Newsletter")
    link = post.get("canonical_url") or post.get("url") or "https://newsletter.forocoches.com"
    codes = codes_override if codes_override is not None else [c.code for c in decoded.candidates]

    if not codes:
        text = (
            "👀 <b>Número nuevo, sin códigos en el texto</b>\n"
            f"<i>{title}</i>\n\n"
            "No he encontrado nada que parezca un código. Puede que este número "
            "no traiga invis.\n\n"
            f'<a href="{html.escape(link)}">Ver el número</a>'
        )
        return text, None

    if updated:
        header = "🆕 <b>Códigos nuevos · Newsletter de ForoCoches</b>"
        intro = "El número se ha editado y han aparecido estos códigos:"
    else:
        header = "🔑 <b>Invis · Newsletter de ForoCoches</b>"
        intro = "Toca para copiar:"

    lines = [header, f"<i>{title}</i>", "", intro]
    lines += [f"<code>{html.escape(code)}</code>" for code in codes]
    if decoded.instruction:
        lines += ["", f"Regla: <i>{html.escape(decoded.instruction)}</i>"]
    lines += ["", f'<a href="{html.escape(link)}">Ver el número</a>']
    return "\n".join(lines), build_keyboard(codes)


# -------------------------------- Fuente ----------------------------------

async def fetch_posts(session: aiohttp.ClientSession) -> list[dict]:
    async with session.get(SUBSTACK_API, headers=HEADERS) as resp:
        resp.raise_for_status()
        data = await resp.json(content_type=None)
    posts = data.get("posts") or []
    return [p for p in posts if p.get("id")]


def post_blocks(post: dict) -> list[str]:
    soup = BeautifulSoup(post.get("body_html") or "", "html.parser")
    nodes = soup.find_all(["p", "h1", "h2", "h3", "li", "blockquote"])
    return [node.get_text(" ", strip=True) for node in nodes if node.get_text(strip=True)]


def body_hash(post: dict) -> str:
    return hashlib.sha1((post.get("body_html") or "").encode("utf-8")).hexdigest()


def _parse_codes(raw: str | None) -> list[str]:
    """Códigos guardados en el estado (JSON). Tolera el formato viejo '1'."""
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(value, list):
        return []
    return [str(code) for code in value]


async def handle_post(
    session: aiohttp.ClientSession,
    state: JsonState | UpstashState,
    post: dict,
    send: bool,
    dry_run: bool,
) -> bool:
    post_id = str(post["id"])
    decoded = decode_blocks(post_blocks(post), max_candidates=MAX_CODES)
    text, keyboard = message_for(post, decoded)

    count = len(decoded.candidates)
    when = (post.get("post_date") or "")[:16]
    # No se imprimen los códigos: en un repo público los logs de Actions son
    # públicos. El mensaje de Telegram ya te los lleva a ti.
    log(f"número {post_id} ({when}): {count} candidato(s)")

    if dry_run or not send:
        print("-" * 60)
        print(text)
        if keyboard:
            print(json.dumps(keyboard, ensure_ascii=False))
        print("-" * 60)
        return True

    if not await tg_send(session, text, keyboard):
        log("no se pudo enviar; no marco el número como visto")
        return False

    codes = [c.code for c in decoded.candidates]
    await state.set(f"fc:sent:{post_id}", json.dumps(codes, ensure_ascii=False))
    await state.set(f"fc:hash:{post_id}", body_hash(post))
    return True


async def check_once(
    session: aiohttp.ClientSession,
    state: JsonState | UpstashState,
    *,
    send: bool = True,
    dry_run: bool = False,
    preview_only: bool = False,
) -> int:
    posts = await fetch_posts(session)
    if not posts:
        log("la API no devolvió posts")
        return 0

    posts.sort(key=lambda p: int(p["id"]))

    if preview_only:
        post = posts[-1]
        await handle_post(session, state, post, send=send, dry_run=dry_run)
        return 0

    last = await state.get(STATE_KEY)

    if not last:
        newest = posts[-1]
        recent = [p for p in posts if age_hours(p) <= FIRST_RUN_HOURS]
        log(f"primera ejecución: {len(recent)} números recientes de {len(posts)}")
        ok = True
        for post in recent:
            if await state.get(f"fc:sent:{post['id']}") is not None:
                continue
            if not await handle_post(session, state, post, send=send, dry_run=dry_run):
                ok = False
                break
        if ok:
            await state.set(STATE_KEY, str(newest["id"]))
        return len(recent)

    new = [p for p in posts if int(p["id"]) > int(last)]
    if len(new) > MAX_POSTS_PER_RUN:
        log(f"{len(new)} números nuevos; proceso sólo los {MAX_POSTS_PER_RUN} últimos")
        new = new[-MAX_POSTS_PER_RUN:]

    processed: list[int] = []
    for post in new:
        if await state.get(f"fc:sent:{post['id']}") is not None:
            processed.append(int(post["id"]))
            continue
        if not await handle_post(session, state, post, send=send, dry_run=dry_run):
            break
        processed.append(int(post["id"]))

    if processed:
        await state.set(STATE_KEY, str(max(processed)))

    await recheck_recent(session, state, posts, send=send, dry_run=dry_run)
    return len(new)


async def recheck_recent(
    session: aiohttp.ClientSession,
    state: JsonState | UpstashState,
    posts: list[dict],
    *,
    send: bool = True,
    dry_run: bool = False,
) -> None:
    """Si un número ya enviado se edita y añade códigos, avisa otra vez."""
    for post in posts[-RECHECK_POSTS:]:
        if age_hours(post) > RECHECK_HOURS:
            continue

        post_id = str(post["id"])
        sent_raw = await state.get(f"fc:sent:{post_id}")
        if sent_raw is None:
            continue  # todavía no se ha procesado

        digest = body_hash(post)
        old_hash = await state.get(f"fc:hash:{post_id}")
        if old_hash == digest:
            continue
        if old_hash is None:
            # Estado viejo sin hash: se toma como base sin reenviar nada.
            await state.set(f"fc:hash:{post_id}", digest)
            continue

        decoded = decode_blocks(post_blocks(post), max_candidates=MAX_CODES)
        new_codes = [c.code for c in decoded.candidates]
        old_codes = _parse_codes(sent_raw)
        additions = [code for code in new_codes if code not in old_codes]

        if additions:
            log(f"número {post_id} editado: {len(additions)} código(s) nuevo(s)")
            text, keyboard = message_for(
                post, decoded, updated=True, codes_override=additions
            )
            if dry_run or not send:
                print("-" * 60)
                print(text)
                if keyboard:
                    print(json.dumps(keyboard, ensure_ascii=False))
                print("-" * 60)
                continue
            if not await tg_send(session, text, keyboard):
                log("no se pudo enviar la actualización; se reintentará")
                continue
            merged = old_codes + additions
            await state.set(f"fc:sent:{post_id}", json.dumps(merged, ensure_ascii=False))

        await state.set(f"fc:hash:{post_id}", digest)


async def run_loop(session: aiohttp.ClientSession, state, send: bool) -> None:
    log(f"vigilando {SUBSTACK_API} cada ~{POLL_SECONDS:.0f}s")
    while True:
        try:
            await check_once(session, state, send=send)
        except Exception as exc:  # noqa: BLE001
            log(f"error en la pasada: {type(exc).__name__}: {exc}")
        delay = POLL_SECONDS * random.uniform(0.85, 1.15)
        await asyncio.sleep(delay)


# --------------------------------- Main -----------------------------------

async def main(args: argparse.Namespace) -> int:
    timeout = aiohttp.ClientTimeout(total=30)

    if args.once and os.getenv("GITHUB_ACTIONS") and not has_upstash():
        log("ERROR: en GitHub Actions necesitas UPSTASH_URL y UPSTASH_TOKEN; "
            "sin estado persistente avisaría del mismo número en cada ejecución.")
        return 2

    async with aiohttp.ClientSession(timeout=timeout) as session:
        state = (
            UpstashState(session, UPSTASH_URL, UPSTASH_TOKEN)
            if has_upstash()
            else JsonState(STATE_PATH)
        )

        if args.test:
            ok = await tg_send(
                session,
                "✅ Prueba: el vigilante de invis está vivo.\n"
                f"Fuente: {html.escape(SUBSTACK_API)}",
            )
            log("mensaje de prueba enviado" if ok else "no se pudo enviar la prueba")
            return 0 if ok else 1

        if args.preview:
            await check_once(session, state, send=args.send, dry_run=not args.send, preview_only=True)
            return 0

        if args.once:
            await check_once(session, state, send=True)
            return 0

        await run_loop(session, state, send=True)
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Vigilante de invis de ForoCoches")
    parser.add_argument("--test", action="store_true", help="enviar un mensaje de prueba y salir")
    parser.add_argument("--preview", action="store_true", help="decodificar el último número y enseñarlo")
    parser.add_argument("--send", action="store_true", help="con --preview: enviarlo de verdad")
    parser.add_argument("--once", action="store_true", help="una sola pasada (cron)")
    parser.add_argument("--loop", action="store_true", help="vigilar en bucle")
    ns = parser.parse_args()

    if not (ns.test or ns.preview or ns.once or ns.loop):
        ns.loop = True

    try:
        raise SystemExit(asyncio.run(main(ns)))
    except KeyboardInterrupt:
        sys.exit(0)
