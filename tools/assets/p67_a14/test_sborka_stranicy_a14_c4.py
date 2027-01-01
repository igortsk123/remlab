"""Тесты сборщика пакета страницы (Z3852 / Z-A14, c4). Страница, протоколы, манифест — синтетика в tmp; номера товаров только здесь.
Запуск: python3 -m pytest test_sborka_stranicy_a14_c4.py -q   (на cpu1)"""
import hashlib
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sborka_stranicy_a14_c4 as S  # noqa: E402

BAZA = 1000


def sha(b):
    return hashlib.sha256(b).hexdigest()


def cfg(n=4):
    c = S.chitat_konfig(os.path.join(HERE, 'a14_podpisi.json'))
    c['ozhidaemo_kartochek'] = n
    return c


def kartochka(n, izm='0', brak=False, plan='Без изmenений: исходная модель', prev=False):
    extra = ' data-brak="1"' if brak else ' data-izm="%s"' % izm
    idn = ('b%d' if brak else 'p%d') % n
    mv = 'data-src="m/n%02d.glb?v=123"' % n
    if prev:    # как на живой странице: data-nw, data-prev, data-src; «прежняя версия» переключается кнопкой
        mv = 'data-nw="m/n%02d.glb?v=123" data-prev="m/prev-n%02d.glb?v=9" %s' % (n, n, mv)
    return ('<section class="pair" id="%s" data-tags="korpus" data-pere="0"%s><h2><span class="n">%d</span> Товар %d</h2><div class="row">'
            '<figure class="ref"><img src="f/n%02d.jpg" loading="lazy"><figcaption>Фото</figcaption></figure>'
            '<figure><model-viewer %s camera-controls alt="x"></model-viewer><figcaption>Модель</figcaption></figure></div>'
            '<p class="plan">%s</p><details class="prov"><summary>для проверяющего</summary><p>служебное %d</p></details></section>\n') % (idn, extra, n, n, n, mv, plan, n)


def stranica(tmp, rasm=None, ids=(1, 2, 3, 4), brak=(), izm=None, prev=()):
    """папка текущей страницы; rasm {n: байты модели}; -> (папка, {n: байты})"""
    d = tmp / 'tek'
    (d / 'm').mkdir(parents=True)
    (d / 'f').mkdir()
    rasm = dict(rasm or {})
    izm = izm or {}
    h = '<html><head><style>.x{}</style></head><body><header>шапка</header><main>\n'
    for n in ids:
        b = rasm.setdefault(n, b'T%02d' % n + b'x' * (BAZA - 3))
        (d / 'm' / ('n%02d.glb' % n)).write_bytes(b)
        (d / 'f' / ('n%02d.jpg' % n)).write_bytes(b'jpg%d' % n)
        h += kartochka(n, izm=izm.get(n, '0'), brak=n in brak, prev=n in prev)
        if n in prev:
            (d / 'm' / ('prev-n%02d.glb' % n)).write_bytes(b'PREV%d' % n)
    h += '</main><script>var q=1;</script></body></html>\n'
    (d / 'index.html').write_text(h, encoding='utf-8')
    return d, rasm


def manifest(tmp, baza=None, rasm=None, ids=(1, 2, 3, 4)):
    baza = baza or {}
    rasm = rasm or {}
    p = tmp / 'manifest.tsv'
    rows = ['n\tsha16_сейчас\tbaza_bajt\tbaza_sha16']
    for n in ids:
        b = rasm.get(n, b'')
        rows.append('%d\t%s\t%s\t%s' % (n, sha(b)[:16] if b else '', baza.get(n, BAZA), sha(b)[:16] if b else 'x'))
    p.write_text('\n'.join(rows) + '\n', encoding='utf-8')
    return str(p)


def protokol(tmp, n, novyj, status='PASS', etapy=None, vyhod_sha=None, proverki='OK', vhod=b'base'):
    """итоговый протокол интегратора + файл-выход"""
    koren = tmp / 'prot'
    d = koren / ('n%d' % n)
    d.mkdir(parents=True, exist_ok=True)
    f = d / 'out.glb'
    f.write_bytes(novyj)
    s_new, s_in = sha(novyj), sha(vhod)
    if etapy is None:
        etapy = [{'etap': 'cvet', 'status': 'OK', 'vhod_sha256': s_in, 'vyhod_sha256': s_new},
                 {'etap': 'proverki', 'status': proverki, 'vhod_sha256': s_new, 'vyhod_sha256': s_new}]
    p = {'product_id': 'n%d' % n, 'status': status, 'prichina': 'причина-%s' % status, 'etapy': etapy, 'vyhod': str(f), 'vyhod_sha256': vyhod_sha or s_new}
    (d / 'itog-protokol.json').write_text(json.dumps(p, ensure_ascii=False), encoding='utf-8')
    return p


