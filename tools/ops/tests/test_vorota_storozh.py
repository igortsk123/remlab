"""Z101 Г2 «Гонки» + Г3: сторож ворот и окна выключения прода (`infra/vorota/vorota_storozh.py`). Временные папки, поддельные docker,
deploy-remote.sh, здоровье и часы. Запуск: `python -m pytest tools/ops/tests/test_vorota_storozh.py -q -p no:cacheprovider`."""
import datetime as dt
import fcntl
import json
import re
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

VO = Path(__file__).resolve().parents[3] / "infra" / "vorota"
sys.path.insert(0, str(VO))
import vorota_exec as VE  # noqa: E402
import vorota_storozh as S  # noqa: E402

MSK = ZoneInfo("Europe/Moscow")
SHA, SHA2 = "a" * 40, "b" * 40
IMG = "ghcr.io/x/remlab-app@sha256:" + "1" * 64
IMG2 = "ghcr.io/x/remlab-app@sha256:" + "2" * 64
NOW = dt.datetime(2026, 12, 23, 12, 0, tzinfo=dt.timezone.utc).timestamp()      # среда


@pytest.fixture
def mir(tmp_path):
    k = {"svoe": str(tmp_path / "svoe"), "uvedomleniya": str(tmp_path / "uved"), "vypusk_dlya_bota": str(tmp_path / "vypuski" / "sajt.json"),
         "zamok": str(tmp_path / ".deploy.lock"), "deploy": "/opt/remlab/deploy-remote.sh", "health_url": "https://x/api/health"}
    w = {"k": k, "t": [NOW], "obraz": IMG, "inspect_rc": 0, "deploy": [], "deploy_ok": True, "zdorov": {SHA: True}, "zapuski": []}

    def run(cmd, **kw):
        if cmd[:2] == ["docker", "inspect"]:
            if w.get("inspect_exc"):
                raise w["inspect_exc"]
            err = w.get("inspect_err", "Error: No such object: remlab-app" if w["inspect_rc"] else "")
            return subprocess.CompletedProcess(cmd, w["inspect_rc"], "" if w["inspect_rc"] else w["obraz"] + "\n", err)
        if cmd == [k["deploy"]]:
            if w.get("deploy_net"):
                raise FileNotFoundError(cmd[0])
            w["deploy"].append((kw["env"]["REMLAB_IMAGE"], kw["env"]["APP_VERSION"]))
            if w["deploy_ok"]:
                w["obraz"] = kw["env"]["REMLAB_IMAGE"]
            return subprocess.CompletedProcess(cmd, 0 if w["deploy_ok"] else 1, "ok", "")
        w["zapuski"].append((cmd, kw.get("timeout")))
        with open(k["zamok"], "a") as g:                         # Ж2: замок выкладки держится, пока идёт команда
            try:
                fcntl.flock(g, fcntl.LOCK_EX | fcntl.LOCK_NB)
                w["zamok_svoboden_v_komande"] = True
            except BlockingIOError:
                w["zamok_svoboden_v_komande"] = False
        if w.get("komanda_dolgo"):
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
        return subprocess.CompletedProcess(cmd, 0, "", "")
    now = lambda: w["t"][0]                                     # noqa: E731
    isp = VE.Ispolnitel(k, run=run, zdorovye=lambda url, sha: (w["zdorov"].get(sha, False), f"version {sha[:12]}"), now=now, pauza=0, son=lambda s: None)
    w["s"] = S.Storozh(k, isp=isp, run=run, now=now)
    w["isp"] = isp
    return w


def dej(w, sha=SHA, image=IMG):
    w["isp"].zapomnit_dejstvuyushchij({"sha": sha, "image": image, "digest": "sha256:" + image.rsplit(":", 1)[1], "reshenie_at": int(NOW)})


def uved(w):
    d = Path(w["k"]["uvedomleniya"])
    return [json.loads(p.read_text())["tekst"] for p in sorted(d.glob("*.json"))] if d.exists() else []


def projti(w, dt_s=60):
    w["t"][0] += dt_s
    return w["s"].projti()


def test_net_reliza_molchit(mir):
    assert projti(mir) == 0 and uved(mir) == [] and mir["deploy"] == []


def test_vse_v_poryadke_molchit(mir):
    dej(mir)
    assert projti(mir) == 0 and uved(mir) == [] and mir["deploy"] == []


