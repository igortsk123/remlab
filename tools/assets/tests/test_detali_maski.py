"""Геометрия и маски деталей одним шагом (Z3404, Z-A03, R03–R06): синтетический стул (сиденье, спинка, 4 тонкие ножки, подушка-остаток) на листе 64×64.
Проверяем: маски по деталям пака; случай перестановки граней; нет пака — вся модель НЕ красится; остаток без ножек по SAM2; смешанная деталь; UV-конфликт разных материалов;
тонкие опоры меньше текселя; перенос граней по центрам (шум 0,2 мм да, 5 мм нет); габарит; паспорт-копия; в коде нет номеров товаров. Без сети и платного."""
import copy
import os
import re
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.append(os.path.join(HERE, "..", "..", "scout"))
import remlab_tmp  # noqa: E402
remlab_tmp.use("test_detali_maski")
import detali_maski as DM  # noqa: E402

WH = 64


class Model:
    def __init__(self):
        self.v, self.t, self.f = [], [], []
        self.faces = {}
        self.nf = 0

    def patch(self, name, o, u, vv, n, uvr):
        """сетка n×n клеток: начало o, оси u и vv (3-векторы); uvr = (u0, v0, u1, v1) в листе"""
        o, u, vv = np.array(o, float), np.array(u, float), np.array(vv, float)
        base = len(self.v)
        for i in range(n + 1):
            for j in range(n + 1):
                self.v.append(o + u * i / n + vv * j / n)
                self.t.append([uvr[0] + (uvr[2] - uvr[0]) * i / n, uvr[1] + (uvr[3] - uvr[1]) * j / n])
        ids = []
        for i in range(n):
            for j in range(n):
                k = base + i * (n + 1) + j
                self.f += [[k, k + n + 1, k + 1], [k + 1, k + n + 1, k + n + 2]]
                ids += [self.nf, self.nf + 1]
                self.nf += 2
        self.faces.setdefault(name, []).extend(ids)

    def arrays(self):
        return np.array(self.v), np.array(self.t), np.array(self.f, dtype=np.int64)


def stul(ugol_podushki=(0.52, 0.52, 0.98, 0.98), nozhka_uv=0.012):
    """острова на листе с полем 1–2 текселя: seat (0.02..0.48)², back (0.52..0.98)×(0.02..0.48), подушка (0.52..0.98)², ножки — мельче текселя, ряд v=0.6"""
    m = Model()
    m.patch("seat", (0, 0, 0.4), (1, 0, 0), (0, 1, 0), 8, (0.02, 0.02, 0.48, 0.48))
    m.patch("back", (0, 1, 0.4), (1, 0, 0), (0, 0, 0.8), 8, (0.52, 0.02, 0.98, 0.48))
    m.patch("cushion", (0.2, 0.2, 0.45), (0.6, 0, 0), (0, 0.6, 0), 4, ugol_podushki)
    for k, p in enumerate([(0, 0), (0.96, 0), (0, 0.96), (0.96, 0.96)]):
        x, y = p
        u0, v0, w = 0.05 + 0.1 * k, 0.6, nozhka_uv
        sides = [((x, y, 0), (0.04, 0, 0)), ((x + 0.04, y, 0), (0, 0.04, 0)), ((x + 0.04, y + 0.04, 0), (-0.04, 0, 0)), ((x, y + 0.04, 0), (0, -0.04, 0))]
        for s, (o, u) in enumerate(sides):
            m.patch("leg%d" % k, o, u, (0, 0, 0.4), 1, (u0 + w * s / 4, v0, u0 + w * (s + 1) / 4, v0 + w))
    return m


def pak_i_pasport(m, bez_nozhki=None):
    det = [{"id": "d0", "rol": "karkas", "grani": {"0": sorted(m.faces["seat"])}}, {"id": "d1", "rol": "karkas", "grani": {"0": sorted(m.faces["back"])}}]
    parts = [{"part_id": "d0", "pack_ids": ["d0"], "role": "karkas", "material": "velour", "status": "planned"},
             {"part_id": "d1", "pack_ids": ["d1"], "role": "karkas", "material": "wood_oak", "status": "planned"}]
    for k in range(4):
        if k == bez_nozhki:
            continue
        det.append({"id": "d%d" % (k + 2), "rol": "nozhka", "grani": {"0": sorted(m.faces["leg%d" % k])}})
        parts.append({"part_id": "d%d" % (k + 2), "pack_ids": ["d%d" % (k + 2)], "role": "nozhka", "material": "chrome", "status": "planned"})
    parts.append({"part_id": "ostatok", "pack_ids": [], "role": "obivka_ostatok", "material": "velour", "status": "planned"})
    pak = {"granej_modeli": m.nf, "meshes": [{"mesh": "0", "granej": m.nf}], "detali": det}
    return pak, {"product_id": "t1", "parts": parts, "chuzhoj": {"x": 1}}


