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
        self.vyzovy, self.webhook, self.mid, self.obnovleniya, self.url_otkaz = [], webhook, 100, [], False

    def __call__(self, metod, **par):
        self.vyzovy.append((metod, par))
        if metod == "sendMessage" and self.url_otkaz and any("url" in b for r in (par.get("reply_markup") or {}).get("inline_keyboard", []) for b in r):
            raise B.Sboj("Telegram sendMessage: Wrong HTTP URL")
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


class FakeGh:
    """GitHub compare: без сети. По умолчанию кандидат — впереди на 1 коммит; `zadat(base, head, …)` — своё; `ruhnut` — GitHub не отвечает"""

    def __init__(self):
        self.otvety, self.vyzovy, self.ruhnut = {}, [], False

    def zadat(self, base, head, status="ahead", kommity=("Z1-n1 тест",), fajly=(), ahead_by=None):
        self.otvety[(base, head)] = {"status": status, "ahead_by": len(kommity) if ahead_by is None else ahead_by,
                                     "commits": [{"sha": "c" * 40, "commit": {"message": m}} for m in kommity],
                                     "files": [{"filename": f} for f in fajly]}

    def __call__(self, base, head):
        self.vyzovy.append((base, head))
        if self.ruhnut:
            raise B.Sboj("GitHub compare: HTTP 502")
        if (base, head) not in self.otvety:
            self.zadat(base, head)
        return self.otvety[(base, head)]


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
    gh = FakeGh()
    b = B.Bot(k, FakeApi(), now=lambda: chasy["t"], sravnit=gh)
    b.chasy, b.vor, b.stend, b.gh = chasy, vor, stend, gh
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
    assert "Выкладка: сейчас" in t and f"версия {SHA_NEW[:12]} · digest {DIG[7:19]}" in t and DIG not in t and "github.com" not in t
    assert "тест зелёный: 2026-12-23T10:00:00Z" in t and "Проверки пройдены" in t
    assert NEW.split("/")[-1] in t and "тест /try зелёный" in t and "30 минут" in t
    kn = m["reply_markup"]["inline_keyboard"][0]
    assert [x["text"] for x in kn] == ["Выложить сейчас", "Отмена"] and kn[0]["callback_data"][3:] == kn[1]["callback_data"][4:]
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
    assert bot.api.tolko("sendMessage")[-1]["reply_markup"]["inline_keyboard"][0][0]["text"] == "Выложить ночью (02:00 МСК)"


def test_chuzhie_soobshcheniya_ignor(bot):
    sajt_zelenyj(bot)
    soobshchenie(bot, "/start seychas", frm=CHUZHOJ)
    soobshchenie(bot, "/start seychas", chat=-100500, tip="group")
    assert bot.api.vyzovy == []
    assert (bot.S / "zhurnal.log").read_text().count("чужое сообщение") == 2


# ── Z172-n2: выбор кандидата — только НОВЕЕ прода по порядку коммитов main ──

SHA_3, SHA_4, SHA_5 = "3" * 40, "4" * 40, "5" * 40
DIG_4, DIG_5 = "sha256:" + "cd" * 32, "sha256:" + "ef" * 32


def poslednee(bot):
    return bot.api.tolko("sendMessage")[-1]["text"]


def test_uzhe_vylozheno_novogo_net(bot):
    """прод уже на версии стенда — «нового нет», старая подписанная не предлагается, GitHub не спрашивали"""
    vypushen(bot, SHA_NEW)
    sajt_zelenyj(bot, sha=SHA_NEW)
    soobshchenie(bot, "/vylozhit_seychas")
    assert "нового нет" in poslednee(bot) and not (bot.S / "predlozheniya").exists() and bot.gh.vyzovy == []


def test_novee_prodakshena_predlagaetsya(bot):
    vypushen(bot)
    sajt_zelenyj(bot)
    soobshchenie(bot, "/vylozhit_seychas")
    assert bot.gh.vyzovy == [(SHA_PREV, SHA_NEW)] and f"версия {SHA_NEW[:12]}" in poslednee(bot) and "на сайте сейчас 111111111111" in poslednee(bot)


