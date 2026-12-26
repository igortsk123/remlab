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

KEYS = HARD / "ssh-keys"
TUNNEL_UNIT = ROOT / "tools" / "scout" / "systemd" / "remlab-render-tunnel.service"
PROD_IP = "89.167.127.0"
# файлы, где ищем адрес прода (опись путей ssh): без заметок, данных, самих настроек Б2–Б5 и тестов
PROD_EXCL = [":!*.md", ":!data", ":!*.json", ":!*.csv", ":!*.tsv", ":!tools/memory-migrations", ":!infra/server/hardening", ":!tools/ops/tests", ":!tools/ops/hardening_conf_check.py", ":!tests", ":!.memory_bank"]
PINNED = ("tools/scout/publish_demo.sh", "tools/assets/publish_rt.sh")   # ключ хоста закреплён файлом репо
KEYSCAN_OK = {".github/workflows/deploy.yml"}                           # CI: замена — отдельным шагом (README § 3)
_KEY_BODY = re.compile(r"\b(?:ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp\d+|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com)\s+AAAA[0-9A-Za-z+/=]{20,}")
_OPTS = re.compile(r'^((?:[^\s"]|"[^"]*")+)\s+(<PUBKEY-[A-Z0-9-]+>)\s+(\S+)$')
_LOOSE = re.compile(r"StrictHostKeyChecking[=\s]+(?:no|accept-new)\b|ssh-keyscan")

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


def tunnel_addr(unit: Path = TUNNEL_UNIT) -> str | None:
    """Адрес, на который юнит туннеля просит `-R` (прод-шлюз docker-сети: 172.18.0.1:8601)."""
    try:
        m = re.search(r"-R\s+(\d{1,3}(?:\.\d{1,3}){3}:\d+):", unit.read_text(encoding="utf-8"))
    except OSError:
        return None
    return m.group(1) if m else None


def _auth_opts(raw: str) -> list[str]:
    """Разбор «restrict,command="a b",permitlisten="x:1"» на опции (запятые внутри кавычек не делят)."""
    out, cur, q = [], "", False
    for ch in raw:
        if ch == '"':
            q = not q
        if ch == "," and not q:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return out + [cur]


