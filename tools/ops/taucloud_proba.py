#!/usr/bin/env python3
"""Проба «домены уже на Taucloud и отвечает ли сайт» — ТОЛЬКО ЧТЕНИЕ (T-20261223-taucloud, поручение директора 23.12).

На каждый домен: `dig NS` через два резолвера (1.1.1.1 и 77.88.8.8) и `curl -sI https://домен/` (статус и заголовки сервера). Никаких записей, ключа Taucloud не нужно.
Вывод — по строке на домен и итоговая строка директору. Запуск на pakardev: `python3 tools/ops/taucloud_proba.py` (свои домены — `--domen`, свои резолверы — `--resolver`).

Коды выхода: 0 — все домены на Taucloud и сайт отвечает; 1 — что-то ещё не переключилось или не отвечает; 3 — нет dig/curl.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys

DOMENY = ("remont-lab.online", "rem-lab.online", "rem-lab.ru")
RESOLVERY = ("1.1.1.1", "77.88.8.8")
TAU = re.compile(r"(^|\.)taucloud\.ru\.?$", re.I)
SHAPKI = ("server", "via", "x-powered-by", "x-taucloud", "cf-ray", "strict-transport-security", "location")


def vypolnit(cmd: list[str], timeout: int = 20) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout
    except (subprocess.TimeoutExpired, OSError) as e:  # noqa: BLE001
        return 124, f"{type(e).__name__}"


def ns(domen: str, resolver: str, run=vypolnit) -> list[str] | None:
    """Имена NS по ответу резолвера; None — резолвер не ответил."""
    rc, out = run(["dig", "+short", "+time=3", "+tries=1", "NS", domen, f"@{resolver}"])
    if rc != 0:
        return None
    return sorted({s.strip().rstrip(".").lower() for s in out.splitlines() if s.strip() and not s.startswith(";")})


def sajt(domen: str, run=vypolnit) -> dict:
    """Статус и заголовки сервера: `curl -sI`, без перехода по редиректам."""
    rc, out = run(["curl", "-sI", "-m", "12", "--max-redirs", "0", f"https://{domen}/"], 20)
    res: dict = {"rc": rc, "status": None, "shapki": {}}
    for i, line in enumerate(out.splitlines()):
        line = line.strip()
        if i == 0 and line.upper().startswith("HTTP/"):
            parts = line.split()
            res["status"] = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
        elif ":" in line:
            k, _, v = line.partition(":")
            if k.strip().lower() in SHAPKI:
                res["shapki"][k.strip().lower()] = v.strip()
    return res


def na_taucloud(imena: list[str] | None) -> str:
    if imena is None:
        return "нет ответа"
    if not imena:
        return "NS пусто"
    return "Taucloud" if all(TAU.search(n) for n in imena) else "не Taucloud"


def proverit(domeny=DOMENY, resolvery=RESOLVERY, run=vypolnit) -> list[dict]:
    itog = []
    for d in domeny:
        per = {r: ns(d, r, run) for r in resolvery}
        itog.append({"domen": d, "ns": per, "sajt": sajt(d, run)})
    return itog


def stroka(z: dict) -> str:
    ns_txt = "; ".join(f"{r}: {na_taucloud(v)}" + (f" ({','.join(v)})" if v else "") for r, v in z["ns"].items())
    s = z["sajt"]
    if s["status"] is None:
        site = f"сайт не отвечает (curl rc={s['rc']})"
    else:
        sh = " ".join(f"{k}={v}" for k, v in s["shapki"].items() if k in ("server", "via", "location"))
        site = f"HTTP {s['status']}" + (f" {sh}" if sh else "")
    return f"{z['domen']} · NS {ns_txt} · {site}"


def gotov(z: dict) -> bool:
    return all(na_taucloud(v) == "Taucloud" for v in z["ns"].values()) and z["sajt"]["status"] is not None and z["sajt"]["status"] < 500


def main(argv=None, run=vypolnit) -> int:
    ap = argparse.ArgumentParser(description="Проба домены → Taucloud (только чтение)")
    ap.add_argument("--domen", action="append", help="домен (можно несколько; по умолчанию remont-lab.online, rem-lab.online, rem-lab.ru)")
    ap.add_argument("--resolver", action="append", help="резолвер (по умолчанию 1.1.1.1 и 77.88.8.8)")
    a = ap.parse_args(argv)
    if run is vypolnit and not (shutil.which("dig") and shutil.which("curl")):
        print("нет dig или curl", file=sys.stderr)
        return 3
    itog = proverit(tuple(a.domen or DOMENY), tuple(a.resolver or RESOLVERY), run)
    for z in itog:
        print(stroka(z))
    gotovy = [z["domen"] for z in itog if gotov(z)]
    ne = [z["domen"] for z in itog if not gotov(z)]
    print(f"ИТОГ: на Taucloud и отвечают — {', '.join(gotovy) or 'никто'}; не готовы — {', '.join(ne) or 'нет'}")
    return 0 if not ne else 1


if __name__ == "__main__":
    sys.exit(main())