@pytest.mark.parametrize("status", ["behind", "diverged", "identical"])
def test_starshe_ili_razoshlos_ne_predlagaetsya(bot, status):
    """подписанный выпуск старше прода (прод ушёл вперёд) или ветки разошлись — не «обновление»"""
    vypushen(bot)
    sajt_zelenyj(bot)
    bot.gh.zadat(SHA_PREV, SHA_NEW, status=status, kommity=())
    soobshchenie(bot, "/vylozhit_seychas")
    assert "нового нет" in poslednee(bot) and not (bot.S / "predlozheniya").exists()


def test_iz_neskolkih_beretsya_samyj_daleko_vperedi(bot):
    vypushen(bot)
    sajt_zelenyj(bot, sha=SHA_4, dig=DIG_4, at="2026-12-23T11:00:00Z")        # позже по времени, но впереди на 1
    sajt_zelenyj(bot, sha=SHA_5, dig=DIG_5, at="2026-12-23T09:00:00Z")        # раньше по времени, впереди на 3
    sajt_zelenyj(bot, sha=SHA_3, dig="sha256:" + "01" * 32, at="2026-12-23T12:00:00Z")   # позже всех, но старше прода
    bot.gh.zadat(SHA_PREV, SHA_4, kommity=("Z1-n1 а",))
    bot.gh.zadat(SHA_PREV, SHA_5, kommity=("Z1-n1 а", "Z2-n1 б", "Z3-n1 в"))
    bot.gh.zadat(SHA_PREV, SHA_3, status="behind", kommity=())
    soobshchenie(bot, "/vylozhit_seychas")
    assert f"версия {SHA_5[:12]}" in poslednee(bot)


def test_github_ne_otvechaet_ne_molchim_i_ne_predlagaem(bot):
    vypushen(bot)
    sajt_zelenyj(bot)
    bot.gh.ruhnut = True
    soobshchenie(bot, "/vylozhit_seychas")
    assert "Не смог проверить" in poslednee(bot) and "Ничего не выложено" in poslednee(bot) and not (bot.S / "predlozheniya").exists()
    assert "порядок версий" in (bot.S / "zhurnal.log").read_text()
    bot.gh.ruhnut = False
    soobshchenie(bot, "/vylozhit_seychas")
    assert f"версия {SHA_NEW[:12]}" in poslednee(bot)


def test_nepoynyatnyj_otvet_github_eto_sboj(bot):
    vypushen(bot)
    sajt_zelenyj(bot)
    bot.sravnit = lambda b, h: {"message": "Not Found"}
    soobshchenie(bot, "/vylozhit_seychas")
    assert "Не смог проверить" in poslednee(bot)


def test_prod_neizvesten_predlagaem_svezhee_bez_sravneniya(bot):
    sajt_zelenyj(bot)
    soobshchenie(bot, "/vylozhit_seychas")
    t = poslednee(bot)
    assert bot.gh.vyzovy == [] and f"версия {SHA_NEW[:12]}" in t and "определить не удалось" in t and "Обновление базы: не удалось определить" in t


def test_proba_pokazyvaet_kandidata_tolko_vperedi(bot):
    vypushen(bot)
    sajt_zelenyj(bot)
    bot.gh.zadat(SHA_PREV, SHA_NEW, status="behind", kommity=())
    assert bot.kandidat_sajt() is None
    bot.gh.zadat(SHA_PREV, SHA_5, kommity=("Z1-n1 а",))                  # другой пар — свой ответ; кэш по паре не мешает
    sajt_zelenyj(bot, sha=SHA_5, dig=DIG_5, at="2026-12-23T12:00:00Z")
    assert bot.kandidat_sajt()[0]["sha"] == SHA_5


# ── Z172-n2: текст для владельца ──

REESTR = ("# Реестр задач\n"
          "Z87\tФото\tфото-рендеры на try-pokaz автоматом после расстановки (TG 7231, 7269)\t92\t—\t7231\n"
          "Z150\tПроцесс\tДиск pakardev: автоочистка сама при свободном < 20 ГБ\t0\t—\t6010\n"
          "битая строка без табов\n")


def bot_s_reestrom(bot, tmp_path):
    p = tmp_path / "zadachi.tsv"
    p.write_text(REESTR, encoding="utf-8")
    bot.k["zadachi"] = str(p)
    return bot


