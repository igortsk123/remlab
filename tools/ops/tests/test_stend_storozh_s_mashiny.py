"""Z177-r19: сторож стенда с чужой машины — плановое окно, очередь строк в ХОД по ssh (доставка/повтор), юниты таймера; без сети."""
import datetime
import importlib.util
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

_KOREN = Path(__file__).resolve().parents[3]
_P = _KOREN / "tools/ops/stend_storozh_s_mashiny.py"
_spec = importlib.util.spec_from_file_location("stend_storozh_s_mashiny", _P)
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)
_TU = _KOREN / "infra/test-env/storozh-stenda"

UTC = datetime.timezone.utc


def _t(ch, m):
    return datetime.datetime(2026, 12, 31, ch, m, tzinfo=UTC)     # зимой Лондон = UTC


@pytest.mark.parametrize("ch,m,v", [(1, 4, False), (1, 5, True), (3, 0, True), (5, 29, True), (5, 30, False), (12, 0, False)])
def test_plan_okno_po_umolchaniyu(ch, m, v):
    assert S.v_okne(_t(ch, m), S.OKNO_PO_UMOLCHANIYU) is v


def test_okno_cherez_polnoch_i_net():
    assert S.v_okne(_t(23, 30), "23:00-02:00") and S.v_okne(_t(1, 0), "23:00-02:00") and not S.v_okne(_t(12, 0), "23:00-02:00")
    assert not S.v_okne(_t(3, 0), "нет") and not S.v_okne(_t(3, 0), "")
    with pytest.raises(ValueError):
        S.v_okne(_t(3, 0), "в три")


def _ssh_fake(tmp_path, rc=0):
    """Подставной ssh: последний аргумент — команда «cat >> путь»; пишет stdin в файл tmp_path/hod-udal.txt (или падает с rc)."""
    f = tmp_path / "ssh-fake"
    f.write_text("#!/bin/sh\n" + (f"exit {rc}\n" if rc else f"cat >> {tmp_path / 'hod-udal.txt'}\n"), encoding="utf-8")
    f.chmod(f.stat().st_mode | stat.S_IXUSR)
    return str(f)


def _env(tmp_path, ssh, **dop):
    e = {"STOROZH_HOD_SSH": "pakar@host", "STOROZH_HOD_PUT": "/x/hod.txt", "STOROZH_PAPKA": str(tmp_path / "st"), "STOROZH_SSH": ssh}
    e.update(dop)
    return e


def _zapusk_pishet(stroka, rc=1):
    def f(args):
        hod = Path(args[args.index("--hod") + 1])
        with hod.open("a", encoding="utf-8") as h:
            h.write(stroka + "\n")
        return rc
    return f


def test_beda_dohodit_do_hod_i_ochered_pusteet_kod_0(tmp_path):
    rc = S.main(seychas=_t(12, 0), zapusk_fn=_zapusk_pishet("[12:00] a1 → c2 · ❗ СТЕНД ПУСТОЙ: пусто: магазинов Каталога 0"), env=_env(tmp_path, _ssh_fake(tmp_path)))
    assert rc == 0, "беда стенда — в ХОД, служба не краснеет"
    assert "магазинов Каталога 0" in (tmp_path / "hod-udal.txt").read_text(encoding="utf-8")
    assert (tmp_path / "st/hod-ochered.txt").read_text(encoding="utf-8") == ""
    assert "доставлено строк 1" in (tmp_path / "st/zhurnal.log").read_text(encoding="utf-8")


def test_hod_nedostupen_kopit_i_doslat_po_poryadku(tmp_path):
    S.main(seychas=_t(12, 0), zapusk_fn=_zapusk_pishet("A ❗"), env=_env(tmp_path, _ssh_fake(tmp_path, rc=255)))
    S.main(seychas=_t(12, 10), zapusk_fn=_zapusk_pishet("B ✅", rc=0), env=_env(tmp_path, _ssh_fake(tmp_path, rc=255)))
    assert (tmp_path / "st/hod-ochered.txt").read_text(encoding="utf-8") == "A ❗\nB ✅\n"
    assert "ХОД недоступен" in (tmp_path / "st/zhurnal.log").read_text(encoding="utf-8")
    S.main(seychas=_t(12, 20), zapusk_fn=lambda a: 0, env=_env(tmp_path, _ssh_fake(tmp_path)))
    assert (tmp_path / "hod-udal.txt").read_text(encoding="utf-8") == "A ❗\nB ✅\n"
    assert (tmp_path / "st/hod-ochered.txt").read_text(encoding="utf-8") == ""