def sam_dlya(m):
    lab = np.full(m.nf, -1, dtype=np.int64)
    lab[m.faces["seat"]] = 0
    lab[m.faces["back"]] = 0
    lab[m.faces["cushion"]] = 1
    for k in range(4):
        lab[m.faces["leg%d" % k]] = 2 + k
    return {"part": lab, "roles": {0: "body", 1: "body", 2: "legs", 3: "legs", 4: "legs", 5: "legs"}}


def zapusk(m=None, **kw):
    m = m or stul()
    pak, pas = pak_i_pasport(m, kw.pop("bez_nozhki", None))
    pos, uv, idx = m.arrays()
    kw.setdefault("poryadok_dokazan", True)
    kw.setdefault("pak", pak)
    kw.setdefault("sam", sam_dlya(m))
    return m, pas, DM.postroit((pos, uv, idx), (WH, WH), pas, **kw)


class TestMaski(unittest.TestCase):
    def test_maski_po_detalyam(self):
        m, pas, r = zapusk()
        self.assertTrue(r.gotovo, r.prichiny_ostanovki)
        seat, back = r.maska("d0"), r.maska("d1")
        self.assertTrue(seat[3:30, 3:30].all(), "сиденье закрашено целиком")
        self.assertEqual(int(seat[:, 33:].sum()) + int(seat[33:, :].sum()), 0, "за островом сиденья пусто")
        self.assertTrue(back[3:30, 35:62].all())
        self.assertEqual(int(back[:, :32].sum()), 0)
        self.assertEqual(int(np.logical_and(seat > 0, back > 0).sum()), 0)
        for pid in ("d0", "d1", "ostatok"):
            self.assertEqual(r.chasti[pid]["status"], "ok", r.chasti[pid])

    def test_ostatok_podushka(self):
        _, _, r = zapusk()
        o = r.maska("ostatok")
        self.assertTrue(o[35:62, 35:62].all())
        self.assertEqual(int(o[:33, :].sum()) + int(o[:, :32].sum()), 0, "в остатке нет сиденья, спинки и ножек")
        self.assertEqual(r.chasti["ostatok"]["metod"], "pak+sam2")

    def test_tonkie_nozhki_ne_propadayut(self):
        _, _, r = zapusk()
        for k in range(4):
            c = r.chasti["d%d" % (k + 2)]
            self.assertTrue(c["tonkaya"])
            self.assertEqual(c["status"], "ok")
            self.assertGreaterEqual(c["tekseli"], 1, "ножка меньше текселя всё равно в маске")
            self.assertEqual(c["kuskov"], 1)

    def test_perestanovka_granej(self):
        m, pas, base = zapusk()
        pos, uv, idx = m.arrays()
        perm = np.random.default_rng(5).permutation(m.nf)
        pak, _ = pak_i_pasport(m)
        r = DM.postroit((pos, uv, idx[perm]), (WH, WH), pas, pak=pak, sam=sam_dlya(m), istochnik=(pos, idx))
        self.assertEqual(r.perenos["metod"], "centry")
        self.assertTrue(r.perenos["ok"], r.perenos)
        self.assertTrue(r.gotovo, r.prichiny_ostanovki)
        for p in pas["parts"]:
            a, b = base.maska(p["part_id"]), r.maska(p["part_id"])
            self.assertTrue(np.array_equal(a, b), "маска %s после перестановки граней та же" % p["part_id"])

    def test_perestanovka_bez_istochnika_ne_dokazana(self):
        m, pas, base = zapusk()
        pos, uv, idx = m.arrays()
        pak, _ = pak_i_pasport(m)
        perm = np.random.default_rng(5).permutation(m.nf)
        r = DM.postroit((pos, uv, idx[perm]), (WH, WH), pas, pak=pak, sam=sam_dlya(m))
        self.assertFalse(r.gotovo)
        for p in pas["parts"]:
            self.assertEqual(r.chasti[p["part_id"]]["status"], "unknown")
            self.assertIsNone(r.maska_nanesenia(p["part_id"]))
            self.assertIsNone(r.maska(p["part_id"]))
        self.assertIn("не доказан", r.chasti["d0"]["prichina"])

    def test_net_paka_i_sam_vsya_model_ne_krasitsya(self):
        m = stul()
        _, pas = pak_i_pasport(m)
        pos, uv, idx = m.arrays()
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=None, sam=None)
        self.assertFalse(r.gotovo)
        for p in pas["parts"]:
            self.assertEqual(r.chasti[p["part_id"]]["status"], "unknown")
            self.assertIsNone(r.maska_nanesenia(p["part_id"]))
        self.assertIsNone(r.maska("ostatok"), "маски «вся модель» нет")
        self.assertIn("НЕ красится", r.chasti["ostatok"]["prichina"])
        pas2 = {"product_id": "t2", "parts": [{"part_id": "vse", "pack_ids": [], "role": "vse", "material": "velour", "status": "planned"}]}
        r2 = DM.postroit((pos, uv, idx), (WH, WH), pas2)
        self.assertIsNone(r2.maska_nanesenia("vse"))
        self.assertEqual(r2.chasti["vse"]["granej"], 0)

    def test_net_paka_est_sam_obivka_tolko_body(self):
        m = stul()
        _, pas = pak_i_pasport(m)
        pos, uv, idx = m.arrays()
        r = DM.postroit((pos, uv, idx), (WH, WH), {"product_id": "t3", "parts": [pas["parts"][-1]]}, pak=None, sam=sam_dlya(m), poryadok_dokazan=True)
        o = r.maska("ostatok")
        self.assertEqual(r.chasti["ostatok"]["metod"], "sam2")
        self.assertTrue(o[3:30, 3:30].all() and o[35:62, 35:62].all(), "сиденье, спинка, подушка — body")
        self.assertEqual(int(o[34:, :32].sum()), 0, "ножки (legs) не в обивке")

    def test_nozhka_net_v_pake_vynuta_iz_ostatka(self):
        m = stul()
        m2, pas, r = zapusk(m=m, bez_nozhki=3)
        self.assertEqual(r.bez_pasporta, [])
        o = r.maska("ostatok")
        # грани ножки 3 есть в источнике, в паке их нет — по SAM2 это legs, из остатка вынуты
        ln = r.chasti["ostatok"]
        self.assertEqual(ln["status"], "ok")
        pak, pas_ = pak_i_pasport(m, bez_nozhki=3)
        pos, uv, idx = m.arrays()
        r_net = DM.postroit((pos, uv, idx), (WH, WH), pas_, pak=pak, sam=None, poryadok_dokazan=True)
        # без SAM2 ножка 3 попала бы в остаток — проверяем, что SAM2 это исправляет
        ost_bez = r_net.maska("ostatok")
        self.assertGreater(int(ost_bez.sum()), int(o.sum()))
        self.assertGreater(r.neopredelennye, 0, "вынутые грани числятся неопределёнными")
        zash = r._zashita["tkan"]
        self.assertIsNotNone(zash)

    def test_neodnoznachnye_grani_ne_v_maskah_a_v_zashite(self):
        m, pas, base = zapusk()
        pos, uv, idx = m.arrays()
        pak, _ = pak_i_pasport(m)
        perm = np.random.default_rng(9).permutation(m.nf)
        dst = idx[perm].copy()
        podushka = set(m.faces["cushion"])
        plohie = [j for j in range(m.nf) if int(perm[j]) in podushka][:2]
        for j in plohie:
            dst[j] = dst[j][[0, 2, 1]]               # обход развёрнут: образца с такой нормалью нет
        r = DM.postroit((pos, uv, dst), (WH, WH), pas, pak=pak, sam=sam_dlya(m), istochnik=(pos, idx))
        self.assertTrue(r.perenos["ok"], r.perenos)
        self.assertEqual(r.perenos["neodnoznachnyh"], 2)
        self.assertEqual(r.neopredelennye, 2)
        seat = r.maska("d0")
        self.assertEqual(int(seat[33:, :].sum()) + int(seat[:, 33:].sum()), 0, "неоднозначные грани не попали в маску сиденья")
        self.assertEqual(int(r.maska("d1")[33:, :].sum()), 0)
        self.assertTrue((r.part_of_face[plohie] == "").all(), "у неоднозначных граней id части пустой")

    def test_chast_sam_i_v_pake_i_v_ostatke(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pos, uv, idx = m.arrays()
        sam = sam_dlya(m)
        sam["part"][m.faces["cushion"]] = 0               # одна часть SAM2 «body» накрывает и сиденье со спинкой, и подушку
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=sam, poryadok_dokazan=True)
        self.assertIsNone(r.maska_nanesenia("ostatok"), "часть лежит и в деталях пака, и в остатке — подушка не красится")
        self.assertEqual(r.chasti["ostatok"]["status"], "unknown")

    def test_tonkaya_po_forme_bez_roli(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pak["detali"][2]["grani"]["0"] = pak["detali"][2]["grani"]["0"][:2]
        pas["parts"][2]["role"] = "karkas"               # роль не «тонкая», но по форме — прут
        pos, uv, idx = m.arrays()
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=None, poryadok_dokazan=True)
        self.assertTrue(r.chasti["d2"]["tonkaya"])
        self.assertEqual(r.chasti["d2"]["status"], "unknown")

    def test_smeshannaya_detal(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pos, uv, idx = m.arrays()
        sam = sam_dlya(m)
        s = np.array(m.faces["seat"])
        sam["part"][s[: len(s) // 2]] = 2
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=sam, poryadok_dokazan=True)
        self.assertEqual(r.chasti["d0"]["status"], "unknown")
        self.assertIn("смешанная", r.chasti["d0"]["prichina"])
        self.assertIsNone(r.maska_nanesenia("d0"))
        self.assertFalse(r.gotovo)

    def test_uv_konflikt_raznyh_materialov(self):
        m = stul(ugol_podushki=(0.52, 0.2, 0.98, 0.7))   # подушка наезжает на остров спинки (дерево)
        _, pas, r = zapusk(m=m)
        self.assertTrue(r.konflikty and r.konflikty[0]["tekseli"] > 0)
        a, b = r.maska("d1"), r.maska("ostatok")
        self.assertEqual(int(np.logical_and(a > 0, b > 0).sum()), 0, "в общих текселях не пишут ни дерево, ни ткань")
        self.assertEqual(r.chasti["d1"]["status"], "unknown")
        self.assertLess(r.chasti["d1"]["chistota"], DM.CHISTOTA_MIN)
        self.assertFalse(r.gotovo)

    def test_uv_odno_semejstvo_ne_konflikt(self):
        m = stul(ugol_podushki=(0.02, 0.02, 0.48, 0.48))   # подушка (ткань) на острове сиденья (тоже ткань)
        _, _, r = zapusk(m=m)
        self.assertEqual(r.konflikty, [])
        self.assertEqual(r.chasti["d0"]["chistota"], 1.0)

    def test_tekstura_transform(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pos, uv, idx = m.arrays()
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=sam_dlya(m), poryadok_dokazan=True, uv_offset=(0.5, 0.0), uv_scale=(0.5, 1.0))
        s = r.maska("d0")
        self.assertTrue(s[3:30, 34:46].all(), "остров сиденья сдвинут вправо и сжат")
        self.assertEqual(int(s[:, :32].sum()), 0)

    def test_uv_vne_lista(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pos, uv, idx = m.arrays()
        uv = uv.copy()
        uv[:, 0] += 3.0
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=sam_dlya(m), poryadok_dokazan=True)
        self.assertEqual(r.chasti["d0"]["status"], "unknown")
        self.assertIn("UV вне листа", r.chasti["d0"]["prichina"])

    def test_dvojnoe_naznachenie_raznyh_semejstv(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pas["parts"][1]["pack_ids"] = ["d0", "d1"]        # дерево претендует и на сиденье (ткань)
        pos, uv, idx = m.arrays()
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=sam_dlya(m), poryadok_dokazan=True)
        self.assertEqual(r.chasti["d0"]["status"], "unknown")
        self.assertIn("другому семейству", r.chasti["d0"]["prichina"])

    def test_pak_nesoglasovan(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pak["granej_modeli"] = m.nf + 5
        pos, uv, idx = m.arrays()
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=None, poryadok_dokazan=True)
        self.assertFalse(r.gotovo)
        self.assertIn("пак не читается", r.chasti["d0"]["prichina"])
        pak2, _ = pak_i_pasport(m)
        pak2["detali"][0]["grani"] = {"7": [0]}
        r2 = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak2, sam=None, poryadok_dokazan=True)
        self.assertIn("неизвестный меш", r2.chasti["d0"]["prichina"])

    def test_kuski_razryv(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pos, uv, idx = m.arrays()
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=None, poryadok_dokazan=True, ozhid_kuskov={"d2": 2})
        self.assertEqual(r.chasti["d2"]["status"], "unknown")
        self.assertIn("кусков 1, ждали 2", r.chasti["d2"]["prichina"])
        r2 = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=None, poryadok_dokazan=True, ozhid_kuskov={"d2": 1})
        self.assertEqual(r2.chasti["d2"]["status"], "ok")

    def test_tonkaya_malo_granej(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pak["detali"][2]["grani"]["0"] = pak["detali"][2]["grani"]["0"][:2]
        pos, uv, idx = m.arrays()
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=None, poryadok_dokazan=True)
        self.assertEqual(r.chasti["d2"]["status"], "unknown")
        self.assertIn("потеряна", r.chasti["d2"]["prichina"])

    def test_zashita_chuzhih_semejstv(self):
        _, _, r = zapusk()
        z = DM.zashita_png(r, "tkan")
        self.assertTrue(z[3:30, 35:62].all(), "ткани нельзя писать на дерево (спинка)")
        self.assertEqual(int(z[3:30, 3:30].sum()), 0, "на сиденье (ткань) защиты нет")
        zm = DM.zashita_png(r, "metall")
        self.assertTrue(zm[3:30, 3:30].all(), "хрому нельзя писать на обивку")

    def test_status_passporta_not_applicable(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pas["parts"][0]["status"] = "not_applicable"
        pas["parts"][0]["prichina"] = "без обивки"
        pos, uv, idx = m.arrays()
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=None, poryadok_dokazan=True)
        self.assertEqual(r.chasti["d0"]["status"], "not_applicable")
        self.assertIsNone(r.maska_nanesenia("d0"))


