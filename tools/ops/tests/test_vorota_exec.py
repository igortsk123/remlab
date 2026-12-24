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


# ── приёмка r5 (23.12): сбои не роняют проход (С1), порядок по времени (С2), таймаут юнита (С4), версия — 40 hex (З1), Т1–Т4 ──

def isp_s(m, run):
    return X.Ispolnitel(m["k"], run=run, zdorovye=lambda u, s: (True, "HTTP 200"), now=m["bot"].now, pauza=0, son=lambda s: None)


def provalennye(m):
    p = Path(m["k"]["svoe"]) / "provalennye.txt"
    return p.read_text().split() if p.exists() else []


def test_dva_seychas_vykladyvaetsya_novoe_odin_raz(mir):
    n1 = soglasie(mir, A)                          # старое (раньше по времени)
    n2 = soglasie(mir, B2)                         # новое
    assert mir["isp"]().projti() == 0
    assert [e["APP_VERSION"] for e in mir["deploy"]] == [B2], "выкладывается только последнее по времени подписи"
    vylozheno(mir, B2)
    log = (Path(mir["k"]["svoe"]) / "nonce.log").read_text()
    assert f"{n1} zameneno\n" in log and f"{n2} seychas\n" in log and any("заменено более новым" in u for u in uved(mir))


@pytest.mark.parametrize("i", range(6))           # имя файла решения = случайный nonce: порядок файлов не должен влиять
def test_poryadok_po_vremeni_a_ne_po_imeni(mir, i):
    soglasie(mir, A)
    soglasie(mir, B2)
    mir["isp"]().projti()
    vylozheno(mir, B2)


def test_staroe_reshenie_ne_otkatyvaet_novoe(mir, tmp_path):
    n1 = soglasie(mir, A)
    papka = Path(mir["k"]["resheniya"])
    for x in (f"{n1}.json", f"{n1}.json.sig"):     # старое решение «задержалось в доставке»
        (papka / x).rename(tmp_path / x)
    soglasie(mir, B2)
    mir["isp"]().projti()
    vylozheno(mir, B2)
    for x in (f"{n1}.json", f"{n1}.json.sig"):
        (tmp_path / x).rename(papka / x)
    assert mir["isp"]().projti() == 0
    assert [e["APP_VERSION"] for e in mir["deploy"]] == [B2] and "старее действующего релиза" in uved(mir)[-1]
    vylozheno(mir, B2)


def test_staroe_nochnoe_ne_zamenyaet_novoe(mir, tmp_path):
    n1 = soglasie(mir, A, "nochyu")
    papka = Path(mir["k"]["resheniya"])
    for x in (f"{n1}.json", f"{n1}.json.sig"):
        (papka / x).rename(tmp_path / x)
    soglasie(mir, B2, "nochyu")
    mir["isp"]().projti()
    for x in (f"{n1}.json", f"{n1}.json.sig"):
        (tmp_path / x).rename(papka / x)
    mir["isp"]().projti()
    assert svoe(mir, "noch/ozhidaet.json")["sha"] == B2 and "старее уже отложенного" in uved(mir)[-1]


def test_vremya_resheniya_chislo(mir):
    n = soglasie(mir, A)
    perepodpisat(mir, n, at="2026-12-23")
    assert mir["isp"]().projti() == 0 and mir["deploy"] == [] and "время решения не число" in uved(mir)[-1]


def test_deploy_zavis_otkat_na_prezhnij(mir):
    soglasie(mir, A)
    mir["isp"]().projti()
    soglasie(mir, B2)

    def run(cmd, **kw):
        mir["deploy"].append(kw["env"]["APP_VERSION"])
        if kw["env"]["APP_VERSION"] == B2:
            raise subprocess.TimeoutExpired(cmd, X.DEPLOY_S)
        return subprocess.CompletedProcess(cmd, 0, "", "")
    assert isp_s(mir, run).projti() == 0
    assert mir["deploy"][-2:] == [B2, A] and provalennye(mir) == [B2]
    vylozheno(mir, A)
    assert "завис дольше 30 мин" in uved(mir)[-1] and "откатил на aaaaaaaaaaaa" in uved(mir)[-1] and uved(mir)[-1].startswith("❗")


