"""Z4251: сводка этапов владельца кодом — правила подсчёта, честность «нет данных», прирост, вывод.
Запуск (cpu1): bash ~/remlab-logs/na-azure pytest tools/assets/tests/test_svodka_etapov.py -q -p no:cacheprovider. Номера товаров — только здесь (два синтетических протокола и добавки)."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import svodka_etapov as V  # noqa: E402


def etap(imya, status="OK", vhod="h0", vyhod="h0", izm=None, popytki=None, prichina=""):
    return {"etap": imya, "obyazatelnyj": True, "status": status, "vhod_sha256": vhod, "vyhod_sha256": vyhod,
            "popytki": popytki or [{"k": 1, "rc": 0, "prichina": ""}], "izmereniya": izm or {}, "prichina": prichina}


def proverki(rules=("R07",), defekty=None, status="OK", vhod="h1", prichina=""):
    """Этап независимой проверки: правила измерены (primenimo), дефекты — как переданы."""
    return etap("proverki", status, vhod, vhod, prichina=prichina,
                izm={"primenimo": [{"pravilo": r, "part_id": "d1"} for r in rules], "defekty": defekty or []})


def protokol(pid, etapy, status="PASS"):
    ch = [{"etap": e["etap"], "vhod": e["vhod_sha256"], "vyhod": e["vyhod_sha256"]} for e in etapy]
    return {"product_id": pid, "status": status, "prichina": "", "etapy": etapy, "neopredelennye": [], "ves": {"status": "ОК"}, "cepochka_heshey": ch}


def polozhit(koren, pid, p):
    d = os.path.join(str(koren), pid)
    os.makedirs(d, exist_ok=True)
    json.dump(p, open(os.path.join(d, "itog-protokol.json"), "w", encoding="utf-8"), ensure_ascii=False)


def ispravlen(rule="R07"):
    return [{"pravilo": rule, "part_id": "d1", "oblast": "a", "sostoyanie": "ispravlen"}]


def dva_protokola(koren):
    """n1: ткань исправлена и проверена, цвет KEEP без измерения правил; n2: ткань UNKNOWN, пятна — модель не менялась, проверка доказала."""
    polozhit(koren, "n01", protokol("n01", [etap("cvet", "KEEP", "h0", "h0"), etap("tkan", "OK", "h0", "h1"),
                                          proverki(("R07",), ispravlen("R07"))]))
    polozhit(koren, "n02", protokol("n02", [etap("tkan", "UNKNOWN", "h0", "h0", prichina="нет файла входов tkan_vhody.json (библиотека)"),
                                          etap("pyatna", "KEEP", "h0", "h0", prichina="измерено, править нечего"),
                                          proverki(("R10",), vhod="h0")], status="UNKNOWN"))


def test_dva_protokola_znamenateli_i_dolya(tmp_path):
    dva_protokola(tmp_path)
    s = V.svodka(str(tmp_path), zhaloby={"n01"})
    e = s["etapy"]
    assert (e["tkan"]["N"], e["tkan"]["M"], e["tkan"]["dokazano"]) == (1, 2, 0)          # n1 исправлен и проверен, n2 — UNKNOWN
    assert e["tkan"]["gotovo_ids"] == ["n01"] and e["tkan"]["ne_gotovo"] == {"n02": "unknown"}
    assert e["tkan"]["meshaet"] == {"prichina": "нет файла входов tkan_vhody.json (библиотека)", "tovarov": 1}
    assert (e["pyatna"]["N"], e["pyatna"]["M"], e["pyatna"]["dokazano"]) == (0, 1, 1)     # только n2 имеет этап; правка не требовалась — доказано
    assert e["pyatna"]["dokazano_ids"] == ["n02"] and e["pyatna"]["meshaet"] is None
    assert (e["derevo"]["N"], e["derevo"]["M"]) == (0, 0) and e["derevo"]["meshaet"] is None   # применимых нет: 0/0, а не выдуманный знаменатель
    assert (e["cvet"]["N"], e["cvet"]["M"]) == (0, 1)                                      # знаменатель — по жалобам
    assert "не измерены" in e["cvet"]["meshaet"]["prichina"]                               # KEEP без измерения — не доказательство
    assert s["Q"]["n"] == 1 and s["Q"]["iz"] == 67 and s["Q"]["q_proc"] == 1.5 and s["Q"]["ids"] == ["n01"]
    assert len(s["bez_protokola"]) == 65 and s["protokolov"] == 2


def test_cvet_bez_faila_zhalob_net_dannyh(tmp_path):
    dva_protokola(tmp_path)
    c = V.svodka(str(tmp_path))["etapy"]["cvet"]
    assert c["M"] is None and c["N"] is None and "жалоб" in c["prichina"]
    assert "нет данных" in V.tekst_md(V.svodka(str(tmp_path)))


def test_zhaloba_na_tovar_bez_protokola_ostayotsya_v_znamenatele(tmp_path):
    dva_protokola(tmp_path)
    c = V.svodka(str(tmp_path), zhaloby={"n01", "n09"})["etapy"]["cvet"]
    assert c["M"] == 2 and c["ne_gotovo"]["n09"] == "net_protokola"


def test_neprimenimo_ne_vhodit_v_znamenatel(tmp_path):
    polozhit(tmp_path, "n01", protokol("n01", [etap("korpus", "KEEP", izm={"korpus.status_koda": "neprimenimo"}, prichina="неприменимо: нет корпусных деталей"),
                                             proverki(("R05",), vhod="h0")]))
    polozhit(tmp_path, "n02", protokol("n02", [etap("korpus", "OK", "h0", "h1"), proverki(("R05",), ispravlen("R05"))]))
    k = V.svodka(str(tmp_path))["etapy"]["korpus"]
    assert (k["N"], k["M"]) == (1, 1) and k["gotovo_ids"] == ["n02"]


def test_neispravlennyj_defekt_ne_daet_gotovo(tmp_path):
    for sost in ("naiden", "unknown", "fail", "vneseno"):
        d = [{"pravilo": "R07", "part_id": "d1", "oblast": "a", "sostoyanie": sost}]
        polozhit(tmp_path, "n01", protokol("n01", [etap("tkan", "OK", "h0", "h1"), proverki(("R07",), d)]))
        t = V.svodka(str(tmp_path))["etapy"]["tkan"]
        assert (t["N"], t["dokazano"], t["M"]) == (0, 0, 1), sost
        assert "по проверке остались нарушения: R07" in t["meshaet"]["prichina"]


def test_ostavleno_po_pravilu_ne_meshaet(tmp_path):
    d = [{"pravilo": "R07", "part_id": "d1", "oblast": "a", "sostoyanie": "ostavlen"}]
    polozhit(tmp_path, "n01", protokol("n01", [etap("tkan", "OK", "h0", "h1"), proverki(("R07",), d)]))
    assert V.svodka(str(tmp_path))["etapy"]["tkan"]["N"] == 1


def test_defekt_chuzhogo_pravila_ne_meshaet_etapu(tmp_path):
    d = [{"pravilo": "R10", "part_id": "d1", "oblast": "a", "sostoyanie": "naiden"}]       # R10 — этап пятен, не ткани
    polozhit(tmp_path, "n01", protokol("n01", [etap("tkan", "OK", "h0", "h1"), proverki(("R07", "R10"), d)]))
    s = V.svodka(str(tmp_path))["etapy"]
    assert s["tkan"]["N"] == 1


def test_proverka_ne_proshla_ili_net_proverok(tmp_path):
    polozhit(tmp_path, "n01", protokol("n01", [etap("tkan", "OK", "h0", "h1"), proverki(("R07",), ispravlen(), status="UNKNOWN", prichina="нет меры R04")], status="UNKNOWN"))
    polozhit(tmp_path, "n02", protokol("n02", [etap("tkan", "OK", "h0", "h1")], status="UNKNOWN"))
    t = V.svodka(str(tmp_path))["etapy"]["tkan"]
    assert (t["N"], t["M"]) == (0, 2)
    assert t["ne_gotovo"] == {"n01": "ne_podtverzhdeno", "n02": "ne_podtverzhdeno"}


def test_bez_izmereniya_pravil_keep_ne_dokazatelstvo(tmp_path):
    polozhit(tmp_path, "n01", protokol("n01", [etap("pyatna", "KEEP"), proverki(("R07",), vhod="h0")]))      # проверка мерила R07, а не правила пятен
    p = V.svodka(str(tmp_path))["etapy"]["pyatna"]
    assert p["dokazano"] == 0 and p["ne_gotovo"] == {"n01": "ne_podtverzhdeno"}


def test_net_ispolnitelya_i_fail_nazvany_slovami(tmp_path):
    polozhit(tmp_path, "n01", protokol("n01", [etap("metall", "NET_KODA", prichina="скрипта этапа нет"), etap("zashita", "NET_KODA"), proverki(("R22a",), vhod="h0")], status="UNKNOWN"))
    polozhit(tmp_path, "n02", protokol("n02", [etap("derevo", "FAIL", prichina="нет карты граней /home/x/n2.grani.npz; ещё"), proverki(("R17",), vhod="h0")], status="FAIL"))
    s = V.svodka(str(tmp_path))["etapy"]
    assert s["hrom"]["meshaet"] == {"prichina": "исполнителя этапа нет: metall", "tovarov": 1} and s["hrom"]["ne_gotovo"] == {"n01": "net_ispolnitelya"}
    assert s["derevo"]["ne_gotovo"] == {"n02": "fail"} and "/home" not in s["derevo"]["meshaet"]["prichina"] and ";" not in s["derevo"]["meshaet"]["prichina"]


def test_samaya_chastaya_prichina(tmp_path):
    for i, why in enumerate(["нет файла A", "нет файла B", "нет файла B"], 1):
        polozhit(tmp_path, "n%02d" % i, protokol("n%02d" % i, [etap("tkan", "UNKNOWN", prichina=why)], status="UNKNOWN"))
    assert V.svodka(str(tmp_path))["etapy"]["tkan"]["meshaet"] == {"prichina": "нет файла B", "tovarov": 2}


def test_otkat_schitaetsya_i_ne_zaschityvaetsya(tmp_path):
    polozhit(tmp_path, "n01", protokol("n01", [etap("tkan", "OK", "h0", "h1", popytki=[{"k": 1, "rc": 0, "prichina": "", "otkat": True}]), proverki(("R07",), ispravlen())]))
    polozhit(tmp_path, "n02", protokol("n02", [etap("tkan", "OTKAT", "h0", "h0", prichina="откат: ухудшило"), proverki(("R07",), ispravlen(), vhod="h0")], status="UNKNOWN"))
    polozhit(tmp_path, "n03", protokol("n03", [etap("tkan", "OK", "h0", "h1"), proverki(("R07",), ispravlen())]))
    t = V.svodka(str(tmp_path))["etapy"]["tkan"]
    assert t["otkatov"] == 2 and t["otkat_ids"] == ["n01", "n02"]
    assert t["N"] == 1 and t["gotovo_ids"] == ["n03"] and t["M"] == 3


def test_prirost_i_novye_k_proshloj_svodke(tmp_path):
    for i in (1, 2, 3):
        polozhit(tmp_path, "n%02d" % i, protokol("n%02d" % i, [etap("tkan", "OK", "h0", "h1"), proverki(("R07",), ispravlen())]))
    pr = {"tkan": {"n": 1, "ids": ["n01"]}, "Q": {"n": 0, "ids": []}}
    s = V.svodka(str(tmp_path), proshloe=pr)
    assert s["etapy"]["tkan"]["N"] == 3 and s["etapy"]["tkan"]["prirost"] == 2 and s["etapy"]["tkan"]["novye_ids"] == ["n02", "n03"]
    assert s["Q"]["prirost"] == 3 and s["Q"]["novye_ids"] == ["n01", "n02", "n03"]
    assert V.svodka(str(tmp_path))["etapy"]["tkan"]["prirost"] is None                    # первой сводки сравнивать не с чем — не ноль


def test_q_tolko_polnostyu_godnye(tmp_path):
    polozhit(tmp_path, "n01", protokol("n01", [etap("tkan", "OK", "h0", "h1"), proverki(("R07",), ispravlen())]))
    polozhit(tmp_path, "n02", protokol("n02", [etap("tkan", "OK", "h0", "h1"), proverki(("R07",), ispravlen())], status="FAIL"))
    s = V.svodka(str(tmp_path))
    assert s["Q"]["ids"] == ["n01"] and s["etapy"]["tkan"]["N"] == 2                       # этап пройден у обоих, но полностью годен один


def test_md_markdownv2_ssylka_i_ekranirovanie(tmp_path):
    dva_protokola(tmp_path)
    s = V.svodka(str(tmp_path), zhaloby={"n01"})
    md = V.tekst_md(s, "https://x.test/p?etap={etap}&novye={novye}")
    assert md.startswith("*Сводка этапов владельца*")
    assert "*Полностью годны:* 1 из 67 \\= 1,5 %" in md
    assert "[посмотреть новые \\(1\\)](https://x.test/p?etap=tkan&novye=n01)" in md
    assert "исправлено и проверено *1/2*" in md and "первая сводка" in md
    assert "правка не требовалась \\(доказано\\): 1" in md
    assert "Без протокола интегратора: 65" in md
    assert V.esc("a.b-c(d)!") == "a\\.b\\-c\\(d\\)\\!"
    assert "ссылка не задана" in V.tekst_md(s)


def test_chitat_zhaloby_tolko_stroki_s_zhalobo(tmp_path):
    f = tmp_path / "z.tsv"
    f.write_text("id\tzhaloby\tdefekt\nn01\tZH-01\tа\nn02\t\tб\nn3\tZH-02\tв\n", encoding="utf-8")
    assert V.chitat_zhaloby(str(f)) == {"n01", "n03"}


def test_cli_dva_zapuska_sostoyanie_i_vosproizvodimost(tmp_path, capsys):
    kor, out = tmp_path / "pr", tmp_path / "out"
    dva_protokola(kor)
    f = tmp_path / "z.tsv"
    f.write_text("id\tzhaloby\nn01\tZH-01\n", encoding="utf-8")
    args = ["--protokoly", str(kor), "--zhaloby", str(f), "--out", str(out), "--ssylka-shablon", "https://x.test/{etap}"]
    assert V.main(args) == 0
    j1 = (out / "svodka-etapov.json").read_bytes()
    assert (out / "svodka-etapov.md").exists() and (out / V.FNAME_SOSTOYANIE).exists()
    assert "Ткань 1/2" in capsys.readouterr().out
    polozhit(kor, "n03", protokol("n03", [etap("tkan", "OK", "h0", "h1"), proverki(("R07",), ispravlen())]))
    assert V.main(args) == 0
    s2 = json.loads((out / "svodka-etapov.json").read_text(encoding="utf-8"))
    assert s2["etapy"]["tkan"]["prirost"] == 1 and s2["etapy"]["tkan"]["novye_ids"] == ["n03"] and s2["Q"]["prirost"] == 1
    assert s2["Q"]["novye_ids"] == ["n03"] and s2["Q"]["ids"] == ["n01", "n03"]      # состояние прошлой сводки хранит ИДЫ, а не только число
    assert j1 != (out / "svodka-etapov.json").read_bytes()


def test_cli_ne_obnovlyat_ne_trogaet_sostoyanie(tmp_path):
    kor, out = tmp_path / "pr", tmp_path / "out"
    dva_protokola(kor)
    assert V.main(["--protokoly", str(kor), "--out", str(out), "--ne-obnovlyat"]) == 0
    assert not (out / V.FNAME_SOSTOYANIE).exists()


def test_tot_zhe_vvod_tot_zhe_vyvod(tmp_path):
    dva_protokola(tmp_path)
    a = json.dumps(V.svodka(str(tmp_path), {"n01"}), sort_keys=True, ensure_ascii=False)
    assert a == json.dumps(V.svodka(str(tmp_path), {"n01"}), sort_keys=True, ensure_ascii=False)


def test_pustaya_papka_vse_po_nulyam_znamenatel_67(tmp_path):
    s = V.svodka(str(tmp_path))
    assert s["Q"]["n"] == 0 and s["Q"]["iz"] == 67 and len(s["bez_protokola"]) == 67
    assert all(v["M"] in (0, None) for v in s["etapy"].values())


def test_etap_ok_bez_smeny_modeli_eto_dokazano_a_ne_ispravleno(tmp_path):
    polozhit(tmp_path, "n01", protokol("n01", [etap("tkan", "OK", "h0", "h0"), proverki(("R07",), vhod="h0")]))
    t = V.svodka(str(tmp_path))["etapy"]["tkan"]
    assert (t["N"], t["dokazano"], t["M"]) == (0, 1, 1) and t["dokazano_ids"] == ["n01"]


def test_ssylki_net_kogda_novyh_net(tmp_path):
    polozhit(tmp_path, "n01", protokol("n01", [etap("tkan", "OK", "h0", "h1"), proverki(("R07",), ispravlen())]))
    pr = {"tkan": {"n": 1, "ids": ["n01"]}, "Q": {"n": 1, "ids": ["n01"]}}
    s = V.svodka(str(tmp_path), proshloe=pr)
    assert s["etapy"]["tkan"]["novye_ids"] == [] and s["etapy"]["tkan"]["prirost"] == 0
    assert "посмотреть новые" not in V.tekst_md(s, "https://x.test/{etap}")


def test_pri_ravenstve_prichin_pervaya_po_alfavitu(tmp_path):
    for i, why in enumerate(["нет файла B", "нет файла A"], 1):
        polozhit(tmp_path, "n%02d" % i, protokol("n%02d" % i, [etap("tkan", "UNKNOWN", prichina=why)], status="UNKNOWN"))
    assert V.svodka(str(tmp_path))["etapy"]["tkan"]["meshaet"] == {"prichina": "нет файла A", "tovarov": 1}


def test_keep_s_prichinoj_neprimenimo_bez_metki_ne_vhodit_v_znamenatel(tmp_path):
    polozhit(tmp_path, "n01", protokol("n01", [etap("korpus", "KEEP", prichina="неприменимо: нет корпусных деталей"), proverki(("R05",), vhod="h0")]))
    k = V.svodka(str(tmp_path))["etapy"]["korpus"]
    assert (k["N"], k["M"]) == (0, 0)


def test_otkat_po_slovu_v_prichine_popytki(tmp_path):
    polozhit(tmp_path, "n01", protokol("n01", [etap("tkan", "OK", "h0", "h1", popytki=[{"k": 1, "rc": 0, "prichina": "Откат: хуже исходного"}]), proverki(("R07",), ispravlen())]))
    t = V.svodka(str(tmp_path))["etapy"]["tkan"]
    assert t["otkat_ids"] == ["n01"] and t["otkatov"] == 1


def test_zhaloba_na_tovar_bez_etapa_cvet_ostayotsya_v_znamenatele_s_prichinoj(tmp_path):
    dva_protokola(tmp_path)        # у n02 этапа цвет нет
    c = V.svodka(str(tmp_path), zhaloby={"n02"})["etapy"]["cvet"]
    assert c["M"] == 1 and c["N"] == 0 and c["ne_gotovo"] == {"n02": "net_dannyh"}
    assert "жалоба, но этап не применён" in c["meshaet"]["prichina"]