def novaya(n, razmer=BAZA, marker=b'N'):
    return marker + bytes([n]) + b'y' * (razmer - 2)


def sobrat(tmp, rasm, ids=(1, 2, 3, 4), baza=None, c=None, out=None):
    tek = tmp / 'tek'
    out = out or (tmp / 'paket')
    return S.sobrat(str(tek), str(tmp / 'prot'), manifest(tmp, baza, rasm, ids), str(out), c or cfg(len(ids))), out


def test_pass_stavit_novuyu_model_ostalnye_ne_trogaet(tmp_path):
    d, rasm = stranica(tmp_path)
    nb = novaya(2)
    protokol(tmp_path, 2, nb)
    p, out = sobrat(tmp_path, rasm)
    z = p['kartochki']['n2']
    assert z['novaya'] and z['pokazano_sha256'] == sha(nb) and z['pokazano_fajl'] == 'm/n2-%s.glb' % sha(nb)[:8]
    assert (out / z['pokazano_fajl']).read_bytes() == nb
    h = (out / 'index.html').read_text(encoding='utf-8')
    assert z['pokazano_fajl'] in h and 'Изменено автоматом: цвет деталей подогнан под фото' in h
    assert p['izmeneno'] == 1 and p['ostavleno'] == 3 and p['status'] == 'OK'
    for n in (1, 3, 4):       # чужие карточки — байт в байт как были
        a = re.search(r'<section class="pair" id="p%d".*?</section>' % n, d.joinpath('index.html').read_text(encoding='utf-8'), re.S).group(0)
        b = re.search(r'<section class="pair" id="p%d".*?</section>' % n, h, re.S).group(0)
        assert a == b and not p['kartochki']['n%d' % n]['novaya']


def test_izm_stavitsya_po_sravneniyu_s_bazoj(tmp_path):
    d, rasm = stranica(tmp_path)
    nb = novaya(2)
    protokol(tmp_path, 2, nb)
    p, out = sobrat(tmp_path, rasm)
    assert p['kartochki']['n2']['izm'] == '1'
    h = (out / 'index.html').read_text(encoding='utf-8')
    assert re.search(r'id="p2"[^>]*data-izm="1"', h)
    # модель равна базе — «изменено» не ставим
    tmp2 = tmp_path / 'b'
    tmp2.mkdir()
    d2, rasm2 = stranica(tmp2, izm={2: '1'})
    protokol(tmp2, 2, novaya(2))
    man = tmp2 / 'manifest.tsv'
    man.write_text('n\tsha16_сейчас\tbaza_bajt\tbaza_sha16\n2\t\t1000\t%s\n1\t\t1000\tx\n3\t\t1000\tx\n4\t\t1000\tx\n' % sha(novaya(2))[:16], encoding='utf-8')
    p2 = S.sobrat(str(tmp2 / 'tek'), str(tmp2 / 'prot'), str(man), str(tmp2 / 'paket'), cfg())
    assert p2['kartochki']['n2']['izm'] == '0'


@pytest.mark.parametrize('status', ['UNKNOWN', 'FAIL', 'INCOMPLETE', 'PLAN', 'ZAGLUSHKA', None])
def test_ne_pass_ostavlyaet_tekushchuyu(tmp_path, status):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 2, novaya(2), status=status)
    p, out = sobrat(tmp_path, rasm)
    z = p['kartochki']['n2']
    assert not z['novaya'] and z['pokazano_sha256'] == sha(rasm[2]) and str(status) in z['prichina']
    assert p['izmeneno'] == 0
    assert not any(f.name.startswith('n2-') for f in (out / 'm').iterdir())


