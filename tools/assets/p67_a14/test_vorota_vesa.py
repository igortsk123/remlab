"""Z2303 (c4): тесты ворот веса p67/vorota_vesa.py и их вставки в генератор сборщика (z2222/sdelat_kopiyu_r3_vorota.py).
Запуск (cpu1): cd <папка с файлами> && python3 -B -m unittest test_vorota_vesa   (внешних пакетов нет). Файлы — во временной папке, размеры задаются sparse (truncate).
Каталоги модулей: по умолчанию рядом (p67 и p67/z2222); VOROTA_DIR — всё в одной папке (так идут мутанты)."""
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
for _d in (os.environ.get('VOROTA_DIR') or HERE, os.environ.get('VOROTA_DIR') or os.path.join(HERE, 'z2222')):
    sys.path.insert(0, _d)
import vorota_vesa as V  # noqa: E402
import sdelat_kopiyu_r3_vorota as S  # noqa: E402

MIB = 1024 * 1024


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.d = self.td.name

    def tearDown(self):
        self.td.cleanup()

    def f(self, name, size):
        p = os.path.join(self.d, name)
        with open(p, 'wb') as fh:
            fh.truncate(size)
        return p

    def ok(self, novyj, prezhnij):
        return V.proverit(novyj, prezhnij)


class Granicy(Base):
    def test_rovno_plus_5_procentov_prohodit(self):
        self.assertTrue(self.ok(self.f('n', 1050000), self.f('p', 1000000))[0])

    def test_plus_5_i_odin_bajt_ne_prohodit(self):
        ok, why = self.ok(self.f('n', 1050001), self.f('p', 1000000))
        self.assertFalse(ok)
        self.assertIn('тяжелее прежней', why)

    def test_na_4_procenta_prohodit_na_6_net(self):
        self.assertTrue(self.ok(self.f('n', 1040000), self.f('p', 1000000))[0])
        self.assertFalse(self.ok(self.f('n2', 1060000), self.f('p', 1000000))[0])

    def test_ravno_prezhnej_i_legche_prohodit(self):
        self.assertTrue(self.ok(self.f('n', 800000), self.f('p', 800000))[0])
        self.assertTrue(self.ok(self.f('n2', 400000), self.f('p', 800000))[0])

    def test_rovno_5_mb_prohodit(self):
        self.assertTrue(self.ok(self.f('n', 5 * MIB), self.f('p', 5 * MIB))[0])

    def test_5_mb_i_odin_bajt_ne_prohodit_dazhe_ravnaya_prezhnej(self):
        ok, why = self.ok(self.f('n', 5 * MIB + 1), self.f('p', 5 * MIB + 1))
        self.assertFalse(ok)
        self.assertIn('больше 5,00 МБ', why)

    def test_5_mb_ne_prohodit_dazhe_esli_prezhnyaya_tyazhelee(self):
        self.assertFalse(self.ok(self.f('n', 5 * MIB + 1), self.f('p', 6000000))[0])

    def test_5_mb_a_prezhnyaya_nuzhna_dlya_plus_5(self):
        self.assertTrue(self.ok(self.f('n', 5 * MIB), self.f('p', 5000000))[0])       # +4,86 %
        self.assertFalse(self.ok(self.f('n2', 5 * MIB), self.f('p2', 4900000))[0])    # +7,0 %

    def test_mb_eto_mebibajt_a_ne_million(self):
        self.assertTrue(self.ok(self.f('n', 5100000), self.f('p', 5100000))[0])       # 5,1 млн Б < 5 МиБ


class NetFajlov(Base):
    def test_net_prezhnej(self):
        ok, why = self.ok(self.f('n', 1000), os.path.join(self.d, 'net.glb'))
        self.assertFalse(ok)
        self.assertIn('нет прежней', why)

    def test_prezhnyaya_pustaya_bez_deleniya_na_nol(self):
        ok, why = self.ok(self.f('n', 1000), self.f('p', 0))
        self.assertFalse(ok)
        self.assertIn('прежняя модель — пустой', why)

    def test_prezhnyaya_papka_eto_net_prezhnej(self):
        self.assertIn('нет прежней', self.ok(self.f('n', 1000), self.d)[1])

    def test_net_novoj(self):
        ok, why = self.ok(os.path.join(self.d, 'net.glb'), self.f('p', 1000))
        self.assertFalse(ok)
        self.assertIn('нет новой', why)

    def test_novaya_pustaya(self):
        ok, why = self.ok(self.f('n', 0), self.f('p', 1000))
        self.assertFalse(ok)
        self.assertIn('пустой', why)


