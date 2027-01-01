"""Z3486: свод Q и таблицы дефектов из протоколов интегратора — правила подсчёта (Z3402), честность «нет данных», воспроизводимость.
Запуск (cpu1): bash ~/remlab-logs/na-azure pytest tools/assets/tests/test_svod_67.py -q -p no:cacheprovider. Номера товаров — только здесь."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import svod_67 as S  # noqa: E402


def etap(imya, status="OK", vhod="h0", vyhod="h0", izm=None, popytki=None, obyaz=True):
    return {"etap": imya, "obyazatelnyj": obyaz, "status": status, "vhod_sha256": vhod, "vyhod_sha256": vyhod,
            "popytki": popytki or [{"k": 1, "rc": 0, "prichina": ""}], "izmereniya": izm or {}, "prichina": ""}


def protokol(pid, etapy=None, status="PASS", ves="ОК", neop=None, prichina=""):
    if etapy is None:
        etapy = [etap("cvet", "KEEP"), etap("proverki", "OK")]
    ch = [{"etap": e["etap"], "vhod": e["vhod_sha256"], "vyhod": e["vyhod_sha256"]} for e in etapy]
    return {"product_id": pid, "status": status, "prichina": prichina, "etapy": etapy, "neopredelennye": neop or [],
            "ves": {"status": ves}, "cepochka_heshey": ch}


def polozhit(koren, papka, p):
    d = os.path.join(str(koren), papka)
    os.makedirs(d, exist_ok=True)
    json.dump(p, open(os.path.join(d, "itog-protokol.json"), "w", encoding="utf-8"), ensure_ascii=False)


def izm_pravka(izm=None):
    """Цепочка с настоящей правкой: этап tkan меняет хеш h0→h1, дальше h1."""
    return [etap("cvet", "KEEP", "h0", "h0"), etap("tkan", "OK", "h0", "h1", izm=izm), etap("proverki", "OK", "h1", "h1")]


def test_pusto_znamenatel_67(tmp_path):
    s = S.svod(str(tmp_path))
    assert s["Q"]["n"] == 0 and s["Q"]["iz"] == 67 and s["Q"]["q_proc"] == 0.0
    assert s["statusy"] == {"NET_PROTOKOLA": 67}
    assert s["Q"]["porog_dostignut"] is False


def test_q_edited_i_keep(tmp_path):
    polozhit(tmp_path, "n1", protokol("n1", izm_pravka()))
    polozhit(tmp_path, "n2", protokol("n2", izm_pravka()))
    polozhit(tmp_path, "n3", protokol("n3"))
    s = S.svod(str(tmp_path))
    assert s["tovary"]["n01"]["status"] == "PASS_EDITED" and s["tovary"]["n03"]["status"] == "PASS_KEEP"
    assert s["Q"]["n"] == 3 and s["Q"]["iz"] == 67 and s["Q"]["q_proc"] == round(3 / 67 * 100, 2)
    assert s["doli"]["ispravleno"]["n"] == 2 and s["doli"]["ne_trebovalo_pravki"]["n"] == 1
    assert s["doli"]["podtverzhdeno_nezavisimoj_proverkoj"]["n"] == 3
    assert s["doli"]["kartochka_obnovlena"]["n"] is None


def test_q_istochniki_vedut_k_faylu(tmp_path):
    polozhit(tmp_path, "n16", protokol("n16"))
    s = S.svod(str(tmp_path))
    assert s["Q"]["istochniki"] == [os.path.join("n16", "itog-protokol.json")]
    assert s["vhody"]["sha256"]["n16"] == S.sha_faila(os.path.join(str(tmp_path), "n16", "itog-protokol.json"))


@pytest.mark.parametrize("kak", ["zaglushka", "net_koda", "ves", "cep", "bez_proverki", "neop"])
def test_podpisanyj_pass_s_protivorechiem_ne_v_q(tmp_path, kak):
    e = [etap("cvet", "KEEP"), etap("proverki", "OK")]
    kw = {}
    if kak == "zaglushka":
        e = [etap("cvet", "ZAGLUSHKA"), etap("proverki", "OK")]
    elif kak == "net_koda":
        e = [etap("cvet", "NET_KODA"), etap("proverki", "OK")]
    elif kak == "ves":
        kw["ves"] = "НАРУШЕНИЕ"
    elif kak == "cep":
        e = [etap("cvet", "OK", "h0", "h1"), etap("proverki", "OK", "h9", "h9")]
    elif kak == "bez_proverki":
        e = [etap("cvet", "KEEP")]
    elif kak == "neop":
        kw["neop"] = ["d3"]
    polozhit(tmp_path, "n5", protokol("n5", e, **kw))
    s = S.svod(str(tmp_path))
    assert s["tovary"]["n05"]["status"] == "PASS_NEDOSTOVERNO"
    assert s["Q"]["n"] == 0
    assert s["tovary"]["n05"]["klyuch_otkaza"]


def test_vhod_nepolnyj_ne_lomaet(tmp_path):
    polozhit(tmp_path, "n68", protokol("n68"))             # вне 1..67 — не считается
    polozhit(tmp_path, "n7", protokol("n7"))
    polozhit(tmp_path, "n07", protokol("n7"))              # повтор того же товара — ошибка, не двойной зачёт
    s = S.svod(str(tmp_path))
    assert s["lishnie_protokoly"] and any("повторный" in e for e in s["oshibki_chteniya"])
    assert s["Q"]["n"] == 1 and s["Q"]["iz"] == 67


def test_id_tovara():
    assert S.id_tovara("n1") == "n01" and S.id_tovara("N067") == "n67" and S.id_tovara("007") == "n07"
    with pytest.raises(ValueError):
        S.id_tovara("stul")


def test_pravilo_norma():
    assert S.pravilo_norma("R7") == "R07" and S.pravilo_norma("R22а") == "R22a" and S.pravilo_norma("r22b") == "R22b"
    for plohoe in ("R22", "R24", "R0", "X1", ""):
        with pytest.raises(ValueError):
            S.pravilo_norma(plohoe)


def test_net_dannyh_a_ne_nol(tmp_path):
    # заглушка: этап не настоящий → нули не рисуем
    e = [etap("cvet", "ZAGLUSHKA", izm={"defekty": [{"pravilo": "R07", "part_id": "d1", "oblast": "a", "sostoyanie": "naiden"}]})]
    polozhit(tmp_path, "n1", protokol("n1", e, status="INCOMPLETE"))
    s = S.svod(str(tmp_path))
    assert all(s["tablica_pravil"]["R07"][k]["n"] is None for k in S.KOLONKI)
    assert s["resursy"]["vremya_s"]["summa"] is None


def test_nol_tolko_esli_ispolnitel_nazval_pravilo(tmp_path):
    izm = {"primenimo": [{"pravilo": "R07", "part_id": "d1"}, {"pravilo": "R07", "part_id": "d2"}]}
    polozhit(tmp_path, "n1", protokol("n1", izm_pravka(izm)))
    t = S.svod(str(tmp_path))["tablica_pravil"]
    assert t["R07"]["primenimo"]["n"] == 2 and t["R07"]["najdeno"]["n"] == 0 and t["R07"]["fail"]["n"] == 0
    assert t["R08"]["primenimo"]["n"] is None and t["R08"]["najdeno"]["n"] is None


def test_odna_oblast_s_treh_rakursov_odin_defekt_poslednij_etap_pobezhdaet(tmp_path):
    d = lambda s: {"pravilo": "R07", "part_id": "d1", "oblast": "nozhka", "sostoyanie": s}  # noqa: E731
    e = [etap("cvet", "KEEP"), etap("tkan", "OK", "h0", "h1", izm={"defekty": [d("naiden"), d("naiden"), d("naiden")]}),
         etap("metall", "OK", "h1", "h2", izm={"defekty": [d("ispravlen")]}), etap("proverki", "OK", "h2", "h2")]
    polozhit(tmp_path, "n1", protokol("n1", e))
    t = S.svod(str(tmp_path))["tablica_pravil"]["R07"]
    assert t["najdeno"]["n"] == 1 and t["ispravleno"]["n"] == 1 and t["fail"]["n"] == 0
    assert len(t["najdeno"]["istochniki"]) == 1


def test_raznye_oblasti_i_detali_raznye_defekty(tmp_path):
    z = [{"pravilo": "R13", "part_id": "d1", "oblast": "a", "sostoyanie": "ispravlen"},
         {"pravilo": "R13", "part_id": "d1", "oblast": "b", "sostoyanie": "fail"},
         {"pravilo": "R13", "part_id": "d2", "oblast": "a", "sostoyanie": "unknown"},
         {"pravilo": "R13", "part_id": "d3", "oblast": "a", "sostoyanie": "ostavlen"}]
    polozhit(tmp_path, "n1", protokol("n1", izm_pravka({"defekty": z})))
    t = S.svod(str(tmp_path))["tablica_pravil"]["R13"]
    assert (t["najdeno"]["n"], t["ispravleno"]["n"], t["fail"]["n"], t["unknown"]["n"], t["ostavleno"]["n"]) == (4, 1, 1, 1, 1)


def test_vneseno_ne_idet_v_najdeno(tmp_path):
    z = [{"pravilo": "R19", "part_id": "d1", "oblast": "a", "sostoyanie": "vneseno"}]
    polozhit(tmp_path, "n1", protokol("n1", izm_pravka({"defekty": z})))
    t = S.svod(str(tmp_path))["tablica_pravil"]["R19"]
    assert t["vneseno"]["n"] == 1 and t["najdeno"]["n"] == 0


def test_plohaya_zapis_ispolnitelya_ne_teryaetsya_molcha(tmp_path):
    z = [{"pravilo": "R22", "part_id": "d1", "oblast": "a", "sostoyanie": "naiden"},
         {"pravilo": "R07", "part_id": "d1", "oblast": "a", "sostoyanie": "pochinil"},
         {"pravilo": "R99", "part_id": "d1", "oblast": "a", "sostoyanie": "naiden"}]
    polozhit(tmp_path, "n1", protokol("n1", izm_pravka({"defekty": z})))
    s = S.svod(str(tmp_path))
    assert len(s["oshibki_chteniya"]) == 3


def _etalony(tmp_path, stroki):
    f = tmp_path / "etalony.tsv"
    f.write_text("gruppa\tpravila\ttip\tid\tchast_razdeleniya\tnazvanie\tistochnik\tobl_defekta\trazmetka\n" +
                 "".join("G\t%s\t%s\t%s\tx\tn\ti\to\t%s\n" % r for r in stroki), encoding="utf-8")
    return str(f)


def test_lozhnye_i_propuski_tolko_po_razmetke_vladelca(tmp_path):
    kor = tmp_path / "p"
    kor.mkdir()
    nashel = {"defekty": [{"pravilo": "R07", "part_id": "d1", "oblast": "a", "sostoyanie": "ispravlen"}]}
    polozhit(kor, "n1", protokol("n1", izm_pravka(nashel)))                           # нашёл R07 (владелец: дефект) → ок
    polozhit(kor, "n2", protokol("n2", izm_pravka({"primenimo": [{"pravilo": "R07", "part_id": "d1"}]})))  # дефект владельца не найден → пропуск
    polozhit(kor, "n3", protokol("n3", izm_pravka(nashel)))                           # контрпример владельца, а нашёл → ложное
    polozhit(kor, "n4", protokol("n4", izm_pravka({"primenimo": [{"pravilo": "R07", "part_id": "d1"}]})))  # кандидат Астры — не разметка
    polozhit(kor, "n5", protokol("n5", [etap("cvet", "ZAGLUSHKA")], status="INCOMPLETE"))  # заглушка — не оцениваем
    et = _etalony(tmp_path, [("R07", "defekt", "n1", "владелец"), ("R07", "defekt", "n2", "владелец"),
                             ("R07", "kontrprimer", "n3", "владелец"), ("R07", "defekt", "n4", "кандидат Астры (ждёт глаз человека)"),
                             ("R07", "defekt", "n5", "владелец")])
    t = S.svod(str(kor), etalony=et)["tablica_pravil"]["R07"]
    assert t["propuscheno"]["n"] == 1 and t["lozhnyh"]["n"] == 1
    assert t["propuscheno"]["istochniki"] == [os.path.join("n2", "itog-protokol.json")]


def test_bez_etalonov_lozhnye_net_dannyh(tmp_path):
    polozhit(tmp_path, "n1", protokol("n1", izm_pravka({"primenimo": [{"pravilo": "R07", "part_id": "d1"}]})))
    t = S.svod(str(tmp_path))["tablica_pravil"]["R07"]
    assert t["lozhnyh"]["n"] is None and t["propuscheno"]["n"] is None


def test_q_po_chastyam_45_22(tmp_path):
    for i in (1, 2, 3):
        polozhit(tmp_path, "n%d" % i, protokol("n%d" % i))
    r = tmp_path / "r.tsv"
    r.write_text("id\tchast\tsemya\tgruppy_zamechanij\tnazvanie\nn01\tnastroika45\ta\tG1\tx\nn02\tnastroika45\tb\tG1\tx\nn03\tproverka22\tc\tG1\tx\n"
                 "n04\tproverka22\td\tG1\tx\n", encoding="utf-8")
    s = S.svod(str(tmp_path), razdelenie=str(r))
    assert s["Q_po_chastyam"]["nastroika45"]["n"] == 2 and s["Q_po_chastyam"]["nastroika45"]["iz"] == 2
    assert s["Q_po_chastyam"]["proverka22"]["n"] == 1 and s["Q_po_chastyam"]["proverka22"]["iz"] == 2


def test_prichiny_otkazov_i_povtory(tmp_path):
    e = [etap("cvet", "KEEP"), etap("tkan", "FAIL", popytki=[{"k": 1, "rc": 0, "prichina": "допуск"}, {"k": 2, "rc": 0, "prichina": "допуск"}]),
         etap("proverki", "NE_ZAPUSCHEN")]
    polozhit(tmp_path, "n1", protokol("n1", e, status="FAIL", prichina="x"))
    polozhit(tmp_path, "n2", protokol("n2", e, status="FAIL", prichina="x"))
    polozhit(tmp_path, "n3", protokol("n3", [etap("cvet", "NET_KODA")], status="INCOMPLETE"))
    polozhit(tmp_path, "n4", protokol("n4", izm_pravka(), ves="НАРУШЕНИЕ", status="FAIL"))
    s = S.svod(str(tmp_path))
    assert s["prichiny_otkazov"]["этап tkan: FAIL"] == ["n01", "n02"]
    assert s["prichiny_otkazov"]["этап cvet: NET_KODA"] == ["n03"]
    assert s["prichiny_otkazov"]["вес: НАРУШЕНИЕ"] == ["n04"]
    z = s["povtory_etapov"]["tkan"]
    assert z["tovarov"] == 2 and z["popytok_vsego"] == 4 and z["prichiny"] == ["допуск"]


def test_resursy_summa_i_kvantili(tmp_path):
    for i, t in enumerate((10, 20, 30, 40, 100), 1):
        e = [etap("cvet", "OK", "h0", "h1", izm={"resursy": {"vremya_s": t / 2, "cpu_s": t}}), etap("tkan", "OK", "h1", "h2", izm={"resursy": {"vremya_s": t / 2}}),
             etap("proverki", "OK", "h2", "h2")]
        polozhit(tmp_path, "n%d" % i, protokol("n%d" % i, e))
    r = S.svod(str(tmp_path))["resursy"]
    assert r["vremya_s"]["tovarov_s_dannymi"] == 5 and r["vremya_s"]["summa"] == 200 and r["vremya_s"]["p50"] == 30 and r["vremya_s"]["p95"] == 88
    assert r["pamyat_mb"]["summa"] is None


def test_porog_64_iz_67(tmp_path):
    for i in range(1, 65):
        polozhit(tmp_path, "n%d" % i, protokol("n%d" % i))
    s = S.svod(str(tmp_path))
    assert s["Q"]["n"] == 64 and s["Q"]["porog_dostignut"] is True
    assert s["porog_gotovnosti_tysyache"]["lozhnyh_ostanovok_proc"] is None
    os.remove(os.path.join(str(tmp_path), "n64", "itog-protokol.json"))
    assert S.svod(str(tmp_path))["Q"]["porog_dostignut"] is False


def test_vosproizvodimost_i_zapis(tmp_path):
    polozhit(tmp_path, "n1", protokol("n1", izm_pravka({"defekty": [{"pravilo": "R13", "part_id": "d1", "oblast": "a", "sostoyanie": "ispravlen"}]})))
    a, b = tmp_path / "a", tmp_path / "b"
    S.main(["--protokoly", str(tmp_path), "--out", str(a)])
    S.main(["--protokoly", str(tmp_path), "--out", str(b)])
    for f in ("svod-67.json", "svod-67.md", "tablica-pravil.tsv", "tablica-tovarov.tsv"):
        assert (a / f).read_bytes() == (b / f).read_bytes(), f
    j = json.loads((a / "svod-67.json").read_text(encoding="utf-8"))
    sh = j.pop("svod_sha256")
    import hashlib
    assert sh == hashlib.sha256(json.dumps(j, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8")).hexdigest()
    assert len((a / "tablica-pravil.tsv").read_text(encoding="utf-8").splitlines()) == 1 + len(S.PRAVILA)
    assert len((a / "tablica-tovarov.tsv").read_text(encoding="utf-8").splitlines()) == 1 + 67


def test_pravila_polnye():
    assert len(S.PRAVILA) == 24 and "R22a" in S.PRAVILA and "R22b" in S.PRAVILA and "R22" not in S.PRAVILA
    assert [k for k in S.PRAVILA if k.startswith("R2") and k[3:]] == ["R22a", "R22b"]


def test_izmenenie_protokola_menyaet_hesh(tmp_path):
    polozhit(tmp_path, "n1", protokol("n1"))
    h1 = S.svod(str(tmp_path))["vhody"]["sha256"]["n01"]
    polozhit(tmp_path, "n1", protokol("n1", izm_pravka()))
    assert S.svod(str(tmp_path))["vhody"]["sha256"]["n01"] != h1

def test_q_po_chastyam_znamenatel_vklyuchaet_tovary_bez_protokola(tmp_path):
    r = tmp_path / "r.tsv"
    r.write_text("id\tchast\tsemya\tgruppy_zamechanij\tnazvanie\n" + "".join("n%02d\t%s\ta\tG\tx\n" % (i, "nastroika45" if i <= 45 else "proverka22") for i in range(1, 68)), encoding="utf-8")
    s = S.svod(str(tmp_path), razdelenie=str(r))
    assert s["Q_po_chastyam"]["nastroika45"]["iz"] == 45 and s["Q_po_chastyam"]["proverka22"]["iz"] == 22


def test_podtverzhdenie_tolko_esli_proverki_OK_a_ne_KEEP(tmp_path):
    polozhit(tmp_path, "n1", protokol("n1", [etap("cvet", "KEEP"), etap("proverki", "KEEP")]))
    polozhit(tmp_path, "n2", protokol("n2", [etap("cvet", "KEEP"), etap("proverki", "OK")]))
    s = S.svod(str(tmp_path))
    assert s["Q"]["n"] == 2 and s["doli"]["podtverzhdeno_nezavisimoj_proverkoj"]["n"] == 1


def test_q_proc_po_chastyam_delitsya_na_chislo_tovarov_chasti(tmp_path):
    """приёмка p21 (Z3486, мутант M23): процент Q по частям 45 и 22 — от числа товаров ЧАСТИ, не от 67 (Z3402 §6.3)"""
    r = tmp_path / "r.tsv"
    r.write_text("id\tchast\tsemya\tgruppy_zamechanij\tnazvanie\n" + "".join("n%02d\t%s\ta\tG\tx\n" % (i, "nastroika45" if i <= 45 else "proverka22") for i in range(1, 68)), encoding="utf-8")
    for pid in ("n1", "n2", "n46"):
        polozhit(tmp_path, pid, protokol(pid))
    s = S.svod(str(tmp_path), razdelenie=str(r))
    a, b = s["Q_po_chastyam"]["nastroika45"], s["Q_po_chastyam"]["proverka22"]
    assert (a["n"], a["iz"], a["q_proc"]) == (2, 45, 4.44)      # 2/45, а не 2/67 = 2,99
    assert (b["n"], b["iz"], b["q_proc"]) == (1, 22, 4.55)      # 1/22, а не 1/67 = 1,49
    assert s["Q"]["q_proc"] == 4.48                             # общий: 3/67
    assert s["Q"]["n"] == a["n"] + b["n"] and s["Q"]["iz"] == a["iz"] + b["iz"]


def test_q_proc_chasti_bez_tovarov_protokola_ne_nol_delenie(tmp_path):
    """часть, где ни у кого нет протокола, — 0,0 %, а не None и не падение; другая часть не затронута"""
    r = tmp_path / "r.tsv"
    r.write_text("id\tchast\tsemya\tgruppy_zamechanij\tnazvanie\nn01\tnastroika45\ta\tG\tx\nn02\tproverka22\tb\tG\tx\n", encoding="utf-8")
    polozhit(tmp_path, "n1", protokol("n1"))
    s = S.svod(str(tmp_path), razdelenie=str(r))
    assert s["Q_po_chastyam"]["nastroika45"]["q_proc"] == 100.0 and s["Q_po_chastyam"]["proverka22"]["q_proc"] == 0.0


@pytest.mark.parametrize("status", ["ZAGLUSHKA", "NET_KODA", "NE_ZAPUSCHEN"])
def test_neobyazatelnyj_etap_zaglushka_ne_lomaet_pass(tmp_path, status):
    """приёмка p21 (Z3486, мутант M19): интегратор игнорирует необязательные этапы — свод тоже; тот же этап обязательный даёт PASS_NEDOSTOVERNO"""
    opc = [etap("cvet", "KEEP"), etap("dop", status, obyaz=False), etap("proverki", "OK")]
    polozhit(tmp_path, "n1", protokol("n1", opc))
    obyaz = [etap("cvet", "KEEP"), etap("dop", status, obyaz=True), etap("proverki", "OK")]
    polozhit(tmp_path, "n2", protokol("n2", obyaz))
    s = S.svod(str(tmp_path))
    assert s["tovary"]["n01"]["status"] == "PASS_KEEP" and s["tovary"]["n01"]["prichina"] == ""
    assert s["tovary"]["n02"]["status"] == "PASS_NEDOSTOVERNO" and "dop" in s["tovary"]["n02"]["prichina"]
    assert s["Q"]["n"] == 1


def test_granicy_nomera_tovara_n67_da_n68_i_n0_net(tmp_path):
    """приёмка c4 (Z3486): знаменатель 1..67 — n67 и n66 берём, n68 и n0 — «лишний протокол», в свод и в Q не попадают"""
    for pid in ("n66", "n67", "n68", "n0"):
        polozhit(tmp_path, pid, protokol(pid))
    s = S.svod(str(tmp_path))
    assert s["tovary"]["n66"]["status"] == "PASS_KEEP" and s["tovary"]["n67"]["status"] == "PASS_KEEP"
    assert sorted(s["lishnie_protokoly"]) == sorted([os.path.join("n0", "itog-protokol.json"), os.path.join("n68", "itog-protokol.json")])
    assert "n68" not in s["tovary"] and "n00" not in s["tovary"] and len(s["tovary"]) == 67
    assert s["Q"]["n"] == 2 and s["Q"]["iz"] == 67


def test_klyuch_otkaza_net_u_prinyatyh_pass_a_u_nedostovernogo_est(tmp_path):
    """приёмка c4 (Z3486): у PASS_EDITED и PASS_KEEP причины отказа нет, у PASS_NEDOSTOVERNO — названа"""
    polozhit(tmp_path, "n1", protokol("n1", izm_pravka()))
    polozhit(tmp_path, "n2", protokol("n2"))
    polozhit(tmp_path, "n3", protokol("n3", ves="НАРУШЕНИЕ"))
    s = S.svod(str(tmp_path))
    assert s["tovary"]["n01"]["status"] == "PASS_EDITED" and s["tovary"]["n01"]["klyuch_otkaza"] is None
    assert s["tovary"]["n02"]["status"] == "PASS_KEEP" and s["tovary"]["n02"]["klyuch_otkaza"] is None
    assert s["tovary"]["n03"]["status"] == "PASS_NEDOSTOVERNO" and s["tovary"]["n03"]["klyuch_otkaza"] == "вес: НАРУШЕНИЕ"
    assert s["prichiny_otkazov"] == {"вес: НАРУШЕНИЕ": ["n03"]}


def test_sostoyanie_unknown_schitaetsya_najdennym_ne_propuskom_i_ne_molchit(tmp_path):
    """приёмка c4 (Z3486): дефект в состоянии unknown — исполнитель его увидел: «найдено» и «unknown», не «пропущено»; на контрпримере — ложное"""
    unk = {"defekty": [{"pravilo": "R07", "part_id": "d1", "oblast": "a", "sostoyanie": "unknown"}]}
    kor = tmp_path / "p"
    kor.mkdir()
    polozhit(kor, "n1", protokol("n1", izm_pravka(unk)))
    polozhit(kor, "n2", protokol("n2", izm_pravka(unk)))
    et = _etalony(tmp_path, [("R07", "defekt", "n1", "владелец"), ("R07", "kontrprimer", "n2", "владелец")])
    t = S.svod(str(kor), etalony=et)["tablica_pravil"]["R07"]
    assert t["najdeno"]["n"] == 2 and t["unknown"]["n"] == 2
    assert t["propuscheno"]["n"] == 0 and t["lozhnyh"]["n"] == 1
    assert t["lozhnyh"]["istochniki"] == [os.path.join("n2", "itog-protokol.json")]


@pytest.mark.parametrize("status", ["PLAN", "ZAGLUSHKA", "NET_KODA", "NE_ZAPUSCHEN"])
def test_etap_plan_i_zaglushki_ne_rabota_tovar_ne_izmeren(tmp_path, status):
    """приёмка c4 (Z3486): обязательный этап PLAN (как заглушка) — данных исполнителя нет, товар «не измерен», нули в таблицу не идут"""
    polozhit(tmp_path, "n1", protokol("n1", [etap("cvet", "OK"), etap("tkan", status)], status="INCOMPLETE"))
    polozhit(tmp_path, "n2", protokol("n2", [etap("cvet", "KEEP"), etap("tkan", "OK")], status="INCOMPLETE"))
    s = S.svod(str(tmp_path))
    assert s["tovary"]["n01"]["izmeren_ispolnitelyami"] is False
    assert s["tovary"]["n02"]["izmeren_ispolnitelyami"] is True


def test_bez_obyazatelnyh_etapov_tovar_ne_izmeren_i_nuli_ne_risuyutsya(tmp_path):
    """приёмка c4 (Z3486, мутант M13 p21): нет ни одного обязательного этапа (пустой список или одни необязательные) — исполнителей не было, «измерен» нельзя"""
    polozhit(tmp_path, "n1", protokol("n1", [], status="INCOMPLETE"))
    polozhit(tmp_path, "n2", protokol("n2", [etap("dop", "OK", obyaz=False)], status="INCOMPLETE"))
    polozhit(tmp_path, "n3", protokol("n3", [etap("cvet", "OK")], status="INCOMPLETE"))
    s = S.svod(str(tmp_path))
    assert s["tovary"]["n01"]["izmeren_ispolnitelyami"] is False
    assert s["tovary"]["n02"]["izmeren_ispolnitelyami"] is False
    assert s["tovary"]["n03"]["izmeren_ispolnitelyami"] is True


def test_etap_keep_ne_prichina_otkaza_kak_OK(tmp_path):
    """приёмка c4 (Z3486): этап KEEP — «правка не нужна», то же что OK: причиной отказа называется настоящий неработающий этап, а не KEEP"""
    polozhit(tmp_path, "n1", protokol("n1", [etap("cvet", "KEEP"), etap("tkan", "NE_ZAPUSCHEN"), etap("proverki", "NE_ZAPUSCHEN")], status="INCOMPLETE"))
    polozhit(tmp_path, "n2", protokol("n2", [etap("cvet", "KEEP"), etap("dop", "ZAGLUSHKA"), etap("proverki", "OK")]))
    s = S.svod(str(tmp_path))
    assert s["tovary"]["n01"]["klyuch_otkaza"] == "этап tkan: NE_ZAPUSCHEN"
    assert s["tovary"]["n02"]["status"] == "PASS_NEDOSTOVERNO" and s["tovary"]["n02"]["klyuch_otkaza"] == "этап dop: ZAGLUSHKA"
