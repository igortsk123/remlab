#!/usr/bin/env python3
"""Z172-n1: пропуск для РУЧНОЙ выкладки `deploy.sh` — только по решению, подписанному ключом ворот (то же решение, что исполняет `vorota_exec.py`).

  proverit_ruchnoj.py <решение.json> <allowed_signers> <sha рабочей копии> [журнал nonce]

Код 0 — решение верное и разрешает ИМЕННО эту копию; иначе код 3 и причина в stderr. Проверки: подпись ключом ворот (пространство remlab-vyklad), ровно поля бота,
deystvie=vyklad, срок не истёк и не дальше 36 ч, SHA решения = SHA рабочей копии (собираем только согласованное), nonce ещё не использован (журнал, запись до выкладки).
Код проверки подписи — общий с исполнителем (`zelenyj.proverit_bajty`): ни второй реализации, ни обхода. Ключа ворот здесь нет — подписать нельзя, только проверить."""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "test-env"))
import vorota_bot as VB  # noqa: E402
import zelenyj as ZL  # noqa: E402

SROK_MAKS = 36 * 3600
NONCE_RE = re.compile(r"^[0-9a-f]{32}$")


class Otkaz(Exception):
    pass


def proverit(reshenie: Path, signers: Path, sha: str, zhurnal: Path, now: float | None = None, digest: str | None = None) -> dict:
    now = time.time() if now is None else now
    sig = Path(str(reshenie) + ".sig")
    try:
        dannye, podpis = reshenie.read_bytes(), sig.read_bytes()
    except OSError as e:
        raise Otkaz(f"нет решения или подписи: {e}") from None
    try:
        d = ZL.proverit_bajty(dannye, podpis, signers, VB.NS_SAJT, VB.PODPISANT)
    except ZL.Otkaz as e:
        raise Otkaz(f"подпись ворот: {e}") from None
    if sorted(d) != sorted(VB.POLYA_SAJT):
        raise Otkaz("поля решения не те, что подписывает бот")
    if d["deystvie"] != "vyklad":
        raise Otkaz("действие решения — не выкладка сайта")
    if not ZL.SHA_RE.fullmatch(str(d["sha"])) or not ZL.DIGEST_RE.fullmatch(str(d["digest"])):
        raise Otkaz("версия решения не 40 hex или digest не sha256:64 hex")
    if type(d["srok"]) is not int or d["srok"] < now:
        raise Otkaz("срок решения истёк")
    if d["srok"] > now + SROK_MAKS:
        raise Otkaz("срок решения дальше 36 ч")
    if str(d["sha"]) != sha:
        raise Otkaz(f"решение разрешает {str(d['sha'])[:12]}, а в рабочей копии {sha[:12]} — собирать можно только согласованное")
    if digest and str(d["digest"]) != digest:           # Z172-n4 (deploy.yml): образ, который собираются выкатить, — ровно тот digest, что одобрил владелец
        raise Otkaz(f"решение разрешает образ {str(d['digest'])[:19]}…, а запрошен {digest[:19]}… — выкатывать можно только согласованный образ")
    if not NONCE_RE.fullmatch(str(d["nonce"])):
        raise Otkaz("nonce решения не 32 hex")
    try:
        ispolzovano = zhurnal.read_text().split()
    except FileNotFoundError:
        ispolzovano = []
    if d["nonce"] in ispolzovano:
        raise Otkaz("это решение уже использовано (nonce в журнале) — нужна новая кнопка владельца")
    zhurnal.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(zhurnal, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (d["nonce"] + "\n").encode())
        os.fsync(fd)                  # погашено ДО выкладки, как у исполнителя: сбой не даст повторить
    finally:
        os.close(fd)
    return d


def main(argv: list[str]) -> int:
    if len(argv) not in (4, 5):
        print("использование: proverit_ruchnoj.py <решение.json> <allowed_signers> <sha> [журнал nonce]", file=sys.stderr)
        return 3
    zh = Path(argv[4]) if len(argv) == 5 else Path.home() / ".remlab-deploy-nonce.log"
    try:
        d = proverit(Path(argv[1]), Path(argv[2]), argv[3], zh, digest=os.environ.get("REMLAB_VOROTA_DIGEST") or None)
    except (Otkaz, ZL.Otkaz) as e:
        print(f"ОТКАЗ: {e}", file=sys.stderr)
        return 3
    print(f"решение владельца принято: версия {d['sha'][:12]}, digest {d['digest'][:19]}…")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