def test_tekst_nazvaniya_zadach_i_zagolovki_kommitov(bot, tmp_path):
    bot_s_reestrom(bot, tmp_path)
    vypushen(bot)
    sajt_zelenyj(bot)
    bot.gh.zadat(SHA_PREV, SHA_NEW, kommity=("Z87-n3 шаг 4: «готово N из M» на странице тура\n\nдлинное тело", "Z87-n3 шаг 4: тест pokaz-zhdem",
                                              "Z150-n2: worktree_prune — тишина копии", "fix(ui): кнопка не видна на телефоне (TG 7000)",
                                              "Merge pull request #5 from x/y", "Z999: починил выгрузку", "[c2] T-20261228-1 Z172-n2 unknown: x"),
                 fajly=("app/page.tsx",))
    soobshchenie(bot, "/vylozhit_seychas")
    t = poslednee(bot)
    assert t.startswith("На тесте 5 изменений, на основном сайте их ещё нет.\n")
    assert "• фото-рендеры на try-pokaz автоматом после расстановки\n" in t and "TG" not in t       # одна строка на задачу Z87, без «(TG …)»
    assert "• Диск pakardev: автоочистка сама при свободном < 20 ГБ\n" in t
    assert "• Кнопка не видна на телефоне\n" in t and "• Починил выгрузку\n" in t and "Merge" not in t and "fix(" not in t
    assert "• Unknown: x\n" in t and "Z172" not in t and "T-2026" not in t and "Z87-n3" not in t
    assert "Проверки пройдены (7 из 7), тест зелёный: 2026-12-23T10:00:00Z" in t and "Обновление базы: нет" in t
    assert t.rstrip().endswith(f"версия {SHA_NEW[:12]} · digest {DIG[7:19]} · на сайте сейчас {SHA_PREV[:12]}")
    assert "SHA" not in t and "github.com" not in t


def test_tekst_bez_reestra_zagolovki_kommitov(bot):
    vypushen(bot)
    sajt_zelenyj(bot)
    bot.gh.zadat(SHA_PREV, SHA_NEW, kommity=("Z87-n3 шаг 4: готово на странице", "Z87-n3: тест"))
    soobshchenie(bot, "/vylozhit_seychas")
    t = poslednee(bot)
    assert t.startswith("На тесте 2 изменения,") and "• Готово на странице\n" in t and "• Тест\n" in t


@pytest.mark.parametrize("fajly,ozhid", [(("db/init/090-x.sql", "app/a.ts"), "есть"), (("app/a.ts",), "нет"), ((), "нет"),
                                         (tuple(f"app/f{i}.ts" for i in range(300)), "не удалось определить")])
def test_tekst_obnovlenie_bazy(bot, fajly, ozhid):
    vypushen(bot)
    sajt_zelenyj(bot)
    bot.gh.zadat(SHA_PREV, SHA_NEW, fajly=fajly)
    soobshchenie(bot, "/vylozhit_seychas")
    assert f"Обновление базы: {ozhid}\n" in poslednee(bot) + "\n"


def test_tekst_mnogo_punktov_i_obrezanie_github(bot):
    vypushen(bot)
    sajt_zelenyj(bot)
    bot.gh.zadat(SHA_PREV, SHA_NEW, kommity=tuple(f"Z{i}: задача {i}" for i in range(1, 16)), ahead_by=300)
    soobshchenie(bot, "/vylozhit_seychas")
    t = poslednee(bot)
    assert "На тесте 15 изменений," in t and "• Задача 12\n" in t and "• Задача 13" not in t and "• и ещё 3\n" in t
    assert "GitHub показал не все" in t and len(t) < 4096


def test_tekst_proverki_ne_projdeny(bot):
    d = {"at": "t", "proverki": {"health": {"ok": True}, "g1_shema": {"ok": False}}}
    assert B.Bot.proverki_stroka(d) == "❗ Проверки не пройдены: g1_shema"
    assert B.Bot.proverki_stroka({"at": "t"}).startswith("❗ Проверки не пройдены")


@pytest.mark.parametrize("n,s", [(1, "изменение"), (2, "изменения"), (4, "изменения"), (5, "изменений"), (11, "изменений"), (12, "изменений"),
                                 (21, "изменение"), (22, "изменения"), (100, "изменений")])
def test_mnogo(n, s):
    assert B.mnogo(n) == s