def test_plan_okno_ne_proveryaet(tmp_path):
    zvali = []
    rc = S.main(seychas=_t(3, 0), zapusk_fn=lambda a: zvali.append(a) or 1, env=_env(tmp_path, _ssh_fake(tmp_path)))
    assert rc == 0 and zvali == [] and not (tmp_path / "hod-udal.txt").exists()
    assert "плановое окно" in (tmp_path / "st/zhurnal.log").read_text(encoding="utf-8")


def test_peredaet_sostoyanie_zhurnal_bazu(tmp_path):
    vidal = []
    S.main(seychas=_t(12, 0), zapusk_fn=lambda a: vidal.append(a) or 0, env=_env(tmp_path, _ssh_fake(tmp_path), STEND_DOSTUPNOST_BAZA="https://10.0.0.1:8443"))
    a = vidal[0]
    assert a[a.index("--sostoyanie") + 1].endswith("sostoyanie.json") and a[a.index("--zhurnal") + 1].endswith("zhurnal.log")
    assert a[a.index("--baza") + 1] == "https://10.0.0.1:8443"


def test_bez_nastroek_kod_2(tmp_path):
    assert S.main(env={"STOROZH_PAPKA": str(tmp_path)}) == 2
    assert S.main(seychas=_t(12, 0), env=_env(tmp_path, "ssh", STOROZH_PLAN_OKNO="ночью")) == 2


def test_nastoyashchij_storozh_s_poddelnym_zaprosom(tmp_path, monkeypatch):
    """Без zapusk_fn — настоящий stend_dostupnost.main: пустой каталог → строка ❗ в ХОД через очередь."""
    sd = S._sd()
    monkeypatch.setattr(S, "_sd", lambda: sd)
    monkeypatch.setattr(sd, "zapros", lambda url, tajmaut=5.0: ("200", 0.1))
    monkeypatch.setattr(sd, "chitat_zdorove", lambda baza, tajmaut=5.0: {"stend": {"labItems": 5, "shops": 0}})
    orig = sd.main
    monkeypatch.setattr(sd, "main", lambda argv, seychas=None: orig(argv, zapros_fn=sd.zapros, seychas=seychas, zdorove_fn=sd.chitat_zdorove))
    assert S.main(seychas=_t(12, 0), env=_env(tmp_path, _ssh_fake(tmp_path))) == 0
    h = (tmp_path / "hod-udal.txt").read_text(encoding="utf-8")
    assert "❗ СТЕНД ПУСТОЙ" in h and "магазинов Каталога 0" in h


def test_timer_raz_v_10_minut_i_sluzhba():
    t = (_TU / "remlab-stend-storozh.timer").read_text(encoding="utf-8")
    s = (_TU / "remlab-stend-storozh.service").read_text(encoding="utf-8")
    assert "OnCalendar=*:0/10" in t and "WantedBy=timers.target" in t
    assert "Type=oneshot" in s and "stend_storozh_s_mashiny.py" in s and "EnvironmentFile=%h/.config/remlab-stend-storozh/env" in s


def test_ustanovit_bez_opasnogo_i_sintaksis():
    u = "\n".join(s for s in (_TU / "ustanovit.sh").read_text(encoding="utf-8").splitlines() if not s.lstrip().startswith("#"))
    for zapret in ("sudo ", "rm ", "kill ", "<<", "pkill", "--no-verify"):
        assert zapret not in u, zapret
    assert subprocess.run(["bash", "-n", str(_TU / "ustanovit.sh")]).returncode == 0
    r = subprocess.run(["bash", str(_TU / "ustanovit.sh"), "vypolnit", "x; rm -rf ~", "a@b", "/h"], capture_output=True, text=True, env={**os.environ, "PATH": "/usr/bin:/bin"})
    assert r.returncode == 1 and "ОТКАЗ" in r.stdout


# ---------- Z3475 (план Астры №149): старый, но непустой снимок ≠ пусто ≠ не читается ----------