def test_bez_protokola_i_chuzhoj_protokol(tmp_path):
    d, rasm = stranica(tmp_path)
    p0 = protokol(tmp_path, 2, novaya(2))
    p0['product_id'] = 'n3'
    (tmp_path / 'prot' / 'n2' / 'itog-protokol.json').write_text(json.dumps(p0), encoding='utf-8')
    p, out = sobrat(tmp_path, rasm)
    assert 'чужого товара' in p['kartochki']['n2']['prichina'] and not p['kartochki']['n2']['novaya']
    assert p['kartochki']['n1']['prichina'] == 'нет итогового протокола'


def test_etap_proverok_ne_ok_ne_dopuskaet(tmp_path):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 2, novaya(2), proverki='UNKNOWN')
    protokol(tmp_path, 3, novaya(3), etapy=[{'etap': 'cvet', 'status': 'OK', 'vhod_sha256': 'a', 'vyhod_sha256': 'b'}])
    p, _ = sobrat(tmp_path, rasm)
    assert not p['kartochki']['n2']['novaya'] and not p['kartochki']['n3']['novaya']
    assert 'проверок' in p['kartochki']['n2']['prichina'] and 'проверок' in p['kartochki']['n3']['prichina']


def test_hesh_vyhoda_ne_sovpal_ili_fajla_net(tmp_path):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 2, novaya(2), vyhod_sha='0' * 64)
    protokol(tmp_path, 3, novaya(3))
    os.rename(tmp_path / 'prot' / 'n3' / 'out.glb', tmp_path / 'prot' / 'n3' / 'drugoj.glb')
    p, _ = sobrat(tmp_path, rasm)
    assert 'хеш файла-выхода' in p['kartochki']['n2']['prichina']
    assert 'не найден' in p['kartochki']['n3']['prichina']
    assert p['izmeneno'] == 0


def test_cepochka_hesh_razorvana(tmp_path):
    d, rasm = stranica(tmp_path)
    nb = novaya(2)
    etapy = [{'etap': 'cvet', 'status': 'OK', 'vhod_sha256': 'aa', 'vyhod_sha256': 'bb'},
             {'etap': 'pyatna', 'status': 'OK', 'vhod_sha256': 'cc', 'vyhod_sha256': sha(nb)},
             {'etap': 'proverki', 'status': 'OK', 'vhod_sha256': sha(nb), 'vyhod_sha256': sha(nb)}]
    protokol(tmp_path, 2, nb, etapy=etapy)
    nb3 = novaya(3)
    etapy3 = [{'etap': 'cvet', 'status': 'OK', 'vhod_sha256': 'aa', 'vyhod_sha256': 'bb'},
              {'etap': 'proverki', 'status': 'OK', 'vhod_sha256': 'bb', 'vyhod_sha256': 'bb'}]
    protokol(tmp_path, 3, nb3, etapy=etapy3)
    p, _ = sobrat(tmp_path, rasm)
    assert 'разорвана' in p['kartochki']['n2']['prichina']
    assert 'не равен выходу товара' in p['kartochki']['n3']['prichina']


@pytest.mark.parametrize('razmer,ozhid', [(1050, True), (1051, False), (1000, True), (1, True)])
def test_granica_plus_5_procentov(tmp_path, razmer, ozhid):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 2, novaya(2, max(razmer, 2)) if razmer >= 2 else b'N')
    p, _ = sobrat(tmp_path, rasm)
    assert p['kartochki']['n2']['novaya'] is ozhid
    if not ozhid:
        assert 'НАРУШЕНИЕ' in p['kartochki']['n2']['prichina'] and p['kartochki']['n2']['pokazano_sha256'] == sha(rasm[2])


def test_granica_5_mb_otdelno_ot_procentov(tmp_path):
    tek = 5 * 1024 * 1024 - 10
    d, rasm = stranica(tmp_path, rasm={2: b'T' * tek})
    protokol(tmp_path, 2, novaya(2, 5 * 1024 * 1024 + 1))
    protokol(tmp_path, 3, novaya(3, 5 * 1024 * 1024))
    p, _ = sobrat(tmp_path, rasm, baza={2: 5200000, 3: 5200000})
    assert not p['kartochki']['n2']['novaya'] and 'НАРУШЕНИЕ' in p['kartochki']['n2']['prichina']
    assert p['kartochki']['n3']['novaya']


