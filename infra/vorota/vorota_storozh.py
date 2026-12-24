#!/usr/bin/env python3
"""Z101 Г2 «Гонки» + Г3: сторож ворот и окна выключения прода — под пользователем исполнителя (`remlab-vorota-exec`), кодом, без модели.

  vorota_storozh.py                  # таймер раз в минуту: сторож
  vorota_storozh.py okno obyavit --nachalo "2026-12-25 03:00" --minut 20 --zachem … --ne-rabotaet … --otkat … [--avariya причина]
  vorota_storozh.py okno idti -- <команда>   # команда выключения/перезапуска прода — только внутри объявленного окна
  vorota_storozh.py okno spisok
  vorota_storozh.py proba            # что сделал бы сторож сейчас — без выкладки, сообщений и записей (Z101 шаг 10: перед включением таймера)

Сторож (Г2): под общим замком выкладки (`zamok` конфига; занят — выкладка или откат идёт, пропуск) сверяет образ работающего `app`
(`docker inspect`) с действующим релизом (`dejstvuyushchij.json` исполнителя). Расхождение → ❗ владельцу и возврат одобренного
(`deploy-remote.sh` + 3 проверки здоровья), но не версии из провалившихся и не второй раз подряд для той же беды. Образ верный, а
/api/health не отвечает версией релиза → ❗ «прод недоступен». В объявленном окне — молчит. Одна беда — одно сообщение в час, починилось — ✅.
Окна (Г3): объявление — не меньше чем за 24 ч (аварийное — сразу, с причиной), не дольше 4 ч, не поверх ночной выкладки 02:00 МСК,
серверного бэкапа 03:30, update_geodat 04:00, backup-pull 04:15 (Лондон), acme.sh 04:48 и воскресной очистки 04:30; сразу сообщение
владельцу в бот выкладки. `okno idti` берёт тот же замок выкладки (ждёт до 5 мин, иначе отказ «идёт выкладка») и держит его на время
команды; окно кончилось раньше команды — команда остановлена, код 4. docker не отвечает (не «нет такого контейнера») — одно сообщение,
выкладки нет.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import vorota_exec as VE  # noqa: E402

MSK = ZoneInfo("Europe/Moscow")
ZARANEE_S = 24 * 3600
OKNO_MAKS_MIN = 240
POVTOR_S = 3600
# что окно не должно задевать: (часовой пояс, ЧЧ:ММ начала, минут, день недели 0=пн | None); пояс сервера — konfig «server_tz» (UTC)
ZANYATO = (("Europe/Moscow", "01:45", 75, None, "ночная выкладка 02:00 МСК"),
           ("server", "03:30", 30, None, "бэкап базы 03:30"),
           ("server", "04:00", 15, None, "update_geodat 04:00"),
           ("Europe/London", "04:15", 30, None, "backup-pull 04:15 (Лондон)"),
           ("server", "04:30", 45, 6, "воскресная очистка и restore-drill 04:30"),
           ("server", "04:48", 10, None, "acme.sh 04:48 (продление сертификатов)"))


ZHDAT_ZAMOK_S = 300                    # Ж2: `okno idti` ждёт замок выкладки не дольше 5 мин
KOD_OKNO_KONCHILOS = 4                 # Ж5
NET_KONTEJNERA = ("No such object", "No such container")   # Ж1: только это значит «app нет»; иное — docker не отвечает


class Otkaz(Exception):
    pass


class Storozh:
    def __init__(self, k: dict, isp: VE.Ispolnitel | None = None, run=subprocess.run, now=time.time):
        self.k, self.run, self.now = k, run, now
        self.isp = isp or VE.Ispolnitel(k, run=run, now=now)
        self.svoe = Path(k["svoe"])
        self.kontejner = k.get("app_kontejner", "remlab-app")
        self.server_tz = ZoneInfo(k.get("server_tz", "UTC"))

    # --- окна ---
    def okna(self) -> list:
        d = self.isp.chitat(self.svoe / "okna.json")
        celoe = lambda x: type(x) is int                          # noqa: E731
        # Ж4: неверную запись отбрасываем, а не падаем каждую минуту
        return [o for o in d if isinstance(o, dict) and celoe(o.get("nachalo")) and celoe(o.get("konec")) and o["nachalo"] < o["konec"]
                and celoe(o.get("minut")) and isinstance(o.get("zachem"), str)] if isinstance(d, list) else []

    def okno_seychas(self):
        t = self.now()
        return next((o for o in self.okna() if o["nachalo"] <= t < o["konec"]), None)

    def peresechenie(self, nachalo: float, konec: float) -> str | None:
        den = dt.datetime.fromtimestamp(nachalo, dt.timezone.utc).date()
        for tz_imya, hhmm, minut, dn, chto in ZANYATO:
            tz = self.server_tz if tz_imya == "server" else ZoneInfo(tz_imya)
            for sdvig in (-1, 0, 1):
                d = den + dt.timedelta(days=sdvig)
                h, m = map(int, hhmm.split(":"))
                s = dt.datetime(d.year, d.month, d.day, h, m, tzinfo=tz)
                if dn is not None and s.weekday() != dn:
                    continue
                a, b = s.timestamp(), s.timestamp() + minut * 60
                if nachalo < b and a < konec:
                    return chto
        return None

    def obyavit(self, nachalo_msk: str, minut: int, zachem: str, ne_rabotaet: str, otkat: str, avariya: str | None = None) -> dict:
        try:
            n = dt.datetime.strptime(nachalo_msk, "%Y-%m-%d %H:%M").replace(tzinfo=MSK).timestamp()
        except ValueError:
            raise Otkaz("начало — «ГГГГ-ММ-ДД ЧЧ:ММ» по Москве") from None
        polya = {"зачем": zachem, "что не работает": ne_rabotaet, "как откатить": otkat}
        pusto = [k for k, v in polya.items() if not str(v or "").strip()]
        if pusto:
            raise Otkaz("в объявлении нет: " + ", ".join(pusto))
        if not 1 <= minut <= OKNO_MAKS_MIN:
            raise Otkaz(f"окно 1…{OKNO_MAKS_MIN} минут")
        t = self.now()
        if avariya is not None and not avariya.strip():
            raise Otkaz("аварийное окно — только с причиной")
        if avariya is None and n - t < ZARANEE_S:
            raise Otkaz("окно объявляется не позднее чем за 24 часа (аварийное — --avariya с причиной)")
        if avariya is not None and n < t - 60:
            raise Otkaz("начало аварийного окна уже прошло")
        k = n + minut * 60
        p = self.peresechenie(n, k)
        if p:
            raise Otkaz(f"окно задевает «{p}» — выбрать другое время")
        if any(o["nachalo"] < k and n < o["konec"] for o in self.okna()):
            raise Otkaz("окно пересекается с уже объявленным")
        odna = lambda s: " ".join(str(s).split())[:300]          # noqa: E731
        o = {"nachalo": int(n), "konec": int(k), "minut": minut, "zachem": odna(zachem), "ne_rabotaet": odna(ne_rabotaet),
             "otkat": odna(otkat), "avariya": odna(avariya) if avariya else None, "obyavleno": int(t)}
        zhivye = [x for x in self.okna() if x["konec"] > t - 7 * 86400]
        self.isp.zapisat(self.svoe / "okna.json", json.dumps(sorted(zhivye + [o], key=lambda x: x["nachalo"]), ensure_ascii=False).encode())
        kogda = dt.datetime.fromtimestamp(n, MSK).strftime("%d.%m %H:%M")
        self.isp.skazat(("❗ Аварийно: " if avariya else "Объявляю окно: ") + f"выключу прод на {minut} мин в {kogda} по Москве. Зачем: {o['zachem']}."
                        f" Не будет работать: {o['ne_rabotaet']}. Откат: {o['otkat']}." + (f" Причина срочности: {o['avariya']}." if avariya else ""))
        return o

    def idti(self, komanda: list) -> int:
        o = self.okno_seychas()
        if o is None:
            raise Otkaz("сейчас нет объявленного окна — прод не выключаю (Г3: окно за 24 ч, аварийное — с причиной)")
        if not komanda:
            raise Otkaz("нет команды")
        f = open(self.k["zamok"], "a")
        try:
            srok = self.now() + ZHDAT_ZAMOK_S
            while True:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if self.now() >= srok:
                        raise Otkaz(f"идёт выкладка — замок выкладки занят дольше {ZHDAT_ZAMOK_S // 60} мин, команду не запускаю") from None
                    self.isp.son(5)
            o = self.okno_seychas()                              # пока ждали замок, окно могло кончиться
            ostalos = o["konec"] - int(self.now()) if o else 0
            if ostalos <= 0:
                raise Otkaz("окно кончилось, пока ждали замок выкладки — команду не запускаю")
            try:
                return self.run(komanda, timeout=ostalos).returncode
            except subprocess.TimeoutExpired:
                print("окно кончилось, команда остановлена", file=sys.stderr)
                return KOD_OKNO_KONCHILOS
        finally:
            f.close()

    # --- сторож ---
    def sostoyanie(self) -> dict:
        d = self.isp.chitat(self.svoe / "storozh.json")
        return d if isinstance(d, dict) else {}

    def beda(self, klyuch: str, tekst: str, st: dict) -> bool:
        """→ True, если о ЭТОЙ беде ещё не говорили (или прошёл час); пишет состояние"""
        t = int(self.now())
        novaya = st.get("klyuch") != klyuch
        if novaya or t - st.get("skazano", 0) >= POVTOR_S:
            self.isp.skazat(tekst)
            st.update(klyuch=klyuch, skazano=t)
        if novaya:
            st["vozvrat"] = False
        self.isp.zapisat(self.svoe / "storozh.json", json.dumps(st).encode())
        return novaya

    def obraz_app(self) -> tuple:
        """→ (образ | None, ошибка docker | None); (None, None) — docker прямо сказал «нет такого контейнера»"""
        try:
            r = self.run(["docker", "inspect", "-f", "{{.Config.Image}}", self.kontejner], capture_output=True, text=True, timeout=60,
                         env=VE.OKRUZHENIE, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError) as e:
            return None, type(e).__name__
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip(), None
        if r.returncode != 0 and any(x in (r.stderr or "") for x in NET_KONTEJNERA):
            return None, None
        return None, " ".join((r.stderr or r.stdout or f"код {r.returncode}").split())[:120]

    @staticmethod
    def obraz_veren(obraz: str | None, dej: dict) -> bool:
        return obraz is not None and (obraz == dej["image"] or bool(dej.get("digest")) and obraz.endswith("@" + dej["digest"]))

    def proba(self, out=sys.stdout) -> int:
        """Только чтение: запись релиза, окно, `docker inspect`, одно /api/health. 0 — сторож бы молчал; 1 — выложил бы или сообщил о беде."""
        dej = self.isp.dejstvuyushchij()
        if not dej or not dej.get("image") or not dej.get("sha"):
            print("действующего релиза в записи нет — сторож бы молчал (сторожить нечего); включать рано: сперва шаг 5", file=out)
            return 1
        print(f"действующий релиз: {dej['sha'][:12]}, образ …{dej['image'][-30:]}", file=out)
        if self.okno_seychas():
            print("сейчас объявленное окно — сторож бы молчал", file=out)
        obraz, oshibka = self.obraz_app()
        if oshibka is not None:
            print(f"❗ docker не отвечает ({oshibka}) — сторож сообщил бы владельцу, выкладки бы не было", file=out)
            return 1
        if not self.obraz_veren(obraz, dej):
            chto = "app не найден" if obraz is None else f"на проде …{obraz[-30:]}"
            dalshe = "не вернул бы (версия проваливалась), сообщил бы" if dej["sha"] in self.isp.provalennye() else "ВЫЛОЖИЛ БЫ одобренный"
            print(f"❗ {chto}, а одобрен {dej['sha'][:12]} — сторож {dalshe}. Таймер не включать, пока не совпадёт", file=out)
            return 1
        ok, chto = self.isp.zdorovye(self.k["health_url"], dej["sha"])
        if not ok:
            print(f"❗ образ верный, но здоровье: {chto} — сторож сообщил бы «прод недоступен»", file=out)
            return 1
        print(f"✅ образ на проде = одобренному, здоровье: {chto} — сторож бы молчал; таймер можно включать", file=out)
        return 0

    def projti(self) -> int:
        dej = self.isp.dejstvuyushchij()
        if not dej or not dej.get("image") or not dej.get("sha"):
            print("действующего релиза в записи нет — сторожить нечего")
            return 0
        f = open(self.k["zamok"], "a")
        try:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print("замок выкладки занят — идёт выкладка или откат, пропуск")
                return 0
            if self.okno_seychas():
                print("объявленное окно — молчу")
                return 0
            st = self.sostoyanie()
            dej = self.isp.dejstvuyushchij()                     # под замком — свежий
            obraz, oshibka = self.obraz_app()
            if oshibka is not None:                              # Ж1: демон перезапускается и т. п. — не повод выкладывать
                self.beda("docker", f"❗ Сторож: docker не отвечает ({oshibka}) — проверить образ нельзя, выкладку не запускаю.", st)
                return 0
            if not self.obraz_veren(obraz, dej):
                chto = f"на проде {'app не найден' if obraz is None else obraz[-30:]}, а одобрен {dej['sha'][:12]}"
                prov = dej["sha"] in self.isp.provalennye()
                novaya = self.beda("obraz:" + str(obraz), f"❗ Сторож: {chto}; " + ("одобренный сам проваливался — не возвращаю, нужен человек."
                                                                                   if prov else "возвращаю одобренный."), st)
                if prov or (not novaya and st.get("vozvrat")):
                    return 0                                     # одна попытка возврата на беду; дальше — человек
                st["vozvrat"] = True
                self.isp.zapisat(self.svoe / "storozh.json", json.dumps(st).encode())
                try:
                    ok, hvost = self.isp.deploy(dej["image"], dej["sha"])
                except VE.NeNachato as e:
                    self.isp.skazat(f"❗❗ Сторож: вернуть {dej['sha'][:12]} не вышло — deploy не запустился ({e}), нужен человек.")
                    return 0
                zd = self.isp.zdorov(dej["sha"]) if ok else (False, hvost)
                if zd[0]:
                    self.isp.skazat(f"✅ Сторож: вернул одобренный {dej['sha'][:12]}, здоровье 3/3.")
                    self.isp.zapisat(self.svoe / "storozh.json", b"{}")
                else:
                    self.isp.skazat(f"❗❗ Сторож: вернуть {dej['sha'][:12]} не вышло ({zd[1]}) — нужен человек.")
                return 0
            zd = self.isp.zdorov(dej["sha"])
            if not zd[0]:
                self.beda("zdorovye", f"❗ Сторож: прод недоступен вне объявленного окна ({zd[1]}); образ верный, {dej['sha'][:12]}.", st)
                return 0
            if st.get("klyuch"):
                self.isp.skazat(f"✅ Сторож: прод снова в порядке ({dej['sha'][:12]}).")
                self.isp.zapisat(self.svoe / "storozh.json", b"{}")
            return 0
        finally:
            f.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    o = sub.add_parser("okno").add_subparsers(dest="chto", required=True)
    ob = o.add_parser("obyavit")
    ob.add_argument("--nachalo", required=True)
    ob.add_argument("--minut", type=int, required=True)
    ob.add_argument("--zachem", required=True)
    ob.add_argument("--ne-rabotaet", required=True)
    ob.add_argument("--otkat", required=True)
    ob.add_argument("--avariya")
    i = o.add_parser("idti")
    i.add_argument("komanda", nargs=argparse.REMAINDER)
    o.add_parser("spisok")
    sub.add_parser("proba")
    a = ap.parse_args(argv)
    try:
        k = VE.konfig_chitat(VE.KONFIG)
        if a.cmd == "proba":                                     # исполнитель-проба: записи, сообщения и deploy — пустые
            return Storozh(k, isp=VE.Ispolnitel(k, proba=True)).proba()
        s = Storozh(k)
        os.umask(0o027)
        if a.cmd != "okno":
            return s.projti()
        if a.chto == "obyavit":
            s.obyavit(a.nachalo, a.minut, a.zachem, a.ne_rabotaet, a.otkat, a.avariya)
            return 0
        if a.chto == "idti":
            return s.idti(a.komanda[1:] if a.komanda[:1] == ["--"] else a.komanda)
        for x in s.okna():
            print(dt.datetime.fromtimestamp(x["nachalo"], MSK).strftime("%d.%m %H:%M МСК"), f"{x['minut']} мин —", x["zachem"])
        return 0
    except Otkaz as e:
        print(f"ОТКАЗ: {e}", file=sys.stderr)
        return 3
    except (VE.Sboj, OSError) as e:
        print(f"СБОЙ · {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
