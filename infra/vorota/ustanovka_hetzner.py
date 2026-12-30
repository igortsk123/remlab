#!/usr/bin/env python3
"""Z101, шаги 4–8 листа `remlab-logs/T-20261222-z101-stend/ostalos.md`: ворота выкладки на Hetzner (вариант токена Б).

Только `--proba`: печатает команды шагов 4–10 (9 — кнопка владельца, 10 — проверки после неё) с подставленными значениями и проверяет вход. Ничего не ставит, sudo не зовёт,
на Hetzner и прод не ходит, токен бота не читает (только `lstat`: тип, права, длина). Запускать из чистой копии main на pakardev —
команды `scp` берут файлы из ЭТОЙ копии.

Проверки входа:
- код: копия чистая, файлы ворот на месте и разбираются Python, у юнитов пользователь, ExecStart и ReadWritePaths — из этого же плана;
- открытый ключ стенда (`--stend-pub`, шаг 1): ssh-ed25519, одна строка;
- конфиги bot.json и exec.json: тем же разбором, что у самих ворот (`konfig_chitat`), и каждый путь создаёт этот план или он на проде;
- запись стенда (`--zapis`, шаг 7, если доступна): подпись — ключом из `--stend-pub` тем же `zelenyj.proverit`, что у ворот;
- действующий релиз (`--sha`, `--digest`, шаг 5): 40 hex и sha256:<64 hex>;
- токен (`--token-fajl`, шаг 6 Б, на машине с токеном): обычный файл, права ≤ 600, длина как у токена; значение не открывается.

Код выхода: 0 — всё на входе в порядке, 1 — есть ❗, 2 — запуск без `--proba` (боевого режима в этом скрипте нет).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
KOREN = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(KOREN / "infra" / "test-env"))
import vorota_bot as VB  # noqa: E402
import vorota_exec as VE  # noqa: E402
import zelenyj as ZL  # noqa: E402

HETZNER = "root@89.167.127.0"
COMMON = "common@192.168.0.45"
TOKEN_COMMON = "~/.config/remlab-push-bot/token"
OPT = "/opt/remlab-vorota"
ETC = "/etc/remlab-vorota"
V = "/var/lib/remlab-vorota"
VX = "/var/lib/remlab-vorota-exec"
STEND_ZELENYJ = "/mnt/test-sreda/stend/state/zelenyj"
OBRAZ = "ghcr.io/igortsk123/remlab-app"
POLZOVATELI = ("remlab-vorota", "remlab-vorota-exec")
KOD = ("infra/vorota/vorota_bot.py", "infra/vorota/vorota_exec.py", "infra/vorota/vorota_storozh.py", "infra/test-env/zelenyj.py")
VKLYUCHIT = ("remlab-vorota-bot.service", "remlab-vorota-exec.timer", "remlab-vorota-exec-noch.timer", "remlab-vorota-noch.timer")
POZZHE = ("remlab-vorota-storozh.timer",)          # сторож — после первой выкладки (шаг 10)
PAPKI_BOT = ("", "vhod", "vhod/zelenyj", "vhod/try", "predlozheniya", "ispolzovano", "resheniya", "resheniya/sajt", "resheniya/zhivoy",
             "resheniya/zhivoy-noch")
PAPKI_OBSHCHIE = ("uvedomleniya", "vypuski")        # 770: пишут и бот, и исполнитель (он в группе remlab-vorota)
NA_PRODE = ("/opt/remlab/db/init", "/opt/remlab/scripts/deploy-remote.sh", "/opt/remlab/.deploy.lock")   # deploy.sh:7,29,42 — есть у прода, план их не создаёт
PUB_RE = re.compile(r"^ssh-ed25519 AAAAC3NzaC1lZDI1NTE5[A-Za-z0-9+/]{44,}={0,2}( [^\n]*)?$")
TOKEN_DLINA = range(40, 60)                         # «123456789:AA…» — 9–10 цифр, двоеточие, 35 знаков (+ перевод строки)

BOT_JSON = {"token_fajl": f"{ETC}/bot-token", "klyuch": f"{ETC}/vorota_ed25519", "stend_allowed_signers": f"{ETC}/stend_allowed_signers",
            "sostoyanie": V, "github": "igortsk123/remlab", "chat_id": 95903801,
            "gruppa_chat_id": -1005835219050, "gruppa_tema": 8}      # тема «Выкладка» группы владельца (TG 1255): показ и кнопки — туда; нажимает только chat_id
EXEC_JSON = {"resheniya": f"{V}/resheniya/sajt", "vhod_zelenyj": f"{V}/vhod/zelenyj", "svoe": VX, "vypusk_dlya_bota": f"{V}/vypuski/sajt.json",
             "uvedomleniya": f"{V}/uvedomleniya", "vorota_allowed_signers": f"{ETC}/vorota_allowed_signers",
             "stend_allowed_signers": f"{ETC}/stend_allowed_signers", "db_init": NA_PRODE[0], "deploy": NA_PRODE[1], "zamok": NA_PRODE[2],
             "chat_id": 95903801, "health_url": "https://remont-lab.online/api/health", "obrazy": [OBRAZ]}


class Itog:
    def __init__(self, out):
        self.out, self.plohih = out, 0

    def ok(self, t):
        print(f"  ✅ {t}", file=self.out)

    def beda(self, t):
        self.plohih += 1
        print(f"  ❗ {t}", file=self.out)

    def net(self, t):
        print(f"  — {t}", file=self.out)


def git(*a) -> str:
    return subprocess.run(["git", "-C", str(KOREN), *a], capture_output=True, text=True, timeout=60).stdout.strip()


def sozdayot_plan() -> set:
    """Пути, которые создают шаги 4–6 (папки и файлы на Hetzner)."""
    p = {f"{OPT}/{f}" for f in KOD} | {ETC, VX, f"{VX}/noch", f"{VX}/dejstvuyushchij.json"}
    p |= {f"{ETC}/{x}" for x in ("bot.json", "exec.json", "bot-token", "vorota_ed25519", "vorota_ed25519.pub", "vorota_allowed_signers", "stend_allowed_signers")}
    p |= {f"{V}/{x}".rstrip("/") for x in PAPKI_BOT + PAPKI_OBSHCHIE} | {f"{V}/vypuski/sajt.json"}
    return p


def proverit_kod(it: Itog) -> tuple[str, list]:
    sha = git("rev-parse", "HEAD")
    gryaz = git("status", "--porcelain", "--untracked-files=no")
    (it.beda if gryaz else it.ok)(f"копия {KOREN} на {sha[:12]}" + (" — НЕ чистая: правки не из main уйдут на Hetzner" if gryaz else ", чистая"))
    for f in KOD:
        p = KOREN / f
        try:
            compile(p.read_bytes(), str(p), "exec")
            it.ok(f"{f} разбирается")
        except (OSError, SyntaxError) as e:
            it.beda(f"{f}: {type(e).__name__}")
    yunity = sorted((KOREN / "infra/vorota/systemd").glob("remlab-vorota-*"))
    plan, est = sozdayot_plan(), {u.name for u in yunity}
    for u in yunity:
        t = u.read_text(encoding="utf-8")
        for m in re.finditer(r"^(User|Group)=(\S+)$", t, re.M):
            if m.group(2) not in POLZOVATELI:
                it.beda(f"{u.name}: {m.group(1)}={m.group(2)} — такого пользователя план не создаёт")
        for m in re.finditer(r"^ExecStart=\S+ -I (\S+)", t, re.M):
            if m.group(1) not in plan:
                it.beda(f"{u.name}: ExecStart {m.group(1)} — этот файл план не копирует")
        for m in re.finditer(r"^ReadWritePaths=(.+)$", t, re.M):
            for x in m.group(1).split():
                if x.lstrip("-") not in plan:
                    it.beda(f"{u.name}: ReadWritePaths {x} — эту папку план не создаёт")
    for n in VKLYUCHIT + POZZHE:
        if n not in est:
            it.beda(f"юнита {n} нет в infra/vorota/systemd")
        if n.endswith(".timer") and n.replace(".timer", ".service") not in est:
            it.beda(f"у {n} нет {n.replace('.timer', '.service')}")
    it.ok(f"юниты ({len(yunity)}): пользователи, ExecStart, ReadWritePaths — из плана")
    return sha, [u.name for u in yunity]


def proverit_konfigi(it: Itog):
    plan = sozdayot_plan()
    with tempfile.TemporaryDirectory(prefix="vorota-proba-") as t:
        for imya, d, chitat in (("bot.json", BOT_JSON, VB.konfig_chitat), ("exec.json", EXEC_JSON, VE.konfig_chitat)):
            p = Path(t) / imya
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            p.chmod(0o644)
            try:
                chitat(str(p))
                it.ok(f"{imya}: разбор ворот принял")
            except (VB.Sboj, VE.Sboj) as e:
                it.beda(f"{imya}: {e}")
            for k, v in d.items():
                if isinstance(v, str) and v.startswith("/") and v not in plan and v not in NA_PRODE:
                    it.beda(f"{imya}: {k} = {v} — путь план не создаёт")
    it.net(f"на проде должны быть: {', '.join(NA_PRODE)} — покажет proba исполнителя (шаг 8)")


def proverit_pub(it: Itog, put: str | None) -> str | None:
    if not put:
        it.beda("нет --stend-pub (открытый ключ стенда из шага 1): stend_allowed_signers не собрать")
        return None
    try:
        s = Path(put).read_text(encoding="utf-8").strip()
    except OSError as e:
        it.beda(f"--stend-pub не читается: {type(e).__name__}")
        return None
    if not PUB_RE.fullmatch(s):                      # целиком: вторая строка и хвост не пройдут
        it.beda("--stend-pub: не одна строка «ssh-ed25519 AAAA…»")
        return None
    if not s.endswith(" " + ZL.PRINCIPAL):
        it.net(f"у ключа стенда подпись не «{ZL.PRINCIPAL}» — не мешает (principal задаёт allowed_signers), но проверь, тот ли ключ")
    it.ok("открытый ключ стенда: ssh-ed25519")
    return " ".join(s.split()[:2])


def sha_goden(x) -> bool:
    """Ровно 40 hex (fullmatch: `$` в ZL.SHA_RE пропустил бы перевод строки в конце)."""
    return isinstance(x, str) and bool(ZL.SHA_RE.fullmatch(x))


def proverit_zapis(it: Itog, put: str | None, pub: str | None) -> tuple[str | None, str | None]:
    if not put:
        it.net(f"запись стенда (--zapis) не дана: шаг 7 — с <H> и <SHA> вместо значений; взять из `sudo ls {STEND_ZELENYJ}/`")
        return None, None
    p = Path(put)
    m = re.fullmatch(r"([0-9a-f]{64})\.json", p.name)
    if not m:
        it.beda(f"--zapis: имя не <64 hex>.json: {p.name}")
        return None, None
    try:
        dannye, sig = p.read_bytes(), Path(str(p) + ".sig").read_bytes()
    except OSError as e:
        it.beda(f"--zapis или .sig не читается ({type(e).__name__}): сперва копия через sudo, см. шаг 7")
        return m.group(1), None
    sha = None
    try:
        sha = json.loads(dannye.decode("utf-8")).get("sha")
    except (ValueError, AttributeError):
        pass
    if not sha_goden(sha):      # значение из файла идёт в команду для root-оболочки: только 40 hex, иначе — заглушка
        it.beda("в записи стенда sha не 40 hex — в шаг 7 не подставлен")
        sha = None
    if not pub:
        it.beda("запись есть, но без --stend-pub подпись не проверить")
        return m.group(1), sha
    with tempfile.TemporaryDirectory(prefix="vorota-proba-") as t:
        a = Path(t) / "stend_allowed_signers"
        a.write_text(f'{ZL.PRINCIPAL} namespaces="{ZL.NAMESPACE},{ZL.NAMESPACE_TRY}" {pub}\n', encoding="utf-8")
        a.chmod(0o644)
        try:
            d = ZL.proverit(dannye, sig, a, "sha256:" + m.group(1), sha)
            it.ok(f"запись стенда: подпись ключом стенда, зелёная, версия {d['sha'][:12]}, digest {m.group(1)[:12]}…")
        except ZL.Otkaz as e:
            it.beda(f"запись стенда не принята бы воротами: {e}")
    return m.group(1), sha


def proverit_reliz(it: Itog, sha: str | None, digest: str | None) -> bool:
    if sha is None and digest is None:
        it.net("действующий релиз (--sha, --digest) не дан: шаг 5 — с <SHA>/<DIGEST>, значения — командой шага 5")
        return False
    good = sha_goden(sha) and isinstance(digest, str) and bool(ZL.DIGEST_RE.fullmatch(digest))
    (it.ok if good else it.beda)("действующий релиз: " + ("версия 40 hex, digest sha256:<64 hex>" if good else "нужны --sha (40 hex) и --digest (sha256:<64 hex>)"))
    return good


def proverit_token(it: Itog, put: str | None):
    if not put:
        it.net(f"токен (--token-fajl) не дан: на common проверка без значения — stat -c '%F %a %s' {TOKEN_COMMON}")
        return
    try:
        s = os.lstat(os.path.expanduser(put))
    except OSError as e:
        it.beda(f"токен: {type(e).__name__}")
        return
    if stat.S_ISLNK(s.st_mode) or not stat.S_ISREG(s.st_mode):
        it.beda("токен: не обычный файл")
    elif s.st_mode & 0o077:
        it.beda(f"токен: права {oct(s.st_mode & 0o777)} — шире 600")
    elif s.st_size not in TOKEN_DLINA:
        it.beda(f"токен: длина {s.st_size} — не как у токена бота ({TOKEN_DLINA.start}–{TOKEN_DLINA.stop - 1})")
    else:
        it.ok(f"токен: обычный файл, {oct(s.st_mode & 0o777)}, {s.st_size} байт (значение не открывал)")


def plan(sha_koda: str, yunity: list, pub: str | None, h: str | None, sha_z: str | None, reliz: tuple | None) -> str:
    q = shlex.quote
    H = h or "<H: 64 hex из шага 3>"
    SZ = sha_z or "<SHA записи стенда>"
    kod = " ".join(q(str(KOREN / f)) for f in KOD[:3])
    yu = " ".join(q(str(KOREN / "infra/vorota/systemd" / u)) for u in yunity)
    papki = " ".join(f"$V/{x}".rstrip("/") for x in PAPKI_BOT)
    stend = f'remlab-test-stend namespaces="{ZL.NAMESPACE},{ZL.NAMESPACE_TRY}" {pub or "<ssh-ed25519 AAAA… из шага 1>"}'
    if reliz:
        s, d = reliz
        rel = f'{{"sha":"{s}","digest":"{d}","image":"{OBRAZ}@{d}","at":%s}}'
    else:
        rel = f'{{"sha":"<SHA>","digest":"<DIGEST>","image":"{OBRAZ}@<DIGEST>","at":%s}}'
    L = [
        f"# Шаг 4 — на Hetzner ({HETZNER}), root. Код — из копии {KOREN} ({sha_koda[:12]}).",
        "useradd --system --no-create-home --shell /usr/sbin/nologin remlab-vorota",
        "useradd --system --no-create-home --shell /usr/sbin/nologin -G docker,remlab-vorota remlab-vorota-exec",
        f"install -d -o root -g root -m 755 {OPT}/infra/vorota {OPT}/infra/test-env {ETC}",
        "# с pakardev:",
        f"scp {kod} {HETZNER}:{OPT}/infra/vorota/",
        f"scp {q(str(KOREN / KOD[3]))} {HETZNER}:{OPT}/infra/test-env/",
        f"scp {yu} {HETZNER}:/etc/systemd/system/",
        "# на Hetzner:",
        f"chown -R root:root {OPT} && chmod 644 {OPT}/infra/*/*.py",
        f"sha256sum {OPT}/infra/*/*.py      # сверить с ниже напечатанными",
        f"ssh-keygen -q -t ed25519 -N '' -C remlab-vorota -f {ETC}/vorota_ed25519",
        f"chown remlab-vorota:remlab-vorota {ETC}/vorota_ed25519* && chmod 600 {ETC}/vorota_ed25519",
        f"printf 'remlab-vorota namespaces=\"{VB.NS_SAJT}\" %s\\n' \"$(cut -d' ' -f1,2 {ETC}/vorota_ed25519.pub)\" > {ETC}/vorota_allowed_signers",
        f"printf '%s\\n' {q(stend)} > {ETC}/stend_allowed_signers",
        f"chmod 644 {ETC}/*_allowed_signers",
        f"V={V}",
        f"install -d -o remlab-vorota -g remlab-vorota -m 750 {papki}",
        "install -d -o remlab-vorota -g remlab-vorota -m 770 " + " ".join(f"$V/{x}" for x in PAPKI_OBSHCHIE),
        f"install -d -o remlab-vorota-exec -g remlab-vorota-exec -m 700 {VX} {VX}/noch",
        f"printf '%s\\n' {q(json.dumps(BOT_JSON, ensure_ascii=False))} | install -o root -g root -m 644 /dev/stdin {ETC}/bot.json",
        f"printf '%s\\n' {q(json.dumps(EXEC_JSON, ensure_ascii=False))} | install -o root -g root -m 644 /dev/stdin {ETC}/exec.json",
        "",
        "# Шаг 5 — действующий релиз, на Hetzner, root. Значения (если не даны --sha/--digest):",
        "curl -s https://remont-lab.online/api/health ; docker inspect -f '{{index .RepoDigests 0}}' \"$(docker inspect -f '{{.Config.Image}}' remlab-app)\"",
        f"R=$(printf {q(rel)} \"$(date +%s)\")",
        f"printf '%s\\n' \"$R\" | install -o remlab-vorota-exec -g remlab-vorota-exec -m 600 /dev/stdin {VX}/dejstvuyushchij.json",
        f"printf '%s\\n' \"$R\" | install -o remlab-vorota-exec -g remlab-vorota -m 640 /dev/stdin {V}/vypuski/sajt.json   # бот не предложит действующую версию",
        "",
        "# Шаг 6 (вариант Б) — токен трубой, значение на экран не выходит; с pakardev:",
        f"ssh {COMMON} 'cat {TOKEN_COMMON}' | ssh {HETZNER} 'install -o remlab-vorota -g remlab-vorota -m 400 /dev/stdin {ETC}/bot-token'",
        f"ssh {HETZNER} \"stat -c '%U %a %s' {ETC}/bot-token\"      # remlab-vorota 400 и длина {TOKEN_DLINA.start}–{TOKEN_DLINA.stop - 1}",
        "",
        "# Шаг 7 — запись стенда → ворота; с pakardev:",
        f"H={H}",
        f"sudo cat {STEND_ZELENYJ}/$H.json | ssh {HETZNER} \"install -o remlab-vorota -g remlab-vorota -m 640 /dev/stdin {V}/vhod/zelenyj/$H.json\"",
        f"sudo cat {STEND_ZELENYJ}/$H.json.sig | ssh {HETZNER} \"install -o remlab-vorota -g remlab-vorota -m 640 /dev/stdin {V}/vhod/zelenyj/$H.json.sig\"",
        f"ssh {HETZNER} \"sudo -u remlab-vorota-exec python3 -I {OPT}/infra/test-env/zelenyj.py proverit --zapis {V}/vhod/zelenyj/$H.json "
        f"--allowed-signers {ETC}/stend_allowed_signers --digest sha256:$H --sha {q(SZ)}\"      # код 0",
        "",
        "# Шаг 8 — пробы без действий, потом службы; на Hetzner, root:",
        f"sudo -u remlab-vorota python3 -I {OPT}/infra/vorota/vorota_bot.py proba",
        f"sudo -u remlab-vorota-exec python3 -I {OPT}/infra/vorota/vorota_exec.py proba",
        "systemctl daemon-reload",
        "systemctl enable --now " + " ".join(VKLYUCHIT),
        f"# {', '.join(POZZHE)} — только после первой выкладки (шаг 10)",
        "",
        "# Шаг 9 — владелец: @remlabpush_bot → /vylozhit_seychas (или /vylozhit_nochyu) → «Да»; ждать итог бота.",
        "",
        "# Шаг 10 — после итога «✅ Сайт выложен»; на Hetzner, root:",
        "S=<SHA из итога бота>",
        "curl -s https://remont-lab.online/api/health      # version = $S",
        f"cat {VX}/dejstvuyushchij.json      # sha = $S, в prev — прежний релиз (шаг 5)",
        f"cmp {VX}/dejstvuyushchij.json {V}/vypuski/sajt.json      # одинаковые: бот не предложит действующую",
        f"sudo -u remlab-vorota-exec python3 -I {OPT}/infra/vorota/vorota_storozh.py proba && systemctl enable --now {' '.join(POZZHE)}",
        "# proba сторожа — без выкладки и сообщений: код 0 = образ на проде = одобренному и здоровье в порядке; иначе таймер не включается",
    ]
    return "\n".join(L)


def main(argv=None, out=sys.stdout) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--proba", action="store_true", help="печать шагов и проверка входа (другого режима нет)")
    ap.add_argument("--stend-pub", help="открытый ключ стенда (шаг 1), файл .pub")
    ap.add_argument("--zapis", help="копия записи стенда <64 hex>.json (рядом .json.sig), шаг 7")
    ap.add_argument("--sha", help="версия действующего релиза прода, 40 hex (шаг 5)")
    ap.add_argument("--digest", help="digest образа действующего релиза, sha256:<64 hex> (шаг 5)")
    ap.add_argument("--token-fajl", help="файл токена бота — только lstat, не читается (шаг 6 Б, на машине с токеном)")
    a = ap.parse_args(argv)
    if not a.proba:
        print("только --proba: боевого режима нет — команды выполняет директор по напечатанному", file=sys.stderr)
        return 2
    it = Itog(out)
    print("Проверки входа (ничего не ставлю, на Hetzner и прод не хожу):", file=out)
    sha_koda, yunity = proverit_kod(it)
    proverit_konfigi(it)
    pub = proverit_pub(it, a.stend_pub)
    h, sha_z = proverit_zapis(it, a.zapis, pub)
    reliz = (a.sha, a.digest) if proverit_reliz(it, a.sha, a.digest) else None
    proverit_token(it, a.token_fajl)
    print("\nФайлы кода (sha256 — сверить после scp):", file=out)
    for f in KOD:
        r = subprocess.run(["sha256sum", str(KOREN / f)], capture_output=True, text=True)
        print("  " + (r.stdout.split()[0] if r.returncode == 0 else "?") + "  " + f, file=out)
    print("\nКоманды шагов 4–10 (печать, ничего не выполнено):\n", file=out)
    print(plan(sha_koda, yunity, pub, h, sha_z, reliz), file=out)
    print(f"\nИтог: {'вход в порядке' if not it.plohih else f'❗ {it.plohih} — поправить до шага 4'}", file=out)
    return 1 if it.plohih else 0


if __name__ == "__main__":
    sys.exit(main())
