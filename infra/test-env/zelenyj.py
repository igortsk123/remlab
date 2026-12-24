#!/usr/bin/env python3
"""Z101 · план Г1: подписанная запись «тест зелёный» — стенд подписывает, ворота проверяют.

Ворота на проде принимают только digest, у которого есть запись «тест зелёный», подписанная ключом тестового стенда (Г1).
Красный или непроверенный digest выложить нельзя. Здесь — обе стороны:
  • подпись (стенд, `test_env_update.py` после зелёного итога): запись JSON (версия, digest, хеш db/init выпуска, три проверки А7)
    в каноническом виде + подпись `ssh-keygen -Y sign` в пространстве имён NAMESPACE ключом стенда (ed25519, файл 0600 у владельца);
  • проверка (ворота): `ssh-keygen -Y verify` по allowed_signers (обычный файл, не ссылка; ключ стенда с namespaces=NAMESPACE) →
    разбор записи → вид записи, «зелёный», digest и (если задана) версия совпали с релизом, каждая обязательная проверка — ok.
Любое сомнение — отказ с причиной. Подпись ставится только на зелёный итог; красный не подписывается никогда.

  python3 zelenyj.py klyuch [--env-dir D]   # создать ключ стенда, если его нет; напечатать строку allowed_signers (открытый ключ, не секрет)
  python3 zelenyj.py proverit --zapis F.json --allowed-signers A --digest sha256:… [--sha <40 hex>]   # код 0 — принять, 1 — отказ
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

VID = "remlab-test-zelenyj/1"
NAMESPACE = "remlab-test-zelenyj"
PRINCIPAL = "remlab-test-stend"
OBYAZATELNYE = ("health", "versiya", "vitrina", "g1_ustanovka", "g1_env", "g1_shema", "g1_brauzer")   # три проверки А7 (`test_env_update.razbor_zdorovya`) + Г1 (`g1_proverki.py`)
KLYUCH = Path("podpis") / "zelenyj_ed25519"          # от папки стенда (TEST_ENV_DIR); папка 0700, файл 0600, владелец — пользователь стенда
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


class Otkaz(Exception):
    """Подписать или принять нельзя; текст — причина."""


def kanon(d: dict) -> bytes:
    return (json.dumps(d, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def hesh_db_init(papka: Path) -> str:
    """sha256 состава db/init выпуска: имя и sha256 каждого `NNN-*.sql` по порядку имён. Нет файлов — Otkaz (подписывать нечего)."""
    fs = sorted(papka.glob("[0-9][0-9][0-9]-*.sql")) if papka.is_dir() else []
    if not fs:
        raise Otkaz(f"нет db/init выпуска ({papka})")
    h = hashlib.sha256()
    for f in fs:
        h.update(f"{f.name}\0{hashlib.sha256(f.read_bytes()).hexdigest()}\n".encode())
    return h.hexdigest()


def zapis(sha: str, digest: str, image: str, db_init_sha256: str, proverki: dict, at: str) -> dict:
    """Запись «тест зелёный». `proverki` — {имя: (ok, текст)}; подписывается только если ВСЕ ok и есть каждая обязательная."""
    if not SHA_RE.fullmatch(sha or ""):
        raise Otkaz(f"версия не 40 hex: {sha!r}")
    if not DIGEST_RE.fullmatch(digest or ""):
        raise Otkaz(f"digest не sha256:…: {digest!r}")
    if not image.endswith("@" + digest):
        raise Otkaz("образ не по этому digest")
    net = [k for k in OBYAZATELNYE if k not in proverki]
    if net:
        raise Otkaz("нет обязательных проверок: " + ", ".join(net))
    plohie = [k for k, (ok, _) in proverki.items() if not ok]
    if plohie:
        raise Otkaz("красные проверки не подписываю: " + ", ".join(plohie))
    return {"vid": VID, "zelenyj": True, "sha": sha, "digest": digest, "image": image, "db_init_sha256": db_init_sha256,
            "proverki": {k: {"ok": bool(ok), "chto": str(t)[:300]} for k, (ok, t) in sorted(proverki.items())}, "at": at}


def _fajl_vladelca(p: Path, chto: str, rezhim_maks: int):
    try:
        s = os.lstat(p)
    except FileNotFoundError:
        raise Otkaz(f"{chto} нет: {p}") from None
    if stat.S_ISLNK(s.st_mode) or not stat.S_ISREG(s.st_mode):
        raise Otkaz(f"{chto} — не обычный файл (ссылка?): {p}")
    if s.st_mode & 0o777 & ~rezhim_maks:
        raise Otkaz(f"{chto}: права {oct(s.st_mode & 0o777)} шире {oct(rezhim_maks)}: {p}")
    if s.st_uid != os.geteuid():
        raise Otkaz(f"{chto}: владелец не этот пользователь: {p}")


def podpisat(d: dict, klyuch: Path, papka: Path, run=subprocess.run) -> Path:
    """Пишет `<papka>/<hex digest>.json` (канонические байты) и `.json.sig`. → путь записи. Ключ — 0600 у владельца, не ссылка."""
    if d.get("vid") != VID or d.get("zelenyj") is not True:
        raise Otkaz("подписываю только запись «тест зелёный» своего вида")
    _fajl_vladelca(klyuch, "ключ подписи стенда", 0o600)
    dannye = kanon(d)
    r = run(["ssh-keygen", "-q", "-Y", "sign", "-n", NAMESPACE, "-f", str(klyuch)], input=dannye, capture_output=True, timeout=60)
    sig = r.stdout
    if r.returncode or b"BEGIN SSH SIGNATURE" not in sig:
        raise Otkaz("ssh-keygen -Y sign: " + (r.stderr or b"").decode(errors="replace")[-200:])
    papka.mkdir(parents=True, exist_ok=True)
    put = papka / (d["digest"].split(":", 1)[1] + ".json")
    for p, b in ((put.with_name(put.name + ".sig"), sig), (put, dannye)):     # подпись — раньше записи: запись без подписи ворота не примут
        t = p.with_name(p.name + ".tmp")
        t.write_bytes(b)
        os.replace(t, p)
    return put


def proverit(dannye: bytes, sig: bytes, allowed_signers: Path, digest: str, sha: str | None = None, run=subprocess.run) -> dict:
    """Ворота: → запись, если её можно принять для релиза с этим digest (и версией); иначе Otkaz с причиной."""
    _fajl_vladelca_chtenie(allowed_signers)
    if not DIGEST_RE.fullmatch(digest or ""):
        raise Otkaz(f"digest релиза не sha256:…: {digest!r}")
    with tempfile.TemporaryDirectory(prefix="zelenyj-") as t:
        sp = Path(t) / "z.sig"
        sp.write_bytes(sig)
        r = run(["ssh-keygen", "-Y", "verify", "-f", str(allowed_signers), "-I", PRINCIPAL, "-n", NAMESPACE, "-s", str(sp)],
                input=dannye, capture_output=True, timeout=60)
    if r.returncode:
        raise Otkaz("подпись не принята: " + ((r.stderr or b"") + (r.stdout or b"")).decode(errors="replace").strip()[-200:])
    try:
        d = json.loads(dannye.decode("utf-8"))
    except Exception:
        raise Otkaz("запись не JSON") from None
    if not isinstance(d, dict) or d.get("vid") != VID:
        raise Otkaz(f"вид записи не {VID}")
    if d.get("zelenyj") is not True:
        raise Otkaz("запись не «зелёный»")
    if d.get("digest") != digest:
        raise Otkaz(f"digest записи {str(d.get('digest'))[:19]}… ≠ релиза {digest[:19]}…")
    if sha is not None and d.get("sha") != sha:
        raise Otkaz(f"версия записи {str(d.get('sha'))[:12]} ≠ релиза {sha[:12]}")
    pr = d.get("proverki") if isinstance(d.get("proverki"), dict) else {}
    plohie = [k for k in OBYAZATELNYE if not (isinstance(pr.get(k), dict) and pr[k].get("ok") is True)]
    plohie += [k for k, v in pr.items() if k not in OBYAZATELNYE and not (isinstance(v, dict) and v.get("ok") is True)]
    if plohie:
        raise Otkaz("проверки не зелёные или их нет: " + ", ".join(plohie))
    if not SHA256_RE.fullmatch(str(d.get("db_init_sha256", ""))):
        raise Otkaz("нет хеша db/init")
    return d


def _fajl_vladelca_chtenie(p: Path):
    try:
        s = os.lstat(p)
    except FileNotFoundError:
        raise Otkaz(f"allowed_signers нет: {p}") from None
    if stat.S_ISLNK(s.st_mode) or not stat.S_ISREG(s.st_mode):
        raise Otkaz(f"allowed_signers — не обычный файл (ссылка?): {p}")
    if s.st_mode & 0o022:
        raise Otkaz(f"allowed_signers доступен на запись не только владельцу: {p}")


# --- «тест /try зелёный» (Z101 Г5/Г2): запись о кандидате-снимке /try, подписанная тем же ключом стенда, другим пространством имён ---
# Её показывает бот выкладки («/try: снимок А → Б, отличия»), по ней ворота подписывают решение кнопки, а приёмщик на pakardev берёт путь снимка,
# --menyayu и --prompt-sha для `zhivoy_set vkl`. Пишет её проверка /try стенда `try_zelenyj.py` (прогон эталонного набора по записанным ответам, v3.5 п. 2.3).
VID_TRY = "remlab-test-try-zelenyj/1"
NAMESPACE_TRY = "remlab-test-try-zelenyj"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def podpis_bajtov(dannye: bytes, klyuch: Path, ns: str, run=subprocess.run) -> bytes:
    """`ssh-keygen -Y sign` ключом (0600 у владельца, не ссылка) в пространстве имён ns → подпись."""
    _fajl_vladelca(klyuch, "ключ подписи", 0o600)
    r = run(["ssh-keygen", "-q", "-Y", "sign", "-n", ns, "-f", str(klyuch)], input=dannye, capture_output=True, timeout=60)
    if r.returncode or b"BEGIN SSH SIGNATURE" not in r.stdout:
        raise Otkaz("ssh-keygen -Y sign: " + (r.stderr or b"").decode(errors="replace")[-200:])
    return r.stdout


def proverit_bajty(dannye: bytes, sig: bytes, allowed_signers: Path, ns: str, principal: str, run=subprocess.run) -> dict:
    """подпись principal в пространстве ns по allowed_signers (обычный файл, не ссылка, запись только владельцу) → разобранный JSON-объект."""
    _fajl_vladelca_chtenie(allowed_signers)
    with tempfile.TemporaryDirectory(prefix="zelenyj-") as t:
        sp = Path(t) / "z.sig"
        sp.write_bytes(sig)
        r = run(["ssh-keygen", "-Y", "verify", "-f", str(allowed_signers), "-I", principal, "-n", ns, "-s", str(sp)],
                input=dannye, capture_output=True, timeout=60)
    if r.returncode:
        raise Otkaz("подпись не принята: " + ((r.stderr or b"") + (r.stdout or b"")).decode(errors="replace").strip()[-200:])
    try:
        d = json.loads(dannye.decode("utf-8"))
    except Exception:
        raise Otkaz("запись не JSON") from None
    if not isinstance(d, dict):
        raise Otkaz("запись не объект JSON")
    return d


def zapis_try(sha_snimka: str, snap: str, sha_vorkera: str, menyayu: list, prompt_sha: str | None, proverki: dict, at: str,
              listov: int | None = None) -> dict:
    if not SHA256_RE.fullmatch(sha_snimka or ""):
        raise Otkaz(f"sha снимка не 64 hex: {sha_snimka!r}")
    if not os.path.isabs(snap or "") or ".." in Path(snap).parts:
        raise Otkaz(f"путь снимка не абсолютный: {snap!r}")
    if not SHA_RE.fullmatch(sha_vorkera or ""):
        raise Otkaz(f"SHA воркера не 40 hex: {sha_vorkera!r}")
    if prompt_sha is not None and not SHA256_RE.fullmatch(prompt_sha):
        raise Otkaz("prompt_sha не 64 hex")
    if not proverki or any(not ok for ok, _ in proverki.values()):
        raise Otkaz("тест /try не зелёный — не подписываю")
    return {"vid": VID_TRY, "zelenyj": True, "sha_snimka": sha_snimka, "snap": snap, "sha_vorkera": sha_vorkera,
            "menyayu": sorted(str(m) for m in menyayu), "prompt_sha": prompt_sha,
            "proverki": {k: {"ok": True, "chto": str(t)[:300]} for k, (_, t) in sorted(proverki.items())}, "at": at,
            **({"listov": int(listov)} if listov is not None else {})}   # Ю3: сколько листов по записям прошло — видно боту и приёмке


def podpisat_try(d: dict, klyuch: Path, papka: Path, run=subprocess.run) -> Path:
    """→ `<papka>/<sha снимка>.json` (+ .sig раньше записи)."""
    if d.get("vid") != VID_TRY or d.get("zelenyj") is not True:
        raise Otkaz("подписываю только запись «тест /try зелёный» своего вида")
    dannye = kanon(d)
    sig = podpis_bajtov(dannye, klyuch, NAMESPACE_TRY, run=run)
    papka.mkdir(parents=True, exist_ok=True)
    put = papka / (d["sha_snimka"] + ".json")
    for p, b in ((put.with_name(put.name + ".sig"), sig), (put, dannye)):
        t = p.with_name(p.name + ".tmp")
        t.write_bytes(b)
        os.replace(t, p)
    return put


def proverit_try(dannye: bytes, sig: bytes, allowed_signers: Path, sha_snimka: str, sha_vorkera: str | None = None, run=subprocess.run) -> dict:
    """→ запись «тест /try зелёный» для этого снимка (и воркера); иначе Otkaz."""
    d = proverit_bajty(dannye, sig, allowed_signers, NAMESPACE_TRY, PRINCIPAL, run=run)
    if d.get("vid") != VID_TRY or d.get("zelenyj") is not True:
        raise Otkaz("запись не «тест /try зелёный»")
    if d.get("sha_snimka") != sha_snimka:
        raise Otkaz(f"запись о снимке {str(d.get('sha_snimka'))[:12]}…, а нужен {sha_snimka[:12]}…")
    if sha_vorkera is not None and d.get("sha_vorkera") != sha_vorkera:
        raise Otkaz(f"запись о воркере {str(d.get('sha_vorkera'))[:12]}, а нужен {sha_vorkera[:12]}")
    if not os.path.isabs(str(d.get("snap", ""))) or ".." in Path(str(d.get("snap"))).parts:
        raise Otkaz("путь снимка в записи не абсолютный")
    if not isinstance(d.get("menyayu"), list) or not all(isinstance(m, str) for m in d["menyayu"]):
        raise Otkaz("отличия (menyayu) не список строк")
    if d.get("prompt_sha") is not None and not SHA256_RE.fullmatch(str(d["prompt_sha"])):
        raise Otkaz("prompt_sha не 64 hex")
    if "listov" in d and (type(d["listov"]) is not int or d["listov"] < 1):
        raise Otkaz("listov не целое ≥ 1")
    pr = d.get("proverki")
    if not isinstance(pr, dict) or not pr or any(not (isinstance(v, dict) and v.get("ok") is True) for v in pr.values()):
        raise Otkaz("проверки /try не зелёные или их нет")
    return d


def klyuch_sozdat(env_dir: Path, run=subprocess.run) -> str:
    """Ключ стенда (если нет) → строка allowed_signers для ворот. Существующий ключ не перезаписывается."""
    k = env_dir / KLYUCH
    k.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(k.parent, 0o700)
    if not k.exists():
        r = run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", PRINCIPAL, "-f", str(k)], capture_output=True, timeout=60)
        if r.returncode:
            raise Otkaz("ssh-keygen -t ed25519: " + r.stderr.decode(errors="replace")[-200:])
    _fajl_vladelca(k, "ключ подписи стенда", 0o600)
    pub = Path(str(k) + ".pub").read_text().split()
    return f'{PRINCIPAL} namespaces="{NAMESPACE},{NAMESPACE_TRY}" {pub[0]} {pub[1]}'


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("klyuch")
    a1.add_argument("--env-dir", default=os.environ.get("TEST_ENV_DIR", "/mnt/test-sreda/stend"))
    a2 = sub.add_parser("proverit")
    a2.add_argument("--zapis", required=True)
    a2.add_argument("--sig", help="по умолчанию <zapis>.sig")
    a2.add_argument("--allowed-signers", required=True)
    a2.add_argument("--digest", required=True)
    a2.add_argument("--sha")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "klyuch":
            print(klyuch_sozdat(Path(a.env_dir)))
            return 0
        z = Path(a.zapis)
        d = proverit(z.read_bytes(), Path(a.sig or str(z) + ".sig").read_bytes(), Path(a.allowed_signers), a.digest, a.sha)
        print(f"принять: тест зелёный, версия {d['sha'][:12]}, digest {d['digest'][:19]}…, проверено {d['at']}")
        return 0
    except (Otkaz, OSError) as e:
        print(f"ОТКАЗ: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
