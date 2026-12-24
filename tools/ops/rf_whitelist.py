#!/usr/bin/env python3
"""Замок для DNS русского входа: запись на адрес НЕ из белого списка мобильного интернета РФ — отказ (T-20261223-rf-dostup, план `plan-dostup-rf.md` § 4, поручение директора 23.12).

Список — `hxehex/russia-mobile-internet-whitelist` (`cidrwhitelist.txt` + `ipwhitelist.txt`), собран сообществом; подтягивается раз в сутки (`obnovit`), рядом пишется `meta.json`:
когда скачали и когда файл правили в источнике (дата последнего коммита). Отказ при любом сомнении (список пуст, не скачан, скачан давно, адрес не IPv4/IPv6, адреса нет в сетях).
Дату правки источника показываем всегда; давняя правка — только предупреждение (список — подсказка, а не правда: secrep.ru работает и вне списка).
Слишком широкие сети (короче /8 для IPv4 и /16 для IPv6, например `0.0.0.0/0`) в список не берём — иначе одна строка в источнике разрешила бы любой адрес; сколько отброшено — предупреждение в `status`.
Адрес, который не публичный (loopback, частный, служебный, multicast, `::ffff:`-обёртка над таким) — отказ, даже если сеть в списке.
Исключения — только явной строкой в `ISKLYUCHENIYA` (пара «имя + адрес» и причина; решение директора 23.12): сейчас одно — `ruapi.rem-lab.online` → `193.187.96.6` (имя для рамки партнёров, дорог нет — партнёрам не выдавать).
Сторож: `tools/ops/tests/test_dns_zapis_zamok_storozh.py` — любой код записи DNS в `tools/` обязан сперва звать `zapis` и отказывать при отказе.

Команды (код выхода: 0 — можно, 2 — отказ/нельзя, 3 — сбой чтения/сети):
  python3 tools/ops/rf_whitelist.py obnovit                 — скачать оба файла и дату правки (в сеть ходят только он — GET публичных адресов — и `domeny` — чтение DNS и сайта)
  python3 tools/ops/rf_whitelist.py status                  — дата скачивания, дата правки в источнике, число сетей
  python3 tools/ops/rf_whitelist.py proverit IP [метка=IP …] — каждый адрес: ДА (подсеть) / нет
  python3 tools/ops/rf_whitelist.py domeny [--domen ИМЯ …]  — наши русские имена (DOMENY_RF): адреса A из DNS (два резолвера) в списке или в исключениях,
                                                              сайт отвечает; строка на домен. ТОЛЬКО ЧТЕНИЕ: `dig A` и `curl -I`, в DNS ничего не пишет
  python3 tools/ops/rf_whitelist.py zapis ИМЯ IP            — ЗАМОК: можно ли ставить запись A ИМЯ → IP. Звать перед ЛЮБОЙ записью DNS русского имени (`ИМЯ` — то, что станет русским входом).
Папка списка — `~/.local/state/rf-whitelist` (`--papka`, `RF_WHITELIST_DIR`). Только стандартная библиотека; ключей не читает и не пишет.
"""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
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
VYVOD_DNEJ = 30   # `domeny`: список правили в источнике давнее — «нет в списке» не вывод, а «не знаем»
SVEZHEST_CH = 36  # список тянется раз в сутки; старше 36 ч — отказ (нельзя ставить запись по неизвестно каким данным)
DAVNO_DNEJ = 120  # правка источника старше — предупреждение (не отказ)
MIN_PREFIKS = {4: 8, 6: 16}  # сеть короче (шире) — не принимаем: `0.0.0.0/0` разрешил бы любой адрес
# Явные исключения: ровно эта пара «имя → адрес» (имя строчными, без точки в конце) замок пропускает без белого списка. Добавлять сюда — только по слову директора,
# с причиной; тест `test_exceptions_table_is_exactly_the_approved_one` сверяет таблицу целиком, так что новая строка без правки теста — красная.
ISKLYUCHENIYA = {
    ("ruapi.rem-lab.online", "193.187.96.6"): "имя для рамки партнёров, дорог нет — партнёрам не выдавать (директор 23.12, ❓4; вход `proxy` AdminVPS, в белом списке его нет)",
}

