"""Z101 шаги 4–8: `infra/vorota/ustanovka_hetzner.py --proba` — печать команд и проверки входа без действий."""
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "infra" / "vorota"))
sys.path.insert(0, str(ROOT / "infra" / "test-env"))
import ustanovka_hetzner as U  # noqa: E402
import zelenyj as ZL  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="нужен ssh-keygen")
SHA = "a" * 40
DIG = "sha256:" + "b" * 64


@pytest.fixture
def chisto(monkeypatch):
    """Копия считается чистой (тест не зависит от правок в рабочей копии), остальной git — настоящий."""
    nast = U.git
    monkeypatch.setattr(U, "git", lambda *a: "" if a[:1] == ("status",) else nast(*a))


def klyuch(tmp_path, imya="st", komment=ZL.PRINCIPAL):
    k = tmp_path / imya
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", komment, "-f", str(k)], check=True)
    return k


def zapusk(*a):
    out = io.StringIO()
    rc = U.main(["--proba", *a], out=out)
    return rc, out.getvalue()


def token(tmp_path, dlina=46, rezhim=0o200):
    t = tmp_path / "token"
    t.write_text(("123456789:CANARY" + "x" * 300)[:dlina - 1] + "\n")      # ровно dlina байт
    t.chmod(rezhim)                          # 200: прочитать нельзя — если скрипт откроет файл, будет PermissionError
    return t


def test_bez_proby_otkaz():
    assert U.main([], out=io.StringIO()) == 2


def test_polnyj_vhod_zelenyj_i_tolko_pechat(tmp_path, chisto, monkeypatch):
    k = klyuch(tmp_path)
    zvali = []
    nast = subprocess.run
    monkeypatch.setattr(U.subprocess, "run", lambda c, *a, **kw: (zvali.append(c[0]), nast(c, *a, **kw))[1])
    rc, t = zapusk("--stend-pub", f"{k}.pub", "--sha", SHA, "--digest", DIG, "--token-fajl", str(token(tmp_path)))
    assert rc == 0, t
    assert "❗" not in t and "Итог: вход в порядке" in t and "CANARY" not in t
    assert set(zvali) <= {"git", "sha256sum"}, zvali                  # ни ssh, ни scp, ни sudo — только печать
    for shag in ("Шаг 4", "Шаг 5", "Шаг 6", "Шаг 7", "Шаг 8"):
        assert f"# {shag}" in t
    pub = " ".join(Path(f"{k}.pub").read_text().split()[:2])
    assert f'remlab-test-stend namespaces="{ZL.NAMESPACE},{ZL.NAMESPACE_TRY}" {pub}' in t
    assert f'"sha":"{SHA}","digest":"{DIG}","image":"{U.OBRAZ}@{DIG}"' in t
    assert "systemctl enable --now " + " ".join(U.VKLYUCHIT) in t and "remlab-vorota-storozh.timer" not in t.split("systemctl enable --now")[1].split("\n")[0]


def test_konfigi_v_pechati_te_zhe_i_prinyaty_vorotami(chisto):
    rc, t = zapusk()
    for imya, d in (("bot.json", U.BOT_JSON), ("exec.json", U.EXEC_JSON)):
        stroka = next(s for s in t.splitlines() if s.endswith(f"/etc/remlab-vorota/{imya}") and s.startswith("printf"))
        assert json.loads(shlex.split(stroka)[2]) == d
        assert f"✅ {imya}: разбор ворот принял" in t


def test_konfig_s_putyom_vne_plana_i_plohoj_konfig(chisto, monkeypatch):
    monkeypatch.setitem(U.EXEC_JSON, "svoe", "/srv/drugoe")
    monkeypatch.setitem(U.BOT_JSON, "github", "ne repo")
    rc, t = zapusk()
    assert rc == 1 and "❗ exec.json: svoe = /srv/drugoe — путь план не создаёт" in t and "❗ bot.json: github" in t


def test_yunity_s_chuzhim_polzovatelem(chisto, monkeypatch):
    monkeypatch.setattr(U, "POLZOVATELI", ("remlab-vorota",))
    rc, t = zapusk()
    assert rc == 1 and "User=remlab-vorota-exec — такого пользователя план не создаёт" in t


def test_gryaznaya_kopiya(monkeypatch):
    nast = U.git
    monkeypatch.setattr(U, "git", lambda *a: " M infra/vorota/vorota_bot.py" if a[:1] == ("status",) else nast(*a))
    rc, t = zapusk()
    assert rc == 1 and "НЕ чистая" in t


