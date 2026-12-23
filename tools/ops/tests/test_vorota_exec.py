"""Z101 Г2: исполнитель ворот `infra/vorota/vorota_exec.py` — выкладка сайта только по решению кнопки, проверки, здоровье, откат, ночь.
Решения делает настоящий бот (`vorota_bot.py`: предложение → «Да») с тестовыми ключами; deploy-remote.sh и /api/health — подставные.
Запуск: `python -m pytest tools/ops/tests/test_vorota_exec.py -q -p no:cacheprovider`."""
import fcntl
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_vorota_bot import B, ZL, gates_allowed, nazhat, soobshchenie, bot, stend  # noqa: E402,F401 — фикстуры
from test_zhivoy_set import VLADELEC, vor, vorota  # noqa: E402,F401

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "infra" / "vorota"))
import vorota_exec as X  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="нужен ssh-keygen")
REPO = "ghcr.io/x/remlab"
A, B2, C = "a" * 40, "b" * 40, "c" * 40
DIGS = {A: "sha256:" + "0a" * 32, B2: "sha256:" + "0b" * 32, C: "sha256:" + "0c" * 32}


@pytest.fixture
def mir(bot, tmp_path):
    db = tmp_path / "db-init"
    db.mkdir()
    (db / "001-x.sql").write_text("create table x();\n")
    k = {"resheniya": str(bot.S / "resheniya" / "sajt"), "vhod_zelenyj": str(bot.S / "vhod" / "zelenyj"), "svoe": str(tmp_path / "exec"),
         "vypusk_dlya_bota": str(bot.S / "vypuski" / "sajt.json"), "uvedomleniya": str(bot.S / "uvedomleniya"),
         "vorota_allowed_signers": str(gates_allowed(bot, tmp_path)), "stend_allowed_signers": bot.k["stend_allowed_signers"],
         "db_init": str(db), "deploy": "/opt/test/deploy-remote.sh", "zamok": str(tmp_path / ".deploy.lock"), "chat_id": VLADELEC,
         "health_url": "https://remont-lab.example/api/health", "obrazy": [REPO]}
    m = {"bot": bot, "k": k, "deploy": [], "health": [], "plohie_deploy": set(), "bolnye": set(), "db": db, "sni": []}

    def run(cmd, **kw):
        assert cmd == [k["deploy"]], cmd
        m["deploy"].append(kw["env"])
        rc = 1 if kw["env"]["APP_VERSION"] in m["plohie_deploy"] else 0
        return subprocess.CompletedProcess(cmd, rc, "шаги deploy-remote\n", "FATAL: БД не поднялась" if rc else "")

    def zdorovye(url, sha):
        m["health"].append(sha)
        return (sha not in m["bolnye"]), f"HTTP {500 if sha in m['bolnye'] else 200}"

    m["son"] = m["sni"].append
    m["isp"] = lambda proba=False: X.Ispolnitel(k, proba=proba, run=run, zdorovye=zdorovye, now=bot.now, pauza=0, son=lambda s: m["son"](s))
    return m


def zelenyj(m, sha, at="2026-12-23T10:00:00Z"):
    d = ZL.zapis(sha, DIGS[sha], f"{REPO}@{DIGS[sha]}", ZL.hesh_db_init(m["db"]), {x: (True, "ok") for x in ZL.OBYAZATELNYE}, at)
    return ZL.podpisat(d, m["bot"].stend["klyuch"], m["bot"].S / "vhod" / "zelenyj")


def soglasie(m, sha, rezhim="seychas", at="2026-12-23T10:00:00Z"):
    zelenyj(m, sha, at)
    soobshchenie(m["bot"], f"/start {rezhim}")
    assert f"версия {sha[:12]}" in m["bot"].api.tolko("sendMessage")[-1]["text"]
    n = nazhat(m["bot"])
    assert m["bot"].api.tolko("editMessageText")[-1]["text"].split("\n\n")[-1].startswith("✅"), "бот не принял"
    m["bot"].chasy["t"] += 10
    return n


def svoe(m, imya):
    p = Path(m["k"]["svoe"]) / imya
    return json.loads(p.read_text()) if p.exists() else None


