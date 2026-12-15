"""Журнал товара (T-20261212-15) на трёх товарах, о которых спорили по памяти: 196107, 091088, 258224. Паспорта — по образцу настоящих прогонов, без сети и денег."""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path.insert(0, ROOT)
from tools.scout.konveyer import stranica as S  # noqa: E402
from tools.scout.konveyer import zhurnal_tovara as Z  # noqa: E402

MORRIS, TRIKSI, TUMBA = '112923:16949424525961196107', '112923:1723330863028091088', '112923:10588882839817258224'


def pasport(progon, nomer, sha, shagi, itog, t, vetka='pixal3d-tex/comfy'):
    papka = progon / nomer.replace(':', '_')
    papka.mkdir(parents=True, exist_ok=True)
    d = {'nomer': nomer, 'put': {'put': 'odno'}, 'gen': {'vetka': vetka, 'seed': 42}, 'popytki': [], 'dollary_vsego': 0.1, 'itog': {'status': itog, 'prichina': ''},
         'shagi': [{'imya': 'gen', 'status': 'proshla', 'prichina': '', 'chisla': {'sha_glb_syroy': sha}}]
         + [{'imya': i, 'status': s, 'prichina': p, 'chisla': {}} for i, s, p in shagi]}
    (papka / 'pasport.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    (papka / 'glb.glb').write_bytes(b'glTF')
    (papka / 'list.jpg').write_bytes(b'jpg')
    import hashlib  # noqa: PLC0415 — лист записан с этой же моделью: журнал берёт кадр только такой (list_modeli)
    (papka / 'list-byl').mkdir(exist_ok=True)
    (papka / 'list-byl' / 'seychas.json').write_text(json.dumps({'glb': hashlib.sha256(b'glTF').hexdigest()}), encoding='utf-8')
    os.utime(papka / 'pasport.json', (t, t))
    return str(papka), d


@pytest.fixture
def zhurnal(tmp_path, monkeypatch):
    monkeypatch.setenv('REMLAB_ZHURNAL', str(tmp_path / 'progony.jsonl'))
    monkeypatch.setenv('REMLAB_VLADELEC', str(tmp_path / 'fajly.json'))
    monkeypatch.setenv('REMLAB_SLOVA_UCHET', str(tmp_path / 'uchet-kopiya.txt'))
    monkeypatch.setattr(Z, 'SLOVA', str(tmp_path / 'slova.jsonl'))
    (tmp_path / 'fajly.json').write_text(json.dumps([{'tg': '9001', 'data': '2026-12-12 09:00', 'fajl': '/x/foto.jpg', 'chto': 'тумба 258224: прорези почти не видно'}],
                                                    ensure_ascii=False), encoding='utf-8')
    progon = tmp_path / 'progon-noch'
    pasport(progon, MORRIS, 'a1', [('forma', 'ne_proshla', 'dyra: форма: в модели провал')], 'ne_gotovo', 1_700_000_000)
    pasport(progon, TRIKSI, 'b1', [('forma', 'ne_proshla', 'visyashchaya_nozhka: опоры: ножки не касаются пола')], 'ne_gotovo', 1_700_000_100)
    pasport(progon, TUMBA, 'c1', [('forma', 'proshla', ''), ('cvet', 'proshla', '')], 'gotovo', 1_700_000_200)
    assert Z.sobrat([str(progon)]) == 3
    return tmp_path


def test_zhurnal_sobiraetsya_i_slovo_vladelca_vidno(zhurnal, capsys):
    for korotkij, slovo, kod in (('196107', 'дыры не вижу', 'dyra'), ('091088', 'отличный стол', 'visyashchaya_nozhka'), ('258224', 'прорезей', 'gotovo')):
        assert Z.main([korotkij]) == 0
        out = capsys.readouterr().out
        assert slovo in out and kod in out and 'Pixal3D (Comfy), seed 42' in out, out
        assert 'glb.glb' in out and 'list.jpg' in out
    assert Z.main(['258224']) == 0
    assert '/x/foto.jpg' in capsys.readouterr().out                                  # файл владельца с номером в подписи — в журнале с кадром


def test_slova_iz_uchjota_direktora(zhurnal, monkeypatch, capsys):
    (zhurnal / 'uchet-kopiya.txt').write_text('# Учёт слов владельца: «N · что · куда»\n'
                           '9100 (голос) · «тумба 258224: ящиков «вообще» не видно» · c8 перекрасить\n'
                           '9101 · «скок покрасил» · 2 (258224 в мерке)\n'
                           '9102 · стол Трикси 091088 — брака не видит (отказ «ножка в воздухе») · a2\n'
                           '9103/9104 · «покажи ссылку» · отправил\n', encoding='utf-8')
    tumba = {z['tg']: z for z in Z.slova(TUMBA)}
    assert tumba['TG 9100']['kto'] == 'владелец' and tumba['TG 9100']['slova'] == 'тумба 258224: ящиков «вообще» не видно'
    assert tumba['TG 9101']['kto'] == 'учёт слов' and 'TG 9103/9104' not in tumba       # номер только в «что сделано» — не подпись
    assert Z.poslednee_slovo(TUMBA)['tg'] == 'TG 9100'                                  # новее эталона
    assert Z.poslednee_slovo(TRIKSI)['slova'].startswith('не вижу проблемы')            # пересказ с цитатой причины — не слова владельца
    assert Z.main(['091088']) == 0
    assert 'учёт слов: стол Трикси 091088' in capsys.readouterr().out


def test_uchet_tolko_mestnyj_fajl_i_vidno_ot_kakogo_chasa(zhurnal, capsys):
    """Совет 306 п.3: адрес машины директора в коде молча отдавал бы старый файл после переезда. Файл местный, его свежесть — на виду."""
    kod = open(Z.__file__, encoding='utf-8').read()
    assert '192.168.' not in kod and 'scp' not in kod and 'subprocess' not in kod
    assert Z.uchet_ot() == 'учёт слов: файла нет, слова из учёта не показаны'
    S.sobrat([str(zhurnal / 'progon-noch')], str(zhurnal / 'str-bez'))
    assert 'учёт слов: файла нет' in (zhurnal / 'str-bez' / 'index.html').read_text(encoding='utf-8')
    fajl = zhurnal / 'uchet-kopiya.txt'
    fajl.write_text('9100 · «тумба 258224: ящиков не видно» · c8\n', encoding='utf-8')
    os.utime(fajl, (1_700_000_000, 1_700_000_000))                                    # 14.11.2023 22:13:20 UTC = Лондон зимой
    assert Z.uchet_ot() == 'учёт слов от 14.11 22:13'
    S.sobrat([str(zhurnal / 'progon-noch')], str(zhurnal / 'str'))
    assert 'учёт слов от 14.11 22:13' in (zhurnal / 'str' / 'index.html').read_text(encoding='utf-8')
    assert Z.main(['--list']) == 0 and Z.main(['258224']) == 0
    assert capsys.readouterr().out.count('учёт слов от 14.11 22:13') == 2


def test_rashozhdenie_lovitsya_i_snimaetsya(zhurnal, capsys):
    assert Z.main(['--list']) == 0
    out = capsys.readouterr().out
    assert all(n in out for n in (MORRIS, TRIKSI, TUMBA)) and 'расхождений: 3' in out, out
    assert 'цвет не проверялся' in out and 'проверки прорезей в паспорте нет' in out
    papka, d = pasport(zhurnal / 'progon-2', TRIKSI, 'b2', [('forma', 'proshla', '')], 'gotovo', 1_700_001_000)
    assert Z.dopisat(papka, d)                                                       # − контроль: новая проба отвечает слову — из списка ушёл
    assert {x['nomer'] for x in Z.rashozhdeniya()} == {MORRIS, TUMBA}
    assert [p['sha'] for p in Z.proby(TRIKSI)] == ['b1', 'b2']                       # прежняя проба не стёрта


def test_povtor_bez_novoj_modeli_ne_dvoit(zhurnal):
    papka, d = pasport(zhurnal / 'progon-povtor', TUMBA, 'c1', [('forma', 'proshla', ''), ('cvet', 'proshla', '')], 'gotovo', 1_700_002_000)
    assert not Z.dopisat(papka, d) and len(Z.proby(TUMBA)) == 1


def test_bez_modeli_i_deneg_ne_proba(zhurnal):
    papka, d = pasport(zhurnal / 'progon-suho', MORRIS, '', [], 'ne_provereno', 1_700_003_000)
    d.update(dollary_vsego=0, shagi=[{'imya': 'put', 'status': 'ne_provereno', 'prichina': 'нет вырезки', 'chisla': {}}])
    assert not Z.dopisat(papka, d)


def test_novyj_progon_dopisyvaet_sam(tmp_path, monkeypatch):
    """Конец прогона `run.py` зовёт журнал на каждый товар; сбой записи прогон не роняет."""
    from tools.scout.konveyer import run as R
    vyzovy, stroki = [], []

    def dopisat(papka, d):
        vyzovy.append((os.path.basename(papka), d['nomer']))
        raise OSError('диск')
    monkeypatch.setattr(R.ZH, 'dopisat', dopisat)
    kontekst = R.K.Kontekst(papka_progona=str(tmp_path), suho=True, potolok=0.0)
    cfg = R.zagruzit_konfig()
    r = R.vypolnit_tovary([TRIKSI], kontekst, cfg, log=stroki.append)
    assert r[0]['nomer'] == TRIKSI and vyzovy == [(TRIKSI.replace(':', '_'), TRIKSI)]
    assert any('в журнал товара не записано' in s for s in stroki)


def test_vremennaya_papka_v_obshchij_zhurnal_ne_pishet(tmp_path, monkeypatch):
    monkeypatch.delenv('REMLAB_ZHURNAL', raising=False)
    monkeypatch.setenv('REMLAB_TMP', str(tmp_path))
    pisali = []
    monkeypatch.setattr(Z, '_dopisat_stroku', lambda *a: pisali.append(a))
    papka, d = pasport(tmp_path / 'progon', MORRIS, 'a1', [], 'gotovo', 1_700_000_000)
    assert not Z.dopisat(papka, d) and not pisali


def test_slovo_direktora_i_posledneye_slovo_vladelca(zhurnal):
    Z.zapisat_slovo(TRIKSI, 'директор', 'ножки висят, смотрел кадр', kadr='/x/k.jpg')
    assert Z.poslednee_slovo(TRIKSI)['slova'].startswith('не вижу проблемы')          # директор не перекрывает слово владельца
    Z.zapisat_slovo(TRIKSI, 'владелец', 'теперь хорошо', tg='9100')
    assert Z.poslednee_slovo(TRIKSI)['tg'] == 'TG 9100'
    assert 'директор: «ножки висят' in Z.tekst_tovara(TRIKSI)
    with pytest.raises(ValueError):
        Z.zapisat_slovo(TRIKSI, 'владелец', 'x', zhdem=['net_takoj'])
    Z.zapisat_slovo(MORRIS, 'владелец', 'цвет не тот', tg='9101', zhdem=['cvet_provereno'])
    assert any(e['nomer'] == MORRIS and e['istochnik'] == 'TG 9101' for e in Z.etalony())


def test_slovo_direktora_iz_etalonov_ne_vydaetsya_za_vladelca(zhurnal):
    direktorskie = [e for e in Z.etalony() if 'TG' not in e['istochnik']]
    assert direktorskie, 'в эталонах нет записи директора — проверять нечего'
    for e in direktorskie:
        assert Z.poslednee_slovo(e['nomer']) is None
        assert [z['kto'] for z in Z.slova(e['nomer'])] == ['директор']


def test_na_list_jpg_slovo_vladelca(zhurnal, monkeypatch):
    from PIL import Image

    from tools.scout.konveyer import kontrakt as K
    from tools.scout.konveyer import list as L

    def fake(glb, foto, papka, az=0.0, **kw):
        png = os.path.join(papka, 'list.png')
        Image.new('RGB', (900, 200), (10, 200, 30)).save(png)
        return {'status': L.PROSHLA, 'prichina': '', 'chisla': {}, 'vyhod': {'list': [png, 'x']}}
    monkeypatch.setattr(L, 'sdelat_list', fake)
    listy = {}
    for nomer in (TRIKSI, '112923:1'):
        papka = zhurnal / 'l' / nomer.replace(':', '_')
        papka.mkdir(parents=True)
        fayly = {}
        for imya, fajl in (('glb', 'glb.glb'), ('rgba', 'rgba.png')):
            (papka / fajl).write_bytes(b'x')
            fayly[imya] = str(papka / fajl)
        r = L.run(K.Tovar(nomer=nomer, papka=str(papka), fayly=fayly), K.Kontekst(str(zhurnal)))
        listy[nomer] = Image.open(r.vyhod['list']).convert('L')
    assert listy['112923:1'].size == (900, 200)                                      # − контроль: про товар не говорили — лист как был
    s_podpisyu = listy[TRIKSI]
    assert s_podpisyu.width == 900 and s_podpisyu.height > 200
    assert s_podpisyu.crop((0, 0, 900, s_podpisyu.height - 200)).getextrema()[0] < 100   # в полосе есть буквы


def test_na_liste_pokaza_slovo_vladelca(zhurnal):
    out = zhurnal / 'stranica'
    S.sobrat([str(zhurnal / 'progon-noch')], str(out))
    html = (out / 'index.html').read_text(encoding='utf-8')
    assert 'не вижу проблемы; отличный стол' in html and 'TG 5032' in html
