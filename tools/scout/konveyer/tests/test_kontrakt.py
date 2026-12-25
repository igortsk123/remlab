"""Договор частей и паспорт товара (P0-1; `konveyer-noch-razbivka.md` раздел 3): 4 статуса, номера, итог, атомарная запись, повтор = 0 пересчётов,
смена входа снимает следующие шаги, перезапись файла снимает приёмку, ne_provereno никогда не «прошла». Без сети, без Salad, 0 долл.
    python3 tools/scout/konveyer/tests/test_kontrakt.py          (или pytest tools/scout/konveyer/tests/test_kontrakt.py)"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_kontrakt')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pasport as P  # noqa: E402

NOMER = '112923:10588882839817258224'
PORYADOK = ['a', 'b', 'c']


def zapisat_fayl(put, tekst):
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'w', encoding='utf-8') as f:
        f.write(tekst)
    return put


def raises(exc, f, *a, **kw):
    try:
        f(*a, **kw)
    except exc:
        return True
    except Exception as e:  # noqa: BLE001
        print('   другое исключение:', type(e).__name__, e)
        return False
    return False


def test_statusy():
    with remlab_tmp.tmpdir('konv-') as d:
        fayl = zapisat_fayl(os.path.join(d, 'x.glb'), 'glb')
        assert K.Rezultat('proshla').proverit()
        assert K.Rezultat('ne_proshla', prichina='наклон 13°').proverit()
        assert K.ne_provereno('нет машины (--suho)').proverit()
        assert K.ne_primenyaetsya('зеркало — кодом').proverit()
        assert K.STATUSY == ('proshla', 'ne_proshla', 'ne_provereno', 'ne_primenyaetsya')
        assert raises(K.KontraktError, K.Rezultat('ne_proshla').proverit), 'ne_proshla без причины'
        assert raises(K.KontraktError, K.Rezultat('ne_provereno').proverit), 'ne_provereno без причины'
        assert raises(K.KontraktError, K.Rezultat('ne_primenyaetsya', prichina=' ').proverit), 'ne_primenyaetsya без причины'
        assert raises(K.KontraktError, K.Rezultat('gotovo').proverit), 'чужой статус'
        assert raises(K.KontraktError, K.Rezultat('ne_provereno', prichina='x', vyhod={'glb': fayl}).proverit), 'ne_provereno с файлом'
        assert raises(K.KontraktError, K.Rezultat('proshla', vyhod={'chuzhoj': fayl}).proverit), 'имя файла не из списка'
        assert raises(K.KontraktError, K.Rezultat('proshla', vyhod={'glb': os.path.join(d, 'net.glb')}).proverit), 'файл не записан'
        assert raises(K.KontraktError, K.Rezultat('proshla', pasport={'itog': {}}).proverit), 'шаг не пишет итог'
        assert raises(K.KontraktError, K.Rezultat('proshla', chisla={'s': {1, 2}}).proverit), 'не JSON'
        assert raises(K.KontraktError, K.Rezultat('proshla', dollary=-1).proverit), 'минус деньги'


def test_vyhod_para_put_sha():
    """Шаг может отдать выход как запись паспорта [путь, sha] — принимается как путь; чужой sha — нарушение; пара, паспорт принимает."""
    with remlab_tmp.tmpdir('konv-') as d:
        fayl = zapisat_fayl(os.path.join(d, 'x', 'glb.glb'), 'glb')
        sha = K.sha_fayla(fayl)
        r = K.Rezultat('proshla', vyhod={'glb': [fayl, sha]})
        assert r.vyhod == {'glb': fayl} and r.proverit()
        assert K.Rezultat('proshla', vyhod={'glb': (fayl, '')}).vyhod == {'glb': fayl}
        assert raises(K.KontraktError, K.Rezultat, 'proshla', vyhod={'glb': [fayl, 'ab' * 32]}), 'sha не тот'
        assert raises(K.KontraktError, K.Rezultat('proshla', vyhod={'glb': [os.path.join(d, 'net'), sha]}).proverit), 'файла нет'
        assert raises(K.KontraktError, K.Rezultat('proshla', vyhod={'glb': [1, 2, 3]}).proverit), 'не пара'
        papka = os.path.join(d, 'tovar')
        p = P.Pasport.otkryt(papka, NOMER)
        p.zapisat_shag('c', K.Rezultat('proshla', vyhod={'glb': [fayl, sha]}), 'h', PORYADOK)
        assert p.sha_vyhoda('glb') == sha


def test_tovar_fayl():
    with remlab_tmp.tmpdir('konv-') as d:
        t = K.Tovar(NOMER, os.path.join(d, '112923_10588882839817258224'))
        assert t.korotkij() == '258224'
        assert t.novyj_put('glb_cvet').endswith('glb_cvet.glb')
        assert raises(K.NetFayla, t.fayl, 'glb_forma'), 'нет файла от предыдущего шага'
        assert raises(K.KontraktError, t.fayl, 'chuzhoj')
        t.fayly['glb_forma'] = zapisat_fayl(t.novyj_put('glb_forma'), 'x')
        assert t.fayl('glb_forma') == t.fayly['glb_forma']


def test_nomera():
    polnye = ['112923:10588882839817258224', '99272:10883900372479286161', '114667:15720171431240619440', '5:111111258224']
    assert K.polnyj_nomer('112923_10588882839817258224') == NOMER
    assert K.papka_tovara('/p', NOMER) == '/p/112923_10588882839817258224'
    assert K.razreshit_nomer(NOMER, polnye) == NOMER
    assert K.razreshit_nomer('286161', polnye) == '99272:10883900372479286161'
    assert raises(K.NomerError, K.razreshit_nomer, '258224', polnye), 'два с хвостом 258224 — неоднозначно'
    assert raises(K.NomerError, K.razreshit_nomer, '000000', polnye), 'нет в списке'
    assert raises(K.NomerError, K.razreshit_nomer, '1:2:3'), 'не номер'
    assert raises(K.NomerError, K.razreshit_nomer, '77:123', polnye), 'полный номер не из списка'
    with remlab_tmp.tmpdir('konv-') as d:
        sp = zapisat_fayl(os.path.join(d, 'spisok.txt'), '# десятка\n286161  # Дикинс\n\n112923_10588882839817258224\n286161\n99272:10883900372479286161\n')
        assert K.chitat_spisok(sp, polnye) == ['99272:10883900372479286161', NOMER], 'повторы убраны, порядок сохранён'


def test_sha():
    with remlab_tmp.tmpdir('konv-') as d:
        a = zapisat_fayl(os.path.join(d, 'a'), 'abc')
        assert K.sha_fayla(a) == 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'
        v1 = K.vhod_sha_shaga('forma', '1', {'glb': 'x', 'rgba': 'y'})
        assert v1 == K.vhod_sha_shaga('forma', '1', {'rgba': 'y', 'glb': 'x'}), 'порядок ключей не важен'
        assert v1 != K.vhod_sha_shaga('forma', '2', {'glb': 'x', 'rgba': 'y'}), 'версия кода шага меняет хеш'
        assert v1 != K.vhod_sha_shaga('forma', '1', {'glb': 'z', 'rgba': 'y'}), 'вход меняет хеш'


def zap(status, prichina='', sha='a' * 64):
    return {'status': status, 'prichina': prichina, 'vhod_sha': sha}


def test_itog():
    ob = ['a', 'b']
    z = {'a': zap('proshla'), 'b': zap('ne_primenyaetsya', 'зеркало — кодом')}
    assert K.schitat_itog(z, ob, 's', 's')['status'] == 'gotovo'
    assert K.schitat_itog(z, ob, 's', 'другой')['status'] == 'ne_provereno', 'файл перезаписан после проверки'
    assert K.schitat_itog(z, ob, None, None)['status'] == 'ne_provereno', 'нет файла'
    z['b'] = zap('ne_provereno', 'нет машины')
    assert K.schitat_itog(z, ob, 's', 's')['status'] == 'ne_provereno', 'ne_provereno НИКОГДА не «готово»'
    z['b'] = zap('ne_proshla', 'наклон 13°')
    it = K.schitat_itog(z, ob, 's', 's')
    assert it['status'] == 'ne_gotovo' and 'наклон' in it['prichina']
    assert K.schitat_itog({'a': zap('proshla')}, ob, 's', 's')['status'] == 'ne_provereno', 'шаг b не выполнялся'
    z = {'a': zap('ne_provereno', 'нет машины'), 'b': zap('ne_proshla', 'дыра')}
    assert K.schitat_itog(z, ob, 's', 's')['status'] == 'ne_gotovo', 'отказ важнее непроверенного'
    # необязательный шаг записан и не зачтён — тоже не «готово»: паспорт с «готово» и таким шагом не записывается (13.12)
    ok = {'a': zap('proshla'), 'b': zap('proshla')}
    it = K.schitat_itog({**ok, 'chasti': zap('ne_provereno', 'нужна машина')}, ob, 's', 's')
    assert it['status'] == 'ne_provereno' and 'chasti' in it['prichina'] and 'машина' in it['prichina']
    assert K.schitat_itog({**ok, 'chasti': zap('ne_proshla', 'части слиплись')}, ob, 's', 's')['status'] == 'ne_gotovo'
    assert K.schitat_itog({**ok, 'chasti': zap('ne_primenyaetsya', 'цельный')}, ob, 's', 's')['status'] == 'gotovo'


def test_pometka_vmesto_braka():
    """Бракует только человек (владелец TG 3780–3788): с шага `pometka_vmesto_braka_s` отказ проверки — пометка, итог не «не готово»."""
    cfg = {'poryadok': ['put', 'gen', 'forma', 'cvet', 'list'], K.POMETKA_S: 'forma'}
    assert [i for i in cfg['poryadok'] if K.pometka_vmesto_braka(i, cfg)] == ['forma', 'cvet', 'list']
    assert not K.pometka_vmesto_braka('forma', {'poryadok': cfg['poryadok']}), 'без ключа — статус как было (слово «брак» — нет, см. ниже)'
    assert not K.pometka_vmesto_braka('forma', {**cfg, K.POMETKA_S: 'net_takogo'})
    rez = K.Rezultat('ne_proshla', prichina='proporcii: высота 0,6 от карточки', chisla={'polosa': 'brak', 'iou': 0.5})
    assert K.v_pometku('cvet', rez, cfg) and rez.prichina == 'proporcii: высота 0,6 от карточки', 'причину не трогаем — коды в её начале'
    assert rez.chisla == {'polosa': 'glazom', 'polosa_koda': 'brak', 'iou': 0.5, 'pometka_koda': True}
    z = {'status': rez.status, 'prichina': rez.prichina, 'chisla': rez.chisla, 'vhod_sha': 'a' * 64}
    assert K.na_proverke(z) and K.schitat_itog({'a': zap('proshla'), 'b': z}, ['a', 'b'], 's', 's')['status'] == 'ne_provereno'
    for imya, r in (('put', K.Rezultat('ne_proshla', prichina='нет размеров в MCP')),          # до модели — остаётся отказом
                    ('forma', K.Rezultat('proshla')), ('forma', K.ne_provereno('нет машины'))):
        assert not K.v_pometku(imya, r, cfg) and 'pometka_koda' not in r.chisla, (imya, r)


def test_k6t_cvet_pometka_ne_brak():
    """Z116 (директор 25.12, ADR-0578): в конвейере k6t отказ проверки цвета и всё после неё — пометка для глаза, а форма (размеры, постановка) и раньше — отказ, как был."""
    cfg = json.load(open(os.path.join(HERE, '..', 'shagi-k6t.json'), encoding='utf-8'))
    assert [i for i in cfg['poryadok'] if K.pometka_vmesto_braka(i, cfg)] == ['cvet', 'upak', 'list']
    rez = K.Rezultat('ne_proshla', prichina='paint_color_check: брак — цвет, которого нет на фото: 6.7 % площади', chisla={'ΔE': 9.0})
    assert K.v_pometku('cvet', rez, cfg) and K.na_proverke({'status': rez.status, 'chisla': rez.chisla})
    assert K.schitat_itog({'forma': zap('proshla'), 'cvet': {'status': rez.status, 'prichina': rez.prichina, 'chisla': rez.chisla, 'vhod_sha': 'a' * 64}},
                          ['forma', 'cvet'], 's', 's')['status'] == 'ne_provereno', 'замечание цвета — «на проверке», не «не готово»'
    forma = K.Rezultat('ne_proshla', prichina='razmer: 83 % от карточки')
    assert not K.v_pometku('forma', forma, cfg) and 'pometka_koda' not in forma.chisla, 'брак по размерам остаётся отказом'


def test_shagi_konvejera_ne_brakuyut():
    """Владелец TG 4260/4285, директор 22.12 ❓11: шаги конвейера «брак» не пишут никогда — только «замечание: …» с причиной; бракует кнопка человека.
    Каждый порядок шагов (shagi*.json) с генерацией: у всех шагов после gen причина отказа после v_pometku (зовёт run._zapisat_rez) без слова
    «брак», код причины в начале тот же (povtor его узнаёт); статус «решает глаз» — только где включена пометка (pometka_vmesto_braka_s)."""
    import glob
    import re
    from tools.scout.konveyer import povtor as PV
    sl = re.compile(r'(?<![А-Яа-яЁё])(?<!не )(за)?брак', re.I)
    for f in sorted(glob.glob(os.path.join(os.path.dirname(K.__file__), 'shagi*.json'))):
        cfg = json.load(open(f, encoding='utf-8'))
        por = cfg.get('poryadok') or []
        if 'gen' not in por:
            continue
        posle = por[por.index('gen') + 1:]
        assert posle and all(K.posle_modeli(i, cfg) for i in posle), (f, posle)
        assert not K.posle_modeli('gen', cfg) and not K.posle_modeli('put', cfg), f
        for imya in posle:
            for prichina, polosa in (('брак: dyra: дыра в стенке', 'brak'), ('proporcii: высота 0,6 — забракована', None),
                                     ('paint_color_check: брак — пятна; Брак цвета', 'brak'), ('решает глаз: перекос (не брак)', 'glazom')):
                rez = K.Rezultat('ne_proshla', prichina=prichina, chisla={'polosa': polosa} if polosa else {})
                kod = PV.klassificirovat(imya, prichina)
                K.v_pometku(imya, rez, cfg)
                assert not sl.search(rez.prichina), (f, imya, rez.prichina)
                assert K.na_proverke({'status': rez.status, 'chisla': rez.chisla}) == (K.pometka_vmesto_braka(imya, cfg) or polosa == 'glazom'), \
                    (f, imya, rez.chisla)
                assert PV.klassificirovat(imya, rez.prichina) == kod, (imya, prichina, rez.prichina)
    assert K.bez_slova_brak('брак: dyra; не брак; Забракована; без брака') == 'замечание: dyra; не брак; Отмечена; без замечания'


def test_razmernyj_brak_ostaetsya_brakom():
    """r9 по Z99: размерный брак формы — исключение владельца TG 4332 (ADR-0578), «брак: форма не сходится с размерами каталога: …» код пишет сам.
    Настоящая причина forma_razmery через v_pometku остаётся «брак:» на каждом порядке шагов с gen и forma; остальные причины шага forma — «замечание»."""
    import glob
    import numpy as np
    from tools.scout.konveyer import forma_razmery as FRZ
    V = np.array([[0, 0, 0.3], [1.77, 0, 0.3], [1.77, 2.1, 0.3], [0, 2.1, 0.3], [0, 0, 0.6], [1.77, 0, 0.6], [1.77, 2.1, 0.6], [0, 2.1, 0.6]], float)
    F = np.array([[4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [3, 7, 6], [3, 6, 2], [0, 4, 7], [0, 7, 3], [1, 2, 6], [1, 6, 5], [0, 2, 1], [0, 3, 2]])
    nastoyashchaya = FRZ.proverit(V, F, [177, 210, 60], 'шкаф')['prichina']            # габарит: глубина 30 см против 60 — настоящий текст кода
    assert nastoyashchaya.startswith(FRZ.BRAK), nastoyashchaya
    chislo = 0
    for f in sorted(glob.glob(os.path.join(os.path.dirname(K.__file__), 'shagi*.json'))):
        cfg = json.load(open(f, encoding='utf-8'))
        por = cfg.get('poryadok') or []
        if 'gen' not in por or 'forma' not in por:
            continue
        # код со словом «брак» после него: без признака кода слово переписалось бы в «замечание» (мутант «убрать признак ne_po_razmeram»)
        for prichina in (nastoyashchaya, 'ne_po_razmeram: клин', 'kod=ne_po_razmeram глубина',
                         'ne_po_razmeram: брак, глубина 30 см', 'kod=ne_po_razmeram: брак по размерам'):
            rez = K.Rezultat('ne_proshla', prichina=prichina, chisla={'polosa': 'brak'})
            K.v_pometku('forma', rez, cfg)
            assert rez.prichina == prichina and 'замечание' not in rez.prichina, (f, rez.prichina)
        drugaya = K.Rezultat('ne_proshla', prichina='брак: dyra: дыра в стенке', chisla={'polosa': 'brak'})
        K.v_pometku('forma', drugaya, cfg)
        assert drugaya.prichina == 'замечание: dyra: дыра в стенке', (f, drugaya.prichina)
        chislo += 1
    assert chislo >= 2, chislo


def rez_fayla(papka, imya, tekst, status='proshla', prichina='', dollary=0.0):
    put = zapisat_fayl(os.path.join(papka, K.IMYA_FAYLA[imya]), tekst)
    return K.Rezultat(status, prichina=prichina, vyhod={imya: put}, dollary=dollary, chisla={'t': tekst})


def test_pasport_atomno():
    with remlab_tmp.tmpdir('konv-') as d:
        papka = os.path.join(d, 'tovar')
        p = P.Pasport.otkryt(papka, NOMER, 'abc123')
        assert p.d['itog']['status'] == 'ne_provereno' and P.proverit_pasport(p.d) == []
        p.zapisat_shag('a', rez_fayla(papka, 'rgba', 'png'), 'h1', PORYADOK)
        assert sorted(os.listdir(papka)) == ['pasport.json', 'rgba.png'], 'временного файла не осталось'
        z = json.load(open(os.path.join(papka, 'pasport.json'), encoding='utf-8'))
        assert z['nomer'] == NOMER and z['versiya_koda'] == 'abc123' and z['shagi'][0]['vyhod']['rgba'][0] == 'rgba.png', 'путь внутри папки — относительный'
        p2 = P.Pasport.otkryt(papka, NOMER, 'def456')
        assert p2.d['shagi'] == p.d['shagi'] and p2.d['versiya_koda'] == 'def456'
        assert raises(K.KontraktError, P.Pasport.otkryt, papka, '112923:1'), 'чужой номер не затираем'
        # сбой на замене: старый паспорт цел, мусора нет
        stroka = open(os.path.join(papka, 'pasport.json'), encoding='utf-8').read()
        zam = os.replace

        def lomaem(a, b):
            raise OSError('диск')
        os.replace = lomaem
        try:
            assert raises(OSError, p.zapisat)
        finally:
            os.replace = zam
        assert open(os.path.join(papka, 'pasport.json'), encoding='utf-8').read() == stroka
        assert sorted(os.listdir(papka)) == ['pasport.json', 'rgba.png']
        # битый паспорт не открываем
        zapisat_fayl(os.path.join(papka, 'pasport.json'), json.dumps({'skhema': 1, 'nomer': NOMER}))
        assert raises(K.KontraktError, P.Pasport.otkryt, papka, NOMER)


def hod(p, papka, versii, suho=False, poryadok=PORYADOK):
    """Мини-раннер на 3 вымышленных шагах: a → b → c; выход шага зависит от входа (шаг делает файл «<имя>:<вход>:<версия>»). → сколько шагов посчитали."""
    imena_fayla = {'a': 'rgba', 'b': 'glb_forma', 'c': 'glb'}
    posle = {'a': None, 'b': 'a', 'c': 'b'}
    schitano = 0
    for imya in poryadok:
        vhod = {} if posle[imya] is None else {'pred': p.sha_vyhoda(imena_fayla[posle[imya]]) or 'net'}
        vsha = K.vhod_sha_shaga(imya, versii[imya], vhod)
        if not p.nuzhen_pereschet(imya, vsha, suho=suho):
            continue
        schitano += 1
        if suho and imya == 'b':
            rez = K.ne_provereno('нужна машина')
        else:
            rez = rez_fayla(papka, imena_fayla[imya], f'{imya}:{vhod}:{versii[imya]}', dollary=0.1)
        p.zapisat_shag(imya, rez, vsha, poryadok)
    return schitano


def test_povtor_i_smena_vhoda():
    with remlab_tmp.tmpdir('konv-') as d:
        papka = os.path.join(d, 't')
        p = P.Pasport.otkryt(papka, NOMER)
        v = {'a': '1', 'b': '1', 'c': '1'}
        assert hod(p, papka, v) == 3
        assert abs(p.d['dollary_vsego'] - 0.3) < 1e-9
        assert p.zapisat_itog(['a', 'b', 'c'], imya_glb='glb')['status'] == 'gotovo'
        assert hod(p, papka, v) == 0, 'повтор той же команды стоит 0'
        assert abs(p.d['dollary_vsego'] - 0.3) < 1e-9, 'повтор денег не добавляет'
        assert hod(P.Pasport.otkryt(papka, NOMER), papka, v) == 0, 'и после перечитывания паспорта'
        # сменилась версия шага b: пересчитываются b и c (c — потому что выход b другой), a не трогаем
        v['b'] = '2'
        assert hod(p, papka, v) == 2
        assert p.zapis('a')['vhod_sha'] and len(p.d['shagi']) == 3
        # сменился вход a, но его выход тот же по sha? — тут выход зависит от версии, значит другой: a, b, c заново
        v['a'] = '2'
        assert hod(p, papka, v) == 3
        # шаг дал другой результат — следующие записи сняты сразу при записи
        p.zapisat_shag('a', rez_fayla(papka, 'rgba', 'другое'), 'h-new', PORYADOK)
        assert [z['imya'] for z in p.d['shagi']] == ['a'] and p.d['itog']['status'] == 'ne_provereno'


def test_vyhod_tot_zhe_sledujushie_ostayutsya():
    """Пересчитали шаг a, выход тот же по sha — b и c остаются (их вход не изменился)."""
    with remlab_tmp.tmpdir('konv-') as d:
        papka = os.path.join(d, 't')
        p = P.Pasport.otkryt(papka, NOMER)
        p.zapisat_shag('a', rez_fayla(papka, 'rgba', 'один'), 'h1', PORYADOK)
        p.zapisat_shag('b', rez_fayla(papka, 'glb_forma', 'два'), 'h2', PORYADOK)
        snyato = p.zapisat_shag('a', rez_fayla(papka, 'rgba', 'один'), 'h1-другой-вход', PORYADOK)
        assert snyato == [] and [z['imya'] for z in p.d['shagi']] == ['a', 'b']


def test_perezapis_glb_snimaet_priemku():
    with remlab_tmp.tmpdir('konv-') as d:
        papka = os.path.join(d, 't')
        p = P.Pasport.otkryt(papka, NOMER)
        v = {'a': '1', 'b': '1', 'c': '1'}
        hod(p, papka, v)
        assert p.zapisat_itog(PORYADOK)['status'] == 'gotovo'
        assert p.proverit_fayly(PORYADOK) == []
        zapisat_fayl(os.path.join(papka, 'glb_forma.glb'), 'кто-то перезаписал')                # перезапись файла шага b
        nashli = p.proverit_fayly(PORYADOK)
        assert nashli and nashli[0][0] == 'b' and 'изменён' in nashli[0][1]
        assert [z['imya'] for z in p.d['shagi']] == ['a'], 'сняты b и все следующие'
        assert p.d['itog']['status'] == 'ne_provereno'
        assert hod(p, papka, v) == 2, 'b и c пересчитываются'
        # итог по файлу на диске: правка glb после записи итога — не «готово»
        assert p.zapisat_itog(PORYADOK)['status'] == 'gotovo'
        zapisat_fayl(os.path.join(papka, 'glb.glb'), 'правка после приёмки')
        assert p.zapisat_itog(PORYADOK)['status'] == 'ne_provereno'
        # удалённый файл тоже ловится
        zapisat_fayl(os.path.join(papka, 'glb.glb'), 'c:{...}')
        os.unlink(os.path.join(papka, 'rgba.png'))
        assert p.proverit_fayly(PORYADOK)[0][0] == 'a' and p.d['shagi'] == []


def test_suho_ne_proshla_nikogda():
    with remlab_tmp.tmpdir('konv-') as d:
        papka = os.path.join(d, 't')
        p = P.Pasport.otkryt(papka, NOMER)
        v = {'a': '1', 'b': '1', 'c': '1'}
        assert hod(p, papka, v, suho=True) == 3
        assert p.zapis('b')['status'] == 'ne_provereno'
        assert p.zapisat_itog(PORYADOK)['status'] == 'ne_provereno', 'после --suho готово быть не может'
        assert hod(p, papka, v, suho=True) == 0, 'в --suho непроверенное повторно не считаем'
        sch = hod(p, papka, v, suho=False)
        assert sch >= 1 and p.zapis('b')['status'] == 'proshla', 'настоящий прогон досчитал'


def test_polya_popytki_dollary():
    with remlab_tmp.tmpdir('konv-') as d:
        papka = os.path.join(d, 't')
        p = P.Pasport.otkryt(papka, NOMER)
        rez = rez_fayla(papka, 'rgba', 'png', dollary=0.043)
        rez.pasport = {'put': {'put': 'mv', 'prichina': '3 разных ракурса'}, 'gen': {'seed': 42, 'gpu': 'RTX 5090'}}
        rez.popytki = ['перекос низа 13°']
        p.zapisat_shag('a', rez, 'h1', PORYADOK)
        assert p.d['put']['put'] == 'mv' and p.d['gen']['seed'] == 42
        assert p.d['popytki'] == [{'nomer': 1, 'prichina': 'перекос низа 13°'}]
        assert abs(p.d['dollary_vsego'] - 0.043) < 1e-9
        assert raises(K.KontraktError, p.slit_polya, {'itog': {}})
        assert raises(K.KontraktError, p.dobavit_popytku, ' ')
        assert raises(K.KontraktError, p.zapisat_shag, 'chuzhoj', K.Rezultat('proshla'), 'h', PORYADOK)


def test_pole_shaga_zamenyaetsya_celikom_staryj_uslovnyj_klyuch_ne_zhivet():
    """13.12: условные ключи поля (gen.forma_glb, put.ne_mv, put.pozy, gen.predupr) пишутся не каждым запуском; слияние со старым оставляло ключ прошлого запуска. Поле шага — целиком."""
    with remlab_tmp.tmpdir('konv-') as d:
        papka = os.path.join(d, 't')
        p = P.Pasport.otkryt(papka, NOMER)
        rez = rez_fayla(papka, 'rgba', 'png')
        rez.pasport = {'put': {'put': 'odno', 'ne_mv': 'один ракурс', 'pozy': {'vidy': ['a']}, 'prichina': 'не mv'}, 'gen': {'seed': 42, 'forma_glb': '/x/forma.glb', 'predupr': 'старое'},
                       'vhod': {'foto': ['s1'], 'zerkalo': 'x'}}
        p.zapisat_shag('a', rez, 'h1', PORYADOK)
        assert p.d['put']['ne_mv'] and p.d['gen']['forma_glb'] and p.d['vhod']['zerkalo']
        rez2 = rez_fayla(papka, 'rgba', 'png2')
        rez2.pasport = {'put': {'put': 'mv', 'prichina': '3 ракурса'}, 'gen': {'seed': 43}, 'vhod': {'foto': ['s1', 's2']}}
        p.zapisat_shag('a', rez2, 'h2', PORYADOK)
        assert p.d['put'] == {'put': 'mv', 'prichina': '3 ракурса'}, p.d['put']
        assert p.d['gen'] == {'seed': 43}, p.d['gen']
        assert p.d['vhod'] == {'foto': ['s1', 's2']}, p.d['vhod']
        rez3 = rez_fayla(papka, 'rgba', 'png3')                       # шаг, не отдавший поле (ничего не пишет в паспорт), прежнее не трогает
        p.zapisat_shag('a', rez3, 'h3', PORYADOK)
        assert p.d['gen'] == {'seed': 43} and p.d['put']['put'] == 'mv'


def test_shag_pishushchij_polya_chastyami_ne_teryaet_svoyo():
    """Один шаг отдаёт ВСЕ свои поля в одном `Rezultat.pasport` (put + vhod у `shag_put`, gen у `shag_gen*`): ни одно из них после замены не пропадает, поля разных шагов друг друга не затирают."""
    with remlab_tmp.tmpdir('konv-') as d:
        papka = os.path.join(d, 't')
        p = P.Pasport.otkryt(papka, NOMER)
        a = rez_fayla(papka, 'rgba', 'png')
        a.pasport = {'put': {'put': 'mv', 'obhod': True}, 'vhod': {'foto': ['s1'], 'razmery': {'sh': 1}}}
        p.zapisat_shag('a', a, 'h1', PORYADOK)
        b = K.Rezultat('proshla', vyhod={}, pasport={'gen': {'seed': 42, 'gruppa': 'g'}})
        p.zapisat_shag('b', b, 'h2', PORYADOK)
        assert p.d['put'] == {'put': 'mv', 'obhod': True} and p.d['vhod']['razmery'] == {'sh': 1}, 'поля шага put пережили запись шага gen'
        assert p.d['gen'] == {'seed': 42, 'gruppa': 'g'}


def main():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_') and callable(f)]
    bad = 0
    for n, f in tests:
        try:
            f()
            print('  ok  ', n)
        except Exception as e:  # noqa: BLE001
            bad += 1
            print('  FAIL', n, type(e).__name__, e)
    print(f'{len(tests) - bad} passed, {bad} failed')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
