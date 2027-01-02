"""Z4439 (p15): тесты maski_granej.py — маска деталей по ГРАНЯМ (этап 5 «Корпус», подход Z4373) на выдуманной геометрии (numpy/scipy/PIL; ни GLB, ни пака на диске, ни сети).
Запуск: python -m pytest tools/scout/korpus_rovno/tests/test_maski_granej.py -q -p no:cacheprovider · номеров товаров нет, только кубы, сферы, цвета, числа.
Что держат: нарезка по острым рёбрам (куб — 6, сфера — 1), слияние мелких по похожей нормали (не по длине границы), роль сегмента по голосам паспорта, точные метки фурнитуры,
палитра (нулевой канал, различимость), декод кадра (край по ближайшему чистому), силуэт, две доли тела в деталях, проверка силуэта в детекторе."""
import json
import os
import sys
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
import remlab_tmp  # noqa: E402
import detektor_kadry as DK  # noqa: E402
import maski_granej as MG  # noqa: E402

remlab_tmp.use('test_maski_granej')


def kub(n=3, razmer=1.0):
    """Куб, каждая грань n×n клеток по 2 треугольника. → (F, 3, 3), индекс грани → номер стороны куба (0…5) в `storona`."""
    tri, storona = [], []
    t = np.linspace(0, razmer, n + 1)
    for os_, znak in ((0, 0), (0, 1), (1, 0), (1, 1), (2, 0), (2, 1)):
        a, b = [i for i in range(3) if i != os_]
        for i in range(n):
            for j in range(n):
                p = np.zeros((4, 3))
                for k, (u, v) in enumerate(((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))):
                    p[k, os_], p[k, a], p[k, b] = znak * razmer, t[u], t[v]
                for q in ((0, 1, 2), (0, 2, 3)):
                    tri.append(p[list(q)])
                    storona.append(os_ * 2 + znak)
    return np.array(tri), np.array(storona)


def sfera(nl=80, nb=40):
    """UV-сфера радиуса 1: шаг по долготе 4,5°, по широте 4,5° — соседние нормали различаются меньше UGOL_GRAN."""
    tri = []
    for i in range(nb):
        f0, f1 = np.pi * i / nb, np.pi * (i + 1) / nb
        for j in range(nl):
            l0, l1 = 2 * np.pi * j / nl, 2 * np.pi * (j + 1) / nl

            def p(f, l):
                return (np.sin(f) * np.cos(l), np.cos(f), np.sin(f) * np.sin(l))
            a, b, c, d = p(f0, l0), p(f0, l1), p(f1, l1), p(f1, l0)
            if i > 0:
                tri.append((a, b, c))
            if i < nb - 1:
                tri.append((a, c, d))
    return np.array(tri)


def pak_dlya(F, detali, meshes=None):
    return {'granej_modeli': F, 'meshes': meshes or [{'mesh': 0, 'granej': F}], 'detali': detali}


class Palitra(unittest.TestCase):
    def test_palitra_chernyj_i_36_tsvetov_s_nulevym_kanalom(self):
        lin, px = MG.palitra()
        self.assertEqual(len(lin), 37)
        self.assertEqual(lin[0].tolist(), [0, 0, 0])
        self.assertEqual(len(MG.VIDY), 6)
        for c in lin[1:]:
            self.assertEqual(float(c.min()), 0.0, c)       # тон-маппинг «neutral» вычитает смещение от минимального канала — нулевой канал смещение убирает
            self.assertGreater(float(c.max()), 0.0)
        self.assertEqual(len({tuple(x) for x in lin}), 37)

    def test_palitra_tsveta_na_kadre_razlichimy_s_zapasom_nad_dopuskom(self):
        _, px = MG.palitra()
        for i in range(len(px)):
            for j in range(i + 1, len(px)):
                self.assertGreater(int(np.abs(px[i] - px[j]).max()), 2 * MG.DOPUSK_TSVETA, (i, j, px[i], px[j]))

    def test_tsvet_granej_metka_vne_palitry_oshibka(self):
        with self.assertRaises(ValueError):
            MG.tsvet_granej(np.array([0, 1, 37]))
        self.assertEqual(MG.tsvet_granej(np.array([0, 0])).shape, (2, 3))


