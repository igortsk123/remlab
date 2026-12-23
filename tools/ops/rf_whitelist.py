#!/usr/bin/env python3
"""Замок для DNS русского входа: запись на адрес НЕ из белого списка мобильного интернета РФ — отказ (T-20261223-rf-dostup, план `plan-dostup-rf.md` § 4, поручение директора 23.12).

Список — `hxehex/russia-mobile-internet-whitelist` (`cidrwhitelist.txt` + `ipwhitelist.txt`), собран сообществом; подтягивается раз в сутки (`obnovit`), рядом пишется `meta.json`:
когда скачали и когда файл правили в источнике (дата последнего коммита). Отказ при любом сомнении (список пуст, не скачан, скачан давно, адрес не IPv4/IPv6, адреса нет в сетях).
Дату правки источника показываем всегда; давняя правка — только предупреждение (список — подсказка, а не правда: secrep.ru работает и вне списка).

Команды (код выхода: 0 — можно, 2 — отказ/нельзя, 3 — сбой чтения/сети):
  python3 tools/ops/rf_whitelist.py obnovit                 — скачать оба файла и дату правки (единственное, что ходит в сеть; только GET публичных адресов)
  python3 tools/ops/rf_whitelist.py status                  — дата скачивания, дата правки в источнике, число сетей
  python3 tools/ops/rf_whitelist.py proverit IP [метка=IP …] — каждый адрес: ДА (подсеть) / нет
  python3 tools/ops/rf_whitelist.py zapis ИМЯ IP            — ЗАМОК: можно ли ставить запись A ИМЯ → IP. Звать перед ЛЮБОЙ записью DNS русского имени (`ИМЯ` — то, что станет русским входом).
Папка списка — `~/.local/state/rf-whitelist` (`--papka`, `RF_WHITELIST_DIR`). Только стандартная библиотека; ключей не читает и не пишет.
"""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import sys
import tempfile
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

FAJLY = ("cidrwhitelist.txt", "ipwhitelist.txt")
REPO = "hxehex/russia-mobile-internet-whitelist"
RAW = "https://raw.githubusercontent.com/" + REPO + "/HEAD/{}"
API = "https://api.github.com/repos/" + REPO + "/commits?path={}&per_page=1"
PAPKA = Path(os.environ.get("RF_WHITELIST_DIR") or Path.home() / ".local" / "state" / "rf-whitelist")
SVEZHEST_CH = 36  # список тянется раз в сутки; старше 36 ч — отказ (нельзя ставить запись по неизвестно каким данным)
DAVNO_DNEJ = 120  # правка источника старше — предупреждение (не отказ)


def seti_iz_teksta(text: str) -> list:
    """Сети из текста: строка = адрес или сеть, `#` и пустые пропускаются, негодное пропускается."""
    out = []
    for s in text.splitlines():
        s = s.split("#", 1)[0].strip()
        if not s:
            continue
        try:
            out.append(ipaddress.ip_network(s, strict=False))
        except ValueError:
            pass
    return out


def zagruzit(papka: Path) -> list:
    seti: list = []
    for imya in FAJLY:
        p = papka / imya
        if p.is_file():
            seti += seti_iz_teksta(p.read_text(encoding="utf-8", errors="replace"))
    return seti


def v_spiske(ip: str, seti: list):
    """Подсеть списка, в которой лежит адрес, или None (негодный адрес — None)."""
    try:
        a = ipaddress.ip_address(ip.strip())
    except ValueError:
        return None
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    for n in seti:
        if n.version == a.version and a in n:
            return n
    return None