def test_ves_iz_protokola_na_veru_ne_berem(tmp_path):
    d, rasm = stranica(tmp_path)
    nb = novaya(2, 2000)        # файл вдвое тяжелее базы
    pr = protokol(tmp_path, 2, nb)
    pr['ves'] = {'status': 'ОК', 'bajt': 1000, 'baza_bajt': 1000}
    (tmp_path / 'prot' / 'n2' / 'itog-protokol.json').write_text(json.dumps(pr), encoding='utf-8')
    p, _ = sobrat(tmp_path, rasm)
    assert not p['kartochki']['n2']['novaya'] and 'НАРУШЕНИЕ' in p['kartochki']['n2']['prichina']


def test_net_bazy_v_manifeste_blokiruet(tmp_path):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 2, novaya(2))
    man = tmp_path / 'manifest.tsv'
    man.write_text('n\tsha16_сейчас\tbaza_bajt\tbaza_sha16\n1\t\t1000\tx\n2\t\t\tx\n3\t\t1000\tx\n4\t\t1000\tx\n', encoding='utf-8')
    p = S.sobrat(str(tmp_path / 'tek'), str(tmp_path / 'prot'), str(man), str(tmp_path / 'paket'), cfg())
    assert not p['kartochki']['n2']['novaya'] and 'НЕТ_БАЗЫ' in p['kartochki']['n2']['prichina']


def test_vyhod_raven_modeli_na_stranice_bez_izmenenij(tmp_path):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 2, rasm[2], vhod=rasm[2])
    p, out = sobrat(tmp_path, rasm)
    assert not p['kartochki']['n2']['novaya'] and 'без изменений' in p['kartochki']['n2']['prichina']
    assert p['izmeneno'] == 0


def test_pass_vyhod_raven_vhodu_bez_izmenivshih_etapov_podpis_bez_izmenenij(tmp_path):
    d, rasm = stranica(tmp_path)
    nb = novaya(2)
    etapy = [{'etap': 'cvet', 'status': 'KEEP', 'vhod_sha256': sha(nb), 'vyhod_sha256': sha(nb)},
             {'etap': 'proverki', 'status': 'OK', 'vhod_sha256': sha(nb), 'vyhod_sha256': sha(nb)}]
    protokol(tmp_path, 2, nb, etapy=etapy)
    p, out = sobrat(tmp_path, rasm)
    assert p['kartochki']['n2']['novaya'] and p['kartochki']['n2']['podpis'] == cfg()['bez_izmenenij']


def test_podpisi_po_etapam_i_neizvestnyj_etap_bez_anglijskogo(tmp_path):
    d, rasm = stranica(tmp_path)
    nb = novaya(2)
    a, b, c = sha(b'1'), sha(b'2'), sha(nb)
    etapy = [{'etap': 'cvet', 'status': 'OK', 'vhod_sha256': a, 'vyhod_sha256': b},
             {'etap': 'tkan', 'status': 'OK', 'vhod_sha256': b, 'vyhod_sha256': c},
             {'etap': 'novyj_etap_xyz', 'status': 'OK', 'vhod_sha256': c, 'vyhod_sha256': c},
             {'etap': 'proverki', 'status': 'OK', 'vhod_sha256': c, 'vyhod_sha256': c}]
    protokol(tmp_path, 2, nb, etapy=etapy)
    etapy3 = [{'etap': 'novyj_etap_xyz', 'status': 'OK', 'vhod_sha256': a, 'vyhod_sha256': sha(novaya(3))},
              {'etap': 'proverki', 'status': 'OK', 'vhod_sha256': sha(novaya(3)), 'vyhod_sha256': sha(novaya(3))}]
    protokol(tmp_path, 3, novaya(3), etapy=etapy3)
    p, _ = sobrat(tmp_path, rasm)
    t = p['kartochki']['n2']['podpis']
    assert 'цвет деталей подогнан под фото, ткань по названию материала' in t and 'xyz' not in t
    t3 = p['kartochki']['n3']['podpis']
    assert cfg()['obshchaya_podpis'] in t3 and 'xyz' not in t3


