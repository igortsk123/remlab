#!/usr/bin/env python3
"""Сторож доступности тест-сайта (Z177-n83э, 30.12): открываются ли страницы стенда БЕЗ ключа и без входа.

Каждый запуск (раз в 5 минут — обёрткой) делает GET по списку путей, редиректы НЕ проходит:
  беда — 403, 404, 5xx, таймаут дольше 5 с или нет соединения; всё остальное (2xx, редирект на вход, 401) — открылось.
В ХОД пишет только при СМЕНЕ состояния: «❗ СТЕНД НЕ ОТКРЫВАЕТСЯ: <путь> <код> <время>» или «✅ СТЕНД ОТКРЫЛСЯ».
Состояние — JSON-файл рядом (набор «путь код» прошлого замера). Ключей, личных ссылок и cookie нет: голый GET.
Тело ответа не читается и не печатается — только код и время. Единственное исключение (Z177-q25): `/api/health` читается как JSON ради блока `stend`
(числа `labItems`, `shops`; их отдаёт тест-сайт при `STEND_SOSTOYANIE=1`). Беда и тут: `labItems`=0 («пусто: карточек приёмки мешей 0»), `shops`=0 («пусто: магазинов
Каталога 0»), `-1` («не читается»), блока нет («нет сигнала о данных: STEND_SOSTOYANIE выключен»). Ключей и личных ссылок нет и здесь.
Z3475: `shopsAgeH` — возраст файла снимка магазинов в часах; магазинов больше 0, а возраст выше SNIMOK_STALE_H (3 ч) — «снимок каталога устарел: старше 3 ч» (отдельная беда, не «пусто»; часы в текст не пишем — состояние не должно меняться каждый замер).

Запуск:  python3 tools/ops/stend_dostupnost.py --hod <hod.txt> --sostoyanie <state.json> [--baza URL] [--zhurnal <log>]
Код возврата: 0 — всё открылось, 1 — беда, 2 — ошибка запуска.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BAZA = "https://192.168.0.44:8443"
PUTI = ("/", "/lk/vhod", "/lab/mesh-audit", "/api/health")
TAJMAUT_S = 5.0
KOMU = "c2, директору"
SNIMOK_STALE_H = 3      # Z3475: снимок магазинов конвейер пишет раз в час; «устарел» — та же граница, что у экрана «Магазины» (FIDY_STALE_H в lib/admin/magaziny/view.ts; сверяет тест)


class _BezRedirekta(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):      # редирект не проходим: «редирект на вход» — уже ответ
        return None


def zapros(url: str, tajmaut: float = TAJMAUT_S) -> tuple[str, float]:
    """→ (код как строка: «200», «302», «403», «таймаут», «нет связи»; секунды). Самоподписанный сертификат стенда — без проверки."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    op = urllib.request.build_opener(_BezRedirekta(), urllib.request.HTTPSHandler(context=ctx))
    t0 = time.monotonic()
    try:
        with op.open(urllib.request.Request(url, method="GET", headers={"User-Agent": "remlab-stend-dostupnost"}), timeout=tajmaut) as r:
            kod = str(r.status)
    except urllib.error.HTTPError as e:         # 3xx/4xx/5xx приходят сюда (редирект не пройден)
        kod = str(e.code)
    except (TimeoutError, socket.timeout):
        kod = "таймаут"
    except urllib.error.URLError as e:
        kod = "таймаут" if isinstance(e.reason, (TimeoutError, socket.timeout)) else "нет связи"
    except OSError:
        kod = "нет связи"
    dt = time.monotonic() - t0
    if dt > tajmaut and kod not in ("таймаут", "нет связи"):
        kod = "таймаут"
    return kod, dt


def beda(kod: str) -> bool:
    """403, 404, 5xx, таймаут, нет связи — беда; 2xx, 3xx (редирект на вход), 401 — открылось."""
    return kod in ("403", "404", "таймаут", "нет связи") or (kod.isdigit() and kod.startswith("5") and len(kod) == 3)


