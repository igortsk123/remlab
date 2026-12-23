#!/usr/bin/env python3
"""Taucloud (вход с российскими адресами из белых списков): опись зоны, план переноса DNS и план включения прокси — T-20261223-taucloud.

ЧТЕНИЕ: класс `Api` умеет один метод — GET; записать в Taucloud из ЭТОГО файла нечем (ни POST, ни PUT, ни PATCH, ни DELETE). `perenos` и `vkl-proxy` работают только с `--suho` и печатают,
КАКИЕ запросы ушли бы. ЗАПИСЬ — только `proxy-vkl` / `proxy-vykl` (модуль `taucloud_zapis.py`): одно имя за вызов, по умолчанию сухо, настоящая — с `--da` и только по слову директора на это имя;
каждая запись — строка «было → стало» и команда отката в `hod.txt`.

  python3 tools/ops/taucloud.py opis [--zona remont-lab.online]      # что сейчас в зоне: записи, настройки имён (TLS, защита, ожидание сертификата)
  python3 tools/ops/taucloud.py perenos --suho [--zona Z]            # какие записи создал бы перенос (по описи dns-opis.md), что уже есть, что расходится
  python3 tools/ops/taucloud.py vkl-proxy --suho [--zona Z]          # что включил бы на apex и www: origins 89.167.127.0, proxy, белый список
  python3 tools/ops/taucloud.py uzly                                 # свежий список адресов узлов (открытый, без ключа) против caddy/taucloud-nodes.txt
  python3 tools/ops/taucloud.py proxy-vkl|proxy-vykl --imya ИМЯ [--origin IP] [--da]   # прокси на одном имени: без --da — сухо; с --da — запись + hod.txt (см. taucloud_zapis.py)

Ключ — файл `~/.config/remlab-taucloud/token` (права 600; другой путь — `--token-file` или TAUCLOUD_TOKEN_FILE). В вывод, журнал и сообщения об ошибках он не попадает.
Адрес API — https://www.taucloud.ru/api/v1 (`--base` или TAUCLOUD_API — для проверки на подменённом сервере в тестах). Коды выхода: 0 — всё совпало/план без расхождений,
1 — есть что делать/расхождение, 2 — неверный вызов (например, нет --suho), 3 — API или ключ не ответили."""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = "https://www.taucloud.ru/api/v1"
TOKEN_FILE = Path.home() / ".config" / "remlab-taucloud" / "token"
NODES_FILE = ROOT / "caddy" / "taucloud-nodes.txt"
ORIGIN_IP = "89.167.127.0"  # Hetzner, наш прод
DMARC = "v=DMARC1; p=quarantine; adkim=r; aspf=r; rua=mailto:dmarc_rua@onsecureserver.net;"

# Что должно быть в зоне: имя, тип, значение, TTL. Источник — опись `~/remlab-logs/T-20261223-taucloud/dns-opis.md` (23.12) и записи, которые директор вернул руками
# (api. и ruapi. у rem-lab.online). NS/SOA сервер имён Taucloud ведёт сам; `_domainconnect` — служебная запись GoDaddy, не переносится.
ZONES: dict[str, list[tuple[str, str, str, int]]] = {
    "remont-lab.online": [
        ("remont-lab.online", "A", ORIGIN_IP, 600),
        ("www.remont-lab.online", "CNAME", "remont-lab.online", 3600),
        ("_dmarc.remont-lab.online", "TXT", DMARC, 3600),
    ],
    "rem-lab.online": [
        ("rem-lab.online", "A", ORIGIN_IP, 600),
        ("www.rem-lab.online", "CNAME", "rem-lab.online", 3600),
        ("_dmarc.rem-lab.online", "TXT", DMARC, 3600),
        ("api.rem-lab.online", "A", ORIGIN_IP, 300),
        ("ruapi.rem-lab.online", "A", "193.187.96.6", 300),  # русский вход: свой узел, через Taucloud не пускаем
    ],
}
# Имена, которые идут через прокси Taucloud (apex и www). api. и ruapi. — прямые: вебхуки и русский вход не должны упираться в защиту от ботов.
PROXIED: dict[str, list[str]] = {
    "remont-lab.online": ["remont-lab.online", "www.remont-lab.online"],
    "rem-lab.online": ["rem-lab.online", "www.rem-lab.online"],
}
SERVICE_TYPES = {"NS", "SOA"}


class ApiError(Exception):
    pass