@pytest.mark.parametrize("osh", [FileNotFoundError, PermissionError])
def test_deploy_ne_zapuskaetsya_prod_ne_tronut(mir, osh):
    soglasie(mir, A)
    mir["isp"]().projti()
    soglasie(mir, B2)

    def run(cmd, **kw):
        raise osh(cmd[0])
    assert isp_s(mir, run).projti() == 0
    vylozheno(mir, A)
    assert provalennye(mir) == [], "процесс не стартовал — версия не «провалившаяся»"
    assert uved(mir)[-1].startswith("❗ Выкладка bbbbbbbbbbbb не начата: deploy-remote.sh не запускается")


def test_otkat_ne_zapuskaetsya(mir):
    soglasie(mir, A)
    mir["isp"]().projti()
    soglasie(mir, B2)
    mir["bolnye"].add(B2)
    vyzov = {"n": 0}

    def run(cmd, **kw):
        vyzov["n"] += 1
        if vyzov["n"] > 1:
            raise PermissionError(cmd[0])
        return subprocess.CompletedProcess(cmd, 0, "", "")
    s = X.Ispolnitel(mir["k"], run=run, zdorovye=lambda u, sha: (sha != B2, "HTTP 500"), now=mir["bot"].now, pauza=0, son=lambda x: None)
    assert s.projti() == 0
    assert uved(mir)[-1].startswith("❗❗") and "откат на aaaaaaaaaaaa не запустился" in uved(mir)[-1]


def test_neozhidannyj_sboj_ne_ronyaet_prohod(mir):
    soglasie(mir, A)

    def run(cmd, **kw):
        raise RuntimeError("что-то странное")
    assert isp_s(mir, run).projti() == 0
    assert "сбой исполнителя (RuntimeError" in uved(mir)[-1] and uved(mir)[-1].startswith("❗")


def test_zamok_zanyat_vladelcu_skazano(mir, monkeypatch):
    soglasie(mir, A)
    lk = open(mir["k"]["zamok"], "a")
    fcntl.flock(lk, fcntl.LOCK_EX)
    t = {"v": 0.0}

    def mono():
        t["v"] += 400
        return t["v"]
    monkeypatch.setattr(X.time, "monotonic", mono)
    try:
        assert mir["isp"]().projti() == 0
    finally:
        lk.close()
    assert mir["deploy"] == [] and uved(mir)[-1].startswith("❗ Выкладка aaaaaaaaaaaa не начата: замок выкладки занят дольше 15 минут")


def test_noch_sboj_deploy_skazano(mir):
    soglasie(mir, A, "nochyu")
    mir["isp"]().projti()

    def run(cmd, **kw):
        raise FileNotFoundError(cmd[0])
    assert isp_s(mir, run).noch() == 0
    assert uved(mir)[-1].startswith("❗ Ночная выкладка aaaaaaaaaaaa не начата")


def test_versiya_ne_hex_v_deploy_ne_popadaet(mir):
    bad = "x; touch /tmp/pwn #"
    dig = DIGS[A]
    z = {"vid": ZL.VID, "zelenyj": True, "sha": bad, "digest": dig, "image": f"{REPO}@{dig}", "db_init_sha256": ZL.hesh_db_init(mir["db"]),
         "proverki": {k: {"ok": True, "chto": "ok"} for k in ZL.OBYAZATELNYE}, "at": "2026-12-23T10:00:00Z"}
    b = ZL.kanon(z)
    papka = mir["bot"].S / "vhod" / "zelenyj"
    papka.mkdir(parents=True, exist_ok=True)
    (papka / (dig[7:] + ".json.sig")).write_bytes(ZL.podpis_bajtov(b, mir["bot"].stend["klyuch"], ZL.NAMESPACE))
    (papka / (dig[7:] + ".json")).write_bytes(b)
    soobshchenie(mir["bot"], "/start seychas")
    nazhat(mir["bot"])
    mir["bot"].chasy["t"] += 10
    assert mir["isp"]().projti() == 0 and mir["deploy"] == []
    assert any("не принято: версия решения не 40 hex" in u for u in uved(mir)), uved(mir)
    assert (Path(mir["k"]["svoe"]) / "nonce.log").read_text().endswith(" otkaz\n"), "отказ — на проверке решения, до выкладки"
    with pytest.raises(X.NeNachato):
        mir["isp"]().deploy(f"{REPO}@{dig}", bad)