def chitat_zdorove(baza: str, tajmaut: float = TAJMAUT_S) -> dict | None:
    """GET /api/health → JSON или None (нет связи, не JSON). Редиректы не проходим, сертификат стенда не проверяем."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    op = urllib.request.build_opener(_BezRedirekta(), urllib.request.HTTPSHandler(context=ctx))
    try:
        with op.open(urllib.request.Request(baza.rstrip("/") + "/api/health", method="GET", headers={"User-Agent": "remlab-stend-dostupnost"}), timeout=tajmaut) as r:
            d = json.loads(r.read(65536).decode("utf-8", "replace"))
    except (OSError, ValueError):               # 503 и обрыв — «беда по коду», числа тут не нужны
        return None
    return d if isinstance(d, dict) else None


def pustoe(zdorove: dict | None, kod_health: str) -> list[str]:
    """Беды по ЧИСЛАМ: пустые данные или нет сигнала. Если здоровье вообще не открылось — это уже беда по коду, добавлять нечего."""
    if beda(kod_health) or zdorove is None:
        return []
    s = zdorove.get("stend")
    if not isinstance(s, dict):
        return ["нет сигнала о данных (STEND_SOSTOYANIE выключен)"]
    out: list[str] = []
    for pole, imya in (("labItems", "карточек приёмки мешей"), ("shops", "магазинов Каталога")):
        v = s.get(pole)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            out.append(f"не читается: {imya}")
        elif v == 0:
            out.append(f"пусто: {imya} 0")
    chisl = s.get("shops")
    vozrast = s.get("shopsAgeH")         # Z3475: есть только на сайте с новым /api/health; старый ответ без поля — не беда
    if isinstance(chisl, int) and not isinstance(chisl, bool) and chisl > 0 and isinstance(vozrast, (int, float)) and not isinstance(vozrast, bool) and vozrast > SNIMOK_STALE_H:
        out.append(f"снимок каталога устарел: старше {SNIMOK_STALE_H} ч")      # магазины есть, но файл старый: не «пусто» и не «не читается». Без часов в тексте: беда — часть состояния, новая цифра каждый замер = строка в ХОД каждый раз
    return out


def chisla(zdorove: dict | None) -> str:
    """Z177-q56: числа данных стенда словами — «карточек приёмки мешей 188, магазинов Каталога 2». Нет блока, не число или -1 («не читается») — пусто (беду называет `pustoe`)."""
    s = zdorove.get("stend") if isinstance(zdorove, dict) else None
    if not isinstance(s, dict):
        return ""
    chasti = []
    for pole, imya in (("labItems", "карточек приёмки мешей"), ("shops", "магазинов Каталога")):
        v = s.get(pole)
        if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
            chasti.append(f"{imya} {v}")
    return ", ".join(chasti)


def zamer(baza: str = BAZA, puti=PUTI, zapros_fn=zapros) -> list[tuple[str, str, float]]:
    return [(p, *zapros_fn(baza.rstrip("/") + p)) for p in puti]


def stroka(zam, prosh: list[str], vremya: str, pusto: list[str] | None = None, chisla_dannyh: str = "") -> tuple[str | None, list[str]]:
    """→ (строка для ХОД или None, если состояние не сменилось; новое состояние — список бед: «путь код» и «пусто: …»)."""
    kody = [f"{p} {k}" for p, k, _ in zam if beda(k)]
    bedy = kody + list(pusto or [])
    if bedy == prosh:
        return None, bedy
    if kody:
        return f"[{vremya}] a1 → {KOMU} · ❗ СТЕНД НЕ ОТКРЫВАЕТСЯ: {'; '.join(bedy)} {vremya} (без ключа, сторож Z177-n83э)", bedy
    if bedy:
        return f"[{vremya}] a1 → {KOMU} · ❗ СТЕНД ПУСТОЙ ИЛИ НЕ ВИДНО ДАННЫХ: {'; '.join(bedy)} {vremya} (без ключа, сторож Z177-q25)", bedy
    vse = ", ".join(f"{p} {k}" for p, k, _ in zam)
    dannye = f"; данные: {chisla_dannyh}" if chisla_dannyh else ""
    return f"[{vremya}] a1 → {KOMU} · ✅ СТЕНД ОТКРЫЛСЯ без ключа и с данными: {vse}{dannye} {vremya} (сторож Z177-n83э, q25)", bedy


def main(argv=None, zapros_fn=zapros, seychas=None, zdorove_fn=chitat_zdorove) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--hod", required=True, type=Path)
    ap.add_argument("--sostoyanie", required=True, type=Path)
    ap.add_argument("--baza", default=os.environ.get("STEND_DOSTUPNOST_BAZA", BAZA))
    ap.add_argument("--zhurnal", type=Path)
    a = ap.parse_args(argv)
    if "?" in a.baza or "@" in a.baza:
        print("ОТКАЗ: адрес стенда без ключей и логинов (без ? и @)", file=sys.stderr)
        return 2
    vremya = (seychas or datetime.datetime.now(datetime.timezone.utc)).astimezone(_london()).strftime("%H:%M")
    try:
        prosh = json.loads(a.sostoyanie.read_text(encoding="utf-8")).get("bedy")
    except (OSError, ValueError, AttributeError):
        prosh = None                            # первого замера ещё не было: любой итог — смена состояния
    zam = zamer(a.baza, PUTI, zapros_fn)
    kod_h = next((k for p, k, _ in zam if p == "/api/health"), "нет связи")
    zd = zdorove_fn(a.baza)
    pusto = pustoe(zd, kod_h)
    chis = "" if beda(kod_h) else chisla(zd)
    s, bedy = stroka(zam, prosh if isinstance(prosh, list) else None, vremya, pusto, chis)
    if a.zhurnal:
        with a.zhurnal.open("a", encoding="utf-8") as f:
            f.write(vremya + " " + " ".join(f"{p}={k}/{dt:.1f}s" for p, k, dt in zam) + (f" | {chis}" if chis else "") + "\n")
    if s:
        with a.hod.open("a", encoding="utf-8") as f:
            f.write(s + "\n")
        print(s)
    a.sostoyanie.write_text(json.dumps({"bedy": bedy, "vremya": vremya}, ensure_ascii=False), encoding="utf-8")
    return 1 if bedy else 0


def _london():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/London")
    except Exception:                           # без базы зон — UTC (в Лондоне зимой то же)
        return datetime.timezone.utc


if __name__ == "__main__":
    sys.exit(main())
