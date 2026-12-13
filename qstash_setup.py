#!/usr/bin/env python3
"""Reloj externo para el vigilante: QStash dispara el workflow de GitHub.

GitHub degradó los cron programados en 2026 (la mayoría de workflows `*/5`
acaban corriendo 1-3 veces al día). `workflow_dispatch` sí arranca al
instante, así que este script crea un schedule de Upstash QStash que pulsa
ese botón cada 2 minutos.

Uso:
    python qstash_setup.py              # crea/actualiza el schedule
    python qstash_setup.py --dry-run    # enseña lo que haría, sin enviar nada
    python qstash_setup.py --delete     # borra el schedule

Pide por consola (sin mostrarlos) el QSTASH_TOKEN y un token de GitHub.
También puede leerlos de las variables de entorno QSTASH_TOKEN y GH_PAT.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import urllib.error
import urllib.request

REPO = "AlbertoCalzada/botFC"
WORKFLOW = "watch.yml"
REF = "main"
SCHEDULE_ID = "botfc-dispatch"
CRON = "*/2 * * * *"  # cada 2 minutos

DISPATCH_URL = f"https://api.github.com/repos/{REPO}/actions/workflows/{WORKFLOW}/dispatches"
SCHEDULE_URL = f"https://qstash.upstash.io/v2/schedules/{DISPATCH_URL}"


def ask(name: str, prompt: str) -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    try:
        return getpass.getpass(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print("\nCancelado.", file=sys.stderr)
        sys.exit(1)


def request(method: str, url: str, headers: dict[str, str], body: bytes | None = None):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except urllib.error.URLError as exc:
        return 0, str(exc.reason)


def explain(status: int, detail: str) -> None:
    if status == 401:
        print("  → token inválido o caducado.")
    elif status == 403:
        print("  → al token le falta permiso. En el token de GitHub: Actions = Read and write.")
    elif status == 404:
        print("  → el repo o el workflow no existen, o el token no tiene acceso a ese repo.")
    elif status == 422:
        print("  → la rama o el workflow no son válidos.")
    elif status == 0:
        print("  → no hay conexión con el servicio.")
    if detail:
        print(f"  respuesta: {detail[:300]}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Reloj externo QStash para el vigilante")
    parser.add_argument("--dry-run", action="store_true", help="enseñar la petición sin enviarla")
    parser.add_argument("--delete", action="store_true", help="borrar el schedule")
    args = parser.parse_args()

    qstash_token = ask("QSTASH_TOKEN", "QStash token (no se muestra): ")

    if args.delete:
        url = f"https://qstash.upstash.io/v2/schedules/{SCHEDULE_ID}"
        if args.dry_run:
            print(f"DELETE {url}")
            return 0
        status, detail = request("DELETE", url, {"Authorization": f"Bearer {qstash_token}"})
        print(f"DELETE {SCHEDULE_ID}: HTTP {status}")
        explain(status, detail)
        return 0 if status in (200, 204, 404) else 1

    gh_pat = "***" if args.dry_run else ask("GH_PAT", "token de GitHub (no se muestra): ")

    headers = {
        # QStash consume su propio Authorization y reenvía el prefijo Forward-.
        "Authorization": f"Bearer {qstash_token}",
        "Content-Type": "application/json",
        "Upstash-Cron": CRON,
        "Upstash-Schedule-Id": SCHEDULE_ID,
        "Upstash-Method": "POST",
        "Upstash-Retries": "3",
        "Upstash-Forward-Authorization": f"Bearer {gh_pat}",
        "Upstash-Forward-Accept": "application/vnd.github+json",
    }
    body = json.dumps({"ref": REF}).encode()

    if args.dry_run:
        print(f"POST {SCHEDULE_URL}")
        for key, value in headers.items():
            shown = value if not key.startswith("Upstash-Forward-Authorization") else "Bearer ***"
            print(f"  {key}: {shown if not key.startswith('Authorization') else 'Bearer ***'}")
        print(f"  cuerpo: {body.decode()}")
        return 0

    # 1) Comprobar el token de GitHub disparando el workflow una vez.
    print("1/2 Comprobando el token de GitHub…")
    gh_headers = {
        "Authorization": f"Bearer {gh_pat}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    }
    status, detail = request("POST", DISPATCH_URL, gh_headers, body)
    if status != 204:
        print(f"  el disparo de prueba falló: HTTP {status}")
        explain(status, detail)
        return 1
    print("  correcto: GitHub aceptó el disparo (204).")

    # 2) Crear o actualizar el schedule.
    print("2/2 Creando el schedule de QStash…")
    status, detail = request("POST", SCHEDULE_URL, headers, body)
    if status not in (200, 201):
        print(f"  el schedule falló: HTTP {status}")
        explain(status, detail)
        return 1

    try:
        schedule_id = json.loads(detail).get("scheduleId", SCHEDULE_ID)
    except ValueError:
        schedule_id = SCHEDULE_ID

    print(f"  correcto: schedule «{schedule_id}» cada 2 minutos.")
    print()
    print("Listo. Comprobación:")
    print("  - QStash → Schedules: verás el schedule y sus entregas (204).")
    print("  - GitHub → Actions: una ejecución nueva cada 2 minutos,")
    print("    con el disparador «workflow_dispatch».")
    print()
    print("Si algún día quieres borrarlo: python qstash_setup.py --delete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
