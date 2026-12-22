"""Z101 · Б2: конфиги `infra/server/hardening/` (fail2ban на оба порта ssh, потолок журнала) и их проверка `tools/ops/hardening_conf_check.py`.
Зачем: файл уходит на прод руками директора ночью; ошибка в нём — либо бан своих (затёрт белый список), либо снова открытый порт 22, либо переполненный диск.
Запуск: python3 -m pytest tools/ops/tests/test_hardening_conf_check.py"""
from __future__ import annotations

import importlib.util
import os
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("hardening_conf_check", ROOT / "tools" / "ops" / "hardening_conf_check.py")
hc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hc)

JAIL_OK = hc.JAIL.read_text(encoding="utf-8")
JD_OK = hc.JOURNALD.read_text(encoding="utf-8")


def jail(tmp_path: Path, text: str) -> list[str]:
    p = tmp_path / "remlab-sshd.local"
    p.write_text(text, encoding="utf-8")
    return hc.check_jail(p)


def jd(tmp_path: Path, text: str) -> list[str]:
    p = tmp_path / "50-remlab-limit.conf"
    p.write_text(text, encoding="utf-8")
    return hc.check_journald(p)


def test_nastoyaschie_faily_chisty():
    assert hc.check_all() == []


def test_cli_vyhod_0():
    r = subprocess.run(["python3", "-I", str(ROOT / "tools" / "ops" / "hardening_conf_check.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "ok" in r.stdout


def test_razbor_edinic():
    assert hc.seconds("10m") == 600 and hc.seconds("1h") == 3600 and hc.seconds("1w") == 604800 and hc.seconds("1month") == 2592000
    assert hc.seconds("30") == 30 and hc.seconds("x") is None and hc.seconds("5parsek") is None
    assert hc.size("400M") == 400 << 20 and hc.size("2G") == 2 << 30 and hc.size("1024") == 1024 and hc.size("мало") is None


# ── fail2ban ──

@pytest.mark.parametrize("old,new,frag", [
    ("port      = 22,22222", "port      = 22222", "port должен быть ровно 22 и 22222"),
    ("port      = 22,22222", "port      = 22", "port должен быть ровно 22 и 22222"),
    ("port      = 22,22222", "port      = 22,22222,80", "port должен быть ровно 22 и 22222"),
    ("enabled   = true", "enabled   = false", "enabled не true"),
    ("maxretry  = 3", "maxretry  = 50", "maxretry 50 вне 1…5"),
    ("maxretry  = 3", "maxretry  = много", "maxretry не число"),
    ("findtime  = 10m", "findtime  = 5s", "findtime"),
    ("bantime   = 1h", "bantime   = 1m", "bantime не задан или меньше часа"),
    ("bantime.increment = true", "bantime.increment = false", "bantime.increment"),
    ("bantime.maxtime   = 1w", "bantime.maxtime   = 1y", "bantime.maxtime"),
    ("bantime.maxtime   = 1w", "bantime.maxtime   = 10m", "bantime.maxtime"),
])
def test_jail_ploxoe_znachenie(tmp_path, old, new, frag):
    assert old in JAIL_OK
    bad = jail(tmp_path, JAIL_OK.replace(old, new))
    assert any(frag in b for b in bad), bad


@pytest.mark.parametrize("key", ["ignoreip = 127.0.0.1/8", "filter = sshd-evil", "backend = polling", "banaction = nftables-allports", "logpath = /var/log/x"])
def test_jail_zapreshchennye_klyuchi(tmp_path, key):
    bad = jail(tmp_path, JAIL_OK.rstrip("\n") + "\n" + key + "\n")
    assert any(key.split()[0] in b and "задавать нельзя" in b for b in bad), bad


def test_jail_ignoreip_v_nashem_fajle_net():
    """Белый список — только на сервере: в файле репо ключа нет даже в комментарии-значении."""
    for line in JAIL_OK.splitlines():
        assert not line.strip().lower().startswith("ignoreip"), line


def test_jail_default_i_chuzhie_sektsii(tmp_path):
    assert any("[DEFAULT]" in b for b in jail(tmp_path, "[DEFAULT]\nbantime = 1d\n" + JAIL_OK))
    assert any("ровно одна секция" in b for b in jail(tmp_path, JAIL_OK + "\n[recidive]\nenabled = true\n"))
    assert any("ровно одна секция" in b for b in jail(tmp_path, "# пусто\n"))


def test_jail_ne_chitaetsya(tmp_path):
    assert any("не читается" in b for b in jail(tmp_path, "порт без секции = 22\n"))
    assert any("не читается" in b for b in hc.check_jail(tmp_path / "net-takogo"))


# ── journald ──

@pytest.mark.parametrize("old,new,frag", [
    ("SystemMaxUse=400M", "SystemMaxUse=20G", "SystemMaxUse"),
    ("SystemMaxUse=400M", "SystemMaxUse=10M", "SystemMaxUse"),
    ("SystemKeepFree=2G", "SystemKeepFree=100M", "SystemKeepFree"),
    ("SystemMaxFileSize=40M", "SystemMaxFileSize=900M", "SystemMaxFileSize"),
    ("MaxRetentionSec=1month", "MaxRetentionSec=1s", "MaxRetentionSec"),
    ("MaxRetentionSec=1month", "MaxRetentionSec=вечно", "MaxRetentionSec"),
    ("RuntimeMaxUse=100M", "RuntimeMaxUse=2G", "RuntimeMaxUse"),
])
def test_journald_plohoe_znachenie(tmp_path, old, new, frag):
    assert old in JD_OK
    bad = jd(tmp_path, JD_OK.replace(old, new))
    assert any(frag in b for b in bad), bad


@pytest.mark.parametrize("key", ["SystemMaxUse", "SystemKeepFree", "SystemMaxFileSize", "MaxRetentionSec", "RuntimeMaxUse"])
def test_journald_net_klyucha(tmp_path, key):
    text = "\n".join(l for l in JD_OK.splitlines() if not l.startswith(key + "="))
    assert any(key in b for b in jd(tmp_path, text)), key


@pytest.mark.parametrize("val", ["none", "volatile"])
def test_journald_storage_ne_menyat(tmp_path, val):
    assert any("Storage" in b for b in jd(tmp_path, JD_OK + f"Storage={val}\n"))


def test_journald_chuzhaya_sektsiya(tmp_path):
    assert any("ровно одна секция" in b for b in jd(tmp_path, "[Other]\nSystemMaxUse=400M\n"))


# ── серверный скрипт: только чтение ──

SH = ROOT / "infra" / "server" / "hardening" / "proverka-servera.sh"


def test_proverka_servera_sintaksis_i_bit():
    assert subprocess.run(["bash", "-n", str(SH)], capture_output=True).returncode == 0
    assert os.stat(SH).st_mode & stat.S_IXUSR, "нет бита исполнения (scp его снимает — урок keep-file-modes)"


def test_proverka_servera_nichego_ne_menyaet():
    """Скрипт читает: ни одной команды записи на сервере, кроме файла снимка по заданному пути."""
    text = SH.read_text(encoding="utf-8")
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    for bad in ("systemctl", "fail2ban-client set", "fail2ban-client reload", "fail2ban-client unban", "fail2ban-client banip", "iptables -A", "iptables -D", "iptables -I",
                "rm ", "mv ", "sed -i", "vacuum", "restart", "reload", "kill"):
        assert bad not in code, bad


def test_proverka_servera_snimok_ne_perezapisyvaet(tmp_path):
    f = tmp_path / "snimok.txt"
    f.write_text("старый\n", encoding="utf-8")
    r = subprocess.run(["bash", str(SH), "snimok", str(f)], capture_output=True, text=True)
    assert r.returncode == 2 and "уже есть" in r.stdout
    assert f.read_text(encoding="utf-8") == "старый\n"
    r = subprocess.run(["bash", str(SH), "posle", str(tmp_path / "net.txt")], capture_output=True, text=True)
    assert r.returncode == 2
    assert subprocess.run(["bash", str(SH), "ерунда"], capture_output=True, text=True).returncode == 2