# Наши русские имена — что проверяет `domeny` (решение директора 24.12, ❓45 r5): сайт и ruapi. Имена — блоки `caddy/Caddyfile.rem-lab` (тест сверяет).
DOMENY_RF = ("remont-lab.online", "www.remont-lab.online", "rem-lab.online", "www.rem-lab.online", "ruapi.rem-lab.online")
RESOLVERY = ("1.1.1.1", "77.88.8.8")  # общий и Яндекс — как имя видят из России


def seti_iz_teksta(text: str, shirokie: list | None = None) -> list:
    """Сети из текста: строка = адрес или сеть, `#` и пустые пропускаются, негодное пропускается.
    Сеть шире MIN_PREFIKS (короче /8 для IPv4, /16 для IPv6) не берётся; если дан список `shirokie` — отброшенные кладём туда."""
    out = []
    for s in text.splitlines():
        s = s.split("#", 1)[0].strip()
        if not s:
            continue
        try:
            n = ipaddress.ip_network(s, strict=False)
        except ValueError:
            continue
        if n.prefixlen < MIN_PREFIKS[n.version]:
            if shirokie is not None:
                shirokie.append(n)
            continue
        out.append(n)
    return out


def zagruzit_i_shirokie(papka: Path) -> tuple[list, list]:
    """(годные сети, отброшенные слишком широкие)."""
    seti: list = []
    shirokie: list = []
    for imya in FAJLY:
        p = papka / imya
        if p.is_file():
            seti += seti_iz_teksta(p.read_text(encoding="utf-8", errors="replace"), shirokie)
    return seti, shirokie


def zagruzit(papka: Path) -> list:
    return zagruzit_i_shirokie(papka)[0]


def _adres(ip: str):
    """Адрес из строки (`::ffff:a.b.c.d` — как IPv4) или None."""
    try:
        a = ipaddress.ip_address(ip.strip())
    except ValueError:
        return None
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a


def publichnyj(a) -> bool:
    """Адрес из общего интернета: не loopback, не частный/CGNAT, не link-local, не multicast, не зарезервированный, не нулевой."""
    return bool(a.is_global and not (a.is_loopback or a.is_link_local or a.is_multicast or a.is_reserved or a.is_unspecified))


def v_spiske(ip: str, seti: list):
    """Подсеть списка, в которой лежит адрес, или None (негодный и не публичный адрес — None)."""
    a = _adres(ip)
    if a is None or not publichnyj(a):
        return None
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


def pravka_spiska(meta: dict | None) -> datetime | None:
    """Последняя правка файлов списка в источнике (по meta.json) или None."""
    prav = [_t(v) for v in ((meta or {}).get("pravka") or {}).values()] if isinstance((meta or {}).get("pravka"), dict) else []
    prav = [p for p in prav if p]
    return max(prav) if prav else None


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
    seti, shirokie = zagruzit_i_shirokie(papka)
    if not seti:
        return False, "список пуст" + (f" (отброшено слишком широких сетей: {len(shirokie)})" if shirokie else ""), warns
    if shirokie:
        warns.append(f"отброшено слишком широких сетей (короче /{MIN_PREFIKS[4]} для IPv4, /{MIN_PREFIKS[6]} для IPv6): {len(shirokie)} — {', '.join(str(n) for n in shirokie[:3])}")
    poslednyaya = pravka_spiska(meta)
    if poslednyaya:
        if now - poslednyaya > timedelta(days=DAVNO_DNEJ):
            warns.append(f"в источнике список правили {poslednyaya:%d.%m.%Y} — давно (старше {DAVNO_DNEJ} дн.)")
    else:
        warns.append("дата правки в источнике неизвестна")
    return True, f"список скачан {got:%d.%m.%Y %H:%M} UTC", warns