def check_authorized_keys(path: Path = KEYS / "authorized_keys.template", unit: Path = TUNNEL_UNIT) -> list[str]:
    """Б3: шаблон authorized_keys — без настоящих ключей (метки <PUBKEY-…>), у каждого пути `restrict` и своё разрешённое; туннель — `permitlisten` ровно по адресу юнита."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        return [f"authorized_keys: не читается ({e.__class__.__name__})"]
    bad: list[str] = []
    if _KEY_BODY.search(text):
        bad.append("authorized_keys: в шаблоне настоящий публичный ключ — вставлять можно только на сервере, в репо метки <PUBKEY-…>")
    rows: dict[str, list[str]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = _OPTS.match(line)
        if not m:
            bad.append(f"authorized_keys: строка не по форме «опции <PUBKEY-…> метка»: {line[:60]}")
            continue
        opts = _auth_opts(m.group(1))
        rows[m.group(3)] = opts
        if opts[0] != "restrict":
            bad.append(f"authorized_keys: {m.group(3)} — первой опцией должна быть restrict")
        for o in opts:
            if o in ("agent-forwarding", "X11-forwarding", "user-rc"):
                bad.append(f"authorized_keys: {m.group(3)} — «{o}» не нужен ни одному пути")
    for label in ("remlab-render-tunnel", "remlab-backup-pull", "remlab-publish", "remlab-ci-deploy-2", "remlab-director", "remlab-ops"):
        if label not in rows:
            bad.append(f"authorized_keys: нет строки «{label}»")
    for label, opts in rows.items():
        if label != "remlab-render-tunnel" and "port-forwarding" in opts:
            bad.append(f"authorized_keys: {label} — port-forwarding нужен только туннелю")
        if label != "remlab-director" and "pty" in opts:
            bad.append(f"authorized_keys: {label} — pty нужен только директору (оболочка)")
    t = rows.get("remlab-render-tunnel")
    if t:
        want = tunnel_addr(unit)
        if not want:
            bad.append("authorized_keys: в юните туннеля не нашёл -R <адрес:порт>:… (сверять не с чем)")
        elif f'permitlisten="{want}"' not in t:
            bad.append(f"authorized_keys: у туннеля permitlisten должен быть ровно \"{want}\" (как -R в юните)")
        if "port-forwarding" not in t:
            bad.append("authorized_keys: у туннеля нет port-forwarding (restrict без него убьёт -R)")
        if any(o.startswith("permitopen") for o in t):
            bad.append("authorized_keys: permitopen у туннеля бесполезен (-R он не ограничивает) — только permitlisten")
        if 'command="/bin/false"' not in t:
            bad.append("authorized_keys: у туннеля должна быть command=\"/bin/false\" (оболочки нет)")
    b = rows.get("remlab-backup-pull")
    if b is not None and 'command="rrsync -ro /opt/remlab/backups"' not in b:
        bad.append('authorized_keys: бэкап — command="rrsync -ro /opt/remlab/backups" (только чтение каталога бэкапов)')
    p = rows.get("remlab-publish")
    if p is not None and not any(o.startswith('command="rrsync ') for o in p):
        bad.append("authorized_keys: публикация — command=\"rrsync …\" (один rsync в приёмную папку)")
    c = rows.get("remlab-ci-deploy-2")
    if c is not None and any(o.startswith("command=") for o in c):
        bad.append("authorized_keys: CI-ключу command= не ставим, пока выкладка гоняет ssh/scp/rsync/скрипты (план Б3)")
    return bad


def check_sshd_users(path: Path = KEYS / "sshd-users.conf.example", unit: Path = TUNNEL_UNIT) -> list[str]:
    """Б3: образец Match-блоков — туннель только -R на адрес из юнита и без оболочки; backup/publish без проброса; файл кончается `Match all`."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        return [f"sshd-users: не читается ({e.__class__.__name__})"]
    blocks: dict[str, dict[str, str]] = {}
    cur: dict[str, str] | None = None
    last = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        last = line.lower()
        k, _, v = line.partition(" ")
        if k.lower() == "match":
            cur = {}
            blocks[v.strip().lower()] = cur
        elif cur is not None:
            cur[k.lower()] = v.strip()
        else:
            return [f"sshd-users: ключ «{k}» вне Match — пример только для отдельных пользователей"]
    bad: list[str] = []
    if last != "match all":
        bad.append("sshd-users: последней строкой должна быть «Match all» (блок не должен протечь дальше)")
    t = blocks.get("user tunnel")
    want = tunnel_addr(unit)
    if t is None:
        bad.append("sshd-users: нет блока «Match User tunnel»")
    else:
        for k, v in {"forcecommand": "/bin/false", "permittty": "no", "allowtcpforwarding": "remote", "allowstreamlocalforwarding": "no", "x11forwarding": "no", "allowagentforwarding": "no"}.items():
            if t.get(k) != v:
                bad.append(f"sshd-users: tunnel — «{k}» должен быть «{v}», а есть «{t.get(k)}»")
        if not want or t.get("permitlisten") != want:
            bad.append(f"sshd-users: tunnel — PermitListen должен быть «{want}» (как -R в юните), а есть «{t.get('permitlisten')}»")
        for k in ("clientaliveinterval", "clientalivecountmax"):
            if k not in t:
                bad.append(f"sshd-users: tunnel — нет {k} (иначе мёртвая сессия держит порт 8601)")
    o = blocks.get("user remlab-backup,publish")
    if o is None:
        bad.append("sshd-users: нет блока «Match User remlab-backup,publish»")
    else:
        for k, v in {"allowtcpforwarding": "no", "allowstreamlocalforwarding": "no", "permittty": "no", "x11forwarding": "no", "allowagentforwarding": "no"}.items():
            if o.get(k) != v:
                bad.append(f"sshd-users: remlab-backup,publish — «{k}» должен быть «{v}», а есть «{o.get(k)}»")
    return bad


def check_known_hosts(path: Path = KEYS / "known_hosts", readme: Path = KEYS / "README.md") -> list[str]:
    """Б3: закреплённый ключ хоста — три типа, записи на оба порта; отпечатки (`ssh-keygen -lf`) совпадают с таблицей в README, где директор сверяет их с сервером."""
    import base64
    import shutil
    try:
        lines = [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]
        doc = readme.read_text(encoding="utf-8")
    except OSError as e:
        return [f"known_hosts: не читается ({e.__class__.__name__})"]
    bad: list[str] = []
    types: set[str] = set()
    for l in lines:
        f = l.split()
        if len(f) != 3 or f[0] != f"{PROD_IP},[{PROD_IP}]:22222":
            bad.append(f"known_hosts: строка не по форме «{PROD_IP},[{PROD_IP}]:22222 тип ключ»: {l[:50]}")
            continue
        try:
            base64.b64decode(f[2], validate=True)
        except ValueError:
            bad.append(f"known_hosts: ключ {f[1]} не base64")
        types.add(f[1])
    for t in ("ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256"):
        if t not in types:
            bad.append(f"known_hosts: нет ключа хоста типа {t}")
    if shutil.which("ssh-keygen") and not bad:
        out = subprocess.run(["ssh-keygen", "-lf", str(path)], capture_output=True, text=True).stdout
        fps = re.findall(r"SHA256:(\S+)", out)
        if len(fps) != len(lines):
            bad.append("known_hosts: ssh-keygen не разобрал все строки")
        for fp in fps:
            if fp not in doc:
                bad.append(f"known_hosts: отпечатка SHA256:{fp} нет в таблице README § 3 (обновили файл — обновить и таблицу)")
    return bad


