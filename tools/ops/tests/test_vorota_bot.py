"""Z101 Г2: бот выкладки `infra/vorota/vorota_bot.py` — предложение, кнопка только владельца, разовый nonce, подпись решений, ночь, уведомления.
Telegram — подставной (запись вызовов); ключи ворот и стенда — тестовые (ssh-keygen) во временных папках; настоящий токен не читается.
Решение /try, подписанное ботом, проверяется настоящим `zhivoy_set.proverit_podpis` (как его проверит приёмщик).
Запуск: `python -m pytest tools/ops/tests/test_vorota_bot.py -q -p no:cacheprovider`."""
import io
import json
import os
import shutil
import sys
import time
import urllib.error
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "infra" / "vorota"))
sys.path.insert(0, str(ROOT / "tools" / "ops"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import vorota_bot as B  # noqa: E402
import zhivoy_set as ZS  # noqa: E402
from test_zhivoy_set import OTLICHIYA, NEW, REPO_SHA, VLADELEC, vor, vorota  # noqa: E402,F401 — фикстуры

ZL = B.ZL
pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="нужен ssh-keygen")
SHA_PREV, SHA_NEW = "1" * 40, "2" * 40
DIG = "sha256:" + "ab" * 32
CHUZHOJ = 777


class FakeApi:
    def __init__(self, webhook=""):
        self.vyzovy, self.webhook, self.mid, self.obnovleniya = [], webhook, 100, []

    def __call__(self, metod, **par):
        self.vyzovy.append((metod, par))
        if metod == "sendMessage":
            self.mid += 1
            return {"message_id": self.mid}
        if metod == "getWebhookInfo":
            return {"url": self.webhook}
        if metod == "getUpdates":
            u, self.obnovleniya = self.obnovleniya, []
            return u
        return True

    def tolko(self, metod):
        return [p for m, p in self.vyzovy if m == metod]


@pytest.fixture(scope="session")
def stend(tmp_path_factory):
    d = tmp_path_factory.mktemp("stend-bot")
    line = ZL.klyuch_sozdat(d)
    al = d / "allowed"
    al.write_text(line + "\n")
    al.chmod(0o644)
    return {"klyuch": d / ZL.KLYUCH, "allowed": al}


@pytest.fixture
def bot(vor, stend, tmp_path):
    S = tmp_path / "vorota"
    for p in ("vhod/zelenyj", "vhod/try", "vypuski"):
        (S / p).mkdir(parents=True)
    k = {"token_fajl": "/nonexistent/token", "klyuch": str(vor["vorota"]["klyuch"]), "stend_allowed_signers": str(stend["allowed"]),
         "sostoyanie": str(S), "github": "owner/remlab", "chat_id": VLADELEC}
    chasy = {"t": 1_766_500_000.0}
    b = B.Bot(k, FakeApi(), now=lambda: chasy["t"])
    b.chasy, b.vor, b.stend = chasy, vor, stend
    return b


def sajt_zelenyj(bot, sha=SHA_NEW, dig=DIG, klyuch=None, at="2026-12-23T10:00:00Z", proverki=None):
    d = ZL.zapis(sha, dig, "ghcr.io/x/remlab@" + dig, "f" * 64, proverki or {k: (True, "ok") for k in ZL.OBYAZATELNYE}, at)
    return ZL.podpisat(d, klyuch or bot.stend["klyuch"], bot.S / "vhod" / "zelenyj")


def try_zelenyj(bot, at="2026-12-23T10:00:00Z"):
    d = ZL.zapis_try(bot.vor["sha_new"], str(bot.vor["v"] / NEW), REPO_SHA, OTLICHIYA.split(","), None, {"zapisannye": (True, "12/12")}, at)
    return ZL.podpisat_try(d, bot.stend["klyuch"], bot.S / "vhod" / "try")


def vypushen(bot, sha=SHA_PREV):
    (bot.S / "vypuski" / "sajt.json").write_text(json.dumps({"sha": sha}))


def soobshchenie(bot, tekst, frm=VLADELEC, chat=None, tip="private"):
    bot.obnovlenie({"update_id": 1, "message": {"from": {"id": frm}, "chat": {"id": chat or frm, "type": tip}, "text": tekst}})


def nazhat(bot, da=True, nonce=None, frm=VLADELEC, mid=None, tip="private"):
    pr = bot.api.tolko("sendMessage")[-1]
    nonce = nonce or pr["reply_markup"]["inline_keyboard"][0][0]["callback_data"].split(":")[1]
    bot.obnovlenie({"update_id": 2, "callback_query": {"id": "cq", "from": {"id": frm}, "data": ("da:" if da else "net:") + nonce,
                                                     "message": {"message_id": mid or bot.api.mid, "chat": {"id": frm, "type": tip}, "text": pr["text"]}}})
    return nonce


def itog(bot):
    return bot.api.tolko("editMessageText")[-1]["text"].split("\n\n")[-1]


def resheniya(bot, papka):
    p = bot.S / "resheniya" / papka
    return sorted(p.glob("*.json")) if p.is_dir() else []


def gates_allowed(bot, tmp_path):
    pub = Path(str(bot.k["klyuch"]) + ".pub").read_text().split()
    a = tmp_path / "vorota_allowed"
    a.write_text('%s namespaces="%s" %s %s\n' % (B.PODPISANT, B.NS_SAJT, pub[0], pub[1]))
    a.chmod(0o644)
    return a


# ── предложение ──

def test_predlozhenie_pokazyvaet_chto_ujdet(bot):
    vypushen(bot)
    sajt_zelenyj(bot)
    try_zelenyj(bot)
    soobshchenie(bot, "/start seychas")
    m = bot.api.tolko("sendMessage")[-1]
    t = m["text"]
    assert "сейчас" in t and DIG in t and f"digest {DIG[7:19]}…" in t and f"версия {SHA_NEW[:12]}" in t
    assert f"https://github.com/owner/remlab/compare/{SHA_PREV}...{SHA_NEW}" in t and "тест зелёный: 2026-12-23T10:00:00Z" in t
    assert NEW.split("/")[-1] in t and "тест /try зелёный" in t and "30 минут" in t
    kn = m["reply_markup"]["inline_keyboard"][0]
    assert [x["text"] for x in kn] == ["Да, выложить", "Отмена"] and kn[0]["callback_data"][3:] == kn[1]["callback_data"][4:]
    nonce = kn[0]["callback_data"][3:]
    pr = json.loads((bot.S / "predlozheniya" / f"{nonce}.json").read_text())
    assert pr["message_id"] == bot.api.mid and pr["srok"] == int(bot.chasy["t"]) + 1800 and pr["rezhim"] == "seychas"


def test_predlagaet_tolko_zelenoe_svoego_stenda_i_novoe(bot, tmp_path):
    vypushen(bot, SHA_NEW)
    sajt_zelenyj(bot)                                               # = действующая — не предлагается
    chuzhoj = Path(ZL.klyuch_sozdat(tmp_path) and tmp_path / ZL.KLYUCH)
    sajt_zelenyj(bot, sha="3" * 40, dig="sha256:" + "cd" * 32, klyuch=chuzhoj)   # чужой ключ стенда — не предлагается
    soobshchenie(bot, "/vylozhit_nochyu")
    assert "нечего" in bot.api.tolko("sendMessage")[-1]["text"] and not (bot.S / "predlozheniya").exists()
    sajt_zelenyj(bot, sha="4" * 40, dig="sha256:" + "ef" * 32, at="2026-12-23T11:00:00Z")
    sajt_zelenyj(bot, sha="5" * 40, dig="sha256:" + "01" * 32, at="2026-12-23T09:00:00Z")
    soobshchenie(bot, "/vylozhit_nochyu")
    t = bot.api.tolko("sendMessage")[-1]["text"]
    assert "ночью в 02:00 МСК" in t and "версия 444444444444" in t and "/try: без изменений" in t


def test_chuzhie_soobshcheniya_ignor(bot):
    sajt_zelenyj(bot)
    soobshchenie(bot, "/start seychas", frm=CHUZHOJ)
    soobshchenie(bot, "/start seychas", chat=-100500, tip="group")
    assert bot.api.vyzovy == []
    assert (bot.S / "zhurnal.log").read_text().count("чужое сообщение") == 2


# ── нажатие ──

def test_da_podpisyvaet_resheniya_i_zhivoy_set_ih_prinimaet(bot, tmp_path):
    vypushen(bot)
    sajt_zelenyj(bot)
    try_zelenyj(bot)
    soobshchenie(bot, "/start seychas")
    nonce = nazhat(bot)
    assert itog(bot).startswith("✅ Принято: сайт 222222222222 и /try")
    s = resheniya(bot, "sajt")
    assert [p.stem for p in s] == [nonce]
    d = ZL.proverit_bajty(s[0].read_bytes(), Path(str(s[0]) + ".sig").read_bytes(), gates_allowed(bot, tmp_path), B.NS_SAJT, B.PODPISANT)
    assert set(d) == set(B.POLYA_SAJT) and d["sha"] == SHA_NEW and d["digest"] == DIG and d["chat_id"] == VLADELEC and d["rezhim"] == "seychas"
    assert d["srok"] == int(bot.chasy["t"]) + 3600
    z = resheniya(bot, "zhivoy")
    r = ZS.proverit_podpis(str(z[0]), str(bot.vor["vorota"]["zamok"]), str(bot.vor["ptr"]), bot.vor["sha_new"], REPO_SHA, now=bot.chasy["t"])
    assert r["nonce"] == nonce and r["deystvie"] == "vkl"
    assert json.loads((bot.S / "vypuski" / "sajt-soglasie.json").read_text())["sha"] == SHA_NEW
    assert not (bot.S / "predlozheniya" / f"{nonce}.json").exists() and (bot.S / "ispolzovano" / f"{nonce}.json").exists()


def test_povtornoe_nazhatie_i_otmena_odin_raz(bot):
    sajt_zelenyj(bot)
    soobshchenie(bot, "/start seychas")
    n = nazhat(bot)
    nazhat(bot, nonce=n)
    assert bot.api.tolko("answerCallbackQuery")[-1]["text"] == "Это предложение уже обработано" and len(resheniya(bot, "sajt")) == 1
    soobshchenie(bot, "/start seychas")       # согласовано, исполнитель ещё не выложил — предлагать нечего
    assert "нечего" in bot.api.tolko("sendMessage")[-1]["text"]
    vypushen(bot)                             # исполнитель записал действующий релиз — прежний (выкладка не удалась): предлагается снова
    soobshchenie(bot, "/start seychas")
    n2 = nazhat(bot, da=False)
    assert itog(bot) == "❌ Отменено."
    nazhat(bot, nonce=n2)
    assert bot.api.tolko("answerCallbackQuery")[-1]["text"] == "Это предложение уже обработано" and len(resheniya(bot, "sajt")) == 1


def test_chuzhoe_nazhatie_ignor_predlozhenie_zhivo(bot):
    sajt_zelenyj(bot)
    soobshchenie(bot, "/start seychas")
    n = nazhat(bot, frm=CHUZHOJ)
    nazhat(bot, nonce=n, tip="group")
    assert bot.api.tolko("answerCallbackQuery") == [] and (bot.S / "predlozheniya" / f"{n}.json").exists()
    assert "чужое нажатие: from 777" in (bot.S / "zhurnal.log").read_text()
    nazhat(bot, nonce=n)
    assert len(resheniya(bot, "sajt")) == 1


@pytest.mark.parametrize("chto,ozhid", [("mid", "не от этого сообщения"), ("srok", "Срок кнопки истёк"), ("pravka", "изменилась после показа"),
                                        ("musor", None)])
def test_ne_prinyato(bot, chto, ozhid):
    p = sajt_zelenyj(bot)
    soobshchenie(bot, "/start seychas")
    if chto == "srok":
        bot.chasy["t"] += 1801
    if chto == "pravka":                                         # запись подменили (подпись верна — подписана заново тем же стендом)
        p.unlink()
        sajt_zelenyj(bot, at="2026-12-23T12:00:00Z")
    if chto == "musor":
        bot.obnovlenie({"update_id": 3, "callback_query": {"id": "cq", "from": {"id": VLADELEC}, "data": "da:../../etc",
                                                         "message": {"message_id": bot.api.mid, "chat": {"id": VLADELEC, "type": "private"}}}})
        assert "без нашего nonce" in (bot.S / "zhurnal.log").read_text() and len(list((bot.S / "predlozheniya").glob("*.json"))) == 1
        return
    nazhat(bot, mid=bot.api.mid - 1 if chto == "mid" else None)
    assert ozhid in itog(bot) and resheniya(bot, "sajt") == [] and list((bot.S / "predlozheniya").glob("*.json")) == []


@pytest.mark.parametrize("chto", ["propala", "izmenena", "podpis"])
def test_ne_prinyato_try_nichego_ne_podpisano(bot, tmp_path, chto):
    """С3 (приёмка r5, П6): «Да» на сайт + /try, запись /try пропала, изменилась или у неё подменили подпись после показа →
    не подписано НИЧЕГО (и сайт тоже)"""
    vypushen(bot)
    sajt_zelenyj(bot)
    try_zelenyj(bot)
    soobshchenie(bot, "/start seychas")
    assert "/try" in bot.api.tolko("sendMessage")[-1]["text"]
    if chto == "propala":
        for p in (bot.S / "vhod" / "try").glob("*"):
            p.rename(tmp_path / p.name)
    elif chto == "podpis":                                       # байты те же, подпись — ключом ворот, не стенда
        p = next((bot.S / "vhod" / "try").glob("*.json"))
        Path(str(p) + ".sig").write_bytes(ZL.podpis_bajtov(p.read_bytes(), Path(bot.k["klyuch"]), ZL.NAMESPACE_TRY))
    else:
        for p in (bot.S / "vhod" / "try").glob("*"):
            p.unlink()
        try_zelenyj(bot, at="2026-12-23T12:00:00Z")
    nazhat(bot)
    assert "Не принято" in itog(bot)
    assert resheniya(bot, "sajt") == [] and resheniya(bot, "zhivoy") == [] and not (bot.S / "vypuski" / "sajt-soglasie.json").exists()



@pytest.mark.parametrize("gde", ["podpis", "zapis"])
def test_z7_sboj_vtorogo_resheniya_gasit_pervoe(bot, monkeypatch, gde):
    """З7 (r5 круг 2, проба Q6): подпись /try (ssh-keygen) или запись решения /try упала после решения сайта — «Не принято»,
    и решение сайта не лежит действующим (подписи — в памяти до записи; записанное этого нажатия гасится)"""
    vypushen(bot)
    sajt_zelenyj(bot)
    try_zelenyj(bot)
    soobshchenie(bot, "/start seychas")
    if gde == "podpis":
        nastoyashchaya = ZL.podpis_bajtov
        monkeypatch.setattr(ZL, "podpis_bajtov", lambda b, k, ns: (_ for _ in ()).throw(OSError("ssh-keygen")) if ns == B.NS_ZHIVOY
                            else nastoyashchaya(b, k, ns))
    else:
        nastoyashchaya = B.Bot.zapisat

        def zapisat(self, p, b):
            if p.parent.name == "zhivoy" and p.suffix == ".json":
                raise OSError("диск")
            return nastoyashchaya(self, p, b)
        monkeypatch.setattr(B.Bot, "zapisat", zapisat)
    nonce = nazhat(bot)
    assert "Не принято" in itog(bot)
    assert resheniya(bot, "sajt") == [] and resheniya(bot, "zhivoy") == []
    assert not list((bot.S / "resheniya" / "sajt").glob("*"))   # ни решения, ни подписи сайта
    assert not list((bot.S / "resheniya" / "zhivoy").glob("*")) if (bot.S / "resheniya" / "zhivoy").is_dir() else True   # и подписи /try нет
    if gde == "zapis":
        assert (bot.S / "ispolzovano" / f"annulirovano-{nonce}.json").exists()


def test_z7_nochnoe_gasitsya_tolko_posle_zapisi_novogo(bot, monkeypatch):
    """прежнее ночное согласие /try не гасится, если новое не записалось"""
    vypushen(bot)
    try_zelenyj(bot)
    noch = bot.S / "resheniya" / "zhivoy-noch"
    noch.mkdir(parents=True, exist_ok=True)
    (noch / "staroe.json").write_text("{}")
    (noch / "staroe.json.sig").write_text("x")
    soobshchenie(bot, "/start seychas")
    nastoyashchaya = B.Bot.zapisat
    monkeypatch.setattr(B.Bot, "zapisat", lambda self, p, b: (_ for _ in ()).throw(OSError("диск")) if p.name == "try-soglasie.json"
                        else nastoyashchaya(self, p, b))
    nazhat(bot)
    assert "Не принято" in itog(bot) and (noch / "staroe.json").exists() and resheniya(bot, "zhivoy") == []

def test_t8_podpis_zapisi_sajta_proveryaetsya_pri_da(bot):
    """Т8 (B7): после показа подменили только .sig записи сайта (байты те же) — «Да» не подписывает"""
    p = sajt_zelenyj(bot)
    soobshchenie(bot, "/start seychas")
    sig = Path(str(p) + ".sig")
    chuzhoj = ZL.podpis_bajtov(p.read_bytes(), Path(bot.k["klyuch"]), ZL.NAMESPACE)       # ключ ворот, не стенда
    sig.write_bytes(chuzhoj)
    nazhat(bot)
    assert "Не принято" in itog(bot) and resheniya(bot, "sajt") == []


# ── ночь ──

def test_noch_posle():
    t = datetime(2026, 12, 23, 1, 59, tzinfo=B.MSK).timestamp()
    assert B.noch_posle(t) == datetime(2026, 12, 23, 2, 0, tzinfo=B.MSK).timestamp()
    t = datetime(2026, 12, 23, 2, 0, tzinfo=B.MSK).timestamp()
    assert B.noch_posle(t) == datetime(2026, 12, 24, 2, 0, tzinfo=B.MSK).timestamp()


def test_nochyu_try_zhdet_02_i_novoe_gasit_staroe(bot):
    try_zelenyj(bot)
    soobshchenie(bot, "/start nochyu")
    n1 = nazhat(bot)
    assert "выложу ночью в 02:00 МСК именно эту версию" in itog(bot)
    assert resheniya(bot, "zhivoy") == [] and [p.stem for p in resheniya(bot, "zhivoy-noch")] == [n1]
    d = json.loads(resheniya(bot, "zhivoy-noch")[0].read_text())
    assert d["srok"] == B.noch_posle(bot.chasy["t"]) + 3600
    (bot.S / "vypuski" / "try-soglasie.json").unlink()          # снова предложить тот же снимок (как после отказа приёмщика)
    soobshchenie(bot, "/start nochyu")
    n2 = nazhat(bot)
    assert [p.stem for p in resheniya(bot, "zhivoy-noch")] == [n2] and (bot.S / "ispolzovano" / f"annulirovano-{n1}.json").exists()
    assert B.noch(bot.k, now=lambda: d["srok"] - 3600) == [n2]
    z = resheniya(bot, "zhivoy")
    assert [p.stem for p in z] == [n2] and Path(str(z[0]) + ".sig").exists() and resheniya(bot, "zhivoy-noch") == []
    ZS.proverit_podpis(str(z[0]), str(bot.vor["vorota"]["zamok"]), str(bot.vor["ptr"]), bot.vor["sha_new"], REPO_SHA, now=d["srok"] - 3600)


def test_noch_prosrochennoe_ne_perenosit(bot):
    try_zelenyj(bot)
    soobshchenie(bot, "/start nochyu")
    nazhat(bot)
    assert B.noch(bot.k, now=lambda: time.time() + 10 * 86400) == [] and len(resheniya(bot, "zhivoy-noch")) == 1


# ── уведомления, опрос, старт ──

def test_uvedomleniya_po_odnomu_razu(bot):
    u = bot.S / "uvedomleniya"
    u.mkdir()
    (u / "1.json").write_text(json.dumps({"tekst": "выкладка 2222: готово"}))
    (u / "2.json").write_text("не json")
    bot.uvedomit()
    bot.uvedomit()
    t = [p["text"] for p in bot.api.tolko("sendMessage")]
    assert t == ["выкладка 2222: готово", "❗ уведомление 2.json не читается"]
    assert all(p["chat_id"] == VLADELEC for p in bot.api.tolko("sendMessage"))


def test_krug_dvigaet_offset_i_ne_padaet(bot, monkeypatch):
    bot.api.obnovleniya = [{"update_id": 41, "message": {"from": {"id": CHUZHOJ}, "chat": {"id": CHUZHOJ, "type": "private"}, "text": "x"}},
                           {"update_id": 42, "message": {"from": {"id": VLADELEC}, "chat": {"id": VLADELEC, "type": "private"}, "text": "/help"}}]
    monkeypatch.setattr(bot, "soobshchenie", lambda m: (_ for _ in ()).throw(B.Sboj("плохое")) if m["text"] == "x" else None)
    bot.krug()
    assert (bot.S / "offset").read_text() == "43" and "сбой обработки: плохое" in (bot.S / "zhurnal.log").read_text()
    assert bot.api.tolko("getUpdates")[0]["offset"] == 0
    bot.krug()
    assert bot.api.tolko("getUpdates")[1]["offset"] == 43


def test_chuzhoj_webhook_ne_zapuskaetsya(bot):
    bot.api.webhook = "https://evil.example/hook"
    with pytest.raises(B.Sboj, match="webhook"):
        bot.start()
    bot.api.webhook = ""
    bot.start()


TOKEN = "123456789:AAH" + "x" * 32


def test_token_ne_popadaet_v_oshibki():
    def otkryt_url(req, timeout):
        raise urllib.error.URLError("нет связи с " + req.full_url)

    def otkryt_http(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized " + req.full_url, {}, io.BytesIO(b""))

    def otkryt_ne_ok(req, timeout):
        return io.BytesIO(json.dumps({"ok": False, "description": "Bad Request"}).encode())

    for otk, ozh in ((otkryt_url, "URLError"), (otkryt_http, "HTTP 401"), (otkryt_ne_ok, "Bad Request")):
        with pytest.raises(B.Sboj) as e:
            B.Api(TOKEN, otkryt=otk)("getMe")
        assert ozh in str(e.value) and "AAH" not in str(e.value) and TOKEN not in repr(e.value.__cause__ or "")
        assert e.value.__context__ is None or e.value.__suppress_context__      # адрес с токеном не всплывёт в traceback
    with pytest.raises(B.Sboj) as e:
        B.Api("не токен " + "y" * 30)
    assert "y" * 30 not in str(e.value)


def test_api_shlet_json_na_metod():
    vidno = {}

    def otkryt(req, timeout):
        vidno.update(url=req.full_url, data=json.loads(req.data), t=timeout)
        return io.BytesIO(json.dumps({"ok": True, "result": {"url": ""}}).encode())

    assert B.Api(TOKEN, otkryt=otkryt)("getWebhookInfo") == {"url": ""}
    assert vidno["url"].endswith("/getWebhookInfo") and vidno["data"] == {} and vidno["t"] == 30


def test_konfig_i_token_zakryty(bot, tmp_path, monkeypatch):
    k = tmp_path / "bot.json"
    k.write_text(json.dumps(bot.k))
    k.chmod(0o644)
    assert B.konfig_chitat(str(k))["chat_id"] == VLADELEC
    k.chmod(0o664)
    with pytest.raises(B.Sboj, match="шире"):
        B.konfig_chitat(str(k))
    k.chmod(0o644)
    s = tmp_path / "ssylka.json"
    s.symlink_to(k)
    with pytest.raises(B.Sboj, match="не обычный файл"):
        B.konfig_chitat(str(s))
    for izm, ozh in (({"chat_id": "424242"}, "chat_id"), ({"sostoyanie": "otn/put"}, "sostoyanie"), ({"github": "x y"}, "владелец/репо")):
        k.write_text(json.dumps(dict(bot.k, **izm)))
        with pytest.raises(B.Sboj, match=ozh):
            B.konfig_chitat(str(k))
    k.write_text(json.dumps(bot.k))
    tok = tmp_path / "token"
    tok.write_text(TOKEN + "\n")
    tok.chmod(0o640)
    monkeypatch.setattr(B, "KONFIG", str(k))
    k.write_text(json.dumps(dict(bot.k, token_fajl=str(tok))))
    assert B.main(["proba"]) == 1                      # токен 0640 — отказ, токен не печатается
    tok.chmod(0o600)
    assert B.main(["proba"]) == 0


def test_konfig_po_umolchaniyu():
    assert B.KONFIG == "/etc/remlab-vorota/bot.json" and B.SROK_KNOPKI == 1800