@pytest.mark.parametrize("vkh,vyh", [("Z150-n2: worktree_prune — тишина", "Worktree_prune — тишина"), ("feat(admin): меню", "Меню"),
                                     ("[c2] T-20261228-3 Z5-n1 шаг 2 — правка", "Правка"), ("Z172-n2 unknown: x", "Unknown: x"), ("Z150ish: x", "Z150ish: x"), ("Z165-n3 (❓21 директора): ❓ в сообщении", "❓ в сообщении"),
                                     ("просто текст `код` (TG 55)", "Просто текст код"), ("Fix: x", "X"), ("Z1", ""), ("", "")])
def test_zagolovok_kommita(vkh, vyh):
    assert B.zagolovok_kommita(vkh) == vyh


def test_zagolovok_dlinnyj_rezhetsya():
    t = B.zagolovok_kommita("слово " * 40)
    assert len(t) <= B.DLINA_STROKI + 1 and t.endswith("…")


def test_knopka_otkryt_test_i_otkaz_telegram(bot):
    bot.k["test_url"] = "https://test.example:8443/"
    vypushen(bot)
    sajt_zelenyj(bot)
    soobshchenie(bot, "/vylozhit_seychas")
    m = bot.api.tolko("sendMessage")[-1]
    assert m["reply_markup"]["inline_keyboard"][1] == [{"text": "Открыть тест", "url": "https://test.example:8443/"}]
    bot.api.url_otkaz = True
    soobshchenie(bot, "/vylozhit_seychas")
    m = bot.api.tolko("sendMessage")[-1]
    assert len(m["reply_markup"]["inline_keyboard"]) == 1 and "Тест: https://test.example:8443/" in m["text"]
    assert "без неё" in (bot.S / "zhurnal.log").read_text()


def test_net_url_net_knopki_otkryt_test(bot):
    vypushen(bot)
    sajt_zelenyj(bot)
    soobshchenie(bot, "/vylozhit_seychas")
    assert len(bot.api.tolko("sendMessage")[-1]["reply_markup"]["inline_keyboard"]) == 1


@pytest.mark.parametrize("chto,plokho", [({"zadachi": "relativnyj/put"}, "zadachi"), ({"test_url": "ftp://x"}, "test_url"),
                                         ({"test_url": 5}, "test_url"), ({"zadachi": "/abs/zadachi.tsv", "test_url": "https://t/"}, None),
                                         ({"zadachi": "", "test_url": ""}, None)])
def test_konfig_novye_polya(bot, tmp_path, chto, plokho):
    k = dict(bot.k, **chto)
    p = tmp_path / "bot.json"
    for x in ("token_fajl", "klyuch", "stend_allowed_signers", "sostoyanie"):
        k[x] = "/abs/" + x
    p.write_text(json.dumps(k))
    p.chmod(0o644)
    if plokho:
        with pytest.raises(B.Sboj, match=plokho):
            B.konfig_chitat(str(p))
    else:
        assert B.konfig_chitat(str(p))["github"] == "owner/remlab"


def test_github_sravnit_adres_i_oshibki(monkeypatch):
    vidno = {}

    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def urlopen(req, timeout):
        vidno.update(url=req.full_url, ua=req.get_header("User-agent"), t=timeout)
        return R(json.dumps({"status": "ahead"}).encode())
    monkeypatch.setattr(B.urllib.request, "urlopen", urlopen)
    assert B.github_sravnit("owner/remlab")(SHA_PREV, SHA_NEW) == {"status": "ahead"}
    assert vidno["url"] == f"https://api.github.com/repos/owner/remlab/compare/{SHA_PREV}...{SHA_NEW}" and vidno["t"] == 20
    with pytest.raises(B.Sboj, match="40 hex"):
        B.github_sravnit("owner/remlab")("main; rm -rf /", SHA_NEW)

    def http404(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "x", {}, io.BytesIO(b""))
    monkeypatch.setattr(B.urllib.request, "urlopen", http404)
    with pytest.raises(B.Sboj, match="HTTP 404"):
        B.github_sravnit("owner/remlab")(SHA_PREV, SHA_NEW)


# ── Z172-n2: кнопка одобряет ТОЛЬКО показанный digest ──