def _prod_files(root: Path = ROOT) -> list[str] | None:
    r = subprocess.run(["git", "-C", str(root), "grep", "-l", "-I", PROD_IP, "--"] + PROD_EXCL, capture_output=True, text=True)
    if r.returncode not in (0, 1):
        return None
    return sorted(r.stdout.split())


def check_puti(root: Path = ROOT, puti: Path = KEYS / "PUTI.md") -> list[str]:
    """Б3: опись полна — каждый файл репо с адресом прода есть в PUTI.md, и каждая строка описи указывает на существующий файл."""
    try:
        doc = puti.read_text(encoding="utf-8")
    except OSError as e:
        return [f"PUTI: не читается ({e.__class__.__name__})"]
    files = _prod_files(root)
    if files is None:
        return ["PUTI: git grep не отработал (нет git или не репозиторий)"]
    bad = [f"PUTI: файл {f} ходит на прод ({PROD_IP}), а в описи его нет — добавить строку в таблицу группы" for f in files if f"`{f}`" not in doc]
    for f in re.findall(r"^\| `([^`]+)` \|", doc, flags=re.M):
        if not (root / f).is_file():
            bad.append(f"PUTI: в описи {f}, а файла нет — убрать строку")
    return bad


def check_pinning(root: Path = ROOT) -> list[str]:
    """Б3: в скриптах, что ходят на прод, нет «приму любой ключ» (StrictHostKeyChecking=no / accept-new / ssh-keyscan; CI — единственное исключение, README § 3);
    publish_demo.sh и publish_rt.sh закреплены файлом `known_hosts` из репо со StrictHostKeyChecking=yes."""
    files = _prod_files(root)
    if files is None:
        return ["pinning: git grep не отработал (нет git или не репозиторий)"]
    bad: list[str] = []
    for f in files:
        txt = (root / f).read_text(encoding="utf-8", errors="replace")
        for m in _LOOSE.finditer(txt):
            if m.group(0) == "ssh-keyscan" and f in KEYSCAN_OK:
                continue
            bad.append(f"pinning: {f} — «{m.group(0)}» (слепое доверие ключу хоста); закреплять файлом ssh-keys/known_hosts")
    for f in PINNED:
        try:
            txt = (root / f).read_text(encoding="utf-8")
        except OSError:
            bad.append(f"pinning: {f} не читается")
            continue
        if "StrictHostKeyChecking=yes" not in txt or "UserKnownHostsFile" not in txt or "infra/server/hardening/ssh-keys/known_hosts" not in txt:
            bad.append(f"pinning: {f} — нужны StrictHostKeyChecking=yes, UserKnownHostsFile и путь infra/server/hardening/ssh-keys/known_hosts")
        if "GlobalKnownHostsFile=/dev/null" not in txt:
            bad.append(f"pinning: {f} — без GlobalKnownHostsFile=/dev/null чужой /etc/ssh/ssh_known_hosts мог бы подменить закреплённое")
        if '[ -s "$KH" ]' not in txt:
            bad.append(f"pinning: {f} — нет отказа при пустом/отсутствующем файле закреплённого ключа")
    demo = (root / PINNED[0]).read_text(encoding="utf-8") if (root / PINNED[0]).is_file() else ""
    for line in demo.splitlines():
        s = line.strip()
        if (s.startswith("scp -P") or s.startswith("SSH=(ssh")) and "HKO" not in s:
            bad.append(f"pinning: {PINNED[0]} — ssh/scp без ${{HKO[@]}}: {s[:60]}")
    return bad


def check_all() -> list[str]:
    return (check_jail() + check_journald() + check_ip6() + check_sshd() + check_authorized_keys() + check_sshd_users()
            + check_known_hosts() + check_puti() + check_pinning())


def main() -> int:
    bad = check_all()
    for line in bad:
        print("ОШИБКА:", line)
    if not bad:
        print("hardening_conf_check: ok (jail sshd на 22 и 22222; потолок журнала; фильтр IPv6; sshd; ключи ssh: шаблон, опись, закреплённый ключ хоста)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