def uved(m):
    d = Path(m["k"]["uvedomleniya"])
    return [json.loads(p.read_text())["tekst"] for p in sorted(d.glob("*-exec-*.json"))] if d.exists() else []


def vylozheno(m, sha):
    assert svoe(m, "dejstvuyushchij.json")["sha"] == sha
    assert json.loads(Path(m["k"]["vypusk_dlya_bota"]).read_text())["sha"] == sha


def perepodpisat(m, n, **izm):
    p = Path(m["k"]["resheniya"]) / f"{n}.json"
    d = {k: v for k, v in dict(json.loads(p.read_bytes()), **izm).items() if v is not ...}
    b = B.kanon(d)
    p.write_bytes(b)
    Path(str(p) + ".sig").write_bytes(ZL.podpis_bajtov(b, Path(m["bot"].k["klyuch"]), B.NS_SAJT))


# ── сейчас ──

def test_seychas_zdorovye_3_iz_3_i_odin_raz(mir):
    n = soglasie(mir, A)
    assert mir["isp"]().projti() == 0
    assert mir["deploy"] == [dict(X.OKRUZHENIE, HOME=mir["k"]["svoe"], REMLAB_IMAGE=f"{REPO}@{DIGS[A]}", APP_VERSION=A)]
    assert mir["health"] == [A, A, A] and mir["sni"] == [0, 0]
    vylozheno(mir, A)
    assert svoe(mir, "dejstvuyushchij.json")["nonce"] == n and uved(mir)[-1].startswith("✅ Сайт выложен: версия aaaaaaaaaaaa")
    assert mir["isp"]().projti() == 0 and len(mir["deploy"]) == 1, "то же решение второй раз не исполняется"
    assert (Path(mir["k"]["svoe"]) / "nonce.log").read_text() == f"{n} seychas\n"
    soobshchenie(mir["bot"], "/start seychas")
    assert "нечего" in mir["bot"].api.tolko("sendMessage")[-1]["text"], "бот видит выложенное действующим"


def test_uzhe_dejstvuet_ne_vykladyvaet(mir):
    n = soglasie(mir, A)
    mir["isp"]().projti()
    p = Path(mir["k"]["resheniya"]) / f"{n}.json"
    n2 = "e" * 32
    shutil.copy(p, p.with_name(f"{n2}.json"))
    perepodpisat(mir, n2, nonce=n2)                       # другое решение на ту же версию (бот такое не предложит)
    assert mir["isp"]().projti() == 0 and len(mir["deploy"]) == 1 and "уже действует" in uved(mir)[-1]


def test_proval_zdorovya_otkat_na_prezhnij(mir):
    soglasie(mir, A)
    mir["isp"]().projti()
    mir["bolnye"].add(B2)
    soglasie(mir, B2)
    assert mir["isp"]().projti() == 0
    assert [e["APP_VERSION"] for e in mir["deploy"]] == [A, B2, A] and mir["health"][-4:] == [B2, A, A, A]
    d = svoe(mir, "dejstvuyushchij.json")
    assert d["sha"] == A and d["otkat"] is True and d["image"] == f"{REPO}@{DIGS[A]}"
    assert (Path(mir["k"]["svoe"]) / "provalennye.txt").read_text() == B2 + "\n"
    assert "откатил на aaaaaaaaaaaa" in uved(mir)[-1] and "проверка 1/3: HTTP 500" in uved(mir)[-1]
    soglasie(mir, B2)                                    # бот снова предлагает B (действующий — A), но исполнитель не выложит
    assert mir["isp"]().projti() == 0 and len(mir["deploy"]) == 3
    assert "уже проваливалась на проде" in uved(mir)[-1]


def test_proval_deploy_bez_zdorovya_i_otkat_ne_na_provalivshijsya(mir):
    soglasie(mir, A)
    mir["isp"]().projti()
    (Path(mir["k"]["svoe"]) / "provalennye.txt").write_text(A + "\n")      # A когда-то уже проваливался
    mir["plohie_deploy"].add(B2)
    soglasie(mir, B2)
    mir["isp"]().projti()
    assert [e["APP_VERSION"] for e in mir["deploy"]] == [A, B2] and mir["health"] == [A, A, A]
    assert "тоже проваливался — не откатываю" in uved(mir)[-1] and "FATAL: БД не поднялась" in uved(mir)[-1]