def test_novaya_versiya_posle_pokaza_pokaz_ustarel(bot):
    vypushen(bot)
    sajt_zelenyj(bot)
    soobshchenie(bot, "/vylozhit_seychas")
    sajt_zelenyj(bot, sha=SHA_4, dig=DIG_4, at="2026-12-23T11:00:00Z")           # тест обновился после показа
    bot.gh.zadat(SHA_PREV, SHA_4, kommity=("Z1-n1 а", "Z2-n1 б"))
    n1 = nazhat(bot)
    assert itog(bot).startswith("⌛ Показ устарел: на тесте уже другая версия сайта. Ничего не выложено — ниже новый показ.")
    assert resheniya(bot, "sajt") == [] and not (bot.S / "vypuski" / "sajt-soglasie.json").exists()
    assert (bot.S / "ispolzovano" / f"{n1}.json").exists()
    t = poslednee(bot)                                                          # новый показ — уже другой digest
    assert f"версия {SHA_4[:12]} · digest {DIG_4[7:19]}" in t and "Выложить сейчас" in str(bot.api.tolko("sendMessage")[-1]["reply_markup"])
    n2 = nazhat(bot)
    assert n2 != n1 and itog(bot).startswith("✅ Принято: сайт 444444444444")
    assert [json.loads(p.read_text())["digest"] for p in resheniya(bot, "sajt")] == [DIG_4]


def test_prod_sdvinulsya_posle_pokaza_pokaz_ustarel(bot):
    vypushen(bot)
    sajt_zelenyj(bot)
    sajt_zelenyj(bot, sha=SHA_4, dig=DIG_4, at="2026-12-23T08:00:00Z")
    bot.gh.zadat(SHA_PREV, SHA_NEW, kommity=("Z1-n1 а", "Z2-n1 б"))
    soobshchenie(bot, "/vylozhit_seychas")
    vypushen(bot, SHA_3)                                                        # кто-то выложил другое — показанное сравнение (с прежним продом) уже неверно
    nazhat(bot)
    assert "основной сайт уже обновили" in itog(bot) and resheniya(bot, "sajt") == []
    assert f"на сайте сейчас {SHA_3[:12]}" in poslednee(bot)


def test_pokazannoe_uzhe_vylozheno_ne_podpisyvaem(bot):
    vypushen(bot)
    sajt_zelenyj(bot)
    soobshchenie(bot, "/vylozhit_seychas")
    vypushen(bot, SHA_NEW)                                                      # исполнитель выложил то, что было показано (другая кнопка)
    nazhat(bot)
    assert "основной сайт уже обновили" in itog(bot) and resheniya(bot, "sajt") == []
    assert "нового нет" in poslednee(bot)


def test_pokazannoe_tolko_pokazannoe_esli_novoe_ne_proverit(bot):
    """после показа появилась новая запись, но GitHub не отвечает → кнопка выкладывает ровно показанный digest (он проверен), новую не трогает"""
    vypushen(bot)
    sajt_zelenyj(bot)
    soobshchenie(bot, "/vylozhit_seychas")
    sajt_zelenyj(bot, sha=SHA_4, dig=DIG_4, at="2026-12-23T11:00:00Z")
    bot.gh.ruhnut = True
    nazhat(bot)
    assert itog(bot).startswith("✅ Принято: сайт 222222222222")
    d = json.loads(resheniya(bot, "sajt")[0].read_text())
    assert d["digest"] == DIG and d["sha"] == SHA_NEW


def test_pokaz_aktualen_nichego_ne_menyaetsya(bot):
    vypushen(bot)
    sajt_zelenyj(bot)
    soobshchenie(bot, "/vylozhit_seychas")
    nazhat(bot)
    assert itog(bot).startswith("✅ Принято") and len(bot.api.tolko("sendMessage")) == 1


def test_try_novyj_snimok_posle_pokaza_pokaz_ustarel(bot):
    try_zelenyj(bot)
    soobshchenie(bot, "/vylozhit_seychas")
    d = ZL.zapis_try("9" * 64, "/x/snimok-novyj", REPO_SHA, ["a.json"], None, {"zapisannye": (True, "12/12")}, "2026-12-24T10:00:00Z")
    ZL.podpisat_try(d, bot.stend["klyuch"], bot.S / "vhod" / "try")
    nazhat(bot)
    assert "на тесте уже другой снимок /try" in itog(bot) and resheniya(bot, "zhivoy") == []
    assert "snimok-novyj" in poslednee(bot)