def isklyuchenie(imya: str, ip: str) -> str | None:
    """Причина, если пара «имя → адрес» есть в ISKLYUCHENIYA (точное совпадение; адрес сравниваем как адрес, имя — без регистра и без точки в конце), иначе None."""
    a = _adres(ip)
    if a is None:
        return None
    return ISKLYUCHENIYA.get(((imya or "").strip().lower().rstrip("."), str(a)))


def razreshit_zapis(imya: str, ip: str, papka: Path = PAPKA, now: datetime | None = None) -> tuple[bool, str]:
    """Замок: можно ли поставить A-запись `imya` → `ip`. (True/False, причина)."""
    now = now or datetime.now(timezone.utc)
    if not imya or not imya.strip():
        return False, "нет имени записи"
    prichina = isklyuchenie(imya, ip)
    if prichina:
        return True, f"ИСКЛЮЧЕНИЕ (не белый список): {imya.strip().lower().rstrip('.')} → {ip.strip()} — {prichina}"
    ok, why, warns = sostoyanie(papka, now)
    if not ok:
        return False, why
    a = _adres(ip)
    if a is None:
        return False, f"{ip!r} — не адрес"
    if not publichnyj(a):
        return False, f"{ip} — не публичный адрес (loopback, частный, служебный) — запись {imya} → {ip} не ставить"
    hit = v_spiske(ip, zagruzit(papka))
    if hit is None:
        return False, f"адреса {ip} нет в белом списке — запись {imya} → {ip} не ставить"
    return True, f"{ip} в списке (подсеть {hit}); {why}" + "".join(f"; ⚠ {w}" for w in warns)


def _vypolnit(cmd: list, timeout: int = 20) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout
    except (subprocess.TimeoutExpired, OSError) as e:
        return 124, type(e).__name__


def adresa_a(domen: str, resolver: str, run=_vypolnit) -> list | None:
    """Адреса A имени по ответу резолвера (CNAME и прочее пропускаем); None — резолвер не ответил."""
    rc, out = run(["dig", "+short", "+time=3", "+tries=1", "A", domen, f"@{resolver}"])
    if rc != 0:
        return None
    adr = set()
    for x in out.splitlines():
        try:
            a = ipaddress.ip_address(x.strip())
        except ValueError:
            continue
        if a.version == 4:
            adr.add(str(a))
    return sorted(adr, key=ipaddress.ip_address)


CURL_PRICHINY = {6: "имя не найдено", 7: "соединение не принято", 28: "нет ответа за 10 с", 35: "не договорились о шифровании TLS",
                 51: "сертификат не на это имя", 60: "сертификат не подходит: чужое имя или не доверенный"}


def kod_sajta(domen: str, run=_vypolnit) -> tuple[str, str]:
    """(код ответа `https://домен/` на HEAD без перехода по редиректам, причина); код "" — не ответил, причина — по коду curl."""
    rc, out = run(["curl", "-s", "-o", "/dev/null", "-I", "--max-time", "10", "-w", "%{http_code}", f"https://{domen}/"])
    out = out.strip()
    if re.fullmatch(r"[1-5][0-9][0-9]", out):                       # код есть — сайт ответил; нет ответа — curl пишет 000
        return out, ""
    return "", f"{CURL_PRICHINY.get(rc, 'сбой')}, curl {rc}"


def proverit_domen(domen: str, seti: list, resolvery=RESOLVERY, run=_vypolnit, staryj: bool = False) -> dict:
    po = {r: adresa_a(domen, r, run) for r in resolvery}
    vse = sorted({a for v in po.values() if v for a in v}, key=ipaddress.ip_address)
    adresa = [(ip, v_spiske(ip, seti), isklyuchenie(domen, ip)) for ip in vse]
    kod, prichina = kod_sajta(domen, run)
    return {"domen": domen, "po": po, "adresa": adresa, "kod": kod, "prichina": prichina, "staryj": staryj}


def _krome_spiska(z: dict) -> bool:
    """Всё, кроме списка: каждый резолвер ответил, адреса есть, сайт ответил не 5xx."""
    return all(v is not None for v in z["po"].values()) and bool(z["adresa"]) and z["kod"] != "" and z["kod"][0] in "1234"


