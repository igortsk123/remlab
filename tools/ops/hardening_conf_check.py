#!/usr/bin/env python3
"""Z101 · Б2: проверка конфигов `infra/server/hardening/` ДО выкладки на сервер (читает файлы репо, на сервер не ходит).

Ловит то, что на проде обошлось бы дорого:
  • fail2ban `jail.d/remlab-sshd.local`: jail `sshd` включён и стережёт ОБА порта (22 и 22222); попыток ≤ 5, окно ≥ 1 мин, бан ≥ 1 ч,
    рост срока включён и ограничен; НЕТ `ignoreip` (файл затёр бы белый список своих адресов), НЕТ `[DEFAULT]`, `filter`, `backend`, `banaction`.
  • journald `50-remlab-limit.conf`: у журнала есть потолок (100 МБ…1 ГБ), свободное место ≥ 1 ГБ, файл ≤ потолка, срок хранения задан и ≥ 1 суток,
    память журнала ≤ 200 МБ; журнал не выключен (`Storage=none`) и не отключена запись (`ForwardTo…` не трогаем).
  • Б4 `firewall/ip6-input.sh plan` (фильтр IPv6 INPUT): `-P INPUT DROP` ровно одна и последняя; первым `-i lo`; есть ответы на свои соединения и ICMPv6 (NDP, ошибки пути);
    открыты по tcp ровно 22, 22222, 8444, 9443, 8443, 443, а 80 и 2222 — нет; в скрипте нет `-F`/`-X`/загрузки файла правил на живую систему/остановки служб.
  • Б5 sshd drop-in `sshd/00-remlab-hardening.conf`: ровно PasswordAuthentication no, KbdInteractiveAuthentication no, MaxAuthTries 3, X11Forwarding no; нет Match, портов,
    проброса, входа root; имя с «00-» (первое значение побеждает); в скрипте только reload и авто-откат ставится до него.
Запуск: `python3 tools/ops/hardening_conf_check.py` (выход 0 — чисто, 1 — список проблем) · тесты: tools/ops/tests/test_hardening_conf_check.py"""
from __future__ import annotations

import configparser
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARD = ROOT / "infra" / "server" / "hardening"
JAIL = HARD / "fail2ban" / "jail.d" / "remlab-sshd.local"
JOURNALD = HARD / "journald" / "50-remlab-limit.conf"
PORTS = {22, 22222}
SSHD_CONF = HARD / "sshd" / "00-remlab-hardening.conf"
SSHD_SH = HARD / "sshd" / "sshd-hardening.sh"
IP6 = HARD / "firewall" / "ip6-input.sh"
TAG = "remlab-z101-b4"
OPEN6 = {22, 22222, 8444, 9443, 8443, 443}   # ssh, VPN, соседи (не закрывать), сайт
CLOSED6 = {80, 2222}                        # заглушка nginx и панель VPN (по v6 не ходит)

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


def _ports(arg: str) -> set[int]:
    return {int(p) for p in arg.split(",") if p.isdigit()}