def test_otkat_rezerv_i_prezhnie_modeli_ostayutsya(tmp_path):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 2, novaya(2))
    p, out = sobrat(tmp_path, rasm)
    assert (out / 'index-prezhnyaya.html').read_text(encoding='utf-8') == (d / 'index.html').read_text(encoding='utf-8')
    assert (out / 'm' / 'n02.glb').read_bytes() == rasm[2]          # прежняя модель рядом — откат карточки
    tsv = (out / 'otkat.tsv').read_text(encoding='utf-8').splitlines()
    assert tsv[0] == 'n\tpokazano_sejchas\tvernut_na' and tsv[1].split('\t')[0] == 'n2' and tsv[1].split('\t')[2] == 'm/n02.glb' and len(tsv) == 2
    assert 'index-prezhnyaya.html' in (out / 'OTKAT.md').read_text(encoding='utf-8')
    assert (out / 'f' / 'n02.jpg').read_bytes() == b'jpg2'          # фото перенесены


def test_prezhnie_prinyatye_ispravleniya_sohranyayutsya_bajt_v_bajt(tmp_path):
    d, rasm = stranica(tmp_path, izm={1: '1', 3: '1'})
    protokol(tmp_path, 2, novaya(2))
    p, out = sobrat(tmp_path, rasm)
    for n in (1, 3, 4):
        assert (out / 'm' / ('n%02d.glb' % n)).read_bytes() == rasm[n]
        assert p['kartochki']['n%d' % n]['pokazano_sha256'] == sha(rasm[n])
    h = (out / 'index.html').read_text(encoding='utf-8')
    assert 'id="p1" data-tags="korpus" data-pere="0" data-izm="1"' in h


def test_kartochka_bez_izm_attributa_poluchaet_ego_tolko_pri_zamene(tmp_path):
    d, rasm = stranica(tmp_path, brak=(3,))
    protokol(tmp_path, 3, novaya(3))
    p, out = sobrat(tmp_path, rasm)
    h = (out / 'index.html').read_text(encoding='utf-8')
    assert re.search(r'id="b3"[^>]*data-brak="1"[^>]*data-izm="1"', h)
    a = re.search(r'id="p1".*?</section>', h, re.S).group(0)
    assert 'data-izm="0"' in a


def test_chislo_kartochek_ne_to_problema_i_kod_1(tmp_path):
    d, rasm = stranica(tmp_path, ids=(1, 2, 3))
    p, out = sobrat(tmp_path, rasm, ids=(1, 2, 3), c=cfg(4))
    assert p['status'] == 'PROBLEMY' and any('ожидалось 4' in s for s in p['problemy'])


def test_tekushchaya_model_narushaet_vorota_eto_problema_a_ne_tishina(tmp_path):
    d, rasm = stranica(tmp_path, rasm={2: b'T' * 2000})
    p, out = sobrat(tmp_path, rasm)
    assert p['status'] == 'PROBLEMY' and any('карточка 2' in s and 'ворота' in s for s in p['problemy'])


def test_tekushchaya_nezakonnaya_zamenyaetsya_dopustimoj_novoj(tmp_path):
    d, rasm = stranica(tmp_path, rasm={2: b'T' * 2000})
    protokol(tmp_path, 2, novaya(2))
    p, out = sobrat(tmp_path, rasm)
    assert p['kartochki']['n2']['novaya'] and p['status'] == 'OK'


def test_otkaz_papka_paketa_vnutri_ili_poverh_stranicy_i_neprazdnaya(tmp_path):
    d, rasm = stranica(tmp_path)
    for out in (d, d / 'vnutri', tmp_path):
        with pytest.raises(ValueError):
            sobrat(tmp_path, rasm, out=out)
    zan = tmp_path / 'zanyata'
    zan.mkdir()
    (zan / 'x.txt').write_text('x')
    with pytest.raises(ValueError):
        sobrat(tmp_path, rasm, out=zan)
    assert sorted(os.listdir(d)) == ['f', 'index.html', 'm']        # текущая страница не тронута
    pusta = tmp_path / 'pusta'
    pusta.mkdir()
    p, _ = sobrat(tmp_path, rasm, out=pusta)        # пустая папка допустима
    assert p['kartochek'] == 4


def test_tekushchaya_stranica_ne_menyaetsya(tmp_path):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 2, novaya(2))
    do = {str(f.relative_to(d)): sha(f.read_bytes()) for f in d.rglob('*') if f.is_file()}
    sobrat(tmp_path, rasm)
    posle = {str(f.relative_to(d)): sha(f.read_bytes()) for f in d.rglob('*') if f.is_file()}
    assert do == posle