def test_chuzhoj_obraz_vozvrat_odobrennogo(mir):
    dej(mir)
    mir["obraz"] = IMG2                                           # ручной docker compose up на проде
    assert projti(mir) == 0
    assert mir["deploy"] == [(IMG, SHA)]
    u = uved(mir)
    assert len(u) == 2 and "❗ Сторож" in u[0] and "возвращаю одобренный" in u[0] and "✅ Сторож: вернул одобренный" in u[1]
    assert projti(mir) == 0 and len(uved(mir)) == 2 and len(mir["deploy"]) == 1


def test_app_ne_najden_vozvrat(mir):
    dej(mir)
    mir["inspect_rc"] = 1
    projti(mir)
    assert mir["deploy"] == [(IMG, SHA)] and "app не найден" in uved(mir)[0]


def test_sovpadenie_po_digest(mir):
    dej(mir)
    mir["obraz"] = "remlab-app@sha256:" + "1" * 64
    assert projti(mir) == 0 and mir["deploy"] == [] and uved(mir) == []


def test_vozvrat_ne_vyshel_odin_raz_i_povtor_cherez_chas(mir):
    dej(mir)
    mir["obraz"], mir["deploy_ok"] = IMG2, False
    projti(mir)
    assert len(mir["deploy"]) == 1 and "❗❗ Сторож: вернуть" in uved(mir)[-1]
    n = len(uved(mir))
    projti(mir)
    assert len(mir["deploy"]) == 1 and len(uved(mir)) == n, "та же беда — без нового возврата и без сообщения"
    projti(mir, 3600)
    assert len(mir["deploy"]) == 1 and len(uved(mir)) == n + 1 and uved(mir)[-1].startswith("❗ Сторож:"), "через час — напоминание, без второго возврата"


def test_odobrennyj_provalivalsya_ne_vozvrashchaet(mir):
    dej(mir)
    mir["isp"].svoe.mkdir(parents=True, exist_ok=True)
    mir["isp"].provalilas(SHA)
    mir["obraz"] = IMG2
    projti(mir)
    assert mir["deploy"] == [] and len(uved(mir)) == 1 and "не возвращаю" in uved(mir)[0]


def test_deploy_ne_zapuskaetsya(mir):
    dej(mir)
    mir["obraz"], mir["deploy_net"] = IMG2, True
    assert projti(mir) == 0 and "deploy не запустился" in uved(mir)[-1]


