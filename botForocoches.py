"""
Vigilante de invis de Forocoches con avisos por Telegram.

Fuentes (todas públicas y sin login):
  - Canal de Telegram:  t.me/s/forocoches_oficial
  - YouTube (RSS):      canales de ForoCoches y Electrik

Cada contenido nuevo te llega a tu Telegram, con los candidatos ya descifrados
si los hay, o con un aviso de "he mirado y no he encontrado nada".
El canje lo haces tú en https://forocoches.com/codigo/ (tiene reCAPTCHA).

OBSOLETO: este script queda sustituido por bot.py, que usa la Newsletter
(Substack) como única fuente y manda los códigos ya decodificados a Telegram.
Se conserva sólo como referencia histórica.

Preparación:
    pip install aiohttp beautifulsoup4
    # opcional, mejora la detección de cadenas aleatorias:
    pip install nostril

    export TG_TOKEN="..."     # token de @BotFather (NUNCA lo escribas en el código)
    export TG_CHAT="..."      # tu chat_id
    (en Windows PowerShell:  $env:TG_TOKEN="..."; $env:TG_CHAT="...")

Uso:
    python botForocoches.py            # vigila y avisa
    python botForocoches.py --open     # además abre la web de canje en el navegador
    python botForocoches.py --test     # manda un mensaje de prueba y sale
"""
import argparse
import asyncio
import os
import random
import re
import sys
import webbrowser
from datetime import datetime

from aiohttp import ClientSession, ClientTimeout
from bs4 import BeautifulSoup

TG_TOKEN = os.getenv("TG_TOKEN", "")
TG_CHAT = os.getenv("TG_CHAT", "")

EXCHANGE_URL = "https://forocoches.com/codigo/"
TELEGRAM_CHANNELS = ["forocoches_oficial"]
YOUTUBE_PAGES = {                       # nombre -> página del canal
    "YouTube ForoCoches": "https://www.youtube.com/forocoches",
    "YouTube Electrik": "https://www.youtube.com/electrikfc",
}
# Si la detección automática del canal falla, pon aquí los IDs (empiezan por UC...)
YOUTUBE_CHANNEL_IDS = {}                # {"YouTube ForoCoches": "UCxxxxxxxxxxxxxxxxxxxxxx"}

POLL_SECONDS = (15, 25)
HEARTBEAT_HOURS = 6                     # mensaje "sigo vivo" cada X horas (0 = nunca)
ALERT_AFTER_ERRORS = 5                  # avisa si una fuente falla N veces seguidas

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
COOKIES = {"CONSENT": "YES+1", "SOCS": "CAI"}   # evita la pantalla de cookies de YouTube en la UE

NUMBERS = {"CERO": "0", "UNO": "1", "DOS": "2", "TRES": "3", "CUATRO": "4",
           "CINCO": "5", "SEIS": "6", "SIETE": "7", "OCHO": "8", "NUEVE": "9"}


# ----------------------------- Descifrado ---------------------------------
def spelled_numbers(s: str) -> str:
    for word, digit in NUMBERS.items():
        s = s.replace(f"({word})", digit)
    return s


def get_operation(text: str) -> int:
    add = re.search(r"\+\s?(\d)", text)
    sub = re.search(r"(?<!\w)-\s?(\d)", text)
    if add:
        return int(add.group(1))
    if sub:
        return -int(sub.group(1))
    return 0


def wants_swap_case(text: str) -> bool:
    return bool(re.search(r"MAY[UÚ]S|MIN[UÚ]S", text.upper()))


def apply_operation(s: str, op: int, wrap: bool) -> str:
    out = []
    for c in s:
        if c.isdigit():
            n = int(c) + op
            out.append(str(n % 10 if wrap else n))
        else:
            out.append(c)
    return "".join(out)


def clean(s: str) -> str:
    return re.sub(r"[\W_]", "", s)


def looks_random(token: str) -> bool:
    try:
        from nostril import nonsense
        return nonsense(token)
    except Exception:
        return bool(re.search(r"\d", token)) and bool(re.search(r"[A-Za-z]", token))


def extract_candidates(text: str) -> list[str]:
    text = spelled_numbers(text)
    op = get_operation(text)
    swap = wants_swap_case(text)

    raw = []
    for pat in (r"(?:\w_){5,}\w", r"(?:\w\.){5,}\w", r"(?:\w\s){5,}\w"):
        raw += [clean(m.group(0)) for m in re.finditer(pat, text)]
    raw += [m.group(0) for m in re.finditer(r"\b[A-Za-z0-9]{9}\b", text)
            if looks_random(m.group(0))]

    out, seen = [], set()
    for r in raw:
        variants = {r}
        if swap:
            variants.add(r.swapcase())
        if op:
            variants |= {apply_operation(v, op, wrap) for v in variants for wrap in (True, False)}
        for v in variants:
            if v and v not in seen:
                seen.add(v)
                out.append(v)
    return out


# ------------------------------ Utilidades --------------------------------
def log(msg: str):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


async def fetch(session: ClientSession, url: str) -> str:
    async with session.get(url, headers=HEADERS, cookies=COOKIES) as r:
        r.raise_for_status()
        return await r.text()


