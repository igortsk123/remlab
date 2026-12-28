"""Z113 (совет 25.12, шаг 4): деньги. Нет цены машины → считаем по самой дорогой цене её класса и говорим владельцу К3 (без сумм), ничего не гасим;
пороги с экрана «Пороги» — каждый исполняется кодом; месяц предохранителя у сторожа и контроллера один и тот же."""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_storozh_boevoj import G, T0, s, vmid  # noqa: E402,F401

from tools.azure.bot import klyuch_bot as B  # noqa: E402
from tools.azure.kontroller import kontroller as K  # noqa: E402
from tools.azure.kontroller import porogi as P  # noqa: E402


def vm(sku, spot=False):
    return dict(tip="vm", sku=sku, spot=spot, loc="uksouth")


def test_tsena_izvestnaya_idet_kak_est_i_neizvestnaya_po_maksimumu_klassa():
    ceny = {"Standard_D4as_v5|obych": 0.2, "Standard_D8as_v5|spot": 0.9, "Standard_NC24ads_A100_v4|obych": 3.67, "neizvestnaya_chas": 10.0}
    assert G.tsena_dlya_scheta(vm("Standard_D4as_v5"), ceny) == (0.2, "est")
    assert G.tsena_dlya_scheta(vm("Standard_D8as_v5"), ceny) == (0.2, "maks")                         # обычная CPU без цены: максимум обычных CPU, A100 не в счёт, spot не в счёт
    assert G.tsena_dlya_scheta(vm("Standard_D4as_v5", spot=True), ceny) == (0.9, "maks")              # spot без цены — максимум spot CPU
    assert G.tsena_dlya_scheta(vm("Standard_NC48ads_A100_v4"), ceny) == (3.67, "maks")                # видеокарта без цены — максимум видеокарт
    assert G.tsena_dlya_scheta(vm("Standard_NV36ads_A10_v5", spot=True), ceny) == (10.0, "maks")      # в классе нет ни одной цены — запасное
    assert G.tsena_dlya_scheta(vm("Standard_D8as_v5"), {}) == (10.0, "maks")


def test_tsena_ne_beret_chuzhie_klyuchi_kluchi_s_nulem_i_ne_chisla():
    ceny = {"Standard_D4as_v5|obych": 0.2, "Standard_D8as_v5|obych": 0, "sboj": {"x|obych": "t"}, "ca_vcpu_s": 5, "kurs|obych": True, "Standard_D8as_v5|uksouth|obych": 0.3}
    assert G.tsena_dlya_scheta(vm("Standard_D4as_v5", spot=False), dict(ceny, **{"Standard_D4as_v5|uksouth|obych": 0.25}))[0] == 0.25
    assert G.tsena_dlya_scheta(vm("Standard_D8as_v5"), {k: v for k, v in ceny.items() if "uksouth" not in k}) == (0.2, "maks")


def test_bez_ceny_tolko_rabotayushchie_i_ne_pri_vremennom_sboe():
    now = T0
    sn = dict(resursy=[dict(vm("Standard_D8as_v5"), rabotaet=True), dict(vm("Standard_D4as_v5"), rabotaet=False), dict(vm("Standard_D4as_v5"), rabotaet=True)])
    assert G.bez_ceny(sn, {"Standard_D4as_v5|uksouth|obych": 0.2}, now) == ["Standard_D8as_v5"]
    assert G.bez_ceny(sn, {"Standard_D4as_v5|uksouth|obych": 0.2, "Standard_D8as_v5|uksouth|obych": 0.4}, now) == []
    sboj = {"Standard_D8as_v5|uksouth|obych": (now - timedelta(minutes=5)).isoformat()}
    assert G.bez_ceny(sn, {"Standard_D4as_v5|uksouth|obych": 0.2, "sboj": sboj}, now) == []            # сайт цен лёг 5 минут назад — льгота


def test_predokhranitel_schitaet_bez_ceny_po_maksimumu_klassa_a_ne_nulem(s):
    s.ceny.write_text(json.dumps({"Standard_D4as_v5|obych": 2.0, "Standard_D4as_v5|spot": 2.0}))
    s.fa.vm("vm1", minut=5, spot=False, cpu=90.0)                                           # D8as, цены нет и в файле нет — считаем как самая дорогая CPU (2 долл./ч)
    s.fa.kod["prices.azure.com"] = 500
    s.tik("boevoj", now=T0)
    p = s.tik("boevoj", now=T0 + timedelta(minutes=30))
    assert 0.9 < p["chas"] < 1.1, p                                                            # 30 минут × 2 долл./ч = 1; не ноль и не запасные 10 × 0,5
    assert s.fa.zapisi() == []                                                                 # и не гасит


def test_k3_ceny_s_30_minuty_odno_soobshchenie_snova_izvestny_odno_i_bez_deneg(s):
    s.ceny.write_text("{}")
    s.fa.vm("vm1", minut=5, spot=False, cpu=90.0)
    s.fa.kod["prices.azure.com"] = 500
    for k in (0, 16, 25):
        s.tik("boevoj", now=T0 + timedelta(minutes=k))
    assert s.outbox() == []                                                                    # до 30-й минуты тишина
    s.tik("boevoj", now=T0 + timedelta(minutes=40))                                            # счёт «не известны» идёт с 16-й минуты (первые 15 — льгота сбоя сайта цен)
    assert s.outbox() == []
    s.tik("boevoj", now=T0 + timedelta(minutes=47))
    s.tik("boevoj", now=T0 + timedelta(minutes=48))
    ob = s.outbox()
    assert len(ob) == 1 and "❗ цены размеров машин не известны уже 31 мин" in ob[0] and "Standard_D8as_v5" in ob[0], ob
    assert not re.search(r"долл|\$|£|[0-9]+[.,][0-9]+", ob[0]), ob[0]
    del s.fa.kod["prices.azure.com"]                                                           # сайт цен снова отвечает
    s.tik("boevoj", now=T0 + timedelta(minutes=60))
    ob = s.outbox()
    assert len(ob) == 2 and "цены размеров машин снова известны (не были известны 44 мин)" in " ".join(ob), ob
    s.tik("boevoj", now=T0 + timedelta(minutes=65))
    assert len(s.outbox()) == 2                                                                # дальше тишина