class Geometriya(unittest.TestCase):
    def test_svarit_kub_vosem_vershin_shvy_sovpali(self):
        tri, _ = kub(1)
        vid, diag = MG.svarit(tri)
        self.assertEqual(len(np.unique(vid)), 8)
        self.assertAlmostEqual(diag, 3 ** 0.5, places=6)

    def test_rebra_zamknutyj_kub_kazhdoe_rebro_u_dvuh_granej(self):
        tri, _ = kub(2)
        vid, _ = MG.svarit(tri)
        a, b, _, _ = MG.rebra(vid)
        self.assertEqual(len(a), 3 * len(tri) // 2)

    def test_kub_shest_segmentov_po_storonam(self):
        tri, storona = kub(3)
        seg, k = MG.segmenty_po_granyam(tri)
        self.assertEqual(k, 6)
        for s in range(6):
            self.assertEqual(len(np.unique(seg[storona == s])), 1, s)
        self.assertEqual(len(np.unique(seg)), 6)

    def test_kroshka_kasayushchayasya_tolko_vershinoj_sliyaetsya_s_telom(self):
        tri, _ = kub(3)
        kroshka = np.array([[(1, 1, 1), (1.01, 1, 1), (1, 1.01, 1)]], float)      # треугольник с общей вершиной (1,1,1), ни одного общего ребра
        seg, k = MG.segmenty_po_granyam(np.concatenate([tri, kroshka]))
        self.assertEqual(k, 6)
        self.assertEqual(len(np.unique(seg[:-1])), 6)

    def test_sfera_odin_segment(self):
        _, k = MG.segmenty_po_granyam(sfera())
        self.assertEqual(k, 1)

    def test_shum_normalej_ploskosti_ne_rezhet_ee(self):
        tri, storona = kub(8)
        tri = tri.copy()
        x, y, z = tri[..., 0], tri[..., 1], tri[..., 2]
        tri = tri + 0.006 * np.sin(97 * x + 131 * y + 173 * z)[..., None] * np.array([1.0, 0.7, 0.4])      # одинаковый сдвиг одной и той же вершины (сетка остаётся сварной), шум нормалей в несколько градусов
        seg, k = MG.segmenty_po_granyam(tri)
        self.assertEqual(k, 6)

    def test_maks_ogranichivaet_chislo_segmentov(self):
        tri, _ = kub(3)
        seg, k = MG.segmenty_po_granyam(tri, maks=3)
        self.assertEqual(k, 3)
        self.assertEqual(len(np.unique(seg)), 3)

    def test_pustaya_geometriya(self):
        seg, k = MG.segmenty_po_granyam(np.zeros((0, 3, 3)))
        self.assertEqual((len(seg), k), (0, 0))

    def test_melkij_segment_uhodit_k_sosedu_s_pohozhej_normalyu_a_ne_k_samoj_dlinnoj_granice(self):
        lab = np.array([0] * 4 + [1] * 4 + [2])
        pl = np.ones(9)
        nsum = np.array([[0, 0, 4.0], [4.0, 0, 0], [0, 0, 1.0]])         # сегмент 2 смотрит туда же, куда 0 (вверх), а не как 1
        sa, sb, w = np.array([0, 1]), np.array([2, 2]), np.array([1.0, 2.0])      # граница с 1 вдвое длиннее
        sv, k = MG._slit(lab, 3, pl, nsum, sa, sb, w, 0.2, 36)
        self.assertEqual(k, 2)
        self.assertEqual(sv[8], sv[0])
        self.assertNotEqual(sv[8], sv[4])

    def test_porog_min_dolya_melkij_sliyaetsya_krupnyj_net(self):
        lab = np.array([0] * 95 + [1] * 5)
        nsum = np.array([[0, 0, 95.0], [0, 0, 5.0]])
        argi = (lab, 2, np.ones(100), nsum, np.array([0]), np.array([1]), np.array([1.0]))
        self.assertEqual(MG._slit(*argi, 0.10, 36)[1], 1)      # 5 % < 10 % — в соседа
        self.assertEqual(MG._slit(*argi, 0.04, 36)[1], 2)      # 5 % ≥ 4 % — своя метка

    def test_bez_sosedej_melkij_segment_ostaetsya_otdelnym(self):
        lab = np.array([0] * 5 + [1])
        sv, k = MG._slit(lab, 2, np.ones(6), np.array([[0, 0, 5.0], [1.0, 0, 0]]), np.zeros(0, int), np.zeros(0, int), np.zeros(0), 0.5, 36)
        self.assertEqual(k, 2)

    def test_sgladhivanie_ne_rezhet_rebro_kuba(self):
        tri, _ = kub(4)
        vid, _ = MG.svarit(tri)
        n, pl = MG.normali_ploshchadi(tri)
        a, b, _, _ = MG.rebra(vid)
        ns = MG.sglazhennye_normali(n, pl, a, b)
        self.assertLess(float(np.abs(np.linalg.norm(ns, axis=1) - 1).max()), 1e-9)
        for f in range(len(tri)):
            self.assertGreater(float((ns[f] * n[f]).sum()), 0.99, f)      # у куба нормаль каждой грани осталась своей


class Metki(unittest.TestCase):
    def test_kazhdaya_grani_metka_bolshe_nulya_i_metok_ne_bolshe_palitry(self):
        tri, _ = kub(3)
        r = MG.metki_granej(tri, pak_dlya(len(tri), []))
        self.assertEqual(r['metka'].dtype, np.uint8)
        self.assertGreater(int(r['metka'].min()), 0)
        self.assertLessEqual(int(r['metka'].max()), MG.MAX_METOK)
        self.assertEqual(set(r['roli']), set(np.unique(r['metka']).tolist()))
        self.assertTrue(all(v == '' for v in r['roli'].values()))
        self.assertTrue(all(v == 'segment' for v in r['istochnik'].values()))

    def test_rol_segmenta_po_golosam_pasporta(self):
        tri, storona = kub(3)
        verh = np.flatnonzero(storona == 3)
        pak = pak_dlya(len(tri), [{'id': 'd1', 'rol': 'panel', 'grani': {'0': verh[: int(0.8 * len(verh))].tolist()}}])
        r = MG.metki_granej(tri, pak)
        m_verh = np.unique(r['metka'][verh])
        self.assertEqual(len(m_verh), 1)
        self.assertEqual(r['roli'][int(m_verh[0])], 'panel')
        self.assertEqual([v for k, v in r['roli'].items() if k != int(m_verh[0]) and v], [])
        self.assertAlmostEqual(float(r['pasport_granej'].mean()), int(0.8 * len(verh)) / len(tri))

    def test_malo_golosov_rol_pustaya(self):
        tri, storona = kub(4)
        verh = np.flatnonzero(storona == 3)
        pak = pak_dlya(len(tri), [{'id': 'd1', 'rol': 'panel', 'grani': {'0': verh[:2].tolist()}}])      # 2 грани из 32 — меньше GOLOS_GRANEJ_MIN
        r = MG.metki_granej(tri, pak)
        self.assertEqual([v for v in r['roli'].values() if v], [])

    def test_rol_po_bolshinstvu_golosov(self):
        tri, storona = kub(4)
        verh = np.flatnonzero(storona == 3)
        pak = pak_dlya(len(tri), [{'id': 'a', 'rol': 'panel', 'grani': {'0': verh[:10].tolist()}}, {'id': 'b', 'rol': 'karkas', 'grani': {'0': verh[10:14].tolist()}}])
        r = MG.metki_granej(tri, pak)
        self.assertEqual(r['roli'][int(r['metka'][verh[0]])], 'panel')

    def test_nichya_golosov_rol_pustaya(self):
        tri, storona = kub(3)
        verh = np.flatnonzero(storona == 3)
        pak = pak_dlya(len(tri), [{'id': 'a', 'rol': 'panel', 'grani': {'0': verh[:6].tolist()}}, {'id': 'b', 'rol': 'karkas', 'grani': {'0': verh[6:12].tolist()}},
                                  {'id': 'c', 'rol': 'nozhka', 'grani': {'0': verh[12:18].tolist()}}])      # три роли по трети голосов: никакая не набрала GOLOS_MIN
        r = MG.metki_granej(tri, pak)
        self.assertEqual(r['roli'][int(r['metka'][verh[0]])], '')

    def test_furnitura_svoej_tochnoj_metkoj_a_ostalnoe_tela_ostaetsya_segmentom(self):
        tri, storona = kub(3)
        verh = np.flatnonzero(storona == 3)
        ruchka = verh[:2]
        pak = pak_dlya(len(tri), [{'id': 'r', 'rol': 'furnitura', 'grani': {'0': ruchka.tolist()}}])
        r = MG.metki_granej(tri, pak)
        m = int(r['metka'][ruchka[0]])
        self.assertEqual(set(r['metka'][ruchka].tolist()), {m})
        self.assertEqual(r['roli'][m], 'furnitura')
        self.assertEqual(r['istochnik'][m], 'pasport')
        self.assertEqual(int((r['metka'] == m).sum()), 2)          # точные грани паспорта, не сегмент целиком
        self.assertNotEqual(int(r['metka'][verh[5]]), m)           # остальные грани той же стороны — свой сегмент
        self.assertEqual(r['roli'][int(r['metka'][verh[5]])], '')      # голоса фурнитуры сегмент не красят в furnitura

    def test_furnitura_tselikom_pokryvshaya_segment_ne_ostavlyaet_pustoj_metki(self):
        tri, storona = kub(2)
        verh = np.flatnonzero(storona == 3)
        pak = pak_dlya(len(tri), [{'id': 'r', 'rol': 'furnitura', 'grani': {'0': verh.tolist()}}])
        r = MG.metki_granej(tri, pak)
        self.assertEqual(set(r['roli']), set(np.unique(r['metka']).tolist()))
        self.assertEqual(sorted(r['roli']), list(range(1, len(r['roli']) + 1)))
        self.assertEqual(sum(1 for v in r['roli'].values() if v == 'furnitura'), 1)

    def test_poryadok_granej_ne_dokazan_oshibka(self):
        tri, _ = kub(2)
        with self.assertRaises(ValueError):
            MG.metki_granej(tri, pak_dlya(len(tri) - 1, []))

    def test_grani_pasporta_smeshenie_po_meshu_i_granitsy(self):
        pak = pak_dlya(30, [{'id': 'd', 'rol': 'x', 'grani': {'0': [0, 1], '1': [0, 3, 99]}}], meshes=[{'mesh': 0, 'granej': 10}, {'mesh': 1, 'granej': 20}])
        (did, rol, fc), = MG.grani_pasporta(pak)
        self.assertEqual(fc.tolist(), [0, 1, 10, 13])       # 99 в меше 1 = грань 109 — вне модели (30), отбрасывается

    def test_grani_pasporta_bez_granej(self):
        (did, rol, fc), = MG.grani_pasporta(pak_dlya(5, [{'id': 'd', 'rol': None}]))
        self.assertEqual(len(fc), 0)
        self.assertEqual(rol, '')


def kadr_metok(razmer=(20, 40), metki=((3, 0, 20), (7, 20, 40))):
    a = np.zeros(razmer + (4,), np.uint8)
    _, px = MG.palitra()
    for m, x0, x1 in metki:
        a[4:-4, x0:x1, :3] = px[m]
        a[4:-4, x0:x1, 3] = 255
    return a


class Dekod(unittest.TestCase):
    def test_chistye_metki_krug_tuda_i_obratno(self):
        det, sv = MG.dekodirovat(kadr_metok())
        self.assertEqual(set(np.unique(det).tolist()), {0, 3, 7})
        self.assertTrue((det[4:-4, 1:19] == 3).all() and (det[4:-4, 21:39] == 7).all())
        self.assertTrue((det[:4] == 0).all() and (det[-4:] == 0).all())         # фон (альфа 0) — 0
        self.assertEqual(sv['telo'], 12 * 40)

    def test_kraj_smes_dvuh_metok_beret_blizhajshuyu_chistuyu(self):
        a = kadr_metok()
        _, px = MG.palitra()
        a[4:-4, 19, :3] = (px[3].astype(int) + px[7]) // 2          # сглаживание смешало цвета на стыке
        det, sv = MG.dekodirovat(a)
        self.assertTrue(set(np.unique(det[4:-4, 19]).tolist()) <= {3, 7})
        self.assertGreater(sv['zapolneno'], 0)
        self.assertEqual(sv['ne_nashli'], 0)

    def test_smes_cvetov_sovpavshaya_s_chuzhoj_metkoj_ne_chistaya(self):
        # 1 и 7 рядом — смесь ближе к чужой метке, но пиксель с ЧУЖИМИ соседями не «чистый»: метка берётся у ближайшего чистого
        a = kadr_metok(metki=((1, 0, 20), (7, 20, 40)))
        _, px = MG.palitra()
        a[4:-4, 19:21, :3] = px[12]
        det, _ = MG.dekodirovat(a)
        self.assertTrue(set(np.unique(det[4:-4, 19:21]).tolist()) <= {1, 7})
        self.assertNotIn(12, np.unique(det).tolist())

    def test_dalshe_zalivki_metka_nol(self):
        a = np.zeros((40, 40, 4), np.uint8)
        a[..., 3] = 255
        a[..., :3] = (13, 200, 77)          # цвет не из палитры: чистых пикселей нет вовсе
        det, sv = MG.dekodirovat(a)
        self.assertEqual(int(det.max()), 0)
        self.assertEqual(sv['chistyh'], 0)
        self.assertEqual(sv['ne_nashli'], 1600)

    def test_zalivka_px_granica(self):
        a = np.zeros((1, 40, 4), np.uint8)
        a = np.repeat(a, 5, axis=0)
        _, px = MG.palitra()
        a[:, :10, :3] = px[5]
        a[:, :10, 3] = 255
        a[:, 10:30, :3] = (13, 200, 77)
        a[:, 10:30, 3] = 255
        det, sv = MG.dekodirovat(a)
        z = MG.ZALIVKA_PX
        self.assertTrue((det[2, 10:10 + z - 1] == 5).all(), det[2, :30])
        self.assertTrue((det[2, 10 + z + 3:30] == 0).all())

    def test_nuzhen_kadr_rgba(self):
        with self.assertRaises(ValueError):
            MG.dekodirovat(np.zeros((4, 4, 3), np.uint8))

    def test_silhuet_iou(self):
        a = np.zeros((20, 20), np.uint8)
        a[5:15, 5:15] = 255
        b = np.roll(a, 2, axis=1)
        self.assertEqual(MG.silhuet_iou(a, a), 1.0)
        self.assertAlmostEqual(MG.silhuet_iou(a, b), 80 / 120)
        self.assertEqual(MG.silhuet_iou(a, a[:10]), 0.0)
        self.assertEqual(MG.silhuet_iou(np.zeros((3, 3)), np.zeros((3, 3))), 1.0)

    def test_dolya_v_detalyah_tela_i_po_roli(self):
        telo = np.zeros((10, 10), bool)
        telo[:, :5] = True
        det = np.zeros((10, 10), np.uint8)
        det[:, :4] = 1          # 4 из 5 столбцов тела
        det[:, :2] = 2          # два из них — метка с ролью
        det[:, 7:] = 2          # вне тела — не считается
        v, v_rol = MG.dolya_v_detalyah(det, telo, {1: '', 2: 'karkas'})
        self.assertAlmostEqual(v, 0.8)
        self.assertAlmostEqual(v_rol, 0.4)
        self.assertEqual(MG.dolya_v_detalyah(det, np.zeros((10, 10), bool)), (0.0, 0.0))
        self.assertEqual(MG.dolya_v_detalyah(det, telo), (0.8, 0.8))


class DetektorSilhuet(unittest.TestCase):
    def _papka(self, d, iou=None):
        det = np.zeros((20, 20), np.uint8)
        det[5:15, 5:15] = 1
        Image.fromarray(det, 'L').save('%s/nQ-detali-pk1.png' % d)
        js = {'roli': {'1': 'karkas'}}
        if iou is not None:
            js['silhuet_iou'] = {'pk1': iou}
        with open('%s/nQ-detali.json' % d, 'w', encoding='utf-8') as f:
            json.dump(js, f)

    def test_silhuet_mask_ne_sovpal_ne_podoshla(self):
        import tempfile
        for iou, ozhid in ((0.5, 'ne_podoshla'), (MG.SILHUET_IOU_MIN - 0.001, 'ne_podoshla'), (MG.SILHUET_IOU_MIN, 'est'), (1.0, 'est'), (None, 'est')):
            with tempfile.TemporaryDirectory() as d:
                self._papka(d, iou)
                s = DK.sostoyanie_maski(d, 'nQ', 'pk1', (20, 20))
                self.assertEqual(s['sost'], ozhid, (iou, s))
                if ozhid == 'ne_podoshla':
                    self.assertIn('силуэт маски не совпал', s['prichina'])
                    self.assertIsNone(s['det'])

    def test_stroka_maski_vtoraya_tsifra_s_rolyu_pasporta(self):
        est = {v: dict(sost='est', prichina='') for v in DK.VIDY}
        r = DK.stroka_maski('nQ', est, {v: 1.0 for v in DK.VIDY}, {v: 0.25 for v in DK.VIDY})
        self.assertEqual(r[2], 'есть')
        self.assertIn('закрывает деталями pk1 100 %', r[5])
        self.assertIn('с ролью паспорта: pk1 25 %', r[5])
        r0 = DK.stroka_maski('nQ', est, {v: 1.0 for v in DK.VIDY})
        self.assertNotIn('с ролью паспорта', r0[5])


if __name__ == '__main__':
    unittest.main()
