"""Taucloud: ЗАПИСЬ — включить и выключить прокси на ОДНОМ имени за вызов (T-20261223-taucloud, слово директора 23.12: «писать proxy-vkl/proxy-vykl, одна запись за вызов,
строка в hod.txt было → стало; сам в Taucloud не пиши без моего слова на имя»).

Это единственное место, где мы пишем в Taucloud; `taucloud.py` (опись, планы) остаётся «только чтение» и сюда только передаёт управление.
  python3 tools/ops/taucloud.py proxy-vkl  --imya www.rem-lab.online          # СУХО: что есть и что ушло бы (по умолчанию, ничего не пишется)
  python3 tools/ops/taucloud.py proxy-vkl  --imya www.rem-lab.online --da      # ВКЛЮЧИТЬ прокси на этом имени (PUT …/proxy {"enabled": true}) и дождаться сертификата
  python3 tools/ops/taucloud.py proxy-vykl --imya www.rem-lab.online --da      # ВЫКЛЮЧИТЬ (откат: PUT …/proxy {"enabled": false})
  --origin IP     (только proxy-vkl) перед включением выставить адрес нашего сервера: PUT …/origins {"origins": ["IP"]} — отдельная запись, отдельная строка в hod.txt
Один вызов — одно имя. `--da` без слова директора на ЭТО имя не ставить. api.* и ruapi.* через прокси не пускаем — отказ (код 2). Ключ в вывод и журнал не попадает.
Журнал `hod.txt` (по умолчанию `~/remlab-logs/T-20261223-taucloud/hod.txt`, `--hod`): строка на каждую запись — время по Лондону, имя, «было → стало», что отправлено, КОМАНДА ОТКАТА.
Журнал открывается ДО записи: нельзя вести журнал — в Taucloud ничего не уходит. Коды выхода: 0 — сделано/уже так/сухой прогон, 2 — неверный вызов,
3 — API или ключ не ответили (запись могла не пройти — смотреть hod.txt и `opis`)."""
from __future__ import annotations

import ipaddress
import json
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HOD = Path.home() / "remlab-logs" / "T-20261223-taucloud" / "hod.txt"
DIRECT_PREFIXES = ("api.", "ruapi.")  # прямые имена: вебхуки и русский вход не должны упираться в узлы и защиту от ботов
NAME_TYPES = {"A", "AAAA", "CNAME", "ALIAS", "ANAME"}


class ZapisError(Exception):
    pass


def _why(e) -> str:
    try:
        j = json.loads(e.read().decode("utf-8", "replace"))
        err = j.get("error", {})
        return f"{err.get('code', '')} {err.get('message', '')}".strip()
    except Exception:  # noqa: BLE001 — тело ошибки не обязано быть JSON
        return ""


class ZapisApi:
    """Клиент для записи: GET (прочитать имя) и PUT (одно поле). Ключ не печатается и не попадает в тексты ошибок."""

    def __init__(self, base: str, token: str):
        self.base = base.rstrip("/")
        self._token = token

    def _call(self, method: str, path: str, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self._token}")
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw, code = r.read().decode("utf-8", "replace"), r.status
        except urllib.error.HTTPError as e:
            raise ZapisError(f"{method} {path}: HTTP {e.code} {_why(e)}") from None
        except (urllib.error.URLError, OSError) as e:
            raise ZapisError(f"{method} {path}: нет связи ({type(e).__name__})") from None
        try:
            j = json.loads(raw) if raw.strip() else {}
        except ValueError:
            j = {}
        return code, (j.get("data", j) if isinstance(j, dict) else j)

    def get(self, path: str):
        return self._call("GET", path)[1]

    def put(self, path: str, body: dict):
        return self._call("PUT", path, body)


def zona_imeni(imya: str, zony) -> str | None:
    """Самая длинная зона, в которую входит имя."""
    best = None
    for z in zony:
        if (imya == z or imya.endswith("." + z)) and (best is None or len(z) > len(best)):
            best = z
    return best


def sostoyanie(api, zona: str, imya: str) -> dict:
    n = api.get(f"/zones/{zona}/names/{imya}")
    prox = next((r.get("proxy") for r in (n.get("records") or []) if r.get("proxy")), None)
    vkl = bool(prox) and (prox.get("enabled", True) if isinstance(prox, dict) else True)
    return {"vkl": vkl, "pending": bool(n.get("pending")), "origins": prox.get("origins") if isinstance(prox, dict) else None}


def _s(vkl: bool) -> str:
    return "ВКЛ" if vkl else "выкл"


def _zhurnal(hod: Path, teper, stroka: str):
    with hod.open("a", encoding="utf-8") as f:
        f.write(f"{teper().strftime('%Y-%m-%d %H:%M %Z')} · {stroka}\n")