class TestVhod(unittest.TestCase):
    def test_pak_neskolko_meshej_smeshenie(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        k = m.nf // 2
        det = []
        for d in pak["detali"]:
            g = np.array(d["grani"]["0"])
            det.append({"id": d["id"], "rol": d["rol"], "grani": {"0": [int(x) for x in g[g < k]], "1": [int(x - k) for x in g[g >= k]]}})
        pak2 = {"granej_modeli": m.nf, "meshes": [{"mesh": "0", "granej": k}, {"mesh": "1", "granej": m.nf - k}], "detali": det}
        pos, uv, idx = m.arrays()
        r1 = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=None, poryadok_dokazan=True)
        r2 = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak2, sam=None, poryadok_dokazan=True)
        for p in pas["parts"]:
            self.assertTrue(np.array_equal(r1.maska(p["part_id"]), r2.maska(p["part_id"])), p["part_id"])

    def test_grani_pak_nomera(self):
        g, total = DM.grani_pak({"granej_modeli": 10, "meshes": [{"mesh": "a", "granej": 4}, {"mesh": "b", "granej": 6}],
                                 "detali": [{"id": "x", "grani": {"a": [0, 3], "b": [0, 5]}}]})
        self.assertEqual(total, 10)
        self.assertEqual(list(g["x"]), [0, 3, 4, 9])
        with self.assertRaises(ValueError):
            DM.grani_pak({"granej_modeli": 10, "meshes": [{"mesh": "a", "granej": 4}], "detali": []})
        with self.assertRaises(ValueError):
            DM.grani_pak({"granej_modeli": 4, "meshes": [{"mesh": "a", "granej": 4}], "detali": [{"id": "x", "grani": {"a": [4]}}]})

    def test_chitat_dekod_uzel_i_uv(self):
        import json
        with remlab_tmp.tmpdir("dm-dekod-") as d:
            pos = np.array([[0, 0, 0], [1000, 0, 0], [0, 2000, 0]], dtype=np.uint16)
            uv = np.array([[0, 0], [65535, 0], [0, 65535]], dtype=np.uint16)
            idx = np.array([0, 1, 2], dtype=np.uint32)
            pos.tofile(os.path.join(d, "pos.bin"))
            uv.tofile(os.path.join(d, "uv.bin"))
            idx.tofile(os.path.join(d, "idx.bin"))
            meta = {"pos": {"componentType": 5123}, "uv": {"componentType": 5123, "normalized": True}, "idx": {"componentType": 5125},
                    "nodes": [{"scale": [0.001, 0.001, 0.001], "translation": [1.0, 2.0, 3.0]}]}
            json.dump(meta, open(os.path.join(d, "meta.json"), "w"))
            p, u, i, _ = DM.chitat_dekod(d)
        np.testing.assert_allclose(p[1], [2.0, 2.0, 3.0])
        np.testing.assert_allclose(p[2], [1.0, 4.0, 3.0])
        np.testing.assert_allclose(u[1], [1.0, 0.0])
        self.assertEqual(i.tolist(), [[0, 1, 2]])

    def test_uv_iz_gltf(self):
        def j(tr, tex=None):
            bt = {"index": 0, "extensions": {"KHR_texture_transform": tr}}
            if tex is not None:
                bt["texCoord"] = tex
            return {"meshes": [{"primitives": [{"material": 0}]}], "materials": [{"pbrMetallicRoughness": {"baseColorTexture": bt}}]}
        o, s = DM.uv_iz_gltf(j({"offset": [0.1, 0.2], "scale": [0.5, 0.25]}))
        self.assertEqual((list(o), list(s)), ([0.1, 0.2], [0.5, 0.25]))
        o, s = DM.uv_iz_gltf({"meshes": [], "materials": []})
        self.assertEqual((list(o), list(s)), ([0.0, 0.0], [1.0, 1.0]))
        with self.assertRaises(ValueError):
            DM.uv_iz_gltf(j({"rotation": 0.3}))
        with self.assertRaises(ValueError):
            DM.uv_iz_gltf(j({}, tex=1))

    def test_semejstva(self):
        for mat, sem in (("chrome", "metall"), ("mirror", "metall"), ("wood_oak", "derevo"), ("panel_ldsp", "derevo"), ("velour", "tkan"), ("boucle", "tkan"),
                         ("ecoleather", "kozha"), ("glass", "steklo"), ("plastic", "plastik"), ("unknown", "unknown"), (None, "unknown")):
            self.assertEqual(DM.semejstvo(mat), sem, mat)