def test_zamok_zanyat_propusk(mir):
    dej(mir)
    mir["obraz"] = IMG2
    with open(mir["k"]["zamok"], "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert projti(mir) == 0
    assert mir["deploy"] == [] and uved(mir) == []


def test_v_okne_molchit(mir):
    dej(mir)
    mir["s"].obyavit(dt.datetime.fromtimestamp(NOW + 2 * 86400, MSK).strftime("%Y-%m-%d %H:%M"), 30, "переезд", "весь сайт", "назад на CPX22")
    n = len(uved(mir))
    mir["obraz"], mir["zdorov"] = IMG2, {}
    mir["t"][0] = NOW + 2 * 86400 + 60
    assert mir["s"].projti() == 0 and mir["deploy"] == [] and len(uved(mir)) == n
    mir["t"][0] = NOW + 2 * 86400 + 31 * 60
    assert mir["s"].projti() == 0 and mir["deploy"] == [(IMG, SHA)], "окно кончилось — сторож снова работает"


def test_nedostupen_vne_okna_odno_soobshchenie_i_vosstanovlenie(mir):
    dej(mir)
    mir["zdorov"] = {}
    projti(mir)
    assert mir["deploy"] == [] and len(uved(mir)) == 1 and "недоступен вне объявленного окна" in uved(mir)[0]
    projti(mir)
    assert len(uved(mir)) == 1
    mir["zdorov"] = {SHA: True}
    projti(mir)
    assert len(uved(mir)) == 2 and "снова в порядке" in uved(mir)[1]
    projti(mir)
    assert len(uved(mir)) == 2


# ── окна ──

def msk(sdvig_s):
    return dt.datetime.fromtimestamp(NOW + sdvig_s, MSK).strftime("%Y-%m-%d %H:%M")


def test_okno_obyavleno_i_soobshcheno(mir):
    o = mir["s"].obyavit(msk(2 * 86400), 20, "переезд\nна CPX32", "весь сайт", "снимок CPX22")
    assert o["zachem"] == "переезд на CPX32" and o["konec"] - o["nachalo"] == 1200
    assert json.loads((Path(mir["k"]["svoe"]) / "okna.json").read_text())[0]["nachalo"] == o["nachalo"]
    t = uved(mir)[0]
    assert t.startswith("Объявляю окно: выключу прод на 20 мин в 25.12 15:00 по Москве") and "Откат: снимок CPX22" in t


@pytest.mark.parametrize("kw,prichina", [
    ({"nachalo": 23 * 3600}, "за 24 часа"),
    ({"minut": 0}, "1…240"),
    ({"minut": 241}, "1…240"),
    ({"zachem": " "}, "нет: зачем"),
    ({"otkat": ""}, "как откатить"),
    ({"avariya": " "}, "только с причиной"),
    ({"nachalo": -3600, "avariya": "диск полон"}, "уже прошло"),
])
def test_okno_otkaz(mir, kw, prichina):
    a = {"nachalo": 2 * 86400, "minut": 20, "zachem": "z", "ne_rabotaet": "n", "otkat": "o", "avariya": None}
    a.update(kw)
    with pytest.raises(S.Otkaz, match=prichina):
        mir["s"].obyavit(msk(a.pop("nachalo")), **a)
    assert uved(mir) == []


def test_avarijnoe_srazu(mir):
    o = mir["s"].obyavit(msk(600), 15, "диск", "весь сайт", "назад", avariya="диск полон на 98 %")
    assert o["avariya"] and uved(mir)[0].startswith("❗ Аварийно:") and "диск полон на 98 %" in uved(mir)[0]


@pytest.mark.parametrize("nachalo,minut,chto", [
    ("2026-12-26 01:50", 20, "ночная выкладка"),
    ("2026-12-26 01:30", 20, "ночная выкладка"),       # кончается в 01:50 — задевает подготовку к 02:00
    ("2026-12-26 06:40", 30, "бэкап базы"),            # 03:30 UTC сервера = 06:30 МСК
    ("2026-12-26 07:20", 10, "backup-pull"),           # 04:15 Лондон = 07:15 МСК
    ("2026-12-27 08:00", 10, "воскресная очистка"),    # вс 04:30–05:15 UTC = 07:30–08:15 МСК
])
def test_okno_ne_poverh_raspisaniya(mir, nachalo, minut, chto):
    with pytest.raises(S.Otkaz, match=chto):
        mir["s"].obyavit(nachalo, minut, "z", "n", "o")


def test_okno_voskresnaya_ochistka_tolko_v_voskresene(mir):
    assert mir["s"].obyavit("2026-12-26 08:00", 10, "z", "n", "o")      # суббота, 08:00 МСК — свободно


def test_okna_ne_peresekayutsya(mir):
    mir["s"].obyavit(msk(2 * 86400), 30, "z", "n", "o")
    with pytest.raises(S.Otkaz, match="уже объявленным"):
        mir["s"].obyavit(msk(2 * 86400 + 600), 30, "z", "n", "o")


def test_idti_tolko_v_okne(mir):
    with pytest.raises(S.Otkaz, match="нет объявленного окна"):
        mir["s"].idti(["systemctl", "stop", "x"])
    assert mir["zapuski"] == []
    mir["s"].obyavit(msk(2 * 86400), 30, "z", "n", "o")
    mir["t"][0] = NOW + 2 * 86400 + 60
    assert mir["s"].idti(["systemctl", "stop", "x"]) == 0
    assert mir["zapuski"] == [(["systemctl", "stop", "x"], 29 * 60)]
    assert mir["zamok_svoboden_v_komande"] is False


def test_yunit_timeout_pokryvaet_vozvrat():
    u = (VO / "systemd" / "remlab-vorota-storozh.service").read_text()
    m = re.search(r"^TimeoutStartSec=(\d+)min$", u, re.M)
    assert m and int(m.group(1)) * 60 > VE.DEPLOY_S + 300 and "User=remlab-vorota-exec" in u and "vorota_storozh.py" in u
    t = (VO / "systemd" / "remlab-vorota-storozh.timer").read_text()
    assert "OnUnitActiveSec=1min" in t


def test_sovpadenie_po_obrazu_bez_digest(mir):
    mir["isp"].zapomnit_dejstvuyushchij({"sha": SHA, "image": "ghcr.io/x/remlab-app:v1", "reshenie_at": int(NOW)})
    mir["obraz"] = "ghcr.io/x/remlab-app:v1"
    assert projti(mir) == 0 and mir["deploy"] == [] and uved(mir) == []


def test_backup_pull_po_londonu_letom(mir):
    with pytest.raises(S.Otkaz, match="backup-pull"):         # 04:15 BST = 03:15 UTC = 06:15 МСК
        mir["s"].obyavit("2027-07-10 06:20", 5, "z", "n", "o")



# ── приёмка r5 круг 2: Ж1–Ж5 ──

@pytest.mark.parametrize("sboj", ["demon", "oserror", "pusto"])
def test_zh1_docker_ne_otvechaet_bez_vykladki(mir, sboj):
    dej(mir)
    if sboj == "demon":
        mir["inspect_rc"], mir["inspect_err"] = 1, "Cannot connect to the Docker daemon at unix:///var/run/docker.sock"
    elif sboj == "oserror":
        mir["inspect_exc"] = FileNotFoundError("docker")
    else:
        mir["inspect_rc"], mir["inspect_err"] = 1, ""
    assert projti(mir) == 0 and projti(mir) == 0
    u = uved(mir)
    assert mir["deploy"] == [] and len(u) == 1 and "docker не отвечает" in u[0] and "выкладку не запускаю" in u[0]


def test_zh1_net_kontejnera_vozvrat(mir):
    dej(mir)
    mir["inspect_rc"], mir["inspect_err"] = 1, "Error response from daemon: No such container: remlab-app"
    projti(mir)
    assert mir["deploy"] == [(IMG, SHA)] and "app не найден" in uved(mir)[0]


def okno_seychas(mir, minut=30):
    mir["s"].obyavit(msk(2 * 86400), minut, "z", "n", "o")
    mir["t"][0] = NOW + 2 * 86400 + 60


def tik(mir, osvobodit_posle=None, zamok=None):
    n = [0]

    def son(sek):
        n[0] += 1
        if n[0] > 1000:                                           # мутант с вечным ожиданием падает, а не висит
            raise RuntimeError("idti ждёт замок бесконечно")
        mir["t"][0] += sek
        if osvobodit_posle is not None and n[0] >= osvobodit_posle:
            zamok.close()
    mir["isp"].son = son
    return n


def test_zh2_idti_zhdyot_zamok_i_otkazyvaet(mir):
    okno_seychas(mir)
    g = open(mir["k"]["zamok"], "a")
    fcntl.flock(g, fcntl.LOCK_EX)
    n = tik(mir)
    with pytest.raises(S.Otkaz, match="идёт выкладка"):
        mir["s"].idti(["systemctl", "stop", "x"])
    g.close()
    assert mir["zapuski"] == [] and n[0] == S.ZHDAT_ZAMOK_S // 5


def test_zh2_idti_dozhdalsya_zamka(mir):
    okno_seychas(mir)
    g = open(mir["k"]["zamok"], "a")
    fcntl.flock(g, fcntl.LOCK_EX)
    tik(mir, osvobodit_posle=3, zamok=g)
    assert mir["s"].idti(["systemctl", "stop", "x"]) == 0
    assert mir["zapuski"] == [(["systemctl", "stop", "x"], 29 * 60 - 15)] and mir["zamok_svoboden_v_komande"] is False


def test_zh2_okno_konchilos_poka_zhdali(mir):
    okno_seychas(mir, minut=3)
    g = open(mir["k"]["zamok"], "a")
    fcntl.flock(g, fcntl.LOCK_EX)
    tik(mir, osvobodit_posle=30, zamok=g)                         # 150 с ожидания — окно 3 мин, началось 60 с назад
    with pytest.raises(S.Otkaz, match="окно кончилось") as ei:
        mir["s"].idti(["systemctl", "stop", "x"])
    assert mir["zapuski"] == []
    with open(mir["k"]["zamok"], "a") as h:                  # отказ отпускает замок сразу (ei держит кадр idti живым)
        fcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert ei.value


def test_zh5_timeout_ne_dolshe_okna(mir):
    okno_seychas(mir, minut=3)
    mir["t"][0] += 90                                              # до конца окна 30 с
    assert mir["s"].idti(["systemctl", "stop", "x"]) == 0
    assert mir["zapuski"] == [(["systemctl", "stop", "x"], 30)]


@pytest.mark.parametrize("nachalo,chto", [("2026-12-26 07:00", "update_geodat"), ("2026-12-26 07:50", "acme.sh")])
def test_zh3_geodat_i_acme_zanyaty(mir, nachalo, chto):
    with pytest.raises(S.Otkaz, match=chto):                     # сервер в UTC: 04:00 и 04:48 UTC = 07:00 и 07:48 МСК
        mir["s"].obyavit(nachalo, 5, "z", "n", "o")


def test_zh3_ryadom_svobodno(mir):
    assert mir["s"].obyavit("2026-12-26 08:04", 5, "z", "n", "o")       # 05:04 UTC: acme.sh (04:48 + 10 мин) уже кончился


def test_zh4_musor_v_oknah_otbrasyvaetsya(mir):
    dej(mir)
    okno_seychas(mir)
    dobroe = mir["s"].okna()[0]
    musor = ["str", 5, None, {"nachalo": "1", "konec": 2, "minut": 1, "zachem": "z"}, {"nachalo": 5, "konec": 3, "minut": 1, "zachem": "z"},
             {"nachalo": 1, "konec": 2, "minut": 1}, {"nachalo": True, "konec": 2, "minut": 1, "zachem": "z"}]
    mir["isp"].zapisat(Path(mir["k"]["svoe"]) / "okna.json", json.dumps(musor + [dobroe]).encode())
    assert mir["s"].okna() == [dobroe]
    assert mir["s"].projti() == 0 and mir["deploy"] == []


def test_zh5_okno_konchilos_komanda_ostanovlena(mir, capsys):
    okno_seychas(mir)
    mir["komanda_dolgo"] = True
    assert mir["s"].idti(["systemctl", "stop", "x"]) == 4
    assert "окно кончилось, команда остановлена" in capsys.readouterr().err


# --- `proba` (Z101 шаг 10): что сделал бы сторож — без выкладки, сообщений и записей ---
def proba(w):
    import io
    isp = VE.Ispolnitel(w["k"], proba=True, run=w["s"].run, zdorovye=w["isp"].zdorovye, now=w["isp"].now)
    out = io.StringIO()
    rc = S.Storozh(w["k"], isp=isp, run=w["s"].run, now=w["isp"].now).proba(out=out)
    assert w["deploy"] == [] and uved(w) == [] and not (Path(w["k"]["svoe"]) / "storozh.json").exists()   # только чтение
    return rc, out.getvalue()


def test_proba_net_reliza(mir):
    rc, t = proba(mir)
    assert rc == 1 and "сперва шаг 5" in t


def test_proba_vse_v_poryadke(mir):
    dej(mir)
    rc, t = proba(mir)
    assert rc == 0 and "✅" in t and "таймер можно включать" in t


def test_proba_po_digest(mir):
    dej(mir)
    mir["obraz"] = "remlab-app@sha256:" + "1" * 64
    assert proba(mir)[0] == 0


def test_proba_chuzhoj_obraz_vylozhil_by(mir):
    dej(mir)
    mir["obraz"] = IMG2
    rc, t = proba(mir)
    assert rc == 1 and "ВЫЛОЖИЛ БЫ одобренный" in t and "Таймер не включать" in t
    assert projti(mir) == 0 and mir["deploy"] == [(IMG, SHA)]      # и настоящий проход правда выкладывает — проба говорит то же


def test_proba_app_net_i_provalennyj(mir):
    dej(mir)
    mir["inspect_rc"] = 1
    assert "app не найден" in proba(mir)[1]
    (Path(mir["k"]["svoe"]) / "provalennye.txt").write_text(SHA + "\n")
    rc, t = proba(mir)
    assert rc == 1 and "не вернул бы" in t


def test_proba_docker_ne_otvechaet(mir):
    dej(mir)
    mir["inspect_rc"], mir["inspect_err"] = 1, "Cannot connect to the Docker daemon"
    rc, t = proba(mir)
    assert rc == 1 and "docker не отвечает" in t


def test_proba_zdorove(mir):
    dej(mir)
    mir["zdorov"] = {}
    rc, t = proba(mir)
    assert rc == 1 and "здоровье" in t and "прод недоступен" in t


def test_proba_main_s_ispolnitelem_proboj(mir, monkeypatch):
    bylo = []
    monkeypatch.setattr(VE, "konfig_chitat", lambda p: mir["k"])
    monkeypatch.setattr(S.Storozh, "proba", lambda self, out=None: bylo.append(self.isp.proba) or 0)
    monkeypatch.setattr(S.Storozh, "projti", lambda self: bylo.append("projti") or 0)
    assert S.main(["proba"]) == 0 and bylo == [True]