def test_otkat_ne_podnyalsya(mir):
    soglasie(mir, A)
    mir["isp"]().projti()
    mir["bolnye"].update({A, B2})
    soglasie(mir, B2)
    mir["isp"]().projti()
    assert set((Path(mir["k"]["svoe"]) / "provalennye.txt").read_text().split()) == {A, B2}
    assert "откат на aaaaaaaaaaaa не поднялся" in uved(mir)[-1]
    assert svoe(mir, "dejstvuyushchij.json")["sha"] == A and "otkat" not in svoe(mir, "dejstvuyushchij.json")


def test_pervyj_vyklad_bez_zapisi_otkatyvat_ne_na_chto(mir):
    mir["bolnye"].add(A)
    soglasie(mir, A)
    mir["isp"]().projti()
    assert len(mir["deploy"]) == 1 and "откатывать не на что" in uved(mir)[-1] and svoe(mir, "dejstvuyushchij.json") is None


# ── отказы ──

@pytest.mark.parametrize("chto,prichina", [
    ("chuzhoj_klyuch", "подпись ворот"),
    ("chat", "не из чата владельца"),
    ("srok", "срок решения истёк"),
    ("dalnij_srok", "дальше 36 ч"),
    ("obraz", "не из разрешённого репозитория"),
    ("lishnee_pole", "поля решения"),
    ("bez_polya", "поля решения"),
    ("zapis_podmenili", "не та, что показал бот"),
    ("db_init", "db/init на сервере"),
    ("deystvie", "не выкладка сайта"),
])
def test_otkazy(mir, chto, prichina, tmp_path):
    n = soglasie(mir, A)
    t = mir["bot"].chasy["t"]
    if chto == "chuzhoj_klyuch":
        p = Path(mir["k"]["resheniya"]) / f"{n}.json"
        Path(str(p) + ".sig").write_bytes(ZL.podpis_bajtov(p.read_bytes(), mir["bot"].stend["klyuch"], B.NS_SAJT))
    elif chto == "chat":
        perepodpisat(mir, n, chat_id=1)
    elif chto == "srok":
        mir["bot"].chasy["t"] = t + 7200
    elif chto == "dalnij_srok":
        perepodpisat(mir, n, srok=int(t) + 40 * 3600)
    elif chto == "obraz":
        mir["k"]["obrazy"] = ["ghcr.io/drugoj/remlab"]
    elif chto == "lishnee_pole":
        perepodpisat(mir, n, kompose="evil.yml")
    elif chto == "bez_polya":
        perepodpisat(mir, n, db_init_sha256=...)
    elif chto == "zapis_podmenili":
        zelenyj(mir, A, at="2026-12-23T23:00:00Z")
    elif chto == "db_init":
        (mir["db"] / "002-drop.sql").write_text("drop table x;\n")
    elif chto == "deystvie":
        perepodpisat(mir, n, deystvie="otkat")
    assert mir["isp"]().projti() == 0
    assert mir["deploy"] == [] and prichina in uved(mir)[-1], uved(mir)
    assert svoe(mir, "dejstvuyushchij.json") is None
    if chto != "db_init":
        assert (Path(mir["k"]["svoe"]) / "nonce.log").read_text() == f"{n} otkaz\n"


# ── ночь ──

def test_nochyu_ozhidaet_i_vykladyvaet_rovno_soglasovannoe(mir):
    soglasie(mir, A, "nochyu")
    assert mir["isp"]().projti() == 0 and mir["deploy"] == []
    assert svoe(mir, "noch/ozhidaet.json")["sha"] == A and "выложу ночью в 02:00 МСК" in uved(mir)[-1]
    zelenyj(mir, B2, at="2026-12-23T11:00:00Z")          # новее, но не согласовано — ночью не уходит
    assert mir["isp"]().noch() == 0
    assert [e["APP_VERSION"] for e in mir["deploy"]] == [A] and svoe(mir, "noch/ozhidaet.json") is None
    vylozheno(mir, A)
    assert mir["isp"]().noch() == 0 and len(mir["deploy"]) == 1


