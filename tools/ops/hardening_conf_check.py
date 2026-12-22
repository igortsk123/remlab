#!/usr/bin/env python3
"""Z101 · Б2: проверка конфигов `infra/server/hardening/` ДО выкладки на сервер (читает файлы репо, на сервер не ходит).

Ловит то, что на проде обошлось бы дорого:
  • fail2ban `jail.d/remlab-sshd.local`: jail `sshd` включён и стережёт ОБА порта (22 и 22222); попыток ≤ 5, окно ≥ 1 мин, бан ≥ 1 ч,
    рост срока включён и ограничен; НЕТ `ignoreip` (файл затёр бы белый список своих адресов), НЕТ `[DEFAULT]`, `filter`, `backend`, `banaction`.
  • journald `50-remlab-limit.conf`: у журнала есть потолок (100 МБ…1 ГБ), свободное место ≥ 1 ГБ, файл ≤ потолка, срок хранения задан и ≥ 1 суток,
    память журнала ≤ 200 МБ; журнал не выключен (`Storage=none`) и не отключена запись (`ForwardTo…` не трогаем).
Запуск: `python3 tools/ops/hardening_conf_check.py` (выход 0 — чисто, 1 — список проблем) · тесты: tools/ops/tests/test_hardening_conf_check.py"""
from __future__ import annotations

import configparser
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARD = ROOT / "infra" / "server" / "hardening"
JAIL = HARD / "fail2ban" / "jail.d" / "remlab-sshd.local"
JOURNALD = HARD / "journald" / "50-remlab-limit.conf"
PORTS = {22, 22222}

_UNITS_T = {"s": 1, "sec": 1, "m": 60, "min": 60, "h": 3600, "hour": 3600, "d": 86400, "day": 86400, "w": 604800, "week": 604800, "month": 2592000}
_UNITS_B = {"": 1, "k": 1 << 10, "m": 1 << 20, "g": 1 << 30, "t": 1 << 40}


def seconds(text: str) -> int | None:
    """«10m», «1h», «1w», «1month», «30» → секунды; не разобрано → None."""
    m = re.fullmatch(r"\s*(\d+)\s*([a-z]*)\s*", text.lower())
    if not m or (m.group(2) and m.group(2) not in _UNITS_T):
        return None
    return int(m.group(1)) * _UNITS_T.get(m.group(2), 1)


def size(text: str) -> int | None:
    """«400M», «2G», «1024» → байты; не разобрано → None."""
    m = re.fullmatch(r"\s*(\d+)\s*([kmgt]?)\s*", text.lower())
    return int(m.group(1)) * _UNITS_B[m.group(2)] if m else None


def _read(path: Path, **kw) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None, strict=True, **kw)
    cp.optionxform = str.lower  # type: ignore[assignment,method-assign]
    cp.read_string(path.read_text(encoding="utf-8"))
    return cp


def check_jail(path: Path = JAIL) -> list[str]:
    bad: list[str] = []
    try:
        cp = _read(path)
    except (OSError, configparser.Error) as e:
        return [f"{path.name}: не читается ({e.__class__.__name__}: {e})"]
    if cp.has_section("DEFAULT") or cp.defaults():
        bad.append("jail: есть [DEFAULT] — он перекрыл бы общие настройки всего fail2ban")
    if cp.sections() != ["sshd"]:
        return bad + [f"jail: нужна ровно одна секция [sshd], а есть {cp.sections()}"]
    s = cp["sshd"]
    if s.get("enabled", "").strip().lower() not in ("true", "yes", "1"):
        bad.append("jail: enabled не true")
    ports = {p.strip() for p in s.get("port", "").split(",") if p.strip()}
    if ports != {str(p) for p in PORTS}:
        bad.append(f"jail: port должен быть ровно 22 и 22222, а есть «{s.get('port', '')}»")
    for key in ("ignoreip", "filter", "backend", "banaction", "banaction_allports", "action", "logpath"):
        if key in s:
            bad.append(f"jail: ключ «{key}» задавать нельзя — берётся из существующего jail сервера (белый список и рабочие настройки не затирать)")
    try:
        mr = int(s.get("maxretry", ""))
        if not 1 <= mr <= 5:
            bad.append(f"jail: maxretry {mr} вне 1…5")
    except ValueError:
        bad.append("jail: maxretry не число")
    ft, bt = seconds(s.get("findtime", "")), seconds(s.get("bantime", ""))
    if ft is None or ft < 60:
        bad.append("jail: findtime не задан или меньше минуты")
    if bt is None or bt < 3600:
        bad.append("jail: bantime не задан или меньше часа")
    if s.get("bantime.increment", "").strip().lower() != "true":
        bad.append("jail: bantime.increment должен быть true")
    mx = seconds(s.get("bantime.maxtime", ""))
    if mx is None or (bt is not None and mx < bt) or mx > 30 * 86400:
        bad.append("jail: bantime.maxtime не задан, меньше bantime или больше 30 суток")
    return bad


def check_journald(path: Path = JOURNALD) -> list[str]:
    try:
        cp = _read(path)
    except (OSError, configparser.Error) as e:
        return [f"{path.name}: не читается ({e.__class__.__name__}: {e})"]
    if cp.sections() != ["Journal"] and cp.sections() != ["journal"]:
        return [f"journald: нужна ровно одна секция [Journal], а есть {cp.sections()}"]
    s = cp[cp.sections()[0]]
    bad: list[str] = []
    mx, keep, one, rt = (size(s.get(k, "")) for k in ("systemmaxuse", "systemkeepfree", "systemmaxfilesize", "runtimemaxuse"))
    if mx is None or not (100 << 20) <= mx <= (1 << 30):
        bad.append("journald: SystemMaxUse не задан или вне 100 МБ…1 ГБ")
    if keep is None or keep < (1 << 30):
        bad.append("journald: SystemKeepFree не задан или меньше 1 ГБ (диск прода уже занят на 81 %)")
    if one is None or (mx is not None and one > mx):
        bad.append("journald: SystemMaxFileSize не задан или больше SystemMaxUse")
    if rt is None or rt > (200 << 20):
        bad.append("journald: RuntimeMaxUse не задан или больше 200 МБ")
    ret = seconds(s.get("maxretentionsec", ""))
    if ret is None or ret < 86400:
        bad.append("journald: MaxRetentionSec не задан или меньше суток")
    if s.get("storage", "persistent").strip().lower() in ("none", "volatile"):
        bad.append("journald: Storage менять нельзя (none/volatile — журнал пропадёт или не переживёт перезагрузку)")
    return bad


def check_all() -> list[str]:
    return check_jail() + check_journald()


def main() -> int:
    bad = check_all()
    for line in bad:
        print("ОШИБКА:", line)
    if not bad:
        print("hardening_conf_check: ok (jail sshd на 22 и 22222; потолок журнала)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