def test_timeout_yunitov_pokryvaet_hudshij_prohod():
    hudshij = (X.ZAMOK_S + 2 * X.DEPLOY_S) / 60 + 2          # замок + deploy + откат (deploy) + здоровье, минут
    papka = Path(X.__file__).resolve().parent / "systemd"
    for imya in ("remlab-vorota-exec.service", "remlab-vorota-exec-noch.service"):
        s = [ln for ln in (papka / imya).read_text().splitlines() if ln.startswith("TimeoutStartSec=")]
        assert len(s) == 1 and s[0].endswith("min") and int(s[0].split("=")[1][:-3]) >= hudshij, (imya, s)


def test_t1_reshenie_pod_chuzhim_imenem(mir):
    n = soglasie(mir, A)
    mir["isp"]().projti()
    p = Path(mir["k"]["resheniya"]) / f"{n}.json"
    n2 = "f" * 32
    shutil.copy(p, p.with_name(f"{n2}.json"))
    shutil.copy(str(p) + ".sig", str(p.with_name(f"{n2}.json")) + ".sig")
    assert mir["isp"]().projti() == 0 and len(mir["deploy"]) == 1
    assert "nonce решения не тот" in uved(mir)[-1]


@pytest.mark.parametrize("izm", ["image", "db_init"])
def test_t2_obraz_i_db_init_resheniya_ravny_zapisi(mir, izm):
    drugoj = "ghcr.io/y/remlab"
    mir["k"]["obrazy"] = [REPO, drugoj]
    n = soglasie(mir, A)
    if izm == "image":
        perepodpisat(mir, n, image=f"{drugoj}@{DIGS[A]}")
    else:
        perepodpisat(mir, n, db_init_sha256="f" * 64)
    assert mir["isp"]().projti() == 0 and mir["deploy"] == []
    assert "образ или db/init решения ≠ записи теста" in uved(mir)[-1]


def test_t3_noch_sha_rovno_otlozhennomu(mir):
    soglasie(mir, A, "nochyu")
    mir["isp"]().projti()
    p = Path(mir["k"]["svoe"]) / "noch" / "ozhidaet.json"
    p.write_bytes(B.kanon(dict(json.loads(p.read_text()), sha=B2)))
    assert mir["isp"]().noch() == 0 and mir["deploy"] == []
    assert "отложенное не совпадает с решением" in uved(mir)[-1]


def test_t3_nochnoe_gasit_tolko_udachnaya_vykladka(mir):
    soglasie(mir, A, "nochyu")
    mir["isp"]().projti()
    soglasie(mir, B2, at="2026-12-23T11:00:00Z")
    mir["plohie_deploy"].add(B2)
    mir["isp"]().projti()
    assert svoe(mir, "noch/ozhidaet.json")["sha"] == A, "провалившаяся выкладка не гасит ночное согласие"
    assert mir["isp"]().noch() == 0
    vylozheno(mir, A)


def test_t4_zapis_stenda_na_tu_zhe_versiyu(mir):
    n = soglasie(mir, A)
    perepodpisat(mir, n, sha=B2)                   # digest и запись — версии A, а решение — на B2
    assert mir["isp"]().projti() == 0 and mir["deploy"] == []
    assert "запись «тест зелёный»" in uved(mir)[-1]


# ── перевод строки в конце — отказ: `$` в ^…$ пропускал «…\n», проверки — fullmatch (директор 24.12) ──
@pytest.mark.parametrize("pole,prichina", [("sha", "версия решения не 40 hex"), ("digest", "версия решения не 40 hex"), ("nonce", "nonce решения не тот")])
def test_otkaz_perevod_stroki_v_reshenii(mir, pole, prichina):
    n = soglasie(mir, A)
    d = json.loads((Path(mir["k"]["resheniya"]) / f"{n}.json").read_bytes())
    perepodpisat(mir, n, **{pole: d[pole] + "\n"})
    assert mir["isp"]().projti() == 0
    assert mir["deploy"] == [] and prichina in uved(mir)[-1], uved(mir)
    assert svoe(mir, "dejstvuyushchij.json") is None


def test_deploy_sha_s_perevodom_stroki_ne_otdaetsya(mir):
    with pytest.raises(X.NeNachato, match="не 40 hex"):
        mir["isp"]().deploy(f"{REPO}@{DIGS[A]}", A + "\n")
    assert mir["deploy"] == []
