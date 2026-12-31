#!/usr/bin/env python3
"""Сторож стенда по расписанию с ЧУЖОЙ машины (Z177-r19): раз в 10 минут (таймер infra/test-env/storozh-stenda) запускает
сторож доступности и пустых данных `stend_dostupnost.py` (n83э + q25) не с pakardev, а с другой машины сети — чтобы видеть стенд снаружи
и не зависеть от того, жив ли pakardev.

Что делает один запуск:
  1. В плановое окно выключения стенда (по умолчанию 01:05–05:30 Лондон: стенд гасит remlab-test-stop.timer в 01:05, поднимает
     remlab-test-start.timer в 05:15, +15 мин на подъём) — не проверяет: строка в журнал «плановое окно», ХОД не трогает.
  2. Иначе — `stend_dostupnost.main`: свой журнал и своё состояние на этой машине; строки для ХОД (только на СМЕНУ состояния:
     ❗ не открывается / ❗ пустой / ✅ открылся) — в местную очередь `hod-ochered.txt`.
  3. Очередь доставляет в ХОД на pakardev по ssh (`cat >> <путь>`). Не доставилось (pakardev молчит) — строки остаются в очереди
     и уходят следующим запуском, по порядку; в журнале — «ХОД недоступен, в очереди N». Очередь не удаляется, только опустошается.
Ключей, личных ссылок и cookie нет (сам сторож делает голый GET). Пути ХОД и машины — из окружения (файл env службы), не из кода.

Окружение (файл `~/.config/remlab-stend-storozh/env` у службы):
  STOROZH_HOD_SSH   — куда по ssh (например pakar@<адрес pakardev>)    · обязательно
  STOROZH_HOD_PUT   — путь файла ХОД на той машине                       · обязательно
  STEND_DOSTUPNOST_BAZA — адрес стенда (по умолчанию тот, что в stend_dostupnost.py)
  STOROZH_PLAN_OKNO — плановое окно «ЧЧ:ММ-ЧЧ:ММ» по Лондону (по умолчанию 01:05-05:30; «нет» — проверять всегда)
  STOROZH_PAPKA     — папка состояния (по умолчанию ~/.local/state/remlab-stend-storozh)
Код возврата: 0 — запуск прошёл (и при беде стенда: беда — в ХОД, служба не краснеет), 2 — ошибка настройки.
"""
from __future__ import annotations

import datetime
import fcntl
import importlib.util
import os
import shlex
import subprocess
import sys
from pathlib import Path

OKNO_PO_UMOLCHANIYU = "01:05-05:30"


def _sd():
    """stend_dostupnost.py лежит рядом (в репо — tools/ops/, на машине — копия в той же папке)."""
    p = Path(__file__).resolve().with_name("stend_dostupnost.py")
    spec = importlib.util.spec_from_file_location("stend_dostupnost", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def v_okne(seychas_london: datetime.datetime, okno: str) -> bool:
    """«01:05-05:30» → True, если время внутри [начало, конец). Окно через полночь («23:00-02:00») тоже работает. «нет» / пусто — окна нет."""
    okno = (okno or "").strip()
    if not okno or okno.lower() in ("нет", "net", "0", "off"):
        return False
    try:
        a, b = (datetime.time.fromisoformat(x.strip()) for x in okno.split("-", 1))
    except ValueError as e:
        raise ValueError(f"STOROZH_PLAN_OKNO «{okno}»: нужно ЧЧ:ММ-ЧЧ:ММ") from e
    t = seychas_london.time().replace(second=0, microsecond=0)
    return a <= t < b if a <= b else (t >= a or t < b)


def dostavit(ochered: Path, kuda_ssh: str, put: str, ssh: str = "ssh") -> tuple[bool, int]:
    """Строки очереди → ХОД по ssh, одним `cat >>`. → (доставлено?, сколько строк было). Успех — очередь опустошается (файл остаётся)."""
    try:
        tekst = ochered.read_text(encoding="utf-8")
    except OSError:
        return True, 0
    n = len([s for s in tekst.splitlines() if s.strip()])
    if not n:
        return True, 0
    if not tekst.endswith("\n"):
        tekst += "\n"
    cmd = [ssh, "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", kuda_ssh, "cat >> " + shlex.quote(put)]
    try:
        r = subprocess.run(cmd, input=tekst, text=True, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False, n
    if r.returncode != 0:
        return False, n
    ochered.write_text("", encoding="utf-8")
    return True, n


def main(argv=None, seychas=None, zapusk_fn=None, env=None) -> int:
    env = os.environ if env is None else env
    kuda, put = env.get("STOROZH_HOD_SSH", "").strip(), env.get("STOROZH_HOD_PUT", "").strip()
    if not kuda or not put:
        print("ОТКАЗ: нет STOROZH_HOD_SSH или STOROZH_HOD_PUT (файл env службы)", file=sys.stderr)
        return 2
    papka = Path(env.get("STOROZH_PAPKA") or Path.home() / ".local/state/remlab-stend-storozh")
    papka.mkdir(parents=True, exist_ok=True)
    zhurnal, ochered, sost = papka / "zhurnal.log", papka / "hod-ochered.txt", papka / "sostoyanie.json"
    sd = _sd()
    london = (seychas or datetime.datetime.now(datetime.timezone.utc)).astimezone(sd._london())
    try:
        plan = v_okne(london, env.get("STOROZH_PLAN_OKNO", OKNO_PO_UMOLCHANIYU))
    except ValueError as e:
        print(f"ОТКАЗ: {e}", file=sys.stderr)
        return 2
    with open(papka / "zamok", "w") as zamok:          # два запуска разом не идут: второй ждёт первого (замер ≤ ~30 с)
        fcntl.flock(zamok, fcntl.LOCK_EX)
        if plan:
            with zhurnal.open("a", encoding="utf-8") as f:
                f.write(f"{london:%H:%M} плановое окно выключения стенда — не проверяю\n")
        else:
            args = ["--hod", str(ochered), "--sostoyanie", str(sost), "--zhurnal", str(zhurnal)]
            if env.get("STEND_DOSTUPNOST_BAZA"):
                args += ["--baza", env["STEND_DOSTUPNOST_BAZA"]]
            rc = (zapusk_fn or (lambda a: sd.main(a, seychas=seychas)))(args)
            if rc == 2:
                return 2
        ok, n = dostavit(ochered, kuda, put, ssh=env.get("STOROZH_SSH", "ssh"))
        if n and not ok:
            with zhurnal.open("a", encoding="utf-8") as f:
                f.write(f"{london:%H:%M} ХОД недоступен ({kuda}), в очереди строк {n} — дошлю следующим запуском\n")
        elif n:
            with zhurnal.open("a", encoding="utf-8") as f:
                f.write(f"{london:%H:%M} в ХОД доставлено строк {n}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