def chitat_meta(papka: Path) -> dict | None:
    try:
        return json.loads((papka / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _t(s: str | None) -> datetime | None:
    try:
        d = datetime.fromisoformat((s or "").replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def sostoyanie(papka: Path, now: datetime) -> tuple[bool, str, list]:
    """(годен, пояснение, предупреждения). Годен — список есть, не пуст и скачан не позже SVEZHEST_CH назад."""
    warns: list = []
    meta = chitat_meta(papka)
    if not meta:
        return False, "список не скачан (нет meta.json) — сперва `obnovit`", warns
    got = _t(meta.get("skachano"))
    if got is None:
        return False, "в meta.json нет даты скачивания", warns
    if now - got > timedelta(hours=SVEZHEST_CH):
        return False, f"список скачан {got:%d.%m.%Y %H:%M} UTC — старше {SVEZHEST_CH} ч, нужен `obnovit`", warns
    if not zagruzit(papka):
        return False, "список пуст", warns
    prav = [_t(v) for v in (meta.get("pravka") or {}).values()]
    prav = [p for p in prav if p]
    if prav:
        poslednyaya = max(prav)
        if now - poslednyaya > timedelta(days=DAVNO_DNEJ):
            warns.append(f"в источнике список правили {poslednyaya:%d.%m.%Y} — давно (старше {DAVNO_DNEJ} дн.)")
    else:
        warns.append("дата правки в источнике неизвестна")
    return True, f"список скачан {got:%d.%m.%Y %H:%M} UTC", warns


def razreshit_zapis(imya: str, ip: str, papka: Path = PAPKA, now: datetime | None = None) -> tuple[bool, str]:
    """Замок: можно ли поставить A-запись `imya` → `ip`. (True/False, причина)."""
    now = now or datetime.now(timezone.utc)
    if not imya or not imya.strip():
        return False, "нет имени записи"
    ok, why, warns = sostoyanie(papka, now)
    if not ok:
        return False, why
    try:
        ipaddress.ip_address(ip.strip())
    except ValueError:
        return False, f"{ip!r} — не адрес"
    hit = v_spiske(ip, zagruzit(papka))
    if hit is None:
        return False, f"адреса {ip} нет в белом списке — запись {imya} → {ip} не ставить"
    return True, f"{ip} в списке (подсеть {hit}); {why}" + "".join(f"; ⚠ {w}" for w in warns)


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "rf-whitelist/1", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 — только публичные https-адреса списка, GET
        return r.read()


def obnovit(papka: Path = PAPKA, get=_get, now: datetime | None = None) -> dict:
    """Скачать оба файла (GET) и дату последней правки каждого. Заменяет файлы только если оба скачаны и содержат сети; иначе старое остаётся, исключение."""
    now = now or datetime.now(timezone.utc)
    novye: dict = {}
    for imya in FAJLY:
        tekst = get(RAW.format(imya)).decode("utf-8", errors="replace")
        if not seti_iz_teksta(tekst):
            raise ValueError(f"{imya}: в скачанном нет ни одной сети — старый список оставлен")
        novye[imya] = tekst
    pravka: dict = {}
    for imya in FAJLY:
        try:
            d = json.loads(get(API.format(imya)).decode("utf-8"))
            pravka[imya] = d[0]["commit"]["committer"]["date"]
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            pass  # дату правки узнать не вышло — список всё равно годен, предупреждение скажет об этом
    papka.mkdir(parents=True, exist_ok=True)
    for imya, tekst in novye.items():
        fd, tmp = tempfile.mkstemp(dir=papka, prefix=imya + ".")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(tekst)
        os.replace(tmp, papka / imya)
    meta = {"skachano": now.isoformat(), "pravka": pravka, "sha256": {i: hashlib.sha256(t.encode()).hexdigest() for i, t in novye.items()},
            "setej": {i: len(seti_iz_teksta(t)) for i, t in novye.items()}}
    fd, tmp = tempfile.mkstemp(dir=papka, prefix="meta.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    os.replace(tmp, papka / "meta.json")
    return meta


def main(argv=None, get=_get) -> int:
    ap = argparse.ArgumentParser(description="Замок DNS: белый список мобильного интернета РФ")
    ap.add_argument("--papka", default=str(PAPKA))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("obnovit")
    sub.add_parser("status")
    p = sub.add_parser("proverit")
    p.add_argument("adresa", nargs="+")
    z = sub.add_parser("zapis")
    z.add_argument("imya")
    z.add_argument("ip")
    a = ap.parse_args(argv)
    papka = Path(a.papka)
    now = datetime.now(timezone.utc)
    try:
        if a.cmd == "obnovit":
            m = obnovit(papka, get, now)
            print(f"скачано: сетей {m['setej']}, дата правки в источнике {m['pravka'] or 'неизвестна'}")
            return 0
        if a.cmd == "status":
            ok, why, warns = sostoyanie(papka, now)
            m = chitat_meta(papka) or {}
            print(f"{'годен' if ok else 'НЕ годен'}: {why}; сетей: {len(zagruzit(papka))}; правка в источнике: {m.get('pravka') or 'неизвестна'}" + "".join(f"; ⚠ {w}" for w in warns))
            return 0 if ok else 2
        if a.cmd == "proverit":
            ok, why, warns = sostoyanie(papka, now)
            if not ok:
                print(f"отказ: {why}")
                return 2
            seti = zagruzit(papka)
            vse = True
            for arg in a.adresa:
                metka, _, ip = arg.rpartition("=")
                hit = v_spiske(ip, seti)
                vse = vse and hit is not None
                print(f"{metka or ip}\t{ip}\t{'ДА ' + str(hit) if hit else 'нет'}")
            for w in warns:
                print(f"⚠ {w}")
            return 0 if vse else 2
        ok, why = razreshit_zapis(a.imya, a.ip, papka, now)
        print(("МОЖНО: " if ok else "ОТКАЗ: ") + why)
        return 0 if ok else 2
    except (OSError, ValueError) as e:
        print(f"сбой: {type(e).__name__}: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