def test_proverka_aktualnosti_ne_proshla_ne_podpisyvaem(bot):
    """прод сдвинулся, а GitHub не отвечает → «Не принято», ничего не подписано"""
    vypushen(bot)
    sajt_zelenyj(bot)
    soobshchenie(bot, "/vylozhit_seychas")
    vypushen(bot, SHA_3)
    bot.gh.ruhnut = True
    sajt_zelenyj(bot, sha=SHA_4, dig=DIG_4, at="2026-12-23T11:00:00Z")
    nazhat(bot)
    assert "основной сайт уже обновили" in itog(bot) and resheniya(bot, "sajt") == []
    assert "Не смог проверить" in poslednee(bot)                                # новый показ собрать не вышло — GitHub молчит, ничего не предложено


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


# ── Z101-knopka: кнопка «Выкладка» в теме группы (владелец TG 1255): показ в группу, нажимает только он ──

GRUPPA, TEMA = -1005835219050, 8


@pytest.fixture
def botg(bot):
    bot.gruppa, bot.tema = GRUPPA, TEMA
    return bot


def v_teme(bot, tekst, frm=VLADELEC, chat=GRUPPA, tema=TEMA, tip="supergroup"):
    m = {"from": {"id": frm}, "chat": {"id": chat, "type": tip}, "text": tekst}
    if tema is not None:
        m["message_thread_id"] = tema
    bot.obnovlenie({"update_id": 1, "message": m})


def nazhat_v_teme(bot, data, frm=VLADELEC, mid=None, chat=GRUPPA, tema=TEMA, tip="supergroup", tekst="x"):
    m = {"message_id": mid or bot.api.mid, "chat": {"id": chat, "type": tip}, "text": tekst}
    if tema is not None:
        m["message_thread_id"] = tema
    bot.obnovlenie({"update_id": 2, "callback_query": {"id": "cq", "from": {"id": frm}, "data": data, "message": m}})