def izmenit(api, cmd: str, imya: str, zony, da: bool, origin: str | None, hod: Path, out, zhdat: int = 90, spat=time.sleep, teper=None, cmd_prefix: str = "python3 tools/ops/taucloud.py") -> int:
    teper = teper or (lambda: datetime.now(ZoneInfo("Europe/London")))
    vkl = cmd == "proxy-vkl"
    imya = imya.strip().lower().rstrip(".")
    zona = zona_imeni(imya, zony)
    if zona is None:
        print(f"{cmd}: имя {imya} не из наших зон ({', '.join(zony)})", file=out)
        return 2
    if imya.startswith(DIRECT_PREFIXES):
        print(f"{cmd}: {imya} — прямое имя (вебхуки/русский вход), через прокси не пускаем", file=out)
        return 2
    if origin is not None:
        if not vkl:
            print("--origin только для proxy-vkl", file=out)
            return 2
        try:
            if ipaddress.ip_address(origin).version != 4:
                raise ValueError
        except ValueError:
            print(f"--origin {origin!r}: нужен адрес IPv4", file=out)
            return 2
    recs = api.get(f"/zones/{zona}/records")["records"]
    if not any(r["name"].lower() == imya and r["type"] in NAME_TYPES for r in recs):
        print(f"{cmd}: в зоне {zona} нет записи имени {imya} (A/AAAA/CNAME) — сперва `opis`", file=out)
        return 2
    before = sostoyanie(api, zona, imya)
    base = f"/zones/{zona}/names/{imya}"
    shagi = []
    if origin is not None and (before["origins"] or []) != [origin]:
        shagi.append(("origins", {"origins": [origin]}))
    if before["vkl"] != vkl:
        shagi.append(("proxy", {"enabled": vkl}))
    print(f"имя {imya} (зона {zona}): прокси сейчас {_s(before['vkl'])}" + (f", origins {before['origins']}" if before["origins"] else "") + (", ЖДЁТ сертификат" if before["pending"] else ""), file=out)
    if not shagi:
        print(f"  уже {_s(vkl)} — писать нечего", file=out)
        return 0
    for kuda, body in shagi:
        print(f"  {'' if da else 'СУХО: '}PUT {base}/{kuda}  {json.dumps(body, ensure_ascii=False)}", file=out)
    if not da:
        print("  ничего не отправлено; для записи — тот же вызов с --da (только по слову директора на это имя)", file=out)
        return 0
    try:
        hod.parent.mkdir(parents=True, exist_ok=True)
        hod.open("a", encoding="utf-8").close()
    except OSError as e:
        print(f"ОШИБКА: журнал {hod} не открыть ({type(e).__name__}) — в Taucloud ничего не отправлено", file=out)
        return 3
    undo = f"{cmd_prefix} {'proxy-vykl' if vkl else 'proxy-vkl'} --imya {imya} --da"
    for kuda, body in shagi:
        path = f"{base}/{kuda}"
        if kuda == "origins":
            was, now, otkat = f"origins: {before['origins']}", f"origins: {body['origins']}", (
                f"{cmd_prefix} proxy-vkl --imya {imya} --origin {before['origins'][0]} --da" if before["origins"] else "прежних origins не было — откат только выключением прокси")
        else:
            was, now, otkat = f"прокси: {_s(before['vkl'])}", f"прокси: {_s(vkl)}", undo
        try:
            code, _ = api.put(path, body)
        except ZapisError as e:
            _zhurnal(hod, teper, f"{imya} · {was} → НЕ УДАЛОСЬ ({e}) · PUT {path} {json.dumps(body, ensure_ascii=False)}")
            print(f"ОШИБКА: {e}", file=out)
            return 3
        _zhurnal(hod, teper, f"{imya} · {was} → {now} · PUT {path} {json.dumps(body, ensure_ascii=False)} (HTTP {code}) · откат: {otkat}")
        print(f"  готово: {was} → {now} (HTTP {code}); откат: {otkat}", file=out)
    waited = 0
    while True:  # сертификат: прокси может ответить 202 «pending» — ждём, пока имя перестанет ждать
        try:
            now_st = sostoyanie(api, zona, imya)
        except ZapisError as e:
            print(f"  состояние после записи не прочитано: {e}", file=out)
            return 3
        if not now_st["pending"] and now_st["vkl"] == vkl:
            break
        if waited >= zhdat:
            _zhurnal(hod, teper, f"{imya} · после записи за {waited} с: прокси {_s(now_st['vkl'])}, ждёт сертификат: {now_st['pending']} — смотреть `opis`")
            print(f"  за {waited} с не дошло до конца: прокси {_s(now_st['vkl'])}, ждёт сертификат: {now_st['pending']} — смотреть `opis`", file=out)
            return 3
        spat(3)
        waited += 3
    _zhurnal(hod, teper, f"{imya} · итог: прокси {_s(now_st['vkl'])}, ожидания сертификата нет (ждали {waited} с)")
    print(f"  итог: прокси {_s(now_st['vkl'])}, сертификат не ждётся (ждали {waited} с)", file=out)
    return 0