class Api:
    """Клиент ТОЛЬКО ДЛЯ ЧТЕНИЯ: единственный метод — `get`. Ключ не печатается и не попадает в тексты ошибок."""

    def __init__(self, base: str, token: str | None):
        self.base = base.rstrip("/")
        self._token = token

    def get(self, path: str, auth: bool = True):
        url = self.base + path
        req = urllib.request.Request(url, method="GET")
        if auth:
            req.add_header("Authorization", f"Bearer {self._token}")
        req.add_header("Accept", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise ApiError(f"GET {path}: HTTP {e.code} {self._why(e)}") from None
        except (urllib.error.URLError, OSError) as e:
            raise ApiError(f"GET {path}: нет связи ({type(e).__name__})") from None
        return raw if not auth else _json(raw, path)

    def _why(self, e) -> str:
        try:
            j = json.loads(e.read().decode("utf-8", "replace"))
            err = j.get("error", {})
            return f"{err.get('code', '')} {err.get('message', '')}".strip()
        except Exception:  # noqa: BLE001 — тело ошибки не обязано быть JSON
            return ""


def _json(raw: str, path: str):
    try:
        j = json.loads(raw)
    except ValueError:
        raise ApiError(f"GET {path}: ответ не JSON") from None
    return j.get("data", j) if isinstance(j, dict) else j


def read_token(path: Path) -> str:
    try:
        t = path.read_text(encoding="utf-8").strip()
    except OSError as e:
        raise ApiError(f"ключ не прочитан: {path} ({type(e).__name__})") from None
    if not t:
        raise ApiError(f"файл ключа пуст: {path}")
    return t


def norm(typ: str, value: str) -> str:
    v = value.strip()
    return v.lower().rstrip(".") if typ in ("CNAME", "NS", "ANAME", "A", "AAAA") else v


# ── команды ─────────────────────────────────────────────────────────────────────────────────────────
def zone_records(api: Api, zone: str) -> list[dict]:
    return api.get(f"/zones/{zone}/records")["records"]


def cmd_opis(api: Api, zones: list[str], out) -> int:
    for zone in zones:
        recs = zone_records(api, zone)
        print(f"== зона {zone}: записей {len(recs)}", file=out)
        for r in sorted(recs, key=lambda x: (x["name"], x["type"])):
            val = r["value"] if r["type"] != "SOA" else "(служебная)"
            flags = ("" if not r.get("disabled") else " [выключена]") + (f" прокси={r['proxy']}" if r.get("proxy") else "")
            print(f"  {r['name']} · {r['type']} · {val} · ttl {r['ttl']}{flags}", file=out)
        for name in sorted({r["name"] for r in recs if r["type"] not in SERVICE_TYPES}):
            n = api.get(f"/zones/{zone}/names/{name}")
            s = n.get("settings") or {}
            wait = " ЖДЁТ сертификат" if n.get("pending") else ""
            print(f"  · имя {name}: TLS {s.get('tlsMode')}, к нам {s.get('originScheme')}:{s.get('originPort') or 'порт по умолчанию'}, "
                  f"PROXY protocol {'да' if s.get('proxyProtocol') else 'нет'}, HTTP без редиректа {'да' if s.get('serveHttp') else 'нет'}, защита {n.get('protection')}{wait}", file=out)
    return 0


def plan_records(have: list[dict], zone: str) -> tuple[list[str], int]:
    """Строки плана и число расхождений для зоны: чего нет (создать), что есть, что расходится (изменить — только по слову), что лишнее (не трогаем)."""
    lines, todo = [], 0
    by_key: dict[tuple[str, str], list[dict]] = {}
    for r in have:
        by_key.setdefault((r["name"].lower(), r["type"]), []).append(r)
    wanted_keys = set()
    for name, typ, value, ttl in ZONES[zone]:
        wanted_keys.add((name, typ))
        cur = by_key.get((name, typ), [])
        if not cur:
            lines.append(f"  СОЗДАТЬ  POST /zones/{zone}/records  {{name: {name}, type: {typ}, value: {value}, ttl: {ttl}}}")
            todo += 1
        elif any(norm(typ, c["value"]) == norm(typ, value) for c in cur):
            ttl_note = "" if any(c["ttl"] == ttl for c in cur) else f" (ttl сейчас {cur[0]['ttl']}, в описи {ttl} — не критично)"
            lines.append(f"  есть     {name} · {typ} · {value}{ttl_note}")
        else:
            lines.append(f"  РАСХОДИТСЯ {name} · {typ}: в Taucloud «{cur[0]['value']}», по описи «{value}» — PATCH только по слову директора")
            todo += 1
    for (name, typ), cur in sorted(by_key.items()):
        if typ not in SERVICE_TYPES and (name, typ) not in wanted_keys:
            lines.append(f"  лишняя   {name} · {typ} · {cur[0]['value']} — в описи нет, не трогаем (если это не наша — спросить)")
    return lines, todo


def cmd_perenos(api: Api, zones: list[str], out) -> int:
    todo = 0
    for zone in zones:
        print(f"== перенос DNS в зону {zone} (СУХОЙ ПРОГОН: в Taucloud ничего не пишется)", file=out)
        lines, n = plan_records(zone_records(api, zone), zone)
        print("\n".join(lines), file=out)
        print(f"  итого к созданию/правке: {n}", file=out)
        todo += n
    print("NS у регистратора (GoDaddy → ns.taucloud.ru, ns2.taucloud.ru) — отдельный шаг у регистратора; проверять `dig @ns.taucloud.ru` ДО смены, не после.", file=out)
    return 1 if todo else 0


def plan_proxy(api: Api, zone: str) -> tuple[list[str], int]:
    lines, todo = [], 0
    for name in PROXIED[zone]:
        n = api.get(f"/zones/{zone}/names/{name}")
        recs = n.get("records") or []
        proxied = any(r.get("proxy") for r in recs)
        s = n.get("settings") or {}
        lines.append(f"  имя {name}: сейчас прокси {'ВКЛ' if proxied else 'выкл'}, TLS {s.get('tlsMode')}, к нам {s.get('originScheme')}, защита {n.get('protection')}"
                     f"{', ждёт сертификат' if n.get('pending') else ''}")
        steps = [
            ("PUT", f"/zones/{zone}/names/{name}/origins", {"origins": [ORIGIN_IP]}, "адрес нашего сервера (Hetzner)"),
            ("PUT", f"/zones/{zone}/names/{name}/proxy", {"enabled": True}, "прокси Taucloud: узел принимает посетителя и ходит к нам; может ответить 202 «pending», пока выпускается сертификат — ждать GET имени"),
            ("PUT", f"/zones/{zone}/names/{name}/whitelist", {"enabled": True}, "имя в белых списках (нужна подписка на белые списки и свободное место; PUT идемпотентен)"),
        ]
        for method, path, body, why in steps:
            skip = proxied and path.endswith("/proxy")
            lines.append(f"    {'(уже сделано) ' if skip else 'ВКЛЮЧИТЬ '}{method} {path}  {json.dumps(body, ensure_ascii=False)}  — {why}")
            todo += 0 if skip else 1
    return lines, todo


NOTES = [
    "Перед включением (всё — по слову директора/владельца, не из этого скрипта):",
    "  1. Адрес посетителя: на сервере включить доверие к узлам (TAUCLOUD_NODES у Caddy + TAUCLOUD_REAL_IP=1 у приложения, ветка taucloud-real-ip) — иначе лимиты по адресу увидят «одного человека».",
    "     1а. ЖИВАЯ ПРОБА заголовков (до TAUCLOUD_REAL_IP=1, приёмка r5 В1): запрос через Taucloud с `X-Forwarded-For: 1.2.3.4` и `X-Real-IP: 5.6.7.8`, смотреть, что дошло до приложения. Узел дописал адрес",
    "         человека в X-Forwarded-For → TAUCLOUD_IP_HEADER=xff; узел пишет свой X-Real-IP (клиентский затёр) → real-ip; ни то ни другое → не включать (клиент подсунет свой адрес). По умолчанию (auto) читаются оба.",
    "  2. TLS к нам: у имён сейчас tlsMode terminate, originScheme auto — Taucloud расшифровывает сам (свой сертификат, выпускает записью в зоне) и ходит к нам; при auto сперва пробует настоящее",
    "     TLS-рукопожатие, нет сертификата — идёт по HTTP. Наш Caddy продлевает сертификат через TLS-ALPN-01 — за прокси проверка Let's Encrypt придёт на узел Taucloud, продление может не пройти;",
    "     срок действия нашего сертификата — посмотреть заранее (`openssl s_client`), уточнить у Taucloud, нужен ли им наш сертификат вообще.",
    "  3. Защита от ботов Taucloud (protection): запросы не из браузера (вебхуки ЮKassa, Telegram, воркер /try) она может остановить. Эти пути живут на api.* (прямой, не проксируется) —",
    "     но на зеркале remont-lab.online приёмное тоже открыто (Caddyfile.rem-lab): решить, что делать с проксированием зеркала, до включения.",
    "  4. Лимит соединений с одного адреса есть у Taucloud в настройках защиты (режим custom: customRps/customConn) — у SecRep «80 → 4000» поднимали, вероятно, там; здесь — решение владельца.",
]


def cmd_vkl_proxy(api: Api, zones: list[str], out) -> int:
    todo = 0
    for zone in zones:
        print(f"== включение прокси в зоне {zone} (СУХОЙ ПРОГОН: в Taucloud ничего не пишется)", file=out)
        lines, n = plan_proxy(api, zone)
        print("\n".join(lines), file=out)
        todo += n
    print("\n".join(NOTES), file=out)
    return 1 if todo else 0


def cmd_uzly(base: str, out, nodes_file: Path = NODES_FILE) -> int:
    site = base.rstrip("/").rsplit("/api/", 1)[0] + "/api"
    live = [x.strip() for x in Api(site, None).get("/ips-v4", auth=False).splitlines() if x.strip()]
    mine = [x.strip() for x in nodes_file.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]
    new, gone = sorted(set(live) - set(mine)), sorted(set(mine) - set(live))
    print(f"узлов Taucloud сейчас: {len(live)}; в {nodes_file.name}: {len(mine)}", file=out)
    for ip in new:
        print(f"  НОВЫЙ узел (нет в файле): {ip}", file=out)
    for ip in gone:
        print(f"  узла больше нет у Taucloud: {ip}", file=out)
    if not new and not gone:
        print("  списки совпадают", file=out)
    print("значение для TAUCLOUD_NODES (через пробел): " + " ".join(live), file=out)
    return 1 if (new or gone) else 0


def main(argv=None, out=None) -> int:
    out = out or sys.stdout
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["opis", "perenos", "vkl-proxy", "uzly", "proxy-vkl", "proxy-vykl"])
    ap.add_argument("--imya", help="имя для proxy-vkl / proxy-vykl (одно за вызов)")
    ap.add_argument("--da", action="store_true", help="proxy-vkl / proxy-vykl: настоящая запись (без него — сухой прогон)")
    ap.add_argument("--origin", help="proxy-vkl: сперва выставить адрес нашего сервера (IPv4)")
    ap.add_argument("--hod", help="журнал записей (по умолчанию ~/remlab-logs/T-20261223-taucloud/hod.txt)")
    ap.add_argument("--zona", action="append", help="зона (можно несколько раз); по умолчанию remont-lab.online и rem-lab.online")
    ap.add_argument("--suho", action="store_true", help="сухой прогон: только показать план (для perenos и vkl-proxy обязателен)")
    ap.add_argument("--base", default=os.environ.get("TAUCLOUD_API", BASE))
    ap.add_argument("--token-file", default=os.environ.get("TAUCLOUD_TOKEN_FILE", str(TOKEN_FILE)))
    ap.add_argument("--uzly-file", default=str(NODES_FILE), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.cmd in ("perenos", "vkl-proxy") and not a.suho:
        print(f"{a.cmd}: настоящая запись в Taucloud здесь не включена — только `--suho` (сухой прогон). Запись — после слова директора.", file=sys.stderr)
        return 2
    if a.cmd in ("proxy-vkl", "proxy-vykl"):
        if not a.imya or a.zona:
            print(f"{a.cmd}: нужен --imya ИМЯ (одно имя за вызов), --zona не нужен", file=sys.stderr)
            return 2
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import taucloud_zapis as Z  # noqa: PLC0415 — запись живёт отдельно, чтобы этот файл оставался «только чтение»
        try:
            return Z.izmenit(Z.ZapisApi(a.base, read_token(Path(a.token_file))), a.cmd, a.imya, list(ZONES), a.da, a.origin, Path(a.hod) if a.hod else Z.HOD, out)
        except (ApiError, Z.ZapisError) as e:
            print(f"ОШИБКА: {e}", file=sys.stderr)
            return 3
    zones = a.zona or list(ZONES)
    for z in zones:
        if z not in ZONES:
            print(f"неизвестная зона {z} (есть: {', '.join(ZONES)})", file=sys.stderr)
            return 2
    try:
        if a.cmd == "uzly":
            return cmd_uzly(a.base, out, Path(a.uzly_file))
        api = Api(a.base, read_token(Path(a.token_file)))
        return {"opis": cmd_opis, "perenos": cmd_perenos, "vkl-proxy": cmd_vkl_proxy}[a.cmd](api, zones, out)
    except ApiError as e:
        print(f"ОШИБКА: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
