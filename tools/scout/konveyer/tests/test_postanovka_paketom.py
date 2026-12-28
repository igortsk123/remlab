"""Z116-n7 (27.12): постановка пачкой не топит машину — один поток на машину, память перед каждой моделью; заявка памяти шага forma = пик + запас.
Повод: 09:33–10:00 pakardev не пускал по ssh — три копии a1-orient.py по ~2,2 ГБ при заявке шага 2,0 ГБ, подкачка 13,8 из 14 ГБ."""
import glob
import json
import os

import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import pamyat as PM
from tools.scout.konveyer import postanovka_paketom as PP

PIK_FORMA_GB = 2.2          # замер 27.12: RSS процесса шага forma (shag_forma_post) на покрашенной модели Л100
ZAPAS_GB = 0.4


def test_zayavka_formy_ne_menshe_pika():
    grafy = [p for p in glob.glob(os.path.join(PP.KOREN, 'tools/scout/konveyer/shagi*.json'))
             if json.load(open(p, encoding='utf-8'))['shagi'].get('forma', {}).get('modul') == PP.MODUL]
    assert grafy, 'нет графов с shag_forma_post'
    for p in grafy:
        gb = json.load(open(p, encoding='utf-8'))['shagi']['forma'].get('pamyat_gb')
        assert gb is not None and gb >= PIK_FORMA_GB + ZAPAS_GB, f'{os.path.basename(p)}: forma pamyat_gb={gb} < пик {PIK_FORMA_GB} + запас {ZAPAS_GB}'
    assert PM.PO_UMOLCHANIYU.get(PP.MODUL, 0) >= PIK_FORMA_GB + ZAPAS_GB


def test_vtoroj_potok_otkaz(tmp_path, monkeypatch, capsys):
    z = tmp_path / 'z.lock'
    monkeypatch.setattr(PP, 'ZAMOK', str(z))
    monkeypatch.setattr(PP.socket, 'gethostname', lambda: 'remlab-cpu1')
    with PP.zamok():
        with pytest.raises(PP.Zanyato):
            PP.zamok()
        assert PP.main(['--vhod', str(tmp_path / 'net.tsv'), '--out', str(tmp_path / 'o')]) == 3
    assert 'ОТКАЗ' in capsys.readouterr().err
    assert not (tmp_path / 'o').exists()
    with PP.zamok():                # отпустили — снова можно
        pass


def test_chastej_net(tmp_path):
    with pytest.raises(SystemExit):
        PP.main(['--vhod', 'x', '--out', str(tmp_path), '--chast', '1/3'])


def test_zhdat_pamyat():
    ryad, sny, log = iter([1.0, 1.9, 2.5]), [], []
    assert PP.zhdat_pamyat(2.0, svobodno=lambda: next(ryad), spat=sny.append, say=log.append) == 60
    assert sny == [30.0, 30.0] and len(log) == 1 and 'жду память' in log[0]
    assert PP.zhdat_pamyat(2.0, svobodno=lambda: 3.0, spat=sny.append, say=log.append) == 0


def _vhody(tmp_path, n):
    stroki = []
    for i in range(n):
        g = tmp_path / f'v{i}.glb'
        g.write_bytes(b'glb%d' % i)
        f = tmp_path / f'f{i}' / 'rgba.png'
        f.parent.mkdir()
        f.write_bytes(b'png')
        stroki.append([f'm_{i}', str(g), str(f)])
    return stroki


def _shag(sobytiya):
    def run_shaga(tv, kt):
        sobytiya.append(('shag', tv.nomer))
        vy = os.path.join(tv.papka, 'glb_forma.glb')
        open(vy, 'wb').write(b'post')
        return K.Rezultat(status='proshla', vyhod={'glb_forma': vy}, chisla={'povernuto_postanovkoj': True})
    return run_shaga


CFG = {'shagi': {'forma': {'modul': PP.MODUL, 'vhod': ['glb_syroy', 'rgba'], 'pamyat_gb': 2.6}}, 'dop': {}}
TIHO = dict(spat=lambda s: None, say=lambda s: None)


def test_perezhivaet_ostanovku(tmp_path):
    """Машину остановили посреди записи: битый rezultat.json — товар считается заново; целые — пропуск; временных файлов не остаётся."""
    stroki, sob = _vhody(tmp_path, 3), []
    out = tmp_path / 'o'
    assert PP.progon(stroki[:2], str(out), CFG, 'g', 'v', _shag(sob), K, svobodno=lambda: 9.0, **TIHO) == 2
    (out / 'm_1' / 'rezultat.json').write_text('{"id": "m_1", "sha_vh', encoding='utf-8')        # оборвано на записи
    sob.clear()
    assert PP.progon(stroki, str(out), CFG, 'g', 'v', _shag(sob), K, svobodno=lambda: 9.0, **TIHO) == 2
    assert sob == [('shag', 'm:1'), ('shag', 'm:2')]
    assert json.load(open(out / 'm_1' / 'rezultat.json', encoding='utf-8'))['status'] == 'proshla'
    assert not list(out.rglob('*.tmp'))