def _zd(shops=2, vozrast=None, lab=188):
    s = {"labItems": lab, "shops": shops}
    if vozrast is not None:
        s["shopsAgeH"] = vozrast
    return {"stend": s}


def test_ustarevshij_snimok_otdelnaya_beda_ne_pusto_i_ne_ne_chitaetsya():
    sd = S._sd()
    stale = sd.pustoe(_zd(2, sd.SNIMOK_STALE_H + 0.1), "200")
    assert stale == [f"снимок каталога устарел: старше {sd.SNIMOK_STALE_H} ч"]
    assert not any(x.startswith(("пусто", "не читается")) for x in stale)
    pust = sd.pustoe(_zd(0, 1.0), "200")
    assert pust == ["пусто: магазинов Каталога 0"]
    ne_chit = sd.pustoe(_zd(-1, -1), "200")
    assert ne_chit == ["не читается: магазинов Каталога"]
    assert len({tuple(stale), tuple(pust), tuple(ne_chit)}) == 3
    assert sd.pustoe(_zd(2, 0.5), "200") == []


def test_porog_ustarevaniya_granica_i_sovpadenie_s_ekranom_magaziny():
    sd = S._sd()
    assert sd.pustoe(_zd(2, sd.SNIMOK_STALE_H), "200") == []                 # ровно порог — ещё свежий, как у экрана (old: строго больше)
    assert sd.pustoe(_zd(2, sd.SNIMOK_STALE_H + 0.1), "200") != []
    view = (_KOREN / "lib/admin/magaziny/view.ts").read_text(encoding="utf-8")
    m = re.search(r"export const FIDY_STALE_H = (\d+);", view)
    assert m and int(m.group(1)) == sd.SNIMOK_STALE_H                        # один порог свежести каталога, свой не придуман


def test_starye_otvety_bez_vozrasta_ili_s_musorom_ne_dayut_bedy_ustarel():
    sd = S._sd()
    assert sd.pustoe(_zd(2), "200") == []                                    # старый сайт без поля — прежнее поведение
    for musor in ("x", None, True, -1, float("nan")):
        assert not any("устарел" in b for b in sd.pustoe(_zd(2, musor), "200")), musor
    assert not any("устарел" in b for b in sd.pustoe(_zd(0, 99), "200"))      # магазинов 0 — это «пусто», а не «устарел»
    assert not any("устарел" in b for b in sd.pustoe(_zd(-1, 99), "200"))


def test_nastoyashchij_storozh_ustarevshij_snimok_stroka_v_hod_tekst_prezhnij(tmp_path, monkeypatch):
    """Через настоящий main: магазины 2, снимок 9 ч → строка «❗ СТЕНД ПУСТОЙ…» с «снимок каталога устарел»; повтор молчит; свежий снимок → ✅."""
    sd = S._sd()
    monkeypatch.setattr(S, "_sd", lambda: sd)
    monkeypatch.setattr(sd, "zapros", lambda url, tajmaut=5.0: ("200", 0.1))
    otvet = {"v": _zd(2, 9.0)}
    monkeypatch.setattr(sd, "chitat_zdorove", lambda baza, tajmaut=5.0: otvet["v"])
    orig = sd.main
    monkeypatch.setattr(sd, "main", lambda argv, seychas=None: orig(argv, zapros_fn=sd.zapros, seychas=seychas, zdorove_fn=sd.chitat_zdorove))
    env = _env(tmp_path, _ssh_fake(tmp_path))
    assert S.main(seychas=_t(12, 0), env=env) == 0
    h = (tmp_path / "hod-udal.txt").read_text(encoding="utf-8")
    assert h.count("снимок каталога устарел") == 1 and "❗ СТЕНД ПУСТОЙ ИЛИ НЕ ВИДНО ДАННЫХ" in h
    assert "пусто: магазинов" not in h and "не читается" not in h
    otvet["v"] = _zd(2, 10.0)                                                  # часы растут — состояние то же, строки нет
    assert S.main(seychas=_t(12, 10), env=env) == 0
    assert (tmp_path / "hod-udal.txt").read_text(encoding="utf-8").count("❗") == 1
    otvet["v"] = _zd(2, 0.4)
    assert S.main(seychas=_t(12, 20), env=env) == 0
    assert "✅ СТЕНД ОТКРЫЛСЯ" in (tmp_path / "hod-udal.txt").read_text(encoding="utf-8")