@pytest.mark.parametrize("telo", ["ssh-rsa AAAAB3NzaC1yc2E x", "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5" + "A" * 48 + " remlab-test-stend\nssh-ed25519 AAAA", "мусор"])
def test_plohoj_klyuch_stenda(tmp_path, chisto, telo):
    p = tmp_path / "k.pub"
    p.write_text(telo)
    rc, t = zapusk("--stend-pub", str(p))
    assert rc == 1 and "--stend-pub: не одна строка" in t


def test_net_klyucha_stenda(chisto):
    rc, t = zapusk()
    assert rc == 1 and "нет --stend-pub" in t and "<ssh-ed25519 AAAA… из шага 1>" in t


@pytest.mark.parametrize("dlina,rezhim,chto", [(46, 0o644, "шире 600"), (46, 0o640, "0o640 — шире 600"), (5, 0o600, "длина 5"), (200, 0o600, "длина 200")])
def test_token_proverka_bez_chteniya(tmp_path, chisto, dlina, rezhim, chto):
    rc, t = zapusk("--token-fajl", str(token(tmp_path, dlina, rezhim)))
    assert chto in t and "CANARY" not in t


def test_token_ssylka(tmp_path, chisto):
    s = tmp_path / "ssylka"
    s.symlink_to(token(tmp_path, rezhim=0o600))
    rc, t = zapusk("--token-fajl", str(s))
    assert "токен: не обычный файл" in t


@pytest.mark.parametrize("sha,dig", [("x" * 40, DIG), (SHA, "b" * 64), (SHA, None)])
def test_plohoj_reliz(chisto, sha, dig):
    a = ["--sha", sha] + (["--digest", dig] if dig else [])
    rc, t = zapusk(*a)
    assert rc == 1 and "нужны --sha (40 hex) и --digest" in t


def zapis_podpisannaya(tmp_path, k):
    os.chmod(k, 0o600)
    d = ZL.zapis(SHA, DIG, f"{U.OBRAZ}@{DIG}", "c" * 64, {x: (True, "ok") for x in ZL.OBYAZATELNYE}, "2026-12-24T00:00:00Z")
    return ZL.podpisat(d, k, tmp_path / "zelenyj")


def test_zapis_stenda_prinyata_i_podstavlena(tmp_path, chisto):
    k = klyuch(tmp_path)
    z = zapis_podpisannaya(tmp_path, k)
    rc, t = zapusk("--stend-pub", f"{k}.pub", "--zapis", str(z))
    assert "✅ запись стенда: подпись ключом стенда, зелёная" in t
    assert f"H={'b' * 64}" in t and f"--sha {SHA}" in t


def test_zapis_chuzhim_klyuchom_ili_isporchena(tmp_path, chisto):
    k, drugoj = klyuch(tmp_path), klyuch(tmp_path, "drugoj")
    z = zapis_podpisannaya(tmp_path, drugoj)
    rc, t = zapusk("--stend-pub", f"{k}.pub", "--zapis", str(z))
    assert rc == 1 and "запись стенда не принята бы воротами: подпись не принята" in t
    (tmp_path / "x").mkdir()
    z2 = zapis_podpisannaya(tmp_path / "x", k)
    z2.write_bytes(z2.read_bytes().replace(b'"zelenyj":true', b'"zelenyj":false'))
    rc, t = zapusk("--stend-pub", f"{k}.pub", "--zapis", str(z2))
    assert rc == 1 and "не принята бы воротами" in t


def test_zapis_ne_dostupna(tmp_path, chisto):
    k = klyuch(tmp_path)
    rc, t = zapusk("--stend-pub", f"{k}.pub", "--zapis", str(tmp_path / ("d" * 64 + ".json")))
    assert rc == 1 and "сперва копия через sudo" in t and f"H={'d' * 64}" in t


def test_shag_10_storozh_tolko_posle_proby(chisto):
    rc, t = zapusk()
    assert "# Шаг 9" in t and "/vylozhit_seychas" in t
    vkl = [s for s in t.splitlines() if "systemctl enable --now remlab-vorota-storozh.timer" in s]
    assert vkl == [f"sudo -u remlab-vorota-exec python3 -I {U.OPT}/infra/vorota/vorota_storozh.py proba && systemctl enable --now remlab-vorota-storozh.timer"]
    assert t.index("# Шаг 10") < t.index(vkl[0]) and "storozh" not in t[:t.index("# Шаг 10")].split("systemctl enable --now")[-1].split("\n")[0]


def test_pechat_ne_soderzhit_sekretov_i_hosty_tolko_svoi(chisto):
    rc, t = zapusk()
    hosty = set(re.findall(r"\b\w+@[\d.]+", t))
    assert hosty <= {U.HETZNER, U.COMMON}, hosty
    assert "cat ~/.config/remlab-push-bot/token' | ssh" in t                # токен — только трубой, не на экран
