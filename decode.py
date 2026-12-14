"""
Decodificador de los códigos de invitación de la Newsletter de ForoCoches.

Los códigos NO usan aritmética. Se publica el código con "basura" incrustada
y la frase siguiente dice qué hay que quitar. Ejemplos reales de la newsletter:

    "9nUPD87xzvJ"          + "Quita los 87 de cada número."             -> 9nUPDxzvJ
    "SEXV11114j4st"        + "quitarles el 1111 de AliExpress"           -> SEXV4j4st
    "pPxxpddAC7"           + "quitar una x minúscula"                    -> pPxpddAC7
    "U2WSb20bXnk"          + "quitar el número que va después del 19"    -> U2WSbbXnk
    "e.C.3.u.D.G.z.7.H.q"  (sin instrucción: se quitan los puntos)       -> eC3uDGz7Hq

Este módulo no hace red ni conoce Telegram: sólo texto -> códigos.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = ["Candidate", "Decoded", "decode_blocks", "decode_text"]

# Un "token" es una posible cadena ofuscada. Permite separadores dentro
# (puntos, guiones, comas, '?') porque el formato cambia cada semana.
TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._,\-?]{6,25}$")
MIN_ALNUM = 7
# Tope de candidatos que se devuelven. Los números antiguos llegaron a traer
# 6-8 códigos; bot.py puede sobrescribirlo con la variable MAX_CODES.
MAX_CANDIDATES = 6

INSTRUCTION_RE = re.compile(
    r"(?i)\b(quita|quitar|quitad|quitarle|quitarles|sobra|sobran|elimina|eliminad|"
    r"borra|borrad|sustituye|cambia|cambiad|fuera)\b"
)

SPLIT_Y = re.compile(r"\s+y\s+", re.I)

# Palabras que aparecen sueltas y no son códigos.
STOPWORDS = {
    "forocoches", "instagram", "telegram", "youtube", "twitter", "facebook",
    "samsung", "aliexpress", "substack", "newsletter", "shurs", "shur",
}

# "quita los guiones", "quita los puntos", etc.
CHAR_WORDS = (
    ("interrogaci", "?"),
    ("guion", "-"),
    ("punto", "."),
    ("coma", ","),
    ("espacio", " "),
)


@dataclass(frozen=True)
class Candidate:
    """Un código propuesto, de dónde salió y qué regla se aplicó."""

    code: str
    source: str
    rule: str


@dataclass
class Decoded:
    candidates: list[Candidate] = field(default_factory=list)
    instruction: str | None = None


# --------------------------------------------------------------------------
# Utilidades de texto
# --------------------------------------------------------------------------

def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\u00a0", " ")).strip()


def _alnum_count(text: str) -> int:
    return sum(1 for c in text if c.isalnum())


def _replace_last(text: str, sub: str, new: str) -> str:
    i = text.rfind(sub)
    if i < 0:
        return text
    return text[:i] + new + text[i + len(sub):]


def _strip_seps(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", text)


def is_token(text: str) -> bool:
    """¿Esta cadena suelta parece un código ofuscado y no una palabra?"""
    text = text.strip().strip(".,;:")
    if not (8 <= len(text) <= 26):
        return False
    if not TOKEN_RE.match(text):
        return False
    if _alnum_count(text) < MIN_ALNUM:
        return False
    if text.lower() in STOPWORDS:
        return False
    # Al menos una señal de que no es una palabra normal.
    has_digit = bool(re.search(r"\d", text))
    has_sep = bool(re.search(r"[._,\-?]", text))
    mixed_case = bool(re.search(r"[A-Z]", text)) and bool(re.search(r"[a-z]", text))
    return has_digit or has_sep or mixed_case


# --------------------------------------------------------------------------
# Localizar los códigos
# --------------------------------------------------------------------------

def find_blocks(blocks: list[str]) -> list[tuple[str, int]]:
    """Devuelve (token, peso). El peso alto = más probable que sea un código."""
    found: list[tuple[str, int]] = []

    for raw in blocks:
        text = _norm(raw)
        if not text:
            continue

        has_eyes = "\U0001F440" in text  # 👀 marca los códigos en varios números
        if has_eyes:
            text = text.rsplit("\U0001F440", 1)[-1]

        # Quitar emojis / viñetas iniciales.
        text = re.sub(r"^[^\w]+", "", text).strip()
        if not text:
            continue

        parts = SPLIT_Y.split(text)
        if len(parts) >= 2 and all(is_token(p) for p in parts):
            weight = 3 if has_eyes else 2
            found.extend((p, weight) for p in parts)
            continue

        words = text.split()
        if 1 <= len(words) <= 4 and all(is_token(w) for w in words):
            weight = 3 if (has_eyes or len(words) == 1) else 2
            found.extend((w, weight) for w in words)

    return found


def find_instruction(blocks: list[str]) -> str | None:
    """
    La última frase con verbo tipo "quita" que además describa algo que quitar.
    Así se evita confundirla con un titular del tipo "mi madre me quita el coche".
    """
    best = None
    for raw in blocks:
        text = _norm(raw)
        if not INSTRUCTION_RE.search(text):
            continue
        junks, _ = parse_junk(text)
        if junks:
            best = text
    return best[:240] if best else None


def parse_junk(instruction: str | None) -> tuple[list[str], bool]:
    """
    Extrae la lista de basura a eliminar y si la instrucción habla en singular
    ("una x"). Devuelve (basuras, singular).

    Cubre los formatos vistos en la newsletter:
        "Quita los 87 de cada número."
        "quitarles el 1111 de AliExpress"
        "quitar una x minúscula"
        "quitar el número que va después del 19"
        "quitar las Bs, los 3s y los puntos"
    """
    if not instruction:
        return [], False

    singular = bool(re.search(r"(?i)\buna?\s+(?:sola\s+)?[a-z0-9?]", instruction))
    junks: list[str] = []

    def add(value: str | None) -> None:
        if value and value not in junks:
            junks.append(value)

    # Separadores por su nombre: "los puntos", "los guiones", "las comas"...
    low = instruction.lower()
    for word, char in CHAR_WORDS:
        if re.search(rf"\b{word}\w*\b", low):
            add(char)

    # Plurales de una letra o un dígito: "las Bs", "los 3s".
    for m in re.finditer(r"(?i)\b(?:los|las)\s+([a-zA-Z]|\d)s\b", instruction):
        add(m.group(1))

    # "quitar el número que va después del 19" -> 20
    m = re.search(r"(?i)despu[eé]s\s+del\s+(\d{1,4})", instruction)
    if m:
        add(str(int(m.group(1)) + 1))

    # Comillas explícitas: quitar la "x"
    m = re.search(r"[\"“”'«»]([^\"“”'«»]{1,6})[\"“”'«»]", instruction)
    if m:
        add(m.group(1))

    # "una x minúscula", "la letra x"
    m = re.search(r"(?i)\b(?:una?|la\s+letra|el)\s+([a-zA-Z])\s*(?:min[uú]scula|may[uú]scula)", instruction)
    if m:
        add(m.group(1))

    # "quita los 87", "quitarles el 1111"
    m = re.search(r"(?i)\b(?:los|las|el|la|les)\s+(\d{2,4})\b", instruction)
    if m:
        add(m.group(1))

    m = re.search(r"\b(\d{2,4})\b", instruction)
    if m:
        add(m.group(1))

    return junks, singular


def wants_swap_case(instruction: str | None) -> bool:
    return bool(re.search(r"(?i)may[uú]scul|min[uú]scul", instruction or "")) and bool(
        re.search(r"(?i)may[uú]scul", instruction or "")
    )


# --------------------------------------------------------------------------
# Generar variantes
# --------------------------------------------------------------------------

def build_variants(
    token: str, junks: list[str], singular: bool, swap: bool
) -> list[tuple[str, str]]:
    """Lista de (regla, variante) en orden de preferencia."""
    out: list[tuple[str, str]] = []

    def add(rule: str, value: str) -> None:
        if value and value != token and value not in (v for _, v in out):
            out.append((rule, value))

    applied = [j for j in junks if j and j in token]
    if applied:
        if singular and len(applied) == 1 and token.count(applied[0]) > 1:
            # "quitar una x minúscula": sólo una, no todas.
            add(f"quitando una «{applied[0]}»", _replace_last(token, applied[0], ""))
        else:
            combined = token
            for junk in applied:
                combined = combined.replace(junk, "")
            labels = ", ".join(f"«{j}»" for j in applied)
            add(f"quitando {labels}", combined)
            if len(applied) == 1:
                add(f"quitando el último «{applied[0]}»", _replace_last(token, applied[0], ""))
                add(f"quitando el primer «{applied[0]}»", token.replace(applied[0], "", 1))

    cleaned = _strip_seps(token)
    if cleaned != token and not any(j in cleaned for j in applied):
        add("quitando separadores", cleaned)

    if "?" in token:
        add("quitando el «?»", token.replace("?", ""))
        # El '?' puede ser un carácter perdido: se ofrece también tal cual.
        out.append(("tal cual (con «?»)", token))

    if not out:
        out.append(("tal cual", token))

    if swap:
        out.extend((f"{rule} + mayúsculas/minúsculas", value.swapcase()) for rule, value in list(out))

    return out


def _valid(code: str) -> bool:
    return (
        7 <= len(code) <= 20
        and bool(re.fullmatch(r"[A-Za-z0-9?]+", code))
        and _alnum_count(code) >= MIN_ALNUM
        and not code.isdigit()
    )


def _score(code: str, weight: int, junk_applied: bool) -> int:
    score = weight
    if 8 <= len(code) <= 12:
        score += 1
    if len(code) == 9:
        score += 1
    if code.isalnum():
        score += 1
    if junk_applied:
        score += 1
    if "?" in code:
        score -= 2
    return score


def decode_blocks(blocks: list[str], max_candidates: int = MAX_CANDIDATES) -> Decoded:
    """Núcleo: bloques de texto (un párrafo por elemento) -> códigos."""
    blocks = [_norm(b) for b in blocks]
    instruction = find_instruction(blocks)
    junks, singular = parse_junk(instruction)
    swap = wants_swap_case(instruction)

    scored: list[tuple[int, int, Candidate]] = []
    seen: set[str] = set()

    for order, (token, weight) in enumerate(find_blocks(blocks)):
        for rule, variant in build_variants(token, junks, singular, swap):
            if not _valid(variant) or variant in seen:
                continue
            seen.add(variant)
            junk_applied = any(j in token for j in junks)
            scored.append(
                (
                    _score(variant, weight, junk_applied),
                    order,
                    Candidate(code=variant, source=token, rule=rule),
                )
            )

    scored.sort(key=lambda item: (-item[0], item[1]))
    chosen = [item[2] for item in scored[:max_candidates]]
    return Decoded(candidates=chosen, instruction=instruction)


def decode_text(text: str, max_candidates: int = MAX_CANDIDATES) -> Decoded:
    """Igual que decode_blocks pero partiendo de texto plano con saltos de línea."""
    blocks = [line for line in re.split(r"\n{1,}", text or "") if line.strip()]
    return decode_blocks(blocks, max_candidates=max_candidates)