def check_ip6(script: Path = IP6) -> list[str]:
    """Б4: `ip6-input.sh plan` — список команд IPv6-фильтра. Не пустит: потерю ssh, лишний открытый порт, закрытый VPN, DROP не последним, разрушающие команды."""
    try:
        out = subprocess.run(["bash", str(script), "plan"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return [f"ip6: plan не запускается ({e.__class__.__name__})"]
    if out.returncode != 0:
        return [f"ip6: plan вернул код {out.returncode}: {out.stderr.strip()[:200]}"]
    lines = [l.strip() for l in out.stdout.splitlines() if l.strip() and not l.startswith("#")]
    bad: list[str] = []
    if not lines or not lines[-1].endswith("-P INPUT DROP") or sum("-P INPUT" in l for l in lines) != 1:
        bad.append("ip6: «-P INPUT DROP» должна быть ровно одна и ПОСЛЕДНЕЙ (иначе окно, когда вход закрыт, а правил ещё нет)")
    rules = [l for l in lines if "-A INPUT" in l]
    if len(rules) != len(lines) - 1:
        bad.append("ip6: в плане есть команды кроме «-A INPUT … -j ACCEPT» и «-P INPUT DROP»")
    if not rules or " -i lo " not in rules[0]:
        bad.append("ip6: первым правилом должно быть «-i lo»")
    open_tcp: set[int] = set()
    icmp: set[str] = set()
    for r in rules:
        if not r.endswith("-j ACCEPT") or f"--comment {TAG}" not in r:
            bad.append(f"ip6: правило без «-j ACCEPT» или метки {TAG}: {r}")
        m = re.search(r"-p (tcp|udp)\b.*?--dports? (\S+)", r)
        if m and m.group(1) == "tcp":
            open_tcp |= _ports(m.group(2))
        m = re.search(r"--icmpv6-type (\S+)", r)
        if m:
            icmp.add(m.group(1))
    if "--ctstate RELATED,ESTABLISHED" not in " ".join(rules):
        bad.append("ip6: нет правила RELATED,ESTABLISHED (ответы на свои соединения)")
    need_icmp = {"destination-unreachable", "packet-too-big", "time-exceeded", "parameter-problem", "router-advertisement", "neighbour-solicitation", "neighbour-advertisement"}
    if need_icmp - icmp:
        bad.append(f"ip6: не хватает ICMPv6 (без него сеть IPv6 ломается): {sorted(need_icmp - icmp)}")
    if open_tcp != OPEN6:
        bad.append(f"ip6: открытые tcp-порты {sorted(open_tcp)} ≠ ожидаемые {sorted(OPEN6)} (ssh 22/22222, VPN 8444/9443, соседи 8443, сайт 443)")
    if open_tcp & CLOSED6:
        bad.append(f"ip6: открыты порты, которые закрываем намеренно: {sorted(open_tcp & CLOSED6)}")
    text = script.read_text(encoding="utf-8")
    code = "\n".join(l.split("#", 1)[0] for l in text.splitlines() if not l.lstrip().startswith("#"))
    for pat in (r"\$IP6T -F", r"ip6tables -F", r"\bip6tables -X", r"\$IP6T -X", r"ip6tables-restore(?! --test| >/dev/null)", r"\bnetfilter-persistent\b(?!\s*-p)", r"(?m)^\s*systemctl (stop|disable|restart|reload)\b", r"\bkill\b", r"\brm -"):
        if re.search(pat, code):
            bad.append(f"ip6: в скрипте разрушающая команда (шаблон {pat})")
    m1 = re.search(r'PORTS_OPEN="([^"]*)"', text)
    m2 = re.search(r'PORTS_CLOSED_ON_PURPOSE="([^"]*)"', text)
    if not m1 or {int(x) for x in m1.group(1).split()} != OPEN6:
        bad.append("ip6: PORTS_OPEN в скрипте не совпадает с правилами")
    if not m2 or {int(x) for x in m2.group(1).split()} != CLOSED6:
        bad.append("ip6: PORTS_CLOSED_ON_PURPOSE в скрипте не совпадает с ожидаемыми 80 и 2222")
    return bad


_SSHD_WANT = {"passwordauthentication": "no", "kbdinteractiveauthentication": "no", "maxauthtries": "3", "x11forwarding": "no"}
_SSHD_FORBIDDEN = {"match", "port", "listenaddress", "addressfamily", "allowusers", "denyusers", "allowgroups", "denygroups", "permitrootlogin", "usepam", "allowtcpforwarding",
                   "allowstreamlocalforwarding", "gatewayports", "authenticationmethods", "forcecommand", "subsystem", "include", "authorizedkeysfile", "clientaliveinterval",
                   "clientalivecountmax", "pubkeyauthentication", "permitopen", "permitlisten", "permittty", "permitemptypasswords", "loglevel", "maxsessions", "maxstartups"}


def check_sshd(path: Path = SSHD_CONF, script: Path = SSHD_SH) -> list[str]:
    """Б5: drop-in sshd — ровно четыре ключа (пароли, клавиатурный ввод, попытки, X11); ничего, что может запереть сервер или сломать туннель/CI; имя раньше соседей по алфавиту."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        return [f"sshd: не читается ({e.__class__.__name__})"]
    bad: list[str] = []
    seen: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, _, val = line.partition(" ")
        key, val = key.lower(), val.strip()
        if key in _SSHD_FORBIDDEN:
            bad.append(f"sshd: ключ «{key}» в этом файле нельзя (порты, Match, проброс, вход root, ключи — не здесь)")
        elif key in seen:
            bad.append(f"sshd: ключ «{key}» повторён")
        elif key not in _SSHD_WANT:
            bad.append(f"sshd: лишний ключ «{key}» — в файле только {sorted(_SSHD_WANT)}")
        seen[key] = val
    for k, v in _SSHD_WANT.items():
        if seen.get(k) != v:
            bad.append(f"sshd: «{k}» должен быть «{v}», а есть «{seen.get(k)}»")
    if not re.match(r"0\d-", path.name) or not path.name.endswith(".conf"):
        bad.append("sshd: имя файла должно начинаться с «00-» и кончаться на .conf (у sshd побеждает первое значение, файлы читаются по алфавиту)")
    try:
        sh = script.read_text(encoding="utf-8")
    except OSError as e:
        return bad + [f"sshd: скрипт не читается ({e.__class__.__name__})"]
    code = "\n".join(l for l in sh.splitlines() if not l.lstrip().startswith("#"))
    for pat in (r'"\$SYSTEMCTL" (restart|stop|disable|mask|kill)', r"\bkill\b", r"\brm -r", r"\bshutdown\b", r"\breboot\b", r"ssh\.socket"):
        if re.search(pat, code):
            bad.append(f"sshd: в скрипте опасная команда (шаблон {pat}); только reload")
    i_timer, i_reload = code.find('"$SYSRUN" --on-active'), code.find('"$SYSTEMCTL" reload "$SVC" || fail_back')
    if i_timer < 0 or i_reload < 0 or i_timer > i_reload:
        bad.append("sshd: авто-откат (systemd-run) должен ставиться ДО перезагрузки конфига (reload) в apply")
    return bad


def check_all() -> list[str]:
    return check_jail() + check_journald() + check_ip6() + check_sshd()


def main() -> int:
    bad = check_all()
    for line in bad:
        print("ОШИБКА:", line)
    if not bad:
        print("hardening_conf_check: ok (jail sshd на 22 и 22222; потолок журнала; фильтр IPv6; sshd)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