class TestKartyGranej(unittest.TestCase):
    def test_det_of_face_i_part_of_face(self):
        m, pas, r = zapusk()
        d, pf = r.det_of_face, r.part_of_face
        self.assertEqual(len(d), m.nf)
        for nm, did in (("seat", "d0"), ("back", "d1"), ("leg0", "d2"), ("leg3", "d5")):
            self.assertTrue((d[m.faces[nm]] == did).all(), nm)
            self.assertTrue((pf[m.faces[nm]] == did).all(), nm)
        self.assertTrue((d[m.faces["cushion"]] == "").all(), "остаток — не деталь пака")
        self.assertTrue((pf[m.faces["cushion"]] == "ostatok").all(), "остаток — часть паспорта")

    def test_part_of_face_unknown_pusto(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pos, uv, idx = m.arrays()
        sam = sam_dlya(m)
        s = np.array(m.faces["seat"])
        sam["part"][s[: len(s) // 2]] = 2
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=sam, poryadok_dokazan=True)
        self.assertTrue((r.part_of_face[m.faces["seat"]] == "").all(), "смешанная деталь не доказана — id не отдаём")
        self.assertTrue((r.det_of_face[m.faces["seat"]] == "d0").all(), "а id детали пака остаётся")

    def test_perestanovka_karta_granej_v_nomerah_modeli(self):
        m, pas, base = zapusk()
        pos, uv, idx = m.arrays()
        pak, _ = pak_i_pasport(m)
        perm = np.random.default_rng(3).permutation(m.nf)
        r = DM.postroit((pos, uv, idx[perm]), (WH, WH), pas, pak=pak, sam=sam_dlya(m), istochnik=(pos, idx))
        self.assertTrue(np.array_equal(r.det_of_face, base.det_of_face[perm]))
        self.assertTrue(np.array_equal(r.part_of_face, base.part_of_face[perm]))

    def test_grani_v_dvuh_detalyah_pusto(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pak["detali"][1]["grani"]["0"] = sorted(set(pak["detali"][1]["grani"]["0"]) | {m.faces["seat"][0]})   # одна грань сиденья лежит и в спинке
        pos, uv, idx = m.arrays()
        r = DM.postroit((pos, uv, idx), (WH, WH), pas, pak=pak, sam=sam_dlya(m), poryadok_dokazan=True)
        self.assertEqual(r.det_of_face[m.faces["seat"][0]], "")
        self.assertEqual(r.det_of_face[m.faces["seat"][1]], "d0")
        self.assertEqual(r.det_of_face[m.faces["back"][0]], "d1")

    def test_zapis_npz(self):
        import json
        m, pas, r = zapusk()
        with remlab_tmp.tmpdir("dm-npz-") as d:
            DM.zapisat(r, pas, d, "t1")
            z = np.load(os.path.join(d, "t1.grani.npz"))
            self.assertTrue(np.array_equal(z["det_of_face"], r.det_of_face))
            zam = json.loads(str(z["zametka"]))
            self.assertEqual(zam["chasti"]["d2"]["tonkaya"], True)
            self.assertEqual(zam["chasti"]["d0"]["status"], "ok")
            self.assertEqual(zam["rules_version"], DM.RULES_VERSION)


class TestStrogost(unittest.TestCase):
    def test_p99_otdelno_ot_diagonali(self):
        m = stul()
        pos, _, idx = m.arrays()
        pos = pos * 10.0                                   # модель 10 м: допуск по диагонали ≈ 16 мм, допуск p99 — 3 мм
        dst = pos.copy()
        n = 8
        seat_vertices = [i * (n + 1) + j for i in range(1, n) for j in range(1, n)]
        dst[seat_vertices, 2] += 0.012                     # 12 мм вверх у внутренних вершин сиденья: габарит и нормали те же
        r = DM.perenos_granej(pos, idx, dst, idx)
        self.assertFalse(r["ok"], r)
        self.assertLess(r["mediana_mm"], 1.0)
        self.assertGreater(r["p99_mm"], DM.MM_P99)
        self.assertIn("p99", r["prichina"])

    def test_mnogo_neodnoznachnyh(self):
        m = stul()
        pos, _, idx = m.arrays()
        dst = idx[np.random.default_rng(4).permutation(len(idx))]
        for j in range(10):
            dst[j] = dst[j][[0, 2, 1]]
        r = DM.perenos_granej(pos, idx, pos, dst)
        self.assertEqual(r["neodnoznachnyh"], 10)
        self.assertFalse(r["ok"])
        self.assertIn("неоднозначных", r["prichina"])

    def test_chislo_granej_ne_sovpadaet_bez_istochnika(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pos, uv, idx = m.arrays()
        r = DM.postroit((pos, uv, idx[:-4]), (WH, WH), pas, pak=pak, sam=sam_dlya(m), poryadok_dokazan=True)
        self.assertFalse(r.gotovo)
        for p in pas["parts"]:
            self.assertEqual(r.chasti[p["part_id"]]["status"], "unknown")
            self.assertIn("порядок граней не доказан", r.chasti[p["part_id"]]["prichina"])
            self.assertIsNone(r.maska_nanesenia(p["part_id"]))

    def test_nozhka_mensheg_piksela_v_uv(self):
        m = stul(nozhka_uv=0.0003)                          # ≈ 0,02 текселя
        _, _, r = zapusk(m=m)
        for k in range(4):
            c = r.chasti["d%d" % (k + 2)]
            self.assertEqual(c["status"], "ok", c)
            self.assertGreaterEqual(c["tekseli"], 1)


class TestPerenos(unittest.TestCase):
    def setUp(self):
        m = stul()
        self.pos, _, self.idx = m.arrays()
        self.perm = np.random.default_rng(11).permutation(len(self.idx))

    def test_tozhdestvo_po_poryadku(self):
        r = DM.perenos_granej(self.pos, self.idx, self.pos, self.idx)
        self.assertEqual(r["metod"], "poryadok")
        self.assertTrue(np.array_equal(r["karta"], np.arange(len(self.idx))))

    def test_perestanovka_tochnaya(self):
        r = DM.perenos_granej(self.pos, self.idx, self.pos, self.idx[self.perm])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["metod"], "centry")
        self.assertTrue(np.array_equal(r["karta"], self.perm))
        self.assertEqual(r["povtorov_istochnika"], 0)

    def test_shum_dopustimyj(self):
        rng = np.random.default_rng(2)
        p2 = self.pos + rng.normal(0, 0.0002 / np.sqrt(3), self.pos.shape)   # ≈ 0,2 мм
        r = DM.perenos_granej(self.pos, self.idx, p2, self.idx[self.perm])
        self.assertTrue(r["ok"], r)
        self.assertLess(r["p99_mm"], DM.MM_P99)

    def test_shum_bolshoj(self):
        rng = np.random.default_rng(2)
        p2 = self.pos + rng.normal(0, 0.005 / np.sqrt(3), self.pos.shape)    # ≈ 5 мм
        r = DM.perenos_granej(self.pos, self.idx, p2, self.idx[self.perm])
        self.assertFalse(r["ok"])
        self.assertTrue(r["prichina"])

    def test_vpisano_po_razmeram_drugoj_poryadok_granej(self):
        k = np.array([0.73, 0.72, 0.80])
        r = DM.perenos_granej(self.pos, self.idx, self.pos * k + np.array([0.1, 0.0, -0.2]), self.idx[self.perm])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["metod"], "centry_gabarit")
        self.assertTrue(np.array_equal(r["karta"], self.perm))
        self.assertAlmostEqual(r["masshtab"][0], 0.73, places=6)

    def test_vpisano_po_razmeram_no_forma_drugaya(self):
        k = np.array([0.73, 0.72, 0.80])
        dst = self.pos * k
        dst[:, 2] += 0.2 * dst[:, 1]                                                 # сдвиг формы (наклон), габаритом не лечится
        r = DM.perenos_granej(self.pos, self.idx, dst, self.idx[self.perm])
        self.assertFalse(r["ok"], "подгонка габарита не должна прятать отличие формы")
        self.assertIn(r["metod"], ("centry_gabarit", "centry"))

    def test_gabarit_absurdnyj_ne_podgonyaem(self):
        r = DM.perenos_granej(self.pos, self.idx, self.pos * np.array([5.0, 1.0, 1.0]), self.idx[self.perm])
        self.assertFalse(r["ok"])
        self.assertEqual(r["metod"], "centry")
        self.assertIn("различаются", r["prichina"])

    def test_obhod_obrashchen_celikom(self):
        dst = self.idx[self.perm][:, [0, 2, 1]]                        # другой порядок граней И все грани развёрнуты (нормали внутрь)
        r = DM.perenos_granej(self.pos, self.idx, self.pos, dst)
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["obhod_obratnyj"])
        self.assertTrue(np.array_equal(r["karta"], self.perm))

    def test_obhod_obratnyj_po_chasti_granej_ne_schitaetsya(self):
        dst = self.idx[self.perm].copy()
        dst[: len(dst) // 2] = dst[: len(dst) // 2][:, [0, 2, 1]]      # развёрнута половина — это не конвертация осей
        r = DM.perenos_granej(self.pos, self.idx, self.pos, dst)
        self.assertFalse(r["obhod_obratnyj"])
        self.assertFalse(r["ok"])
        self.assertGreater(r["neodn_dolya"], 0.3)

    def test_obhod_obratnyj_ne_vklyuchaetsya_bez_flipa(self):
        r = DM.perenos_granej(self.pos, self.idx, self.pos, self.idx[self.perm])
        self.assertFalse(r["obhod_obratnyj"])

    def test_affinnyj_masshtab_poryadok_dokazan(self):
        pos2 = self.pos * np.array([1.03, 1.12, 1.11]) + np.array([0.1, 0.0, -0.2])      # «вписали по размерам»: узел растянут по осям
        r = DM.perenos_granej(self.pos, self.idx, pos2, self.idx)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["metod"], "poryadok_affin")
        self.assertTrue(np.array_equal(r["karta"], np.arange(len(self.idx))))
        self.assertAlmostEqual(r["masshtab"][1], 1.12, places=6)

    def test_affinno_ne_sovpalo(self):
        pos2 = self.pos * np.array([1.03, 1.12, 1.11])
        pos2[5, 2] += 0.01                                                                 # одна вершина сдвинута — это уже не растяжение
        self.assertFalse(DM.tozhdestvo_affinno(self.pos, self.idx, pos2, self.idx)["ok"])
        self.assertFalse(DM.tozhdestvo_affinno(self.pos, self.idx, self.pos * np.array([-1.0, 1.0, 1.0]), self.idx)["ok"], "отражение переворачивает нормали")
        self.assertFalse(DM.tozhdestvo_affinno(self.pos, self.idx, self.pos * 1.05, self.idx[self.perm])["ok"], "порядок граней другой")

    def test_postroit_s_masshtabom(self):
        m = stul()
        pak, pas = pak_i_pasport(m)
        pos, uv, idx = m.arrays()
        r = DM.postroit((pos * np.array([1.03, 1.12, 1.11]), uv, idx), (WH, WH), pas, pak=pak, sam=sam_dlya(m), istochnik=(pos, idx))
        self.assertEqual(r.perenos["metod"], "poryadok_affin")
        self.assertTrue(r.gotovo, r.prichiny_ostanovki)

    def test_raznyj_masshtab(self):
        r = DM.perenos_granej(self.pos, self.idx, self.pos * 1.01, self.idx[self.perm])
        self.assertTrue(r["ok"], r)                                                  # равномерно вписанная модель: габарит подогнан, проверка центров прошла
        self.assertEqual(r["metod"], "centry_gabarit")
        self.assertIsNone(r["prichina"])
        self.assertTrue(np.array_equal(r["karta"], self.perm))

    def test_dvustoronnie_grani_normal_reshaet(self):
        pos = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0.0]])
        src = np.array([[0, 1, 2], [0, 2, 1]])        # одна плоскость, нормали противоположны, центры совпадают
        r = DM.perenos_granej(pos, src, pos, np.array([[0, 2, 1]]))
        self.assertEqual(r["metod"], "centry")
        self.assertEqual(list(r["karta"]), [1], "грань с нормалью -z берёт образец с нормалью -z")
        self.assertTrue(r["ok"], r)

    def test_net_podhodyashchej_normali_neodnoznachno(self):
        pos = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0.0], [1, 1, 0]])
        r = DM.perenos_granej(pos, np.array([[0, 1, 2]]), pos, np.array([[0, 2, 1], [1, 3, 2]]))
        self.assertEqual(int(r["karta"][0]), -1, "нормаль развёрнута — образца нет, не угадываем")
        self.assertGreaterEqual(r["neodnoznachnyh"], 1)
        self.assertFalse(r["ok"])


