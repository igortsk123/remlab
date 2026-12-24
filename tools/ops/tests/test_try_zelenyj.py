"""Z101: проверка /try стенда `infra/test-env/try_zelenyj.py` → запись «тест /try зелёный».
Только временные папки: поддельный стенд (указатель, копия кандидата, код воркера), поддельные API сайта и systemctl; ключ стенда —
тестовый (ssh-keygen). Запуск: `python -m pytest tools/ops/tests/test_try_zelenyj.py -q -p no:cacheprovider`."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

TE = Path(__file__).resolve().parents[3] / "infra" / "test-env"
sys.path.insert(0, str(TE))
import try_zelenyj as T  # noqa: E402
import zelenyj as Z  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="нужен ssh-keygen")
VORKER = "7c3c1fa78cfe78da9f1d928c9f02be524ca43143"
PROD_PUT = "/home/pakar/remlab-logs/etazhi-walls/voronka/versii-kandidat/20261223-kandidat"
PREZHNIJ = "e" * 64
IDS = ["z47-001", "z47-002", "z47-003"]
KUKA, KLYUCH_PRAVKI = "sekretnaya-kuka-stenda", "sekretnyj-klyuch-pravki"


def plan(n_komnat=2, steny=8, area=10.5):
    return {"panels": [{"rooms": [{"name": f"Комната {i}", "kind": "room", "areaM2": area + i, "areaContourM2": area + i, "contour": [[0, 0], [1, 0], [1, 1]]}
                                  for i in range(n_komnat)], "walls": list(range(steny)), "openings": [1, 2]}]}


def sha(b):
    return hashlib.sha256(b).hexdigest()


@pytest.fixture
def mir(tmp_path):
    env = tmp_path / "stend"
    kand = env / "voronka" / "versii-kandidat" / "20261223-kandidat"
    kand.mkdir(parents=True)
    for f, t in (("run_sb100.agent.py", "x = 1\n"), ("reader_v2.py", "y\n"), ("plan_to_result.py", "z\n")):
        (kand / f).write_text(t)
    (kand / "SHA256SUMS").write_text("".join(f"{sha((kand / f).read_bytes())}  {f}\n" for f in sorted(os.listdir(kand)) if f != "SHA256SUMS"))
    s_kand = sha((kand / "SHA256SUMS").read_bytes())
    (env / "voronka" / "ZHIVOY").write_text(f"{PROD_PUT}\n{s_kand}\n")
    Z.klyuch_sozdat(env)
    opt = tmp_path / "opt"
    (opt / VORKER).mkdir(parents=True)
    os.chmod(opt / VORKER, 0o755)
    (opt / "current").symlink_to(opt / VORKER)
    # записи и прод-итоги (как на pakardev) → набор
    zap, prod = tmp_path / "zapisi", tmp_path / "prod"
    listy = {}
    for n, i in enumerate(IDS):
        iz = prod / i
        iz.mkdir(parents=True)
        raw = f"jpeg-{i}".encode() * 50
        (iz / "input.jpg").write_bytes(raw)
        (iz / "result.json").write_text(json.dumps(dict(plan(2 + n), etazhi={"snapshot": {"sha256": PREZHNIJ}})))
        (zap / f"k{n}").mkdir(parents=True)
        (zap / f"k{n}" / "ISTOCHNIK.json").write_text(json.dumps({"id": i, "iz": str(iz), "sha256_lista": sha(raw), "job": f"J{n}"}))
        listy[sha(raw)] = i
    T.sobrat_etalon(zap, IDS, IDS[0], env / "try-etalon", povernut=lambda raw: b"povernut-" + raw)
    w = {"env": env, "kand": kand, "sha": s_kand, "opt": opt, "zap": zap, "prod": prod, "listy": listy, "zagruzki": [], "zaprosy": [],
         "show": {"ActiveState": "active", "ExecMainStartTimestamp": "@%d" % (int(time.time()) + 5), "ExecMainPID": "4242", "User": "remlab-stend-worker",
                  "ExecStart": "{ path=/x/python ; argv[]=/x/python -u %s/current/tools/floorplan/worker.py ; }" % opt,
                  "IPAddressDeny": "::/0 0.0.0.0/0", "IPAddressAllow": "192.168.0.44/32 127.0.0.0/8",
                  "BindReadOnlyPaths": f"{kand}:{PROD_PUT}:rbind"},
         "itog": {}, "kontrol": {"status": "failed", "errorCode": "pipeline_error", "stages": [{"stage": "queued"}, {"stage": "raster"}]}}
    for n, i in enumerate(IDS):
        w["itog"][i] = dict(plan(2 + n), etazhi={"snapshot": {"sha256": s_kand}, "costUsd": 0}, costUsd=0)
    return w


def api(w, kod_zagruzki=201):
    zadaniya = {}

    def zapros(method, path, data=None, ctype=None):
        w["zaprosy"].append(path)
        if method == "POST":
            b = ctype.split("boundary=")[1].encode()
            raw = data.split(b'filename="plan.jpg"\r\nContent-Type: image/jpeg\r\n\r\n')[1].split(b"\r\n--" + b)[0]
            w["zagruzki"].append(raw)
            if kod_zagruzki != 201:
                return kod_zagruzki, {"error": "rate_limited"}
            jid = "job%d" % len(zadaniya)
            zadaniya[jid] = w["listy"].get(sha(raw), "kontrol")
            return 201, {"id": jid, "editKey": KLYUCH_PRAVKI}
        jid = path.split("/")[3].split("?")[0]
        assert path.endswith("?k=" + KLYUCH_PRAVKI)
        i = zadaniya[jid]
        if path.split("?")[0].endswith("/result"):
            return 200, {"result": w["itog"][i]}
        if i == "kontrol":
            return 200, {"job": dict(w["kontrol"], id=jid)}
        return 200, {"job": {"id": jid, "status": "done", "stage": "done", "stages": [{"stage": "queued"}, {"stage": "done"}]}}
    return zapros


def run_show(w):
    def run(cmd, **kw):
        assert cmd[:3] == ["systemctl", "show", "remlab-stend-worker"]
        return subprocess.CompletedProcess(cmd, 0, "".join(f"{k}={v}\n" for k, v in w["show"].items()), "")
    return run


def proverka(w, kod_zagruzki=201, **kw):
    kw.setdefault("menyayu", ["run_sb100.agent.py"])
    return T.Proverka(w["env"], kw.pop("sha", w["sha"]), api=kw.pop("api", None) or api(w, kod_zagruzki), run=kw.pop("run", None) or run_show(w),
                      sleep=lambda s: None, vorker_opt=str(w["opt"]), root_uid=os.getuid(), **kw)


def allowed(w):
    p = w["env"] / "allowed"
    p.write_text(Z.klyuch_sozdat(w["env"]) + "\n")
    p.chmod(0o644)
    return p


def zapisi_net(w):
    return not (w["env"] / "state" / "try-zelenyj").exists()


def test_zelenyj_zapis_podpisana_i_prinimaetsya(mir):
    o = proverka(mir).projti()
    assert o["zelenyj"] is True, o
    p = Path(o["zapis"])
    assert p == mir["env"] / "state" / "try-zelenyj" / f"{mir['sha']}.json"
    d = Z.proverit_try(p.read_bytes(), Path(str(p) + ".sig").read_bytes(), allowed(mir), mir["sha"], VORKER)
    assert d["snap"] == PROD_PUT and d["menyayu"] == ["run_sb100.agent.py"] and d["prompt_sha"] is None
    assert d["listov"] == len(IDS)
    assert set(d["proverki"]) == {"vorker", "kontur", "snimok", "zayavleno", "zapisannye", "kontrol", "platnoe"}
    assert "3/3 листов" in d["proverki"]["zapisannye"]["chto"] and PREZHNIJ[:12] in d["proverki"]["zapisannye"]["chto"]
    assert len(mir["zagruzki"]) == 4 and mir["zagruzki"][-1].startswith(b"povernut-"), "3 листа + контроль последним"
    itogi = json.loads((mir["env"] / "state" / "try-itogi" / f"{mir['sha']}.json").read_text())
    assert itogi["sha_snimka"] == mir["sha"] and set(itogi["itogi"]) == set(IDS)
    assert len(list((mir["env"] / "state" / "try-proverka").glob("*.json"))) == 1


def test_sekrety_ne_v_vyvode_i_ne_na_diske(mir, capsys):
    (mir["env"] / "stend.env").write_text(f"TEST_ACCESS_TOKEN={KUKA}\nX=1\n")
    proverka(mir).projti()
    mir["itog"][IDS[1]]["costUsd"] = 0.5
    proverka(mir).projti()
    out = capsys.readouterr()
    for p in (mir["env"] / "state").rglob("*"):
        if p.is_file():
            b = p.read_bytes()
            assert KLYUCH_PRAVKI.encode() not in b and KUKA.encode() not in b, p
    assert KLYUCH_PRAVKI not in out.out + out.err and KUKA not in out.out + out.err


def krasnyj(w, prichina, zagruzok=None, **kw):
    o = proverka(w, **kw).projti()
    assert o["zelenyj"] is False and prichina in o["prichina"], o
    assert zapisi_net(w) and not (w["env"] / "state" / "try-itogi" / f"{w['sha']}.json").exists()
    if zagruzok is not None:
        assert len(w["zagruzki"]) == zagruzok, w["zagruzki"]
    return o


def test_plan_ne_sovpal_krasnyj(mir):
    mir["itog"][IDS[1]] = dict(plan(3, steny=9), etazhi={"snapshot": {"sha256": mir["sha"]}, "costUsd": 0}, costUsd=0)
    o = krasnyj(mir, "план не совпал с прежним снимком")
    assert "z47-002: стены/проёмы 9/2 → 9/2" not in o["prichina"] and "z47-002: стены/проёмы 8/2 → 9/2" in o["prichina"]


def test_zayavlennoe_izmenenie_zelenyj(mir):
    mir["itog"][IDS[1]] = dict(plan(4), etazhi={"snapshot": {"sha256": mir["sha"]}, "costUsd": 0}, costUsd=0)
    o = proverka(mir, menyaetsya=[IDS[1], IDS[2]]).projti()
    assert o["zelenyj"] is True, o
    t = o["proverki"]["zapisannye"]
    assert "изменились, как заявлено: z47-002: комнат 3 → 4" in t and "заявлены, но не изменились: z47-003" in t


def test_zayavleno_ne_iz_nabora_krasnyj(mir):
    krasnyj(mir, "не из набора", zagruzok=0, menyaetsya=["z99"])


@pytest.mark.parametrize("chto,prichina", [
    ("snimok", "а не кандидатом"),
    ("dollary", "платного быть не может"),
    ("dollary_etazhi", "платного быть не может"),
    ("failed", "по записи должен пройти"),
])
def test_list_krasnyj(mir, chto, prichina):
    r = mir["itog"][IDS[2]]
    if chto == "snimok":
        r["etazhi"]["snapshot"]["sha256"] = PREZHNIJ
    elif chto == "dollary":
        r["costUsd"] = 0.01
    elif chto == "dollary_etazhi":
        r["etazhi"]["costUsd"] = 0.01
    else:
        mir["listy"] = {k: ("kontrol" if v == IDS[2] else v) for k, v in mir["listy"].items()}
    krasnyj(mir, prichina, zagruzok=3)


@pytest.mark.parametrize("kontrol", [
    {"status": "done", "errorCode": None, "stages": []},
    {"status": "failed", "errorCode": "vlm_error", "stages": [{"stage": "raster"}]},
    {"status": "failed", "errorCode": "pipeline_error", "stages": [{"stage": "raster"}, {"stage": "labels"}]},
    {"status": "expired", "errorCode": "pipeline_error", "stages": [{"stage": "raster"}]},
])
def test_kontrol_ne_otkazal_chestno_krasnyj(mir, kontrol):
    mir["kontrol"] = kontrol
    if kontrol["status"] == "done":
        mir["itog"]["kontrol"] = mir["itog"][IDS[0]]
    krasnyj(mir, "контроль без записи не отказал честно", zagruzok=4)


def test_ukazatel_ne_na_kandidate_nichego_ne_gruzit(mir):
    krasnyj(mir, "указатель стенда не на кандидате", zagruzok=0, sha="b" * 64)


@pytest.mark.parametrize("chto,prichina", [
    ("net_privyazki", "BindReadOnlyPaths"),
    ("privyazka_ne_iz_kandidatov", "BindReadOnlyPaths"),
    ("fajl_izmenen", "не сошлась с SHA256SUMS"),
    ("lishnij_put", "не сошлась с SHA256SUMS"),
    ("svoj_spisok", "SHA256SUMS копии на стенде"),
])
def test_kopiya_kandidata_krasnyj(mir, tmp_path, chto, prichina):
    if chto == "net_privyazki":
        mir["show"]["BindReadOnlyPaths"] = ""
    elif chto == "privyazka_ne_iz_kandidatov":
        drugaya = tmp_path / "drugaya"
        shutil.copytree(mir["kand"], drugaya)
        mir["show"]["BindReadOnlyPaths"] = f"{drugaya}:{PROD_PUT}:rbind"
    elif chto == "fajl_izmenen":
        (mir["kand"] / "reader_v2.py").write_text("поддельный\n")
    elif chto == "svoj_spisok":                       # копию подменили целиком (файл и список), указатель — на прежнем кандидате
        (mir["kand"] / "reader_v2.py").write_text("поддельный\n")
        k = mir["kand"]
        (k / "SHA256SUMS").write_text("".join(f"{sha((k / f).read_bytes())}  {f}\n" for f in sorted(os.listdir(k)) if f != "SHA256SUMS"))
    else:                                               # файл вне копии через .., с верным хешем
        vne = mir["kand"].parent / "vne.py"
        vne.write_text("чужой\n")
        s = mir["kand"] / "SHA256SUMS"
        s.write_text(s.read_text() + f"{sha(vne.read_bytes())}  ../vne.py\n")
        mir["env"].joinpath("voronka", "ZHIVOY").write_text(f"{PROD_PUT}\n{sha(s.read_bytes())}\n")
        mir["sha"] = sha(s.read_bytes())
    krasnyj(mir, prichina, zagruzok=0)


@pytest.mark.parametrize("chto,prichina", [
    ("start_rano", "не перезапущена"),
    ("execstart", "не из current"),
    ("ne_active", "не работает"),
    ("ne_hex", "код воркера"),
    ("chuzhoj_nado", "а нужен"),
])
def test_vorker_krasnyj(mir, chto, prichina):
    kw = {}
    if chto == "start_rano":
        mir["show"]["ExecMainStartTimestamp"] = "@%d" % (int(time.time()) - 3600)
    elif chto == "execstart":
        mir["show"]["ExecStart"] = "{ argv[]=/x/python -u /home/pakar/igor/remlab/tools/floorplan/worker.py ; }"
    elif chto == "ne_active":
        mir["show"]["ActiveState"] = "failed"
    elif chto == "ne_hex":
        (mir["opt"] / "dev").mkdir()
        (mir["opt"] / "current").unlink()
        (mir["opt"] / "current").symlink_to(mir["opt"] / "dev")
    else:
        kw["sha_vorkera"] = "d" * 40
    krasnyj(mir, prichina, zagruzok=0, **kw)


def test_vorker_papka_pishetsya_krasnyj(mir):
    os.chmod(mir["opt"] / VORKER, 0o775)
    krasnyj(mir, "пишется не только владельцу", zagruzok=0)


@pytest.mark.parametrize("pole,znach,prichina", [
    ("User", "pakar", "воркер не под"),
    ("IPAddressDeny", "", "не закрыт выход"),
    ("IPAddressDeny", "0.0.0.0/0", "не закрыт выход"),
    ("IPAddressAllow", "192.168.0.44/32 1.1.1.1/32", "1.1.1.1/32"),
    ("IPAddressAllow", "", "ходит не только к стенду"),
])
def test_kontur_krasnyj(mir, pole, znach, prichina):
    mir["show"][pole] = znach
    krasnyj(mir, prichina, zagruzok=0)


def test_vorker_smenilsya_posredi_krasnyj(mir):
    w = mir
    vnutri = api(w)

    def zapros(method, path, data=None, ctype=None):
        if method == "POST" and len(w["zagruzki"]) == 2:
            w["show"]["ExecMainPID"] = "5555"
        return vnutri(method, path, data, ctype)
    krasnyj(w, "посреди проверки", zagruzok=4, api=zapros)


def test_limit_zagruzok_429(mir):
    krasnyj(mir, "лимит загрузок стенда", zagruzok=1, kod_zagruzki=429)


def test_zadanie_ne_konchilos(mir):
    mir["kontrol"] = {"status": "queued", "stage": "queued", "stages": []}
    chasy = iter(range(0, 100000, 60))
    krasnyj(mir, "не закончилось за 15 мин", zagruzok=4, now=lambda: next(chasy))


def test_ne_bolshe_devyati_zagruzok(mir):
    p = proverka(mir)
    p.zagruzheno = T.MAKS_ZAGRUZOK
    with pytest.raises(T.Krasnyj, match="больше 9 загрузок"):
        p.zadanie(b"x")
    assert mir["zagruzki"] == []


def test_list_nabora_izmenen_krasnyj(mir):
    (mir["env"] / "try-etalon" / f"{IDS[1]}.jpg").write_bytes(b"podmena")
    krasnyj(mir, "набора изменён", zagruzok=0)


def test_osnova_iz_proshloj_proverki(mir):
    """следующий кандидат сверяется с итогами прошлой зелёной проверки (state/try-itogi/<прежний>.json), а не с прод-итогами набора"""
    assert proverka(mir).projti()["zelenyj"] is True
    prezhnij = mir["sha"]
    s = mir["kand"] / "SHA256SUMS"
    (mir["kand"] / "reader_v2.py").write_text("y2\n")
    s.write_text("".join(f"{sha((mir['kand'] / f).read_bytes())}  {f}\n" for f in sorted(os.listdir(mir["kand"])) if f != "SHA256SUMS"))
    mir["sha"] = sha(s.read_bytes())
    mir["env"].joinpath("voronka", "ZHIVOY").write_text(f"{PROD_PUT}\n{mir['sha']}\n")
    for r in mir["itog"].values():
        r["etazhi"]["snapshot"]["sha256"] = mir["sha"]
    o = proverka(mir, prezhnij=prezhnij).projti()
    assert o["zelenyj"] is True and prezhnij[:12] in o["proverki"]["zapisannye"]


def test_osnova_ne_na_ves_nabor_krasnyj(mir):
    p = mir["env"] / "state" / "try-itogi" / ("c" * 64 + ".json")
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"vid": T.VID_ITOGI, "sha_snimka": "c" * 64, "itogi": {IDS[0]: [], IDS[1]: []}}))
    krasnyj(mir, "не на весь набор", zagruzok=0, prezhnij="c" * 64)
    p.write_text(json.dumps({"vid": T.VID_ITOGI, "sha_snimka": "d" * 64, "itogi": {i: [] for i in IDS}}))
    krasnyj(mir, "не на весь набор", zagruzok=0, prezhnij="c" * 64)


def test_net_osnovy_krasnyj(mir):
    krasnyj(mir, "нет итогов прежнего снимка", zagruzok=0, prezhnij="c" * 64)


def test_bez_podpisi(mir):
    o = proverka(mir, podpisat=False).projti()
    assert o["zelenyj"] is True and "zapis" not in o and zapisi_net(mir)


def test_sha_ne_hex(mir):
    with pytest.raises(T.Krasnyj, match="64 hex"):
        proverka(mir, sha="abc")


# ── набор ──

def test_etalon_sostav(mir):
    e = json.loads((mir["env"] / "try-etalon" / "ETALON.json").read_text())
    assert [x["id"] for x in e["nabor"]] == IDS and e["osnova"]["sha_snimka"] == PREZHNIJ
    assert e["kontrol"]["sha256_lista"] == sha((mir["env"] / "try-etalon" / "kontrol.jpg").read_bytes())
    assert e["osnova"]["itogi"][IDS[0]] == T.plan_kratko(plan(2))


@pytest.mark.parametrize("chto,prichina", [
    ("mnogo", "листов в наборе"),
    ("povtor", "листов в наборе"),
    ("kontrol_ne_iz_nabora", "контроль делается из листа набора"),
    ("net_zapisi", "нет записи"),
    ("list_drugoj", "не равен ключу записи"),
    ("raznye_snimki", "с разных снимков"),
    ("ne_pustaya", "не пустая"),
])
def test_etalon_otkaz(mir, tmp_path, chto, prichina):
    ids, kontrol, kuda = IDS, IDS[0], tmp_path / "nabor2"
    if chto == "mnogo":
        ids = [f"z{i}" for i in range(T.MAKS_LISTOV + 1)]
        kontrol = ids[0]
    elif chto == "povtor":
        ids = [IDS[0], IDS[0]]
    elif chto == "kontrol_ne_iz_nabora":
        kontrol = "z99"
    elif chto == "net_zapisi":
        ids = IDS + ["z99"]
    elif chto == "list_drugoj":
        (mir["prod"] / IDS[1] / "input.jpg").write_bytes(b"drugoj")
    elif chto == "raznye_snimki":
        p = mir["prod"] / IDS[2] / "result.json"
        p.write_text(json.dumps(dict(plan(4), etazhi={"snapshot": {"sha256": "f" * 64}})))
    else:
        kuda.mkdir()
        (kuda / "x").write_text("x")
    with pytest.raises(T.Krasnyj, match=prichina):
        T.sobrat_etalon(mir["zap"], ids, kontrol, kuda, povernut=lambda raw: b"p" + raw)


def test_main_proverit_bez_stend_env_otkaz(mir, capsys):
    assert T.main(["proverit", "--env-dir", str(mir["env"]), "--sha", mir["sha"]]) == 2
    assert "ОТКАЗ" in capsys.readouterr().err


def test_api_stenda_kuka_v_zagolovke_oshibki_bez_adresa(mir, monkeypatch):
    (mir["env"] / "stend.env").write_text(f"X=1\nTEST_ACCESS_TOKEN={KUKA}\n")
    monkeypatch.setattr(T.ssl, "create_default_context", lambda cafile: ("ctx", cafile))
    bylo = []

    class Otvet:
        status = 201

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{\"id\": \"j1\"}"

    def urlopen(rq, context, timeout):
        bylo.append((rq.full_url, rq.get_method(), rq.get_header("Cookie"), context))
        if "/plohoj" in rq.full_url:
            raise T.urllib.error.URLError("нет пути к https://192.168.0.44:8443/api/trial/plohoj?k=" + KLYUCH_PRAVKI)
        return Otvet()
    monkeypatch.setattr(T.urllib.request, "urlopen", urlopen)
    z = T.api_stenda(mir["env"], "https://stend:1")
    assert z("POST", "/api/trial", b"x", "multipart/form-data") == (201, {"id": "j1"})
    assert bylo[0] == ("https://stend:1/api/trial", "POST", "rt_k=" + KUKA, ("ctx", str(mir["env"] / "certs" / "ca.pem")))
    kod, telo = z("GET", "/api/trial/plohoj?k=" + KLYUCH_PRAVKI)
    assert kod == 0 and telo == {"error": "URLError"} and KLYUCH_PRAVKI not in json.dumps(telo)



# ── приёмка r5 круг 2: Ю1 красный отзывает прежнюю зелёную, Ю2 заявленное сверено с кандидатом, Ю3 минимум листов ──

def kandidat_s_promptom(w, tekst="промпт v18\n"):
    """кладёт в кандидата промпт чтения (вложенный путь) и пересчитывает SHA256SUMS, указатель и снимок в итогах"""
    k = w["kand"]
    p = k / T.PROMPT_V_SNIMKE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(tekst)
    fajly = sorted(str(x.relative_to(k)) for x in k.rglob("*") if x.is_file() and x.name != "SHA256SUMS")
    (k / "SHA256SUMS").write_text("".join(f"{sha((k / f).read_bytes())}  {f}\n" for f in fajly))
    w["sha"] = sha((k / "SHA256SUMS").read_bytes())
    (w["env"] / "voronka" / "ZHIVOY").write_text(f"{PROD_PUT}\n{w['sha']}\n")
    for i in IDS:
        w["itog"][i]["etazhi"]["snapshot"]["sha256"] = w["sha"]
    return sha(tekst.encode())


def test_yu2_menyayu_ne_iz_kandidata_krasnyj(mir):
    o = proverka(mir, menyayu=["ne_suschestvuet.py"]).projti()
    assert o["zelenyj"] is False and "нет в кандидате: ne_suschestvuet.py" in o["prichina"] and zapisi_net(mir)


def test_yu2_prompt_sha_iz_kandidata(mir):
    h = kandidat_s_promptom(mir)
    o = proverka(mir, menyayu=[T.PROMPT_V_SNIMKE], prompt_sha=h.upper()).projti()
    assert o["zelenyj"] is True, o
    d = json.loads(Path(o["zapis"]).read_bytes())
    assert d["prompt_sha"] == h and d["menyayu"] == [T.PROMPT_V_SNIMKE]


def test_yu2_prompt_v_menyayu_bez_sha_beryotsya_iz_kandidata(mir):
    h = kandidat_s_promptom(mir)
    o = proverka(mir, menyayu=[T.PROMPT_V_SNIMKE]).projti()
    assert o["zelenyj"] is True and json.loads(Path(o["zapis"]).read_bytes())["prompt_sha"] == h


@pytest.mark.parametrize("prompt", ["est", "net"])
def test_yu2_chuzhoj_prompt_sha_krasnyj(mir, prompt):
    if prompt == "est":
        kandidat_s_promptom(mir)
    o = proverka(mir, prompt_sha="a" * 64).projti()
    assert o["zelenyj"] is False and "--prompt-sha aaaaaaaaaaaa ≠ промпту чтения в кандидате" in o["prichina"] and zapisi_net(mir)


@pytest.mark.parametrize("n", [1, 2])
def test_yu3_malo_listov_krasnyj(mir, tmp_path, n):
    T.sobrat_etalon(mir["zap"], IDS[:n], IDS[0], tmp_path / "malo", povernut=lambda raw: b"povernut-" + raw)
    o = proverka(mir, etalon=tmp_path / "malo").projti()
    assert o["zelenyj"] is False and f"листов в наборе {n}, нужно 3" in o["prichina"] and zapisi_net(mir)


def test_yu3_listov_v_zapisi_proveryaetsya():
    zap = Z.zapis_try("a" * 64, "/x/s", "b" * 40, [], None, {"x": (True, "t")}, "t", listov=3)
    assert zap["listov"] == 3
    assert "listov" not in Z.zapis_try("a" * 64, "/x/s", "b" * 40, [], None, {"x": (True, "t")}, "t")


def test_yu1_krasnyj_otzyvaet_prezhnyuyu_zelenuyu(mir):
    o = proverka(mir).projti()
    assert o["zelenyj"] is True
    p = Path(o["zapis"])
    mir["kontrol"] = {"status": "done", "errorCode": None, "stages": [{"stage": "done"}]}     # среда сломалась: контроль больше не отказывает
    o2 = proverka(mir).projti()
    assert o2["zelenyj"] is False and o2["otozvano"].endswith("_otozvano")
    assert not p.exists() and not Path(str(p) + ".sig").exists()
    ot = sorted(x.name for x in (p.parent / "_otozvano").iterdir())
    assert len(ot) == 2 and all(x.endswith((p.name, p.name + ".sig")) for x in ot)


def test_yu1_krasnyj_bez_prezhnej_nichego_ne_pishet(mir):
    o = proverka(mir, menyayu=["netu.py"]).projti()
    assert o["zelenyj"] is False and "otozvano" not in o and zapisi_net(mir)


def test_yu1_drugoj_snimok_ne_otzyvaetsya(mir):
    papka = mir["env"] / "state" / "try-zelenyj"
    papka.mkdir(parents=True)
    (papka / ("f" * 64 + ".json")).write_text("{}")
    proverka(mir, menyayu=["netu.py"]).projti()
    assert (papka / ("f" * 64 + ".json")).exists()


def test_itogi_tolko_posle_podpisi(mir):
    o = proverka(mir, podpisat=False).projti()
    assert o["zelenyj"] is True and not (mir["env"] / "state" / "try-itogi" / f"{mir['sha']}.json").exists()
    o = proverka(mir).projti()
    assert o["zelenyj"] is True and (mir["env"] / "state" / "try-itogi" / f"{mir['sha']}.json").exists()


# ── перевод строки в конце — отказ: `$` в ^…$ пропускал «…\n», проверки — fullmatch (директор 24.12) ──
def test_nl_sha_kandidata(mir):
    with pytest.raises(T.Krasnyj, match="64 hex"):
        proverka(mir, sha=mir["sha"] + "\n")


def test_nl_kod_vorkera(mir):
    p = mir["opt"] / ("c" * 40 + "\n")
    p.mkdir()
    (mir["opt"] / "current").unlink()
    (mir["opt"] / "current").symlink_to(p)
    krasnyj(mir, "код воркера", zagruzok=0)


def test_nl_nomer_zadaniya(mir):
    a = api(mir)

    def zapros(method, path, data=None, ctype=None):
        st, b = a(method, path, data, ctype)
        if method == "POST" and st == 201:
            b = dict(b, id=b["id"] + "\n")
        return st, b
    krasnyj(mir, "номер задания странный", api=zapros)


def test_nl_etalon_snimok_i_id(mir, tmp_path):
    p = mir["zap"] / "k2" / "ISTOCHNIK.json"              # запись с таким же «id + перевод строки» — без fullmatch лист прошёл бы
    p.write_text(json.dumps(dict(json.loads(p.read_text()), id=IDS[2] + "\n")))
    with pytest.raises(T.Krasnyj, match="нет записи"):
        T.sobrat_etalon(mir["zap"], IDS[:2] + [IDS[2] + "\n"], IDS[0], tmp_path / "n1", povernut=lambda raw: b"p" + raw)
    p.write_text(json.dumps(dict(json.loads(p.read_text()), id=IDS[2])))
    p = mir["prod"] / IDS[1] / "result.json"
    p.write_text(json.dumps(dict(plan(2), etazhi={"snapshot": {"sha256": PREZHNIJ + "\n"}})))
    with pytest.raises(T.Krasnyj, match="нет снимка"):
        T.sobrat_etalon(mir["zap"], IDS, IDS[0], tmp_path / "n2", povernut=lambda raw: b"p" + raw)