class Tekst(Base):
    def test_prichina_s_procentom_i_baytami(self):
        _, why = self.ok(self.f('n', 1100000), self.f('p', 1000000))
        self.assertIn('на 10,0 % тяжелее', why)
        self.assertIn('1100000 Б против 1000000 Б', why)
        self.assertIn('не больше +5 %', why)

    def test_ok_pokazyvaet_raznicu_so_znakom(self):
        self.assertIn('разница +4,0 %', self.ok(self.f('n', 1040000), self.f('p', 1000000))[1])
        self.assertIn('разница -20,0 %', self.ok(self.f('n2', 800000), self.f('p', 1000000))[1])


class Komandnaya(Base):
    def zapusk(self, *a):
        r = subprocess.run([sys.executable, '-B', '-I', os.path.join(os.environ.get('VOROTA_DIR') or HERE, 'vorota_vesa.py')] + list(a), capture_output=True, text=True)
        return r.returncode, r.stdout

    def test_kody_0_1_2(self):
        n, p = self.f('n', 1000), self.f('p', 1000)
        rc, out = self.zapusk(n, p)
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith('ОК:'))
        rc, out = self.zapusk(self.f('tyazh', 2000), p)
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith('НЕЛЬЗЯ: '))
        self.assertEqual(self.zapusk()[0], 2)
        self.assertEqual(self.zapusk(n)[0], 2)
        self.assertEqual(self.zapusk(n, p, p)[0], 2)

    def test_poryadok_novyj_potom_prezhnij(self):
        tyazh, legk = self.f('tyazh', 2000), self.f('legk', 1000)
        self.assertEqual(self.zapusk(tyazh, legk)[0], 1)
        self.assertEqual(self.zapusk(legk, tyazh)[0], 0)

    def test_nichego_ne_menyaet(self):
        n, p = self.f('n', 3000), self.f('p', 1000)
        pered = [(hashlib.sha256(open(x, 'rb').read()).hexdigest(), os.stat(x).st_mtime_ns) for x in (n, p)]
        self.zapusk(n, p)
        V.proverit(n, p)
        posle = [(hashlib.sha256(open(x, 'rb').read()).hexdigest(), os.stat(x).st_mtime_ns) for x in (n, p)]
        self.assertEqual(pered, posle)
        self.assertEqual(sorted(os.listdir(self.d)), ['n', 'p'])


class Kod(unittest.TestCase):
    def test_nomerov_tovarov_v_kode_net(self):
        for f in (V.__file__.replace('.pyc', '.py'), S.__file__.replace('.pyc', '.py')):
            src = open(f, encoding='utf-8').read()
            self.assertEqual(re.findall(r"(?<![-\w/])n\d{2}(?![-\w/])", src), [], f)

    def test_porogi_v_odnom_meste_s_komentariem_tg(self):
        src = open(V.__file__.replace('.pyc', '.py'), encoding='utf-8').read()
        self.assertEqual(src.count('MAKS_BAYT = '), 1)
        self.assertEqual(src.count('MAKS_PRIROST_PROC = '), 1)
        self.assertEqual(len(re.findall(r'1024 \* 1024', src)), 2)      # константа и перевод в МБ для текста
        self.assertIn('TG 1551', src)
        self.assertEqual((V.MAKS_BAYT, V.MAKS_PRIROST_PROC), (5242880, 5))

    def test_porog_sovpadaet_s_rt_weight_json(self):
        p = os.environ.get('RT_WEIGHT') or os.path.join(HERE, '..', '..', '..', 'tools', 'scout', 'rules', 'rt-weight.json')
        if not os.path.exists(p):
            self.skipTest('нет rt-weight.json (%s)' % p)
        import json
        self.assertEqual(json.load(open(p, encoding='utf-8'))['max_bytes'], V.MAKS_BAYT)