class TestGabarit(unittest.TestCase):
    def test_gabarit(self):
        m = stul()
        pos, _, idx = m.arrays()
        self.assertTrue(DM.proverit_gabarit(pos, idx, pos, idx)["ok"])
        r = DM.proverit_gabarit(pos, idx, pos * 1.002, idx)
        self.assertFalse(r["ok"])
        self.assertIn("габарит", r["prichina"])
        r2 = DM.proverit_gabarit(pos, idx, pos, idx[::-1])
        self.assertFalse(r2["ok"])
        self.assertIn("треугольники", r2["prichina"])
        r3 = DM.proverit_gabarit(pos, idx, pos * 1.0005, idx)
        self.assertTrue(r3["ok"])


class TestPasport(unittest.TestCase):
    def test_kopiya_chuzhie_bloki_cely(self):
        m, pas, r = zapusk()
        pas["parts"][0]["tkan"] = {"visota": 3}
        orig = copy.deepcopy(pas)
        out = DM.vstavit_v_pasport(pas, r, "/x", "t1")
        self.assertEqual(pas, orig, "паспорт-оригинал не изменён")
        self.assertEqual(out["parts"][0]["tkan"], {"visota": 3})
        self.assertEqual(out["chuzhoj"], {"x": 1})
        b = out["parts"][0]["maski"]
        self.assertEqual(b["status"], "ok")
        self.assertEqual(b["rules_version"], DM.RULES_VERSION)
        self.assertEqual(len(b["maska_sha256"]), 64)
        self.assertTrue(out["geom"]["gotovo"])
        self.assertEqual(out["geom"]["perenos"]["metod"], "dano_snaruzhi")

    def test_zapis_na_disk(self):
        import json
        import cv2
        m, pas, r = zapusk()
        with remlab_tmp.tmpdir("dm-") as d:
            put = DM.zapisat(r, pas, d, "t1")
            j = json.load(open(put, encoding="utf-8"))
            self.assertTrue(os.path.exists(os.path.join(d, "t1-d0.png")))
            im = cv2.imread(os.path.join(d, "t1-d0.png"), cv2.IMREAD_GRAYSCALE)
            self.assertTrue(np.array_equal(im, r.maska("d0")))
            self.assertEqual(j["parts"][0]["maski"]["maska_sha256"], DM.sha_maski(im))


class TestKod(unittest.TestCase):
    def test_nomerov_tovarov_v_kode_net(self):
        src = open(os.path.join(HERE, "..", "detali_maski.py"), encoding="utf-8").read()
        self.assertIsNone(re.search(r"\bn\d{1,3}\b", src), "ID товаров только в тестах и отчётах")
        self.assertIsNone(re.search(r"['\"]n\d+['\"]", src))


if __name__ == "__main__":
    unittest.main()