def domen_goden(z: dict) -> bool:
    """Каждый резолвер ответил, адреса есть, каждый — в списке или в исключении, сайт ответил не 5xx."""
    return _krome_spiska(z) and all(hit or isk for _, hit, isk in z["adresa"])


def stroka_domena(z: dict) -> str:
    chasti = []
    for ip, hit, isk in z["adresa"]:
        chasti.append(f"{ip} в списке ({hit})" if hit else f"{ip} — исключение" if isk
                      else f"{ip} нет в старом списке — не знаем" if z.get("staryj") else f"{ip} НЕТ в списке")
    if not z["adresa"]:
        chasti.append("адресов A нет" if any(v is not None for v in z["po"].values()) else "DNS не ответил")
    molchat = [r for r, v in z["po"].items() if v is None]
    if molchat:
        chasti.append("не ответил резолвер " + ", ".join(molchat))
    otvety = {r: tuple(v) for r, v in z["po"].items() if v is not None}
    if len(set(otvety.values())) > 1:
        chasti.append("⚠ резолверы отвечают по-разному: " + "; ".join(f"{r} → {', '.join(v) or 'пусто'}" for r, v in otvety.items()))
    chasti.append(f"сайт {z['kod']}" if z["kod"] else f"сайт не отвечает ({z['prichina']})")
    ne_znaem = z.get("staryj") and _krome_spiska(z)   # список старый, а больше ничего не сломано — «не знаем»; сломано другое — ❗
    return f"{'✅' if domen_goden(z) else '❓' if ne_znaem else '❗'} {z['domen']}: " + "; ".join(chasti)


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
            raise ValueError(f"{imya}: в скачанном нет ни одной годной сети (пусто или только слишком широкие) — старый список оставлен")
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


def main(argv=None, get=_get, run=_vypolnit) -> int:
    ap = argparse.ArgumentParser(description="Замок DNS: белый список мобильного интернета РФ")
    ap.add_argument("--papka", default=str(PAPKA))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("obnovit")
    sub.add_parser("status")
    p = sub.add_parser("proverit")
    p.add_argument("adresa", nargs="+")
    d = sub.add_parser("domeny")
    d.add_argument("--domen", action="append", help="своё имя вместо DOMENY_RF (можно несколько)")
    d.add_argument("--resolver", action="append", help="свой резолвер вместо RESOLVERY")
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
        if a.cmd == "domeny":
            ok, why, warns = sostoyanie(papka, now)
            if not ok:
                print(f"отказ: {why}")
                return 2
            net = [x for x in ("dig", "curl") if run is _vypolnit and not shutil.which(x)]
            if net:
                print("сбой: нет " + ", ".join(net), file=sys.stderr)
                return 3
            seti = zagruzit(papka)
            m = chitat_meta(papka) or {}
            pr = pravka_spiska(m)
            staryj = pr is None or now - pr > timedelta(days=VYVOD_DNEJ)
            zz = [proverit_domen(dm, seti, tuple(a.resolver or RESOLVERY), run, staryj) for dm in (a.domen or DOMENY_RF)]
            for z in zz:
                print(stroka_domena(z))
            godny = sum(domen_goden(z) for z in zz)
            spisok = f"список {REPO}, правка {f'{pr:%d.%m.%Y}' if pr else 'неизвестна'}, {why.replace('список ', '')}"
            print(f"итог: годны {godny} из {len(zz)}; {spisok}; сайт проверен отсюда, не из России"
                  + (f"; ❓ список старше {VYVOD_DNEJ} дн. — «нет в списке» не вывод, а «не знаем»" if staryj else "")
                  + "".join(f"; ⚠ {w}" for w in warns))
            return 0 if godny == len(zz) else 2
        ok, why = razreshit_zapis(a.imya, a.ip, papka, now)
        print(("МОЖНО: " if ok else "ОТКАЗ: ") + why)
        return 0 if ok else 2
    except (OSError, ValueError) as e:
        print(f"сбой: {type(e).__name__}: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