def test_k3_ceny_v_chtenii_tozhe_idet_a_cena_iz_fajla_k3_ne_daet(s):
    s.ceny.write_text(json.dumps({"Standard_D8as_v5|obych": 0.4, "Standard_D8as_v5|spot": 0.1}))
    s.fa.vm("vm1", minut=5, spot=False, cpu=90.0)
    s.fa.kod["prices.azure.com"] = 500
    for k in (0, 31, 70):
        s.tik("chitat", now=T0 + timedelta(minutes=k))
    assert s.outbox() == [] and s.fa.zapisi() == []                                            # цена есть в файле → не «неизвестна», К3 нет
    s.ceny.write_text("{}")
    for k in (80, 115):
        s.tik("chitat", now=T0 + timedelta(minutes=k))
    assert len([x for x in s.outbox() if "цены размеров машин не известны" in x]) == 1


def test_ekran_bota_k3_ceny_slovami_bez_deneg():
    import tools.azure.bot.trevogi_ekran as TE
    t = TE.razobrat("❗ цены размеров машин не известны уже 35 мин: Standard_D8as_v5 — расход считается по самой дорогой цене такого класса")
    assert t is not None
    tekst = str(t)
    assert "Не знаю цену машины" in tekst and "Standard_D8as_v5" in tekst and "ничего не выключал" in tekst and "долл" not in tekst
    assert B.Bot.K3_VIDY and any(v[0] == "k3_ceny" for v in B.Bot.K3_VIDY)


# ── пороги: каждый исполняется ────────────────────────────────────────────────────────────────────────────────────────────────────────────
KORNI = os.path.join(os.path.dirname(__file__), "..", "..", "azure")


def kod_bez_kommentariev(*puti):
    out = []
    for p in puti:
        for ln in open(os.path.join(KORNI, p), encoding="utf-8"):
            if not ln.lstrip().startswith("#"):
                out.append(ln.split("  # ", 1)[0])
    return "\n".join(out)


NE_ISPOLNYAETSYA = P.NE_ISPOLNYAETSYA


def listya(d, pref=""):
    for k, v in d.items():
        if isinstance(v, dict):
            yield from listya(v, pref + k + ".")
        else:
            yield pref + k


def test_kazhdyj_porog_iz_fajla_ispolnyaetsya_kodom_kontrollera_ili_storozha():
    kod = kod_bez_kommentariev("kontroller/kontroller.py", "storozh/remlab_guard.py", "storozh/azure_storozh.py")
    ne_najdeny = []
    for put in listya(P.PO_UMOLCHANIYU):
        imya = put.split(".")[-1]
        if put in NE_ISPOLNYAETSYA:
            assert not re.search(r"[\x27\"]" + imya + r"[\x27\"]", kod), f"{put}: теперь исполняется — уберите из NE_ISPOLNYAETSYA"
            continue
        if not re.search(r"[\x27\"]" + re.escape(imya) + r"[\x27\"]", kod):
            ne_najdeny.append(put)
    assert not ne_najdeny, f"пороги без исполнения (добавьте исполнение или уберите с экрана и из NE_ISPOLNYAETSYA): {ne_najdeny}"


def test_na_ekrane_porogov_tolko_ispolnyaemye_i_podpisi_ne_vrut():
    for put in B.PODPISI_POROGOV:
        if put.startswith(B.SERVIS_PREFIKS):                                                     # Z182: переключатель сервиса, не число — его исполняют контроллер и сторож (servis_vklyuchen)
            assert put[len(B.SERVIS_PREFIKS):] in P.SERVISY_IMENA, put
            continue
        if put in B.FLAGI:                                                                           # Z182-n3: флаги боевой остановки — тоже не числа; исполняет сторож
            assert put in (P.BOEVOJ_OSTANOVKA, P.CPU_VO_PROGON) and ('"' + put + '"' in kod_bez_kommentariev("storozh/remlab_guard.py") or "'" + put + "'" in kod_bez_kommentariev("storozh/remlab_guard.py")), put
            continue
        assert put not in NE_ISPOLNYAETSYA, put
        assert put in set(listya(P.PO_UMOLCHANIYU)), put                                         # на экране нет порога, которого нет в файле
    assert "Остаток кредита не обновляли дольше" in B.PODPISI_POROGOV["balans_blok_dnej"][0]    # подпись совпадает с делом: кода «хватит меньше» нет, есть «баланс устарел»


def test_mesyac_predokhranitelya_u_storozha_i_kontrollera_odin_i_tot_zhe():
    start = datetime(2026, 11, 28, 9, 0, tzinfo=timezone.utc)
    for dni in (0, 5, 29.9, 30, 30.1, 59, 60, 61, 95):
        now = start + timedelta(days=dni)
        assert G.nachalo_mesyaca(start, now) == K.nachalo_mesyaca(start, now), dni