class Vstavka(Base):
    """Блок ворот в генераторе сборщика: выполняется на подставных словарях (сам генератор тяжёлый — зовёт cpu1)."""

    def namespace(self, podmena):
        out = os.path.join(self.d, 'out') + '/'
        os.makedirs(out + 'm')
        return out, {'sys': sys, 'os': os, 'OUT': out, 'PODMENA': dict(podmena), 'PODMENA_TXT': {n: 'подпись' for n in podmena}, 'MET_FAKT': {n: ['novfakt'] for n in podmena}}

    def test_tyazhelaya_ne_podmenyaetsya_legkaya_da(self):
        out, ns = self.namespace({17: self.f('new17.glb', 1000), 31: self.f('new31.glb', 1200), 40: self.f('new40.glb', 1000)})
        for n, sz in ((17, 1000), (31, 1000), (40, 1000)):
            with open(out + 'm/prev-n%02d.glb' % n, 'wb') as fh:
                fh.truncate(sz)
        exec(S.BLOK_VOROTA, ns)
        self.assertEqual(sorted(ns['PODMENA']), [17, 40])
        self.assertNotIn(31, ns['PODMENA_TXT'])
        self.assertNotIn(31, ns['MET_FAKT'])
        self.assertIn(17, ns['PODMENA_TXT'])
        stroki = [s.split('\t') for s in open(out + 'vorota-vesa.tsv', encoding='utf-8').read().splitlines()]
        self.assertEqual(stroki[0], ['n', 'itog', 'prichina'])
        self.assertEqual([(s[0], s[1]) for s in stroki[1:]], [('n17', 'пропущена'), ('n31', 'ОТКАЗ'), ('n40', 'пропущена')])
        self.assertIn('тяжелее прежней', stroki[2][2])

    def test_net_prezhnej_v_papke_stenda_otkaz(self):
        out, ns = self.namespace({5: self.f('new5.glb', 1000)})
        exec(S.BLOK_VOROTA, ns)
        self.assertEqual(ns['PODMENA'], {})
        self.assertIn('нет прежней', open(out + 'vorota-vesa.tsv', encoding='utf-8').read())

    def test_pustoj_slovar_pishet_zagolovok(self):
        out, ns = self.namespace({})
        exec(S.BLOK_VOROTA, ns)
        self.assertEqual(open(out + 'vorota-vesa.tsv', encoding='utf-8').read(), 'n\titog\tprichina\n')

    def test_sdelat_vstavlyaet_blok_odin_raz_pered_якорем(self):
        src = os.path.join(self.d, 'r3.py')
        open(src, 'w', encoding='utf-8').write('A = 1\n' + S.ANCHOR + '\n        pass\nB = 2\n')
        old = (S.SRC, S.OUTF)
        S.SRC, S.OUTF = src, os.path.join(self.d, 'r3_vorota.py')
        try:
            S.sdelat()
            s = open(S.OUTF, encoding='utf-8').read()
            self.assertEqual(s.count('import vorota_vesa'), 1)
            self.assertLess(s.index('import vorota_vesa'), s.index(S.ANCHOR))
            compile(s, 'r3_vorota.py', 'exec')
            self.assertEqual(open(src, encoding='utf-8').read(), 'A = 1\n' + S.ANCHOR + '\n        pass\nB = 2\n')      # исходник не тронут
            S.SRC = S.OUTF
            with self.assertRaises(AssertionError):                                                                      # второй раз — отказ
                S.sdelat()
        finally:
            S.SRC, S.OUTF = old

    def test_sdelat_net_yakorya_otkaz(self):
        src = os.path.join(self.d, 'r3.py')
        open(src, 'w', encoding='utf-8').write('A = 1\n')
        old = (S.SRC, S.OUTF)
        S.SRC, S.OUTF = src, os.path.join(self.d, 'r3_vorota.py')
        try:
            with self.assertRaises(AssertionError):
                S.sdelat()
            self.assertFalse(os.path.exists(S.OUTF))
        finally:
            S.SRC, S.OUTF = old

    def test_sdelat_dva_yakorya_otkaz(self):
        src = os.path.join(self.d, 'r3.py')
        open(src, 'w', encoding='utf-8').write(S.ANCHOR + '\n        pass\n' + S.ANCHOR + '\n        pass\n')
        old = (S.SRC, S.OUTF)
        S.SRC, S.OUTF = src, os.path.join(self.d, 'r3_vorota.py')
        try:
            with self.assertRaises(AssertionError):
                S.sdelat()
        finally:
            S.SRC, S.OUTF = old

    def test_nastoyashchij_generator_sborshchika(self):
        real = os.environ.get('R3_GENERATOR') or os.path.join(os.path.dirname(S.__file__), 'stranica_modeli67_v2_r3.py')
        if not os.path.exists(real):
            self.skipTest('нет stranica_modeli67_v2_r3.py (%s)' % real)
        s = open(real, encoding='utf-8').read()
        self.assertEqual(s.count(S.ANCHOR), 1)
        compile(s.replace(S.ANCHOR, S.BLOK_VOROTA + S.ANCHOR), 'r3_vorota', 'exec')


if __name__ == '__main__':
    unittest.main()