def test_lishnij_protokol_i_povrezhdennyj_protokol(tmp_path):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 9, novaya(9))
    protokol(tmp_path, 2, novaya(2))
    (tmp_path / 'prot' / 'n2' / 'itog-protokol.json').write_text('{оборвано', encoding='utf-8')
    p, _ = sobrat(tmp_path, rasm)
    assert p['lishnie_protokoly'] == ['n9'] and any('не читается' in s for s in p['problemy'])
    assert p['kartochki']['n2']['prichina'] == 'нет итогового протокола'


def test_nebezopasnyj_put_modeli_v_stranice(tmp_path):
    d, rasm = stranica(tmp_path)
    h = (d / 'index.html').read_text(encoding='utf-8').replace('m/n02.glb?v=123', '../../etc/x.glb')
    (d / 'index.html').write_text(h, encoding='utf-8')
    p, _ = sobrat(tmp_path, rasm)
    assert p['status'] == 'PROBLEMY' and any('небезопасный путь' in s for s in p['problemy'])


def test_manifest_ustarel_preduprezhdenie(tmp_path):
    d, rasm = stranica(tmp_path)
    r2 = dict(rasm)
    r2[2] = b'Z' * 1000
    p, _ = sobrat(tmp_path, r2)
    assert any('карточка 2' in s and 'манифест' in s for s in p['preduprezhdeniya'])


def test_povtornyj_sbor_daet_tot_zhe_paket(tmp_path):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 2, novaya(2))
    p1, o1 = sobrat(tmp_path, rasm, out=tmp_path / 'p1')
    p2, o2 = sobrat(tmp_path, rasm, out=tmp_path / 'p2')
    assert (o1 / 'index.html').read_bytes() == (o2 / 'index.html').read_bytes()
    assert (o1 / 'paket.json').read_bytes() == (o2 / 'paket.json').read_bytes()


def test_paket_tsv_i_json_soglasovany(tmp_path):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 3, novaya(3))
    p, out = sobrat(tmp_path, rasm)
    rows = (out / 'paket.tsv').read_text(encoding='utf-8').splitlines()
    assert rows[0].split('\t')[:3] == ['n', 'izmeneno', 'pokazano_fajl'] and len(rows) == 5
    assert [r.split('\t')[1] for r in rows[1:]] == ['net', 'net', 'da', 'net']
    assert json.loads((out / 'paket.json').read_text(encoding='utf-8'))['izmeneno'] == 1


def test_main_kody_vozvrata_i_otkaz(tmp_path, capsys):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 2, novaya(2))
    man = manifest(tmp_path, None, rasm)
    a = ['--tekushchaya', str(d), '--protokoly', str(tmp_path / 'prot'), '--manifest', man, '--out', str(tmp_path / 'm1')]
    assert S.main(a) == 1            # конфиг ждёт 67 карточек, тут 4 → проблема
    assert 'ПРОБЛЕМА' in capsys.readouterr().out
    assert S.main(a[:-1] + [str(d)]) == 2      # поверх текущей страницы — отказ
    assert 'ОТКАЗ' in capsys.readouterr().out


def test_konfig_polnyj_i_oshibki(tmp_path):
    c = S.chitat_konfig(os.path.join(HERE, 'a14_podpisi.json'))
    assert c['ozhidaemo_kartochek'] == 67 and c['etap_proverki'] == 'proverki'
    bad = tmp_path / 'c.json'
    bad.write_text(json.dumps({'versiya': 'x'}), encoding='utf-8')
    with pytest.raises(ValueError):
        S.chitat_konfig(str(bad))
    bad.write_text(json.dumps(dict(c, ozhidaemo_kartochek=0)), encoding='utf-8')
    with pytest.raises(ValueError):
        S.chitat_konfig(str(bad))


def test_net_nomerov_tovarov_v_kode_i_konfige():
    for f in ('sborka_stranicy_a14_c4.py', 'a14_podpisi.json'):
        s = open(os.path.join(HERE, f), encoding='utf-8').read()
        assert not re.search(r'''["' ]n\d{1,3}["' ,.:)]''', s), f