def test_potoki_kazhdyj_odin_raz_pamyat_pered_kazhdoj(tmp_path):
    import concurrent.futures as CF
    stroki, sob, zamery = _vhody(tmp_path, 7), [], []

    def svobodno():
        zamery.append(1)
        return 9.0
    with CF.ThreadPoolExecutor(3) as pul:
        n = PP.progon(stroki, str(tmp_path / 'o'), CFG, 'g', 'v', _shag(sob), K, svobodno=svobodno, potoki=3, pul=pul, **TIHO)
    assert n == 7 and sorted(sob) == sorted(('shag', f'm:{i}') for i in range(7)) and len(zamery) >= 7
    with CF.ThreadPoolExecutor(3) as pul:          # повтор — ничего не считаем
        assert PP.progon(stroki, str(tmp_path / 'o'), CFG, 'g', 'v', _shag(sob), K, svobodno=svobodno, potoki=3, pul=pul, **TIHO) == 0
    assert len(sob) == 7


def test_predel_potokov():
    assert PP.predel_potokov(2.6, yader=16, svobodno=lambda: 60.0) == 8
    assert PP.predel_potokov(2.6, yader=16, svobodno=lambda: 11.0) == 4
    assert PP.predel_potokov(2.6, yader=8, svobodno=lambda: 1.0) == 1


def test_pamyat_pered_kazhdoj_modelyu(tmp_path):
    sobytiya, stroki = [], []
    for i in range(3):
        g = tmp_path / f'v{i}.glb'
        g.write_bytes(b'glb%d' % i)
        f = tmp_path / f'f{i}' / 'rgba.png'
        f.parent.mkdir()
        f.write_bytes(b'png')
        (f.parent / 'pasport.json').write_text('{"vhod": {"razmery": {"sh": 50, "g": 50, "v": 80}}}', encoding='utf-8')
        stroki.append([f'm_{i}', str(g), str(f)])
    svob = iter([3.0, 1.0, 3.0, 3.0])        # перед второй моделью памяти мало — ждём, потом считаем

    def svobodno():
        v = next(svob)
        sobytiya.append(('pamyat', v))
        return v

    def run_shaga(tv, kt):
        sobytiya.append(('shag', tv.nomer))
        vy = os.path.join(tv.papka, 'glb_forma.glb')
        open(vy, 'wb').write(b'post')
        return K.Rezultat(status='proshla', vyhod={'glb_forma': vy}, chisla={'povernuto_postanovkoj': True})

    cfg = {'shagi': {'forma': {'modul': PP.MODUL, 'vhod': ['glb_syroy', 'rgba'], 'pamyat_gb': 2.6}}, 'dop': {}}
    n = PP.progon(stroki, str(tmp_path / 'o'), cfg, 'shagi-k6t.json', 'abc', run_shaga, K, svobodno=svobodno, spat=lambda s: None, say=lambda s: None)
    assert n == 3
    assert sobytiya == [('pamyat', 3.0), ('shag', 'm:0'), ('pamyat', 1.0), ('pamyat', 3.0), ('shag', 'm:1'), ('pamyat', 3.0), ('shag', 'm:2')]
    z = json.load(open(tmp_path / 'o' / 'm_1' / 'rezultat.json', encoding='utf-8'))
    assert z['shag'] == 'forma' and z['modul'] == PP.MODUL and z['sha_vyhoda'] == PP.sha(z['vyhod'])
    assert (tmp_path / 'o' / 'm_1' / 'pasport.json').is_file()
    # повтор — тот же вход уже поставлен: шаг не зовём
    sobytiya.clear()
    assert PP.progon(stroki, str(tmp_path / 'o'), cfg, 'shagi-k6t.json', 'abc', run_shaga, K, svobodno=lambda: 3.0, spat=lambda s: None, say=lambda s: None) == 0
    assert not [s for s in sobytiya if s[0] == 'shag']