def test_novoe_nochnoe_zamenyaet_i_vyklad_novee_gasit(mir):
    soglasie(mir, A, "nochyu")
    mir["isp"]().projti()
    soglasie(mir, B2, "nochyu", at="2026-12-23T11:00:00Z")
    mir["isp"]().projti()
    assert svoe(mir, "noch/ozhidaet.json")["sha"] == B2 and any("заменено новым" in u for u in uved(mir))
    soglasie(mir, C, "seychas", at="2026-12-23T12:00:00Z")
    mir["isp"]().projti()
    vylozheno(mir, C)
    assert svoe(mir, "noch/ozhidaet.json") is None and "погашено: выложена более новая" in uved(mir)[-1]
    assert mir["isp"]().noch() == 0 and [e["APP_VERSION"] for e in mir["deploy"]] == [C]


def test_noch_pereproveryaet_v_02(mir):
    soglasie(mir, A, "nochyu")
    mir["isp"]().projti()
    (Path(mir["k"]["svoe"]) / "provalennye.txt").write_text(A + "\n")
    assert mir["isp"]().noch() == 0 and mir["deploy"] == [] and "Ночная выкладка aaaaaaaaaaaa не сделана" in uved(mir)[-1]


# ── проба, замок, конфиг, здоровье ──

def test_proba_nichego_ne_pishet_i_ne_vykladyvaet(mir):
    soglasie(mir, A)
    s = mir["isp"](proba=True)
    assert s.projti() == 0 and mir["deploy"] == [] and mir["health"] == []
    assert not Path(mir["k"]["svoe"]).exists() and uved(mir) == [] and not Path(mir["k"]["zamok"]).exists()
    assert s.soobshcheno and "Сайт выложен" in s.soobshcheno[-1]


def test_zhdet_zamok_vykladki(mir):
    soglasie(mir, A)
    f = open(mir["k"]["zamok"], "a")
    fcntl.flock(f, fcntl.LOCK_EX)
    mir["son"] = lambda s: (mir["sni"].append(("zhdal", s)), f.close())       # первый сон — замок занят; потом его отпускаем
    assert mir["isp"]().projti() == 0
    assert mir["sni"] == [("zhdal", 5), ("zhdal", 0), ("zhdal", 0)] and len(mir["deploy"]) == 1


def test_konfig(mir, tmp_path, monkeypatch):
    k = tmp_path / "exec.json"
    k.write_text(json.dumps(mir["k"]))
    k.chmod(0o644)
    assert X.konfig_chitat(str(k))["obrazy"] == [REPO]
    for izm, ozh in (({"health_url": "http://x/api/health"}, "health_url"), ({"obrazy": []}, "obrazy"), ({"obrazy": ["X Y"]}, "obrazy"),
                     ({"deploy": "deploy-remote.sh"}, "deploy"), ({"chat_id": "1"}, "chat_id")):
        k.write_text(json.dumps(dict(mir["k"], **izm)))
        with pytest.raises(X.Sboj, match=ozh):
            X.konfig_chitat(str(k))
    k.write_text(json.dumps(mir["k"]))
    k.chmod(0o666)
    monkeypatch.setattr(X, "KONFIG", str(k))
    assert X.main([]) == 1
    assert X.main(["proba"]) == 1


def test_konfig_po_umolchaniyu():
    assert X.KONFIG == "/etc/remlab-vorota/exec.json" and X.SROK_MAKS == 36 * 3600


def test_zdorovye_http(monkeypatch):
    class Otv(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(X.urllib.request, "urlopen", lambda url, timeout: Otv(json.dumps({"ok": True, "version": A}).encode()))
    assert X.zdorovye_http("https://h/api/health", A)[0] is True
    assert X.zdorovye_http("https://h/api/health", B2) == (False, "HTTP 200, version aaaaaaaaaaaa")

    def nel(url, timeout):
        raise OSError("нет сети")

    monkeypatch.setattr(X.urllib.request, "urlopen", nel)
    assert X.zdorovye_http("https://h/api/health", A) == (False, "OSError")