def test_nichego_ne_publikuet_net_setevyh_vyzovov():
    s = open(os.path.join(HERE, 'sborka_stranicy_a14_c4.py'), encoding='utf-8').read()
    for zapret in ('urllib', 'requests', 'subprocess', 'socket', 'os.remove', 'os.unlink', 'rmtree', 'os.rename'):
        assert zapret not in s.replace('# ', ''), zapret


def test_absolyutnyj_put_modeli_v_stranice_otklonyaetsya(tmp_path):
    d, rasm = stranica(tmp_path)
    h = (d / 'index.html').read_text(encoding='utf-8').replace('m/n02.glb?v=123', '/etc/x.glb')
    (d / 'index.html').write_text(h, encoding='utf-8')
    p, _ = sobrat(tmp_path, rasm)
    assert p['status'] == 'PROBLEMY' and any('небезопасный путь' in s for s in p['problemy'])
    assert S.otnositelnyj_bezopasen('m/a.glb') and not S.otnositelnyj_bezopasen('/m/a.glb')
    assert not S.otnositelnyj_bezopasen('http://x/a.glb') and not S.otnositelnyj_bezopasen('m/../a.glb') and not S.otnositelnyj_bezopasen('')


def test_povtor_kartochki_ovsoyuz_soobshchaetsya_otdelno(tmp_path):
    d, rasm = stranica(tmp_path)
    h = (d / 'index.html').read_text(encoding='utf-8')
    (d / 'index.html').write_text(h.replace('</main>', kartochka(1) + '</main>'), encoding='utf-8')
    p, _ = sobrat(tmp_path, rasm, c=cfg(5))
    assert any('повторяется' in s for s in p['problemy'])


def test_otnositelnyj_put_vyhoda_v_protokole_schitaetsya_ot_papki_tovara(tmp_path):
    d, rasm = stranica(tmp_path)
    nb = novaya(2)
    pr = protokol(tmp_path, 2, nb)
    pr['vyhod'] = 'out.glb'
    (tmp_path / 'prot' / 'n2' / 'itog-protokol.json').write_text(json.dumps(pr), encoding='utf-8')
    p, _ = sobrat(tmp_path, rasm)
    assert p['kartochki']['n2']['novaya'] and p['kartochki']['n2']['pokazano_sha256'] == sha(nb)


def test_podpis_vstavlyaetsya_esli_net_abzaca_plan(tmp_path):
    d, rasm = stranica(tmp_path)
    h = (d / 'index.html').read_text(encoding='utf-8')
    h = re.sub(r'<p class="plan">[^<]*</p>', '', h)
    (d / 'index.html').write_text(h, encoding='utf-8')
    protokol(tmp_path, 2, novaya(2))
    p, out = sobrat(tmp_path, rasm)
    a = re.search(r'id="p2".*?</section>', (out / 'index.html').read_text(encoding='utf-8'), re.S).group(0)
    assert '<p class="plan">Изменено автоматом' in a and a.index('class="plan"') < a.index('<details')
    # нет ни абзаца, ни деталей — подпись в конце карточки
    h2 = re.sub(r'<details.*?</details>', '', h, flags=re.S)
    (d / 'index.html').write_text(h2, encoding='utf-8')
    p2, out2 = sobrat(tmp_path, rasm, out=tmp_path / 'p2')
    a2 = re.search(r'id="p2".*?</section>', (out2 / 'index.html').read_text(encoding='utf-8'), re.S).group(0)
    assert a2.endswith('</p></section>') and 'Изменено автоматом' in a2


def test_konfig_podpisi_dolzhen_byt_obektom(tmp_path):
    c = S.chitat_konfig(os.path.join(HERE, 'a14_podpisi.json'))
    bad = tmp_path / 'c.json'
    bad.write_text(json.dumps(dict(c, podpisi=['x'])), encoding='utf-8')
    with pytest.raises(ValueError):
        S.chitat_konfig(str(bad))
    bad.write_text(json.dumps(dict(c, ozhidaemo_kartochek='67')), encoding='utf-8')
    with pytest.raises(ValueError):
        S.chitat_konfig(str(bad))