def nonce_posledn(bot):
    return bot.api.tolko("sendMessage")[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"].split(":")[1]


def test_knopka_vykladka_menyu_v_teme(botg):
    v_teme(botg, "Выкладка")
    p = botg.api.tolko("sendMessage")[-1]
    assert (p["chat_id"], p["message_thread_id"]) == (GRUPPA, TEMA)
    assert [b["callback_data"] for b in p["reply_markup"]["inline_keyboard"][0]] == ["vy:seychas", "vy:nochyu"]


def test_knopka_pokaz_v_teme_i_da_tolko_ot_vladelca(botg):
    sajt_zelenyj(botg)
    v_teme(botg, "Выкладка")
    nazhat_v_teme(botg, "vy:seychas")
    p = botg.api.tolko("sendMessage")[-1]
    assert (p["chat_id"], p["message_thread_id"]) == (GRUPPA, TEMA) and "На тесте" in p["text"]      # показ — в тему, не в личку
    n = nonce_posledn(botg)
    pr = json.loads((botg.S / "predlozheniya" / f"{n}.json").read_text())
    assert pr["chat"] == GRUPPA
    nazhat_v_teme(botg, "da:" + n, frm=CHUZHOJ)          # другой участник группы
    assert botg.api.tolko("answerCallbackQuery")[-1:] == [{"callback_query_id": "cq", "text": "Смотрю, что можно выложить"}]
    assert (botg.S / "predlozheniya" / f"{n}.json").exists() and resheniya(botg, "sajt") == []
    assert "чужое нажатие: from 777" in (botg.S / "zhurnal.log").read_text()
    nazhat_v_teme(botg, "da:" + n)
    assert len(resheniya(botg, "sajt")) == 1
    assert botg.api.tolko("editMessageText")[-1]["chat_id"] == GRUPPA


@pytest.mark.parametrize("kak", ["druguyu_temu", "bez_temy", "druguyu_gruppu", "chuzhoj", "tema_ne_zadana"])
def test_v_gruppe_ne_ot_vladelca_ili_ne_ta_tema_ignor(botg, kak):
    sajt_zelenyj(botg)
    if kak == "tema_ne_zadana":
        botg.gruppa = botg.tema = None
    kw = {"druguyu_temu": {"tema": 9}, "bez_temy": {"tema": None}, "druguyu_gruppu": {"chat": -100777}, "chuzhoj": {"frm": CHUZHOJ},
          "tema_ne_zadana": {}}[kak]
    v_teme(botg, "/vylozhit_seychas", **kw)
    assert botg.api.tolko("sendMessage") == []
    nazhat_v_teme(botg, "vy:seychas", **kw)
    assert botg.api.tolko("sendMessage") == [] and botg.api.tolko("answerCallbackQuery") == []
    assert "чужое" in (botg.S / "zhurnal.log").read_text()


def test_komanda_v_teme_s_imenem_bota(botg):
    sajt_zelenyj(botg)
    v_teme(botg, "/vylozhit_nochyu@remlabpush_bot")
    p = botg.api.tolko("sendMessage")[-1]
    assert p["message_thread_id"] == TEMA and "Выложить ночью" in p["reply_markup"]["inline_keyboard"][0][0]["text"]


def test_lichka_rabotaet_kak_ran_she_i_otvet_v_lichku(botg):
    sajt_zelenyj(botg)
    soobshchenie(botg, "/vylozhit_seychas")
    p = botg.api.tolko("sendMessage")[-1]
    assert p["chat_id"] == VLADELEC and "message_thread_id" not in p
    nazhat(botg)
    assert len(resheniya(botg, "sajt")) == 1


def test_da_ne_ot_togo_chata_ne_prinimaetsya(botg):
    """показ ушёл в личку; кнопку с тем же nonce и номером сообщения «нажали» в теме группы — не принято, ничего не подписано"""
    sajt_zelenyj(botg)
    soobshchenie(botg, "/vylozhit_seychas")
    n = nonce_posledn(botg)
    nazhat_v_teme(botg, "da:" + n, mid=botg.api.mid)
    assert resheniya(botg, "sajt") == []
    assert "не от этого сообщения" in itog(botg)


def test_uvedomleniya_v_temu_esli_zadana(botg):
    u = botg.S / "uvedomleniya"
    u.mkdir()
    (u / "1.json").write_text(json.dumps({"tekst": "выкладка 2222: готово"}))
    botg.uvedomit()
    p = botg.api.tolko("sendMessage")[-1]
    assert (p["chat_id"], p["message_thread_id"]) == (GRUPPA, TEMA)


@pytest.mark.parametrize("chto,plokho", [({"gruppa_chat_id": GRUPPA, "gruppa_tema": TEMA}, None), ({"gruppa_chat_id": GRUPPA}, "только вместе"),
                                         ({"gruppa_tema": TEMA}, "только вместе"), ({"gruppa_chat_id": 5, "gruppa_tema": TEMA}, "только вместе"),
                                         ({"gruppa_chat_id": GRUPPA, "gruppa_tema": 0}, "только вместе"),
                                         ({"gruppa_chat_id": "-100", "gruppa_tema": TEMA}, "только вместе")])
def test_konfig_gruppa(bot, tmp_path, chto, plokho):
    k = dict(bot.k, **chto)
    p = tmp_path / "bot.json"
    for x in ("token_fajl", "klyuch", "stend_allowed_signers", "sostoyanie"):
        k[x] = "/abs/" + x
    p.write_text(json.dumps(k))
    p.chmod(0o644)
    if plokho:
        with pytest.raises(B.Sboj, match=plokho):
            B.konfig_chitat(str(p))
    else:
        assert B.konfig_chitat(str(p))["gruppa_tema"] == TEMA


def test_pokaz_ustarel_pri_nazhatii_v_teme_novyj_pokaz_v_temu(botg):
    """Правка по приёмке a15: после «Показ устарел» новый показ уходит туда же, где нажали (группа + тема), а не в личку."""
    vypushen(botg)
    sajt_zelenyj(botg)
    v_teme(botg, "Выкладка")
    nazhat_v_teme(botg, "vy:seychas")
    n1 = nonce_posledn(botg)
    sajt_zelenyj(botg, sha=SHA_4, dig=DIG_4, at="2026-12-23T11:00:00Z")           # тест обновился после показа
    botg.gh.zadat(SHA_PREV, SHA_4, kommity=("Z1-n1 а", "Z2-n1 б"))
    nazhat_v_teme(botg, "da:" + n1)
    assert "Показ устарел" in itog(botg) and resheniya(botg, "sajt") == []
    p = botg.api.tolko("sendMessage")[-1]
    assert (p["chat_id"], p["message_thread_id"]) == (GRUPPA, TEMA) and f"версия {SHA_4[:12]}" in p["text"]
    assert not [x for x in botg.api.tolko("sendMessage") if x["chat_id"] == botg.vladelec]       # в личку ничего не ушло
    pr = json.loads((botg.S / "predlozheniya" / f"{nonce_posledn(botg)}.json").read_text())
    assert pr["chat"] == GRUPPA                                                    # «Да» нового показа привязано к группе