def test_na_pakardev_ne_startuet(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(PP, 'ZAMOK', str(tmp_path / 'z.lock'))
    monkeypatch.setattr(PP.socket, 'gethostname', lambda: 'pakardev')
    assert PP.main(['--vhod', str(tmp_path / 'net.tsv'), '--out', str(tmp_path / 'o')]) == 4
    assert 'pakardev' in capsys.readouterr().err
    assert not (tmp_path / 'o').exists() and not (tmp_path / 'z.lock').exists()      # отказ раньше замка и папок
    assert PP.zapret_mashiny('PAKARDEV.local') and not PP.zapret_mashiny('remlab-cpu1')


CFG3 = {'shagi': {'forma': {'modul': PP.MODUL, 'vhod': ['glb_syroy', 'rgba']}, 'cvet': {'modul': 'x.cvet', 'vhod': ['glb_forma', 'rgba']},
                  'upak': {'modul': 'x.upak', 'vhod': ['glb_cvet']}}, 'dop': {}}


def _cepochka(sob, cvet_otdaet=True):
    def shag(imya, vhod, vyhod, otdaet=True):
        def run(tv, kt):
            sob.append((imya, open(tv.fayly[vhod], 'rb').read()))
            if not otdaet:
                return K.Rezultat(status='ne_provereno', prichina='нет меток частей')
            p = os.path.join(tv.papka, vyhod + '.glb')
            open(p, 'wb').write(open(tv.fayly[vhod], 'rb').read() + b'+' + imya.encode())
            return K.Rezultat(status='proshla', vyhod={vyhod: p})
        return run
    return {'forma': shag('forma', 'glb_syroy', 'glb_forma'), 'cvet': shag('cvet', 'glb_forma', 'glb_cvet', cvet_otdaet), 'upak': shag('upak', 'glb_cvet', 'glb')}


def test_cepochka_po_poryadku_vhod_ot_predydushchego(tmp_path):
    """Z167-n2: forma → cvet → upak, вход шага — выход предыдущего; повтор — ничего; новая форма → cvet и upak заново."""
    stroki, sob = _vhody(tmp_path, 1), []
    out = tmp_path / 'o'
    sh = ('forma', 'cvet', 'upak')
    assert PP.progon(stroki, str(out), CFG3, 'g', 'v', _cepochka(sob), K, svobodno=lambda: 9.0, shagi=sh, **TIHO) == 1
    assert sob == [('forma', b'glb0'), ('cvet', b'glb0+forma'), ('upak', b'glb0+forma+cvet')]
    d = out / 'm_0'
    zz = {s: json.load(open(PP.put_rezultata(str(d), s), encoding='utf-8')) for s in sh}
    assert zz['upak']['sha_vhoda'] == zz['cvet']['sha_vyhoda'] and zz['cvet']['sha_vhoda'] == zz['forma']['sha_vyhoda']
    assert zz['upak']['sha_vyhoda'] == PP.sha(str(d / 'glb.glb'))
    sob.clear()
    assert PP.progon(stroki, str(out), CFG3, 'g', 'v', _cepochka(sob), K, svobodno=lambda: 9.0, shagi=sh, **TIHO) == 0 and sob == []
    (d / 'rezultat.json').write_text('{}', encoding='utf-8')         # форму пересчитать: дальше по цепочке — тоже заново
    open(stroki[0][1], 'ab').write(b'!')
    assert PP.progon(stroki, str(out), CFG3, 'g', 'v', _cepochka(sob), K, svobodno=lambda: 9.0, shagi=sh, **TIHO) == 1
    assert [s[0] for s in sob] == ['forma', 'cvet', 'upak']


def test_zapis_s_chuzhim_putem_shag_zanovo(tmp_path):
    """Z167-n2: запись forma с тем же входом, но путь выхода — другой машины (файла нет): forma заново, cvet и upak идут, а не обрыв молча."""
    stroki, sob = _vhody(tmp_path, 1), []
    out = tmp_path / 'o'
    sh = ('forma', 'cvet', 'upak')
    PP.progon(stroki, str(out), CFG, 'g', 'v', _cepochka(sob)['forma'], K, svobodno=lambda: 9.0, **TIHO)
    rj = out / 'm_0' / 'rezultat.json'
    z = json.load(open(rj, encoding='utf-8'))
    z['vyhod'] = z['vyhod_vse']['glb_forma'] = '/home/drugaya-mashina/glb_forma.glb'
    rj.write_text(json.dumps(z), encoding='utf-8')
    sob.clear()
    assert PP.progon(stroki, str(out), CFG3, 'g', 'v', _cepochka(sob), K, svobodno=lambda: 9.0, shagi=sh, **TIHO) == 1
    assert [s[0] for s in sob] == ['forma', 'cvet', 'upak'] and (out / 'm_0' / 'rezultat-upak.json').exists()


def test_versiya_shaga_smenilas_shag_zanovo(tmp_path):
    """Z167-n2: upak v2 (нормали, 4096/q92) — записи upak v1 на тех же входах не «готовы»: upak заново, forma и cvet — нет.
    Запись без версии (до 27.12) — как была."""
    import copy
    stroki, sob = _vhody(tmp_path, 1), []
    out = tmp_path / 'o'
    sh = ('forma', 'cvet', 'upak')
    c1 = copy.deepcopy(CFG3)
    c1['shagi']['upak']['versiya'] = '1'
    PP.progon(stroki, str(out), c1, 'g', 'v', _cepochka(sob), K, svobodno=lambda: 9.0, shagi=sh, **TIHO)
    assert json.load(open(out / 'm_0' / 'rezultat-upak.json', encoding='utf-8'))['versiya_shaga'] == '1'
    c2 = copy.deepcopy(c1)
    c2['shagi']['upak']['versiya'] = '2'
    sob.clear()
    assert PP.progon(stroki, str(out), c2, 'g', 'v', _cepochka(sob), K, svobodno=lambda: 9.0, shagi=sh, **TIHO) == 1
    assert [s[0] for s in sob] == ['upak']
    rj = out / 'm_0' / 'rezultat-upak.json'
    z = json.load(open(rj, encoding='utf-8'))
    z.pop('versiya_shaga')
    rj.write_text(json.dumps(z), encoding='utf-8')
    sob.clear()
    assert PP.progon(stroki, str(out), c2, 'g', 'v', _cepochka(sob), K, svobodno=lambda: 9.0, shagi=sh, **TIHO) == 0 and sob == []


def test_cvet_ne_otdal_fayl_upak_ne_idyot(tmp_path):
    stroki, sob = _vhody(tmp_path, 1), []
    PP.progon(stroki, str(tmp_path / 'o'), CFG3, 'g', 'v', _cepochka(sob, cvet_otdaet=False), K, svobodno=lambda: 9.0, shagi=('forma', 'cvet', 'upak'), **TIHO)
    assert [s[0] for s in sob] == ['forma', 'cvet']
    z = json.load(open(tmp_path / 'o' / 'm_0' / 'rezultat-cvet.json', encoding='utf-8'))
    assert z['status'] == 'ne_provereno' and z['vyhod'] is None and not (tmp_path / 'o' / 'm_0' / 'rezultat-upak.json').exists()


def test_shagi_tolko_po_poryadku_grafa(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(PP, 'ZAMOK', str(tmp_path / 'z.lock'))
    monkeypatch.setattr(PP.socket, 'gethostname', lambda: 'remlab-cpu1')
    (tmp_path / 'v.tsv').write_text('', encoding='utf-8')
    for plohie in ('cvet,upak', 'forma,upak,x', 'upak', 'forma,upak'):
        assert PP.main(['--vhod', str(tmp_path / 'v.tsv'), '--out', str(tmp_path / 'o'), '--shagi', plohie]) == 2
    assert 'ОТКАЗ' in capsys.readouterr().err


def test_dop_zapuska_shag_s_tem_zhe_nachalom_zanovo(tmp_path):
    """Z167-n2: --dop cvet_…=… — dop шага получает ключ, версия cvet «<версия>+ключ=…»: cvet заново (даже на записи без версии), forma — нет; upak пошёл."""
    stroki, sob = _vhody(tmp_path, 1), []
    out = tmp_path / 'o'
    sh = ('forma', 'cvet', 'upak')
    PP.progon(stroki, str(out), CFG3, 'g', 'v', _cepochka(sob, cvet_otdaet=False), K, svobodno=lambda: 9.0, shagi=sh, **TIHO)
    rj = out / 'm_0' / 'rezultat-cvet.json'
    z = json.load(open(rj, encoding='utf-8'))
    z.pop('versiya_shaga', None)                                     # запись первого прохода (до версий шагов)
    rj.write_text(json.dumps(z), encoding='utf-8')
    c = PP.s_dop(CFG3, PP.razobrat_dop(['cvet_ne_provereno_dalshe=true']))
    assert c['dop'] == {'cvet_ne_provereno_dalshe': True} and CFG3['dop'] == {}
    assert c['shagi']['cvet']['versiya'] == '0+cvet_ne_provereno_dalshe=true' and 'versiya' not in c['shagi']['forma'] and 'versiya' not in c['shagi']['upak']
    videl = []

    def cvet(tv, kt):
        videl.append(kt.dop.get('cvet_ne_provereno_dalshe'))
        return _cepochka(sob)['cvet'](tv, kt)
    sob.clear()
    run = {**_cepochka(sob), 'cvet': cvet}
    assert PP.progon(stroki, str(out), c, 'g', 'v', run, K, svobodno=lambda: 9.0, shagi=sh, **TIHO) == 1
    assert [s[0] for s in sob] == ['cvet', 'upak'] and videl == [True]
    sob.clear()
    assert PP.progon(stroki, str(out), c, 'g', 'v', run, K, svobodno=lambda: 9.0, shagi=sh, **TIHO) == 0 and sob == []
    with pytest.raises(ValueError):
        PP.razobrat_dop(['bez_znaka'])
