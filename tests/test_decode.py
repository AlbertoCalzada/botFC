"""
Tests del decodificador con casos REALES sacados de la Newsletter de ForoCoches.

No necesita red ni pytest:

    python tests/test_decode.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from decode import decode_blocks, decode_text  # noqa: E402


# --------------------------------------------------------------------------
# Casos reales de la newsletter (texto tal cual aparece en el HTML)
# --------------------------------------------------------------------------

def test_quita_los_87():
    """Número del 25-nov-2026."""
    html_tail = [
        "¡Hasta la semana que viene, shurs!",
        "PD: las invis, que se canjean aquí, son…",
        "9nUPD87xzvJ",
        "KYn72b87Ezf",
        "Quita los 87 de cada número.",
    ]
    got = [c.code for c in decode_blocks(html_tail).candidates]
    assert got == ["9nUPDxzvJ", "KYn72bEzf"], got


def test_quitar_1111_de_aliexpress():
    """Número del 04-nov-2026."""
    blocks = [
        "PD: las invis, que se me olvidaban, se canjean en Forocoches.com/codigo y son…",
        "SEXV11114j4st",
        "xpQfk4K1111eE",
        "qvd81111TCyqc",
        "Pero hay que quitarles el 1111 de AliExpress, claro.",
    ]
    got = {c.code for c in decode_blocks(blocks).candidates}
    assert {"SEXV4j4st", "xpQfk4KeE", "qvd8TCyqc"} <= got, got


def test_quitar_una_x_minuscula_singular():
    """Número del 07-oct-2026: con dos x sólo se quita una."""
    blocks = [
        "tendréis que quitar una x minúscula en los códigos, eso sí.",
        "tJmAx5hs9s W46xcXBAN6 pPxxpddAC7",
    ]
    got = [c.code for c in decode_blocks(blocks).candidates]
    assert "pPxpddAC7" in got, got
    assert "pPpddAC7" not in got, f"no debe quitar las dos x: {got}"


def test_quitar_el_numero_despues_del_19():
    """Número del 28-sep-2026: 'el número que va después del 19' es el 20."""
    blocks = [
        "PD: tendréis que quitar el número que va después del 19 de los códigos.",
        "U2WSb20bXnk NBp46eF20Xv kPTjT4Zx20A",
    ]
    got = {c.code for c in decode_blocks(blocks).candidates}
    assert "U2WSbbXnk" in got, got
    assert all("20" not in c for c in got), got


def test_puntos_sin_instruccion():
    """Número con separadores y sin frase que lo explique."""
    blocks = ["\U0001F440 e.C.3.u.D.G.z.7.H.q y X.n.S.w.Q.3.f.Q.U.v"]
    got = [c.code for c in decode_blocks(blocks).candidates]
    assert got[0] == "eC3uDGz7Hq", got
    assert "XnSwQ3fQUv" in got, got


def test_quitar_bs_3s_y_puntos():
    """Número del 07-jul-2025: tres cosas que quitar a la vez."""
    blocks = [
        "Esta semana las tenéis repartidas entre los hilos… ¡a buscar! "
        "Hay que quitar las Bs, los 3s y los puntos.",
        "\U0001F440 g.3.q.B.v.D.z.Y.8.j.q y M.B.8.A.U.3.m.6.2.r.W",
    ]
    got = {c.code for c in decode_blocks(blocks).candidates}
    assert {"gqvDzY8jq", "M8AUm62rW"} <= got, got


def test_no_confunde_quita_el_coche_con_regla():
    """Un titular con el verbo "quita" no es una regla de decodificación."""
    blocks = [
        "\U0001F926\U0001F3FB‍♂️ Mi madre me quita el coche y lo pone en venta",
        "Ir al hilo",
    ]
    assert decode_blocks(blocks).instruction is None


def test_guiones_sin_instruccion():
    blocks = ["\U0001F440 5-P-J-1-h-u-R-F-D-7 y v-W-1-e-z-A-3-T-C-q"]
    got = [c.code for c in decode_blocks(blocks).candidates]
    assert got[0] == "5PJ1huRFD7", got
    assert "vW1ezA3TCq" in got, got


def test_interrogacion():
    """Semanas con '?': se ofrece sin el '?' y tal cual."""
    blocks = ["\U0001F440 h84xDcG?"]
    got = [c.code for c in decode_blocks(blocks).candidates]
    assert "h84xDcG" in got, got


def test_no_confunde_titulos_de_hilos():
    blocks = [
        "El MILAGRO ECONÓMICO ESPAÑOL",
        "Ir al hilo",
        "Hemeroteca forera: ¿se puede ganar una elección por guapo?",
        "Ir al hilo",
    ]
    decoded = decode_blocks(blocks)
    assert decoded.candidates == [], decoded.candidates


def test_ignora_palabras_normales():
    blocks = ["Forocoches", "Instagram", "Telegram"]
    assert decode_blocks(blocks).candidates == []


def test_texto_plano():
    text = (
        "PD: las invis, que se canjean aquí, son…\n"
        "9nUPD87xzvJ\n"
        "KYn72b87Ezf\n"
        "Quita los 87 de cada número.\n"
    )
    got = [c.code for c in decode_text(text).candidates]
    assert got == ["9nUPDxzvJ", "KYn72bEzf"], got


def test_tope_de_candidatos_configurable():
    blocks = [
        "h84xDcG? cDS3Qw?Y GUm2?RYw qubzC?CA",
        "quitad los signos de interrogación",
    ]
    assert len(decode_blocks(blocks, max_candidates=3).candidates) <= 3


def test_seis_codigos_no_se_recortan():
    """Los números antiguos traían 6-8 códigos; por defecto caben 6."""
    blocks = [
        "aB3dE5gH7",
        "kL9mN2pQ4",
        "rS6tU8vW1",
        "xY2zA4bC6",
        "dE7fG9hJ3",
        "kM4nP6qR8",
    ]
    got = [c.code for c in decode_blocks(blocks).candidates]
    assert len(got) == 6, got


# --------------------------------------------------------------------------
# Runner mínimo (sin pytest)
# --------------------------------------------------------------------------

def main() -> int:
    tests = [(name, fn) for name, fn in sorted(globals().items()) if name.startswith("test_")]
    failed = 0
    for name, fn in tests:
        try:
            fn()
        except AssertionError as exc:
            failed += 1
            print(f"FALLO  {name}\n       {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"ERROR  {name}\n       {type(exc).__name__}: {exc}")
        else:
            print(f"ok     {name}")
    print(f"\n{len(tests) - failed}/{len(tests)} correctos")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