async def notify(session: ClientSession, text: str):
    log("TG> " + text.replace("\n", " | ")[:140])
    if not (TG_TOKEN and TG_CHAT):
        log("   (TG_TOKEN/TG_CHAT sin configurar: no se envía)")
        return
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    try:
        async with session.post(url, data={"chat_id": TG_CHAT, "text": text,
                                           "disable_web_page_preview": "true"}) as r:
            if r.status != 200:
                log(f"   Telegram respondió {r.status}: {await r.text()}")
    except Exception as e:
        log(f"   error enviando a Telegram: {e}")


# ------------------------------- Fuentes ----------------------------------
# Cada fuente devuelve {id: (texto, url)}
async def telegram_items(session, channel: str) -> dict:
    html = await fetch(session, f"https://t.me/s/{channel}")
    soup = BeautifulSoup(html, "html.parser")
    items = {}
    for msg in soup.select("div.tgme_widget_message"):
        post_id = msg.get("data-post")
        if not post_id:
            continue
        body = msg.select_one("div.tgme_widget_message_text")
        text = body.get_text(" ") if body else ""
        items[post_id] = (text, f"https://t.me/{post_id}")
    return items


async def resolve_channel_id(session, name: str, page: str) -> str | None:
    if name in YOUTUBE_CHANNEL_IDS:
        return YOUTUBE_CHANNEL_IDS[name]
    html = await fetch(session, page)
    m = (re.search(r'"(?:externalId|channelId)":"(UC[\w-]{22})"', html)
         or re.search(r'channel/(UC[\w-]{22})', html))
    return m.group(1) if m else None


async def youtube_items(session, channel_id: str) -> dict:
    xml = await fetch(session, f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}")
    soup = BeautifulSoup(xml, "html.parser")
    items = {}
    for e in soup.find_all("entry"):
        vid = e.find("yt:videoid")
        if not vid:
            continue
        title = e.find("title").get_text() if e.find("title") else ""
        desc = e.find("media:description").get_text() if e.find("media:description") else ""
        items[f"yt:{vid.get_text()}"] = (f"{title}\n{desc}",
                                         f"https://www.youtube.com/watch?v={vid.get_text()}")
    return items


# --------------------------------- Main -----------------------------------
async def main(open_browser: bool, test: bool):
    async with ClientSession(timeout=ClientTimeout(total=20)) as session:
        if test:
            await notify(session, "✅ Prueba: el bot de invis funciona.")
            return

        # name -> async callable que devuelve items
        sources = {}
        for ch in TELEGRAM_CHANNELS:
            sources[f"Telegram {ch}"] = (lambda ch=ch: telegram_items(session, ch), False)
        for name, page in YOUTUBE_PAGES.items():
            try:
                cid = await resolve_channel_id(session, name, page)
            except Exception as e:
                cid = None
                log(f"no pude leer {page}: {e}")
            if cid:
                sources[name] = (lambda cid=cid: youtube_items(session, cid), True)
            else:
                await notify(session, f"⚠️ No he podido localizar el canal de {name}. "
                                      f"Pon su ID en YOUTUBE_CHANNEL_IDS.")

        seen = {n: set() for n in sources}
        errors = {n: 0 for n in sources}
        first = {n: True for n in sources}
        last_beat = datetime.now()
        checks = 0

        await notify(session, "🟢 Vigilante iniciado. Fuentes: " + ", ".join(sources))

        while True:
            for name, (getter, is_video) in sources.items():
                try:
                    items = await getter()
                    errors[name] = 0
                except Exception as e:
                    errors[name] += 1
                    log(f"error en {name}: {e}")
                    if errors[name] == ALERT_AFTER_ERRORS:
                        await notify(session, f"⚠️ {name} falla desde hace {ALERT_AFTER_ERRORS} intentos: {e}")
                    continue

                for item_id, (text, url) in items.items():
                    if item_id in seen[name]:
                        continue
                    seen[name].add(item_id)
                    if first[name]:
                        continue            # no procesar el histórico

                    cands = extract_candidates(text)
                    if cands:
                        msg = (f"🔑 Posibles invis en {name}\n{url}\n\n"
                               + "\n".join(cands[:15])
                               + f"\n\nCanjear: {EXCHANGE_URL}")
                        with open("invis.txt", "a") as f:
                            f.write(f"# {url}\n" + "\n".join(cands) + "\n\n")
                    else:
                        extra = ("\nEs un vídeo: el código puede ir dentro, míralo tú."
                                 if is_video else
                                 "\nPuede ir en una imagen o vídeo adjunto, mira el post.")
                        msg = f"👀 Contenido nuevo en {name}, no encuentro código en el texto.\n{url}{extra}"
                    await notify(session, msg)
                    if open_browser:
                        webbrowser.open(url)
                        if cands:
                            webbrowser.open(EXCHANGE_URL)
                first[name] = False

            checks += 1
            if HEARTBEAT_HOURS and (datetime.now() - last_beat).total_seconds() > HEARTBEAT_HOURS * 3600:
                await notify(session, f"💤 Sigo vigilando. {checks} comprobaciones, sin novedades desde el último aviso.")
                last_beat = datetime.now()
            await asyncio.sleep(random.uniform(*POLL_SECONDS))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--open", action="store_true", help="abrir el post y la web de canje en el navegador")
    ap.add_argument("--test", action="store_true", help="enviar mensaje de prueba y salir")
    args = ap.parse_args()
    try:
        asyncio.run(main(args.open, args.test))
    except KeyboardInterrupt:
        sys.exit(0)