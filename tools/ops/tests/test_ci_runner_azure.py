"""Z117: свой раннер GitHub на spot-машине Azure (`infra/ci-runner/`) — разбор Azure Scheduled Events, решения сторожа вытеснения,
простой, правила перезапуска, свежесть cloud-init.yaml, синтаксис скриптов. Без сети и Azure: ответы — примеры из документации Microsoft
(learn.microsoft.com/azure/virtual-machines/linux/scheduled-events, сверено 22.12.2026) и их варианты."""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
PAPKA = ROOT / "infra" / "ci-runner"


def _modul(imya: str):
    spec = importlib.util.spec_from_file_location(f"ci_runner_{imya}", PAPKA / f"{imya}.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m        # dataclass ищет модуль по имени
    spec.loader.exec_module(m)
    return m


S = _modul("storozh_vytesneniya")
P = _modul("perezapusk")
SOBR = _modul("sobrat_cloud_init")

# пример из документации (Freeze двух машин), дословно по полям
DOC_FREEZE = """{
    "DocumentIncarnation":  2,
    "Events":  [
                   {
                       "EventId":  "C7061BAC-AFDC-4513-B24B-AA5F13A16123",
                       "EventStatus":  "Scheduled",
                       "EventType":  "Freeze",
                       "ResourceType":  "VirtualMachine",
                       "Resources":  [ "WestNO_0", "WestNO_1" ],
                       "NotBefore":  "Mon, 11 Apr 2026 22:26:58 GMT",
                       "Description":  "Virtual machine is being paused because of a memory-preserving Live Migration operation.",
                       "EventSource":  "Platform",
                       "DurationInSeconds":  5
                   }
               ]
}"""
PUSTO = '{"DocumentIncarnation": 1, "Events": []}'
SEJCHAS = datetime(2026, 12, 22, 18, 0, 0, tzinfo=timezone.utc)


def otvet(*sob: dict, inc: int = 3) -> str:
    return json.dumps({"DocumentIncarnation": inc, "Events": list(sob)})


def sob(tip: str, nb: datetime | None = SEJCHAS + timedelta(seconds=30), status: str = "Scheduled", res=("ci-spot-1",), eid="E1") -> dict:
    return {"EventId": eid, "EventStatus": status, "EventType": tip, "ResourceType": "VirtualMachine", "Resources": list(res),
            "NotBefore": nb.strftime("%a, %d %b %Y %H:%M:%S GMT") if nb else "", "Description": "", "EventSource": "Platform",
            "DurationInSeconds": -1}


# ---- разбор ответа ----

def test_razbor_primera_iz_dokumentacii():
    inc, ev = S.razobrat(DOC_FREEZE)
    assert inc == 2 and len(ev) == 1
    e = ev[0]
    assert (e.id, e.tip, e.status, e.resursy) == ("C7061BAC-AFDC-4513-B24B-AA5F13A16123", "Freeze", "Scheduled", ("WestNO_0", "WestNO_1"))
    assert e.ne_ranshe == datetime(2026, 4, 11, 22, 26, 58, tzinfo=timezone.utc)   # день недели в примере неверный — не мешает


def test_razbor_pustogo_i_nachavshegosya():
    assert S.razobrat(PUSTO) == (1, [])
    _, ev = S.razobrat(otvet(sob("Preempt", nb=None, status="Started")))
    assert ev[0].ne_ranshe is None and ev[0].status == "Started"


@pytest.mark.parametrize("plohoe", ["", "<html>502</html>", "[]", '{"Events": {}}', "null"])
def test_bityj_otvet_valueerror(plohoe):
    with pytest.raises(ValueError):
        S.razobrat(plohoe)


def test_bitye_sobytiya_propuskayutsya_lishnie_polya_ne_meshayut():
    t = json.dumps({"DocumentIncarnation": True, "Events": [5, {"EventId": "x"}, dict(sob("Preempt"), Novoe=1, Resources="ci-spot-1")]})
    inc, ev = S.razobrat(t)
    assert inc is None and len(ev) == 1 and ev[0].tip == "Preempt" and ev[0].resursy == ()


@pytest.mark.parametrize("s,ozhid", [("Mon, 11 Apr 2026 22:26:58 GMT", datetime(2026, 4, 11, 22, 26, 58, tzinfo=timezone.utc)),
                                     ("", None), ("   ", None), (None, None), ("скоро", None)])
def test_vremya_notbefore(s, ozhid):
    assert S.vremya(s) == ozhid


# ---- решения сторожа ----

def reshit(*sobytiya: dict, rabota=True, imya="ci-spot-1"):
    return S.reshit(S.razobrat(otvet(*sobytiya))[1], imya, SEJCHAS, rabota)


def test_preempt_s_zadachej_snyat_za_15_s_do_notbefore():
    r = reshit(sob("Preempt"))
    assert r.deystvie == "snyat" and r.kogda == SEJCHAS + timedelta(seconds=15) and r.sobytie == "E1"
    assert "Preempt" in r.prichina and "доработать" in r.prichina


def test_preempt_bez_zadachi_snyat_srazu():
    r = reshit(sob("Preempt"), rabota=False)
    assert r.deystvie == "snyat" and r.kogda == SEJCHAS


@pytest.mark.parametrize("nb,status", [(SEJCHAS + timedelta(seconds=3), "Scheduled"), (SEJCHAS - timedelta(minutes=1), "Scheduled"),
                                       (None, "Scheduled"), (SEJCHAS + timedelta(minutes=5), "Started")])
def test_srok_vyshel_ili_sobytie_nachalos_snyat_srazu(nb, status):
    assert reshit(sob("Preempt", nb=nb, status=status)).kogda == SEJCHAS


@pytest.mark.parametrize("tip", ["Terminate", "Reboot", "Redeploy"])
def test_drugie_uhody_mashiny_tozhe(tip):
    r = reshit(sob(tip, nb=SEJCHAS + timedelta(minutes=15)))
    assert r.deystvie == "snyat" and r.kogda == SEJCHAS + timedelta(minutes=15, seconds=-15)


def test_freeze_nichego():
    assert S.reshit(S.razobrat(DOC_FREEZE)[1], "WestNO_0", SEJCHAS, True) == S.NICHEGO


def test_sobytie_soseda_ne_nashe():
    assert reshit(sob("Preempt", res=("ci-spot-2",))) == S.NICHEGO
    assert reshit(sob("Preempt", res=("CI-SPOT-1", "ci-spot-2"))).deystvie == "snyat"   # имена Azure без учёта регистра


def test_imya_neizvestno_ili_resources_pust_schitaem_svoim():
    assert reshit(sob("Preempt", res=("ci-spot-2",)), imya=None).deystvie == "snyat"
    assert reshit(sob("Preempt", res=())).deystvie == "snyat"


def test_beryotsya_samyj_rannij_srok():
    r = reshit(sob("Reboot", nb=SEJCHAS + timedelta(minutes=15), eid="R"), sob("Preempt", eid="P"))
    assert r.sobytie == "P" and r.kogda == SEJCHAS + timedelta(seconds=15)


def test_rebalance_bez_zadachi_sdatsya_s_zadachej_dorabotat():
    assert reshit(sob(S.TIP_RISK, nb=None), rabota=False).deystvie == "snyat"
    assert reshit(sob(S.TIP_RISK, nb=None), rabota=True) == S.NICHEGO


# ---- состояние между опросами: простой, ошибки ----

def test_prostoj_bez_zadachi_sdatsya():
    st = S.Storozh("ci-spot-1", 600, start_mono=100.0)
    assert st.shag(PUSTO, SEJCHAS, 699.0, False) == S.NICHEGO
    r = st.shag(PUSTO, SEJCHAS, 700.0, False)
    assert r.deystvie == "snyat" and "простой" in r.prichina


def test_zadacha_byla_prostoj_ne_schitaem():
    st = S.Storozh("ci-spot-1", 600, start_mono=0.0)
    st.shag(PUSTO, SEJCHAS, 10.0, True)
    assert st.shag(PUSTO, SEJCHAS, 5000.0, False) == S.NICHEGO


def test_net_otveta_ili_bityj_ne_padaet_preempt_posle_lovitsya():
    st = S.Storozh("ci-spot-1", 600, start_mono=0.0)
    assert st.shag(None, SEJCHAS, 1.0, True) == S.NICHEGO
    assert st.shag("<html>", SEJCHAS, 2.0, True) == S.NICHEGO
    assert st.shag(otvet(sob("Preempt")), SEJCHAS, 3.0, True).deystvie == "snyat"


def test_posle_snyatiya_bolshe_ne_snimaet():
    st = S.Storozh("ci-spot-1", 600, start_mono=0.0)
    st.snyato = True
    assert st.shag(otvet(sob("Preempt")), SEJCHAS, 3.0, True) == S.NICHEGO


def test_rabota_idet_po_processu(tmp_path):
    (tmp_path / "self").mkdir()
    for pid, comm in (("1", "systemd"), ("77", "Runner.Listener")):
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "comm").write_text(comm + "\n")
    assert S.rabota_idet(tmp_path) is False
    (tmp_path / "78").mkdir()
    (tmp_path / "78" / "comm").write_text("Runner.Worker\n")
    assert S.rabota_idet(tmp_path) is True


def test_snyat_rannera_pishet_metku_i_ostanavlivaet(tmp_path, monkeypatch):
    vyzovy = []
    monkeypatch.setattr(S.subprocess, "run", lambda cmd, check: vyzovy.append(cmd))
    S.snyat_rannera(S.Reshenie("snyat", SEJCHAS, "Preempt: машина уходит", "E1"), tmp_path / "m" / "uhodit.json")
    d = json.loads((tmp_path / "m" / "uhodit.json").read_text())
    assert d["sobytie"] == "E1" and "Preempt" in d["prichina"]
    assert vyzovy == [["systemctl", "stop", "--no-block", "ci-runner.service"]]


# ---- перезапуск (правила контроллера) ----

def test_poteryannye_tolko_failure_na_ushedshej_mashine():
    zadachi = [{"id": 1, "status": "completed", "conclusion": "failure", "runner_name": "ci-spot-1"},
               {"id": 2, "status": "completed", "conclusion": "success", "runner_name": "ci-spot-1"},
               {"id": 3, "status": "completed", "conclusion": "cancelled", "runner_name": "ci-spot-1"},
               {"id": 4, "status": "completed", "conclusion": "failure", "runner_name": "ci-spot-2"},
               {"id": 5, "status": "in_progress", "conclusion": None, "runner_name": "ci-spot-1"}]
    assert [z["id"] for z in P.poteryannye(zadachi, {"ci-spot-1"})] == [1]


@pytest.mark.parametrize("podryad,za_chas,tip", [(0, 0, "Spot"), (1, 1, "Spot"), (2, 2, "Regular"), (1, 3, "Spot"), (1, 4, "Regular")])
def test_tip_mashiny(podryad, za_chas, tip):
    assert P.tip_mashiny(podryad, za_chas) == tip


# ---- cloud-init, скрипты, службы ----

def test_cloud_init_svezhij_i_soderzhit_fajly_kak_est():
    assert (PAPKA / "cloud-init.yaml").read_text(encoding="utf-8") == SOBR.sobrat(), "python3 infra/ci-runner/sobrat_cloud_init.py"
    d = yaml.safe_load(SOBR.sobrat())
    po_putyam = {f["path"]: f for f in d["write_files"]}
    for imya, prava in SOBR.FAJLY:
        f = po_putyam[f"{SOBR.CEL}/{imya}"]
        assert f["content"] == (PAPKA / imya).read_text(encoding="utf-8") and f["permissions"] == prava
    assert d["runcmd"][0] == ["bash", f"{SOBR.CEL}/ustanovka.sh"]


@pytest.mark.parametrize("skript", ["ci-runner.sh", "ustanovka.sh"])
def test_bash_sintaksis(skript):
    assert subprocess.run(["bash", "-n", str(PAPKA / skript)], capture_output=True).returncode == 0


def test_ustanovka_proveryaet_sha256_rannera():
    t = (PAPKA / "ustanovka.sh").read_text(encoding="utf-8")
    assert "sha256sum -c" in t and "actions-runner-linux-x64-$VERSIYA.tar.gz" in t


def test_ustanovka_pakety_chromium_toj_zhe_versii_playwright():
    """Список пакетов Chromium — из nativeDeps playwright версии PLAYWRIGHT; подняли playwright в package.json — тест красный, список сверить."""
    t = (PAPKA / "ustanovka.sh").read_text(encoding="utf-8")
    versiya = re.search(r"^PLAYWRIGHT=(\S+)$", t, re.M).group(1)
    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    vse = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    assert vse["@playwright/test"].lstrip("^~=") == versiya, "playwright поднят — сверить PW_PAKETY с его nativeDeps ubuntu24.04-x64"
    pakety = re.search(r'^PW_PAKETY="([^"]*)"', t, re.M | re.S).group(1).split()
    for p in ("xvfb", "libnss3", "libgbm1", "libasound2t64", "libatk-bridge2.0-0t64", "fonts-liberation"):
        assert p in pakety, p
    assert "$PW_PAKETY" in t.split("install --no-install-recommends", 1)[1].split("\n\n", 1)[0], "список не попал в apt-get install"


def test_ustanovka_gasit_avtoobnovleniya_do_svoego_apt():
    """Замок apt от автообновлений первых минут после загрузки ронял бы `playwright install-deps` в job."""
    t = (PAPKA / "ustanovka.sh").read_text(encoding="utf-8")
    gasim = t.index("systemctl disable --now apt-daily.timer apt-daily-upgrade.timer")
    assert "mask apt-daily.service apt-daily-upgrade.service unattended-upgrades.service" in t
    assert gasim < t.index('"${APT[@]}" update') and "DPkg::Lock::Timeout=" in t


def test_perezapusk_po_odnoj_zadache_ne_failed():
    zadachi = [{"id": 11, "status": "completed", "conclusion": "failure", "runner_name": "vm-a"},
               {"id": 12, "status": "completed", "conclusion": "failure", "runner_name": "vm-zhivaya"},   # настоящий красный — не трогаем
               {"id": 13, "status": "completed", "conclusion": "success", "runner_name": "vm-a"}]
    assert P.puti_perezapuska("o", "r", P.poteryannye(zadachi, {"vm-a"})) == ["/repos/o/r/actions/jobs/11/rerun"]
    for f in ("README.md", "perezapusk.py", "storozh_vytesneniya.py"):
        assert "rerun --failed`" not in (PAPKA / f).read_text(encoding="utf-8").replace("не `--failed`", ""), f


def test_mashina_zhivyot_ne_dolshe_chasa_i_dolshe_lyuboj_zadachi():
    t = (PAPKA / "ci-runner.service").read_text(encoding="utf-8")
    assert "RuntimeMaxSec=1h" in t.splitlines()
    for wf in ("ci.yml", "memory-audit.yml"):     # то, что уйдёт на свои раннеры (build-*, deploy — остаются на GitHub)
        d = yaml.safe_load((ROOT / ".github" / "workflows" / wf).read_text(encoding="utf-8"))
        for imya, job in d["jobs"].items():
            if "timeout-minutes" in job:
                assert int(job["timeout-minutes"]) < 60, f"{wf}:{imya} timeout-minutes {job['timeout-minutes']} ≥ RuntimeMaxSec"


def test_sluzhba_rannera_vyklyuchaet_mashinu_i_odnorazovaya():
    t = (PAPKA / "ci-runner.service").read_text(encoding="utf-8")
    for st in ("User=runner", "ExecStartPre=+/usr/local/lib/ci-runner/ci-runner.sh podgotovka",
               "ExecStopPost=+/usr/local/lib/ci-runner/ci-runner.sh sdatsya", "Restart=no", "KillSignal=SIGINT"):
        assert st in t.splitlines(), st
    sh = (PAPKA / "ci-runner.sh").read_text(encoding="utf-8")
    assert "run.sh --jitconfig" in sh and "systemctl poweroff" in sh and "vzyato" in sh
