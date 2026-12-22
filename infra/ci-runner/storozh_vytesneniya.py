#!/usr/bin/env python3
"""Сторож вытеснения spot-машины Azure для одноразового раннера GitHub (Z117; план r3 § 6а).

Раз в секунду читает Azure Scheduled Events изнутри машины (`169.254.169.254/metadata/scheduledevents`, заголовок `Metadata: true`).
- `Preempt` (spot забирают, предупреждение от 30 с, «по возможности»), `Terminate`, `Reboot`, `Redeploy` для этой машины → машина уходит:
  идущей задаче даём работать до `NotBefore − 15 с`, потом останавливаем раннер (`systemctl stop ci-runner.service` → SIGINT раннеру,
  он снимает задачу и сообщает GitHub — test_ci_runner_signaly.py). GitHub помечает
  задачу упавшей, контроллер перезапускает только эти задачи (`gh run rerun --job <id>`) на другой машине (`perezapusk.py`). Задачи ещё нет —
  раннер снимаем сразу, чтобы GitHub не отдал задачу уходящей машине.
- `SpotRebalanceRecommendation` (риск вытеснения выше обычного): задачи ещё нет — раннер снимаем, машина сдаётся; задача идёт — не трогаем.
- `Freeze` (пауза на секунды) — ничего.
- Простой: за `--prostoj` секунд (по умолчанию 600) задача так и не пришла → раннер снимаем, машина сдаётся (не платим за пустую).
Почему остановили — пишем в `/var/lib/ci-runner/uhodit.json` и в журнал (`journalctl -u ci-runner-storozh`), `ci-runner.sh sdatsya` его печатает.
Событие не подтверждаем (StartRequests): спешить незачем, Azure начнёт сам в NotBefore.
Только стандартная библиотека (Python 3.12 из Ubuntu 24.04); сеть — только адрес метаданных, без прокси.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

URL_SOBYTIYA = "http://169.254.169.254/metadata/scheduledevents?api-version=2020-07-01"
URL_IMYA = "http://169.254.169.254/metadata/instance/compute/name?api-version=2021-02-01&format=text"
SLUZHBA = "ci-runner.service"
METKA = Path("/var/lib/ci-runner/uhodit.json")
ZAPAS_S = 15           # раннер снимаем за столько секунд до NotBefore: раннеру нужно время снять задачу и сказать GitHub (Preempt — от 30 с)
TIPY_UHOD = ("Preempt", "Terminate", "Reboot", "Redeploy")
TIP_RISK = "SpotRebalanceRecommendation"
PROTSESS_ZADACHI = "Runner.Worker"   # процесс раннера, пока идёт задача


@dataclass(frozen=True)
class Sobytie:
    id: str
    tip: str
    status: str
    resursy: tuple[str, ...]
    ne_ranshe: datetime | None   # NotBefore; None — пусто (событие уже началось или срок не назван)


@dataclass(frozen=True)
class Reshenie:
    deystvie: str                 # "nichego" | "snyat"
    kogda: datetime | None = None  # для "snyat": когда останавливать раннер
    prichina: str = ""
    sobytie: str = ""


NICHEGO = Reshenie("nichego")


def vremya(s: object) -> datetime | None:
    """NotBefore («Mon, 11 Apr 2026 22:26:58 GMT», RFC 1123) → время UTC; пусто или непонятно → None."""
    s = str(s or "").strip()
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        return None
    if d is None:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def razobrat(tekst: str) -> tuple[int | None, list[Sobytie]]:
    """Ответ Scheduled Events → (DocumentIncarnation, события). Не JSON или не тот вид → ValueError; лишние поля и битые события — пропуск."""
    d = json.loads(tekst)
    if not isinstance(d, dict):
        raise ValueError("ответ Scheduled Events — не объект")
    sob = d.get("Events", [])
    if not isinstance(sob, list):
        raise ValueError("Events — не список")
    out = []
    for e in sob:
        if not isinstance(e, dict) or not e.get("EventType"):
            continue
        res = e.get("Resources")
        res = tuple(str(r) for r in res) if isinstance(res, list) else ()
        out.append(Sobytie(str(e.get("EventId", "")), str(e["EventType"]), str(e.get("EventStatus", "")), res, vremya(e.get("NotBefore"))))
    inc = d.get("DocumentIncarnation")
    return (inc if isinstance(inc, int) and not isinstance(inc, bool) else None), out


def kasaetsya(e: Sobytie, imya: str | None) -> bool:
    """Событие про эту машину? В наборе машин Azure шлёт события соседей тоже — смотрим Resources.
    Имя своей машины неизвестно или Resources пуст — считаем своим: лишний раз снять раннер дешевле, чем потерять задачу молча."""
    if not imya or not e.resursy:
        return True
    return imya.lower() in (r.lower() for r in e.resursy)


def reshit(sobytiya: list[Sobytie], imya: str | None, seychas: datetime, rabota_idet: bool) -> Reshenie:
    nashi = [e for e in sobytiya if kasaetsya(e, imya)]
    uhod = [e for e in nashi if e.tip in TIPY_UHOD]
    if uhod:
        def srok(e: Sobytie) -> datetime:
            return e.ne_ranshe if (e.ne_ranshe is not None and e.status != "Started") else seychas
        e = min(uhod, key=srok)
        kogda = max(seychas, srok(e) - timedelta(seconds=ZAPAS_S)) if rabota_idet else seychas
        nb = e.ne_ranshe.strftime("%H:%M:%S UTC") if e.ne_ranshe else "сразу"
        return Reshenie("snyat", kogda, f"{e.tip} ({e.status or '?'}, NotBefore {nb}): машина уходит"
                        + (", задача идёт — даём доработать до срока" if rabota_idet else ", задачи нет"), e.id)
    if not rabota_idet:
        risk = [e for e in nashi if e.tip == TIP_RISK]
        if risk:
            return Reshenie("snyat", seychas, f"{TIP_RISK}: риск вытеснения, задачи ещё нет — машина сдаётся", risk[0].id)
    return NICHEGO


class Storozh:
    """Состояние сторожа между опросами (без сети и процессов — для тестов)."""

    def __init__(self, imya: str | None, prostoj_s: float, start_mono: float):
        self.imya, self.prostoj_s, self.start = imya, prostoj_s, start_mono
        self.byla_rabota = False
        self.snyato = False

    def shag(self, tekst: str | None, seychas: datetime, mono: float, rabota_idet: bool) -> Reshenie:
        """tekst — ответ Scheduled Events (None — не получили). Вернёт решение; "snyat" с kogda ≤ seychas — останавливать сейчас."""
        if self.snyato:
            return NICHEGO
        self.byla_rabota |= rabota_idet
        r = NICHEGO
        if tekst is not None:
            try:
                r = reshit(razobrat(tekst)[1], self.imya, seychas, rabota_idet)
            except ValueError:
                r = NICHEGO
        if r.deystvie == "nichego" and not self.byla_rabota and mono - self.start >= self.prostoj_s:
            r = Reshenie("snyat", seychas, f"простой {int(mono - self.start)} с: задача не пришла — машина сдаётся")
        return r


# ---- ввод-вывод (на машине) ----

def oprosit(url: str, sekund: float = 10.0) -> str:
    zapros = urllib.request.Request(url, headers={"Metadata": "true"})
    otkryt = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # адрес метаданных — только напрямую
    with otkryt.open(zapros, timeout=sekund) as o:
        return o.read().decode("utf-8")


def rabota_idet(proc: Path = Path("/proc")) -> bool:
    for p in proc.iterdir():
        if p.name.isdigit():
            try:
                if (p / "comm").read_text().strip() == PROTSESS_ZADACHI:
                    return True
            except OSError:
                continue
    return False


def zhurnal(tekst: str) -> None:
    print(f"ci-runner-storozh: {tekst}", flush=True)


def snyat_rannera(r: Reshenie, metka: Path = METKA) -> None:
    metka.parent.mkdir(parents=True, exist_ok=True)
    metka.write_text(json.dumps({"prichina": r.prichina, "sobytie": r.sobytie,
                                 "vremya": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}, ensure_ascii=False) + "\n")
    zhurnal(f"снимаю раннер: {r.prichina}")
    subprocess.run(["systemctl", "stop", "--no-block", SLUZHBA], check=False)


def glavnaya(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--opros", type=float, default=1.0, help="секунд между опросами (Microsoft Q&A: 1–2 с)")
    ap.add_argument("--prostoj", type=float, default=float(os.environ.get("CI_RUNNER_PROSTOJ_S", 600)))
    a = ap.parse_args(argv)
    try:
        imya = oprosit(URL_IMYA).strip() or None
    except OSError as e:
        imya = None
        zhurnal(f"имя машины не прочитано ({e}) — считаю своими все события")
    zhurnal(f"старт: машина {imya or '?'}, опрос {a.opros} с, простой {a.prostoj:.0f} с")
    s = Storozh(imya, a.prostoj, time.monotonic())
    proshloe, oshibka_v = "", 0.0
    while True:
        try:
            tekst: str | None = oprosit(URL_SOBYTIYA)
        except OSError as e:   # первый запрос включает службу у Azure — до 2 минут бывает пусто или ошибка
            tekst = None
            if time.monotonic() - oshibka_v > 60:
                zhurnal(f"Scheduled Events не ответил: {e}")
                oshibka_v = time.monotonic()
        seychas = datetime.now(timezone.utc)
        r = s.shag(tekst, seychas, time.monotonic(), rabota_idet())
        if r.deystvie == "snyat":
            if r.prichina != proshloe:
                zhurnal(f"решение: {r.prichina}; снять в {r.kogda:%H:%M:%S} UTC")
                proshloe = r.prichina
            if r.kogda is not None and r.kogda <= seychas:
                snyat_rannera(r)
                s.snyato = True
        time.sleep(a.opros)


if __name__ == "__main__":
    sys.exit(glavnaya())