def test_chuzhie_papki_v_korne_protokolov_ignoriruyutsya_i_net_korня(tmp_path):
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 2, novaya(2))
    (tmp_path / 'prot' / 'arhiv').mkdir()
    (tmp_path / 'prot' / 'arhiv' / 'itog-protokol.json').write_text('{}', encoding='utf-8')
    (tmp_path / 'prot' / 'n3').mkdir()                # папка без протокола
    (tmp_path / 'prot' / 'itog.txt').write_text('x', encoding='utf-8')
    p, _ = sobrat(tmp_path, rasm)
    assert p['kartochki']['n2']['novaya'] and p['status'] == 'OK' and p['lishnie_protokoly'] == []
    res, err = S.chitat_protokoly(str(tmp_path / 'net-takoj'))
    assert res == {} and err and 'нет папки' in err[0]


def test_kartochka_s_prezhnej_versiej_data_nw_i_data_prev(tmp_path):
    d, rasm = stranica(tmp_path, prev=(2, 3))
    nb = novaya(2)
    protokol(tmp_path, 2, nb)
    p, out = sobrat(tmp_path, rasm)
    h = (out / 'index.html').read_text(encoding='utf-8')
    tag = re.search(r'<section class="pair" id="p2".*?(<model-viewer[^>]*>)', h, re.S).group(1)
    imya = p['kartochki']['n2']['pokazano_fajl']
    assert 'data-src="%s"' % imya in tag and 'data-nw="%s"' % imya in tag and 'data-prev="m/prev-n02.glb?v=9"' in tag
    assert (out / 'm' / 'prev-n02.glb').read_bytes() == b'PREV2' and (out / 'm' / 'prev-n03.glb').read_bytes() == b'PREV3'
    assert p['status'] == 'OK'
    tag3 = re.search(r'<section class="pair" id="p3".*?(<model-viewer[^>]*>)', h, re.S).group(1)
    assert 'data-nw="m/n03.glb?v=123"' in tag3 and 'data-src="m/n03.glb?v=123"' in tag3


def test_data_nw_ne_raven_data_src_ne_menyaem(tmp_path):
    d, rasm = stranica(tmp_path, prev=(2,))
    h = (d / 'index.html').read_text(encoding='utf-8').replace('data-nw="m/n02.glb?v=123"', 'data-nw="m/prev-n02.glb"')
    (d / 'index.html').write_text(h, encoding='utf-8')
    protokol(tmp_path, 2, novaya(2))
    p, out = sobrat(tmp_path, rasm)
    assert not p['kartochki']['n2']['novaya'] and 'data-nw' in p['kartochki']['n2']['prichina']


def test_atribut_poryadok_ne_vazhen_i_provenance_dopolnyaetsya(tmp_path):
    tag = '<model-viewer camera-controls data-prev="m/p.glb" data-src="m/a.glb?v=1" alt="x">'
    assert S.atribut(tag, 'data-src') == 'm/a.glb' and S.atribut(tag, 'data-nw') is None and S.atribut(tag, 'data-prev') == 'm/p.glb'
    assert 'data-src="m/b.glb"' in S.podmenit_atribut(tag, 'data-src', 'm/b.glb') and 'data-prev="m/p.glb"' in S.podmenit_atribut(tag, 'data-src', 'm/b.glb')
    d, rasm = stranica(tmp_path)
    protokol(tmp_path, 2, novaya(2))
    p, out = sobrat(tmp_path, rasm)
    a = re.search(r'id="p2".*?</section>', (out / 'index.html').read_text(encoding='utf-8'), re.S).group(0)
    assert 'Пакет Z-A14' in a and a.index('Пакет Z-A14') < a.index('</details>')
    assert 'Пакет Z-A14' not in re.search(r'id="p1".*?</section>', (out / 'index.html').read_text(encoding='utf-8'), re.S).group(0)


def test_tsepochka_shoditsya_kraya():
    assert S.tsepochka_shoditsya({'etapy': [], 'vyhod_sha256': 'x'})[0]
    assert S.tsepochka_shoditsya({'etapy': [{'vhod_sha256': 'a', 'vyhod_sha256': 'b'}], 'vyhod_sha256': 'b'})[0]
    assert not S.tsepochka_shoditsya({'etapy': [{'vhod_sha256': 'a', 'vyhod_sha256': 'b'}], 'vyhod_sha256': 'c'})[0]
    assert S.tsepochka_shoditsya({'etapy': [{'vhod_sha256': None, 'vyhod_sha256': None}], 'vyhod_sha256': 'c'})[0]
