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


# --- пробы r8 (приёмка 7c321f3a2, priemka-r8-ustanovka.md): P2–P10 — сверх авторских ---
def plan_bez_zagolovka(t):
    for zag in ("Команды шагов 4–10 (печать, ничего не выполнено):\n", "Команды шагов 4–8 (печать, ничего не выполнено):\n"):
        if zag in t:
            return t.split(zag, 1)[1].rsplit("\nИтог", 1)[0]
    raise AssertionError("нет заголовка плана")


def test_P2_plan_posle_podstanovki_razbiraetsya_bash(tmp_path, chisto):
    k = klyuch(tmp_path)
    z = zapis_podpisannaya(tmp_path, k)
    rc, t = zapusk("--stend-pub", f"{k}.pub", "--zapis", str(z), "--sha", SHA, "--digest", DIG)
    f = tmp_path / "plan.sh"
    f.write_text(plan_bez_zagolovka(t).replace("S=<SHA из итога бота>", "S=x"))      # шаг 10: значение известно только после кнопки
    r = subprocess.run(["bash", "-n", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_P3_shag5_JSON_razbiraetsya_i_vorota_ego_chitayut(tmp_path, chisto):
    k = klyuch(tmp_path)
    rc, t = zapusk("--stend-pub", f"{k}.pub", "--sha", SHA, "--digest", DIG)
    stroka = next(s for s in t.splitlines() if s.startswith("R=$(printf "))
    r = subprocess.run(["bash", "-c", stroka + '; printf "%s" "$R"'], capture_output=True, text=True)
    d = json.loads(r.stdout)
    assert d["sha"] == SHA and d["digest"] == DIG and d["image"] == f"{U.OBRAZ}@{DIG}" and isinstance(d["at"], int)
    assert set(d) == {"sha", "digest", "image", "at"}


def test_P4_token_variant_B_kak_v_ostalos(chisto):
    rc, t = zapusk()
    ozhid = ("ssh common@192.168.0.45 'cat ~/.config/remlab-push-bot/token' | ssh root@89.167.127.0 "
             "'install -o remlab-vorota -g remlab-vorota -m 400 /dev/stdin /etc/remlab-vorota/bot-token'")
    assert ozhid in t


def test_P5_token_ne_otkryvaetsya_dazhe_pri_600(tmp_path, chisto, monkeypatch):
    p = token(tmp_path, rezhim=0o600)
    otkryto = []
    import builtins
    nast = builtins.open
    monkeypatch.setattr(builtins, "open", lambda f, *a, **kw: (otkryto.append(str(f)), nast(f, *a, **kw))[1])
    nast_rb = U.Path.read_bytes
    monkeypatch.setattr(U.Path, "read_bytes", lambda self: (otkryto.append(str(self)), nast_rb(self))[1])
    nast_rt = U.Path.read_text
    monkeypatch.setattr(U.Path, "read_text", lambda self, *a, **kw: (otkryto.append(str(self)), nast_rt(self, *a, **kw))[1])
    rc, t = zapusk("--token-fajl", str(p))
    assert not [x for x in otkryto if str(p) in x], otkryto
    assert "✅ токен" in t


def test_P6_proba_ne_zovyot_ssh_sudo_scp_curl(tmp_path, chisto, monkeypatch):
    k = klyuch(tmp_path)
    z = zapis_podpisannaya(tmp_path, k)
    zvali = []
    nast = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda c, *a, **kw: (zvali.append(list(c)[0]), nast(c, *a, **kw))[1])
    rc, t = zapusk("--stend-pub", f"{k}.pub", "--zapis", str(z), "--sha", SHA, "--digest", DIG, "--token-fajl", str(token(tmp_path)))
    assert set(zvali) <= {"git", "sha256sum", "ssh-keygen"}, zvali      # ssh-keygen -Y — только локальная проверка подписи
    for ch in ("ssh", "scp", "sudo", "curl"):
        assert ch not in zvali


def test_P7_shag5_kladyot_i_vypusk_dlya_bota_toj_zhe_zapisyu(chisto):
    rc, t = zapusk("--sha", SHA, "--digest", DIG)
    assert 'install -o remlab-vorota-exec -g remlab-vorota -m 640 /dev/stdin /var/lib/remlab-vorota/vypuski/sajt.json' in t
    assert 'install -o remlab-vorota-exec -g remlab-vorota-exec -m 600 /dev/stdin /var/lib/remlab-vorota-exec/dejstvuyushchij.json' in t


def test_P9_gryaznaya_kopiya_odna_daet_krasnoe(tmp_path, monkeypatch):
    """всё остальное в порядке — только грязная копия: должен быть ❗ и код 1 (у автора rc==1 держит и отсутствие --stend-pub)"""
    k = klyuch(tmp_path)
    nast = U.git
    monkeypatch.setattr(U, "git", lambda *a: " M x" if a[:1] == ("status",) else nast(*a))
    rc, t = zapusk("--stend-pub", f"{k}.pub", "--sha", SHA, "--digest", DIG, "--token-fajl", str(token(tmp_path)))
    assert rc == 1 and t.count("\n  ❗") == 1 and "НЕ чистая" in t and "Итог: ❗ 1" in t


def test_P10_unit_s_papkoj_vne_plana_krasnyj(tmp_path, chisto, monkeypatch):
    k = klyuch(tmp_path)
    nast = U.sozdayot_plan
    monkeypatch.setattr(U, "sozdayot_plan", lambda: {x for x in nast() if x != "/var/lib/remlab-vorota"})
    rc, t = zapusk("--stend-pub", f"{k}.pub", "--sha", SHA, "--digest", DIG, "--token-fajl", str(token(tmp_path)))
    assert rc == 1 and "ReadWritePaths /var/lib/remlab-vorota — эту папку план не создаёт" in t


def test_P8_adresa_i_puti_kak_v_ostalos(chisto):
    rc, t = zapusk()
    assert "root@89.167.127.0" in t and "common@192.168.0.45" in t
    assert "sudo cat /mnt/test-sreda/stend/state/zelenyj/$H.json | ssh root@89.167.127.0" in t
    assert "--digest sha256:$H --sha " in t and "--allowed-signers /etc/remlab-vorota/stend_allowed_signers" in t
    assert "useradd --system --no-create-home --shell /usr/sbin/nologin -G docker,remlab-vorota remlab-vorota-exec" in t


# --- P1 r8: sha из тела записи стенда идёт в команду для root-оболочки — только 40 hex и в кавычках ---
@pytest.mark.parametrize("plohoj", ["a;touch /tmp/PWNED;#", "a" * 40 + "\n", "A" * 40, "a" * 39, 12345, None, "$(id)"])
def test_P1_sha_zapisi_ne_40_hex_ne_podstavlyaetsya(tmp_path, chisto, plohoj):
    h = "d" * 64
    p = tmp_path / f"{h}.json"
    p.write_text(json.dumps({"sha": plohoj}))
    (tmp_path / f"{h}.json.sig").write_bytes(b"x")
    k = klyuch(tmp_path)
    rc, t = zapusk("--stend-pub", f"{k}.pub", "--zapis", str(p))
    plan_ = plan_bez_zagolovka(t)
    assert rc == 1 and "PWNED" not in plan_ and "$(id)" not in plan_ and "sha не 40 hex — в шаг 7 не подставлен" in t
    assert "--sha '<SHA записи стенда>'" in plan_


def test_P1_sha_v_komande_v_kavychkah(monkeypatch):
    """Даже если значение мимо проверки дойдёт до plan(), оболочка получит его одним словом."""
    stroka = next(s for s in U.plan("c" * 40, [], None, "d" * 64, "a;touch /tmp/PWNED;#", None).splitlines() if "--sha " in s)
    assert "--sha 'a;touch /tmp/PWNED;#'" in stroka


@pytest.mark.parametrize("sha,dig", [("a" * 40 + "\n", DIG), (SHA, DIG + "\n")])
def test_reliz_s_perevodom_stroki_ne_goden(chisto, sha, dig):
    rc, t = zapusk("--sha", sha, "--digest", dig)
    assert rc == 1 and "нужны --sha (40 hex)" in t and '"sha":"<SHA>"' in t


def test_U4_shag_10_sveryaet_dejstvuyushchij_s_vypuskom_bota(chisto):
    rc, t = zapusk()
    st = t.splitlines()
    cmp_ = f"cmp {U.VX}/dejstvuyushchij.json {U.V}/vypuski/sajt.json"
    i = next(n for n, s in enumerate(st) if s.startswith(cmp_))
    assert st.index("# Шаг 10 — после итога «✅ Сайт выложен»; на Hetzner, root:") < i < next(n for n, s in enumerate(st) if "vorota_storozh.py proba" in s)
