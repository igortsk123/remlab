"""Журнал правки /try (Z44 К3): все 8 частей, «после» == результат слияния, пометка «пусто», сбой диска → исключение, большой лист не обрезан, повтор номера → отказ.
Без сети и моделей; всё в tmp_path."""
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'))
import dorabotka_zhurnal as Z  # noqa: E402

JPG = b'\xff\xd8\xff\xe0' + bytes(range(256)) * 40
PLAN_DO = {'version': 3, 'name': 'комната №1', 'walls': [{'id': 'w1', 'from': [0.0, 0.5], 'to': [4.25, 0.5]}], 'rooms': [{'id': 'r1', 'type': 'Кухня'}]}
PLAN_POSLE = {'version': 3, 'name': 'комната №1', 'walls': [{'id': 'w1', 'from': [0.0, 0.5], 'to': [4.5, 0.5]}], 'rooms': [{'id': 'r1', 'type': 'Кухня'}]}
OTCHET = {'v_oblasti': ['w1'], 'prinyato': 1, 'otbrosheno_vne': 0, 'prizhato': 0, 'novye_id_otbrosheny': [], 'hash_vne_ok': True}


def chasti(**izm):
    c = {'foto_lista': JPG, 'vektor_do': PLAN_DO,
         'ramki': [{'n': 1, 'uroven': 0, 'oblast_m': {'x1': 0, 'y1': 0, 'x2': 2, 'y2': 2}, 'oblast_px': [10, 20, 300, 400]}],
         'kommentarij': 'Сдвинь стену вправо\nна полметра — «вот так»', 'prompt': 'ПРОМПТ целиком\n## 0. Режим доработки\n…',
         'otvet_modeli': '```json\n{"walls": []}\n```\nсырой ответ', 'vektor_posle': {'plan': PLAN_POSLE, 'otchet': OTCHET},
         'meta': {'vremya': '2026-12-17 11:00', 'prompt_versiya': 'v17', 'prompt_md5': 'abc', 'request_id': 'rq1', 'versii': [1, 2], 'itog': 'prinyato'}}
    c.update(izm)
    return c


@pytest.fixture
def zad(tmp_path):
    p = tmp_path / 'job1'
    p.mkdir()
    return p


def fajly_papki(p):
    return {f.name: f.read_bytes() for f in sorted(Path(p).iterdir())}


def test_vse_8_chastej_na_meste_i_pobajtno(zad):
    p = Z.zapisat(zad, 1, chasti())
    assert p == zad / 'dorabotka' / '01' and p.is_dir()
    f = fajly_papki(p)
    assert set(f) == {'01-foto-lista.jpg', '02-vektor-do.json', '03-ramki.json', '04-kommentarij.txt', '05-prompt.txt', '06-otvet-modeli.txt',
                      '07-vektor-posle.json', '07-otchet-sliyaniya.json', '08-meta.json', 'SOSTAV.json'}
    assert f['01-foto-lista.jpg'] == JPG                                              # файл как есть
    assert json.loads(f['02-vektor-do.json']) == PLAN_DO
    assert json.loads(f['03-ramki.json'])[0]['oblast_px'] == [10, 20, 300, 400]
    assert f['04-kommentarij.txt'].decode('utf-8') == 'Сдвинь стену вправо\nна полметра — «вот так»'     # дословно
    assert f['05-prompt.txt'].decode('utf-8') == 'ПРОМПТ целиком\n## 0. Режим доработки\n…'
    assert f['06-otvet-modeli.txt'].decode('utf-8') == '```json\n{"walls": []}\n```\nсырой ответ'
    assert json.loads(f['08-meta.json'])['prompt_versiya'] == 'v17'
    assert 'комната №1' in f['02-vektor-do.json'].decode('utf-8')                      # кириллица не в \u-кодах: читается глазом
    assert not [x for x in (zad / 'dorabotka').iterdir() if x.name.endswith('.tmp')]   # временной папки не осталось


def test_vektor_posle_raven_rezultatu_sliyaniya(zad):
    Z.zapisat(zad, 1, chasti())
    r = Z.prochitat(zad, 1)['fajly']
    assert json.loads(r['07-vektor-posle.json']) == PLAN_POSLE and json.loads(r['07-vektor-posle.json']) != PLAN_DO
    assert json.loads(r['07-otchet-sliyaniya.json']) == OTCHET


@pytest.mark.parametrize('kom', ['', '   \n\t', None])
def test_pustoj_kommentarij_pomechen_pusto(zad, kom):
    p = Z.zapisat(zad, 1, chasti(kommentarij=kom))
    assert (p / '04-kommentarij.txt').read_text(encoding='utf-8') == 'пусто'
    assert json.loads((p / 'SOSTAV.json').read_text(encoding='utf-8'))['kommentarij_pust'] is True


def test_neprustoj_kommentarij_ne_pomechen(zad):
    p = Z.zapisat(zad, 1, chasti(kommentarij='пусто'))                                # человек написал слово «пусто» — это его текст, не пометка
    assert json.loads((p / 'SOSTAV.json').read_text(encoding='utf-8'))['kommentarij_pust'] is False


def test_bolshoj_list_ne_obrezan(zad):
    foto = b'\x89PNG\r\n\x1a\n' + os.urandom(12 * 1024 * 1024)
    plan = {'walls': [{'id': 'w%d' % i, 'from': [i * 0.01, 0.0], 'to': [i * 0.01, 1.5]} for i in range(30000)]}
    p = Z.zapisat(zad, 1, chasti(foto_lista=foto, vektor_do=plan, vektor_posle={'plan': plan, 'otchet': OTCHET}, otvet_modeli='я' * 3_000_000))
    f = fajly_papki(p)
    assert f['01-foto-lista.png'] == foto
    assert len(json.loads(f['02-vektor-do.json'])['walls']) == 30000 and json.loads(f['07-vektor-posle.json']) == plan
    assert len(f['06-otvet-modeli.txt'].decode('utf-8')) == 3_000_000
    Z.prochitat(zad, 1)                                                                # sha256 всех файлов сошлись


def test_povtor_nomera_otkaz_prezhnee_cely(zad):
    p = Z.zapisat(zad, 1, chasti())
    do = {n: hashlib.sha256(b).hexdigest() for n, b in fajly_papki(p).items()}
    with pytest.raises(Z.ZhurnalUzheEst):
        Z.zapisat(zad, 1, chasti(kommentarij='другой', meta={'itog': 'sboj'}))
    with pytest.raises(FileExistsError):                                               # и как обычное FileExistsError
        Z.zapisat(zad, 1, chasti())
    assert {n: hashlib.sha256(b).hexdigest() for n, b in fajly_papki(p).items()} == do
    assert [x.name for x in (zad / 'dorabotka').iterdir()] == ['01']                    # ни временных, ни соседних папок
    Z.zapisat(zad, 2, chasti(kommentarij='вторая'))                                    # другой номер — отдельная запись
    assert (zad / 'dorabotka' / '02' / '04-kommentarij.txt').read_text(encoding='utf-8') == 'вторая'
    assert (zad / 'dorabotka' / '01' / '04-kommentarij.txt').read_text(encoding='utf-8').startswith('Сдвинь')


def test_net_papki_zadaniya_isklyuchenie(tmp_path):
    with pytest.raises(Z.ZhurnalOshibka):
        Z.zapisat(tmp_path / 'net-takoj', 1, chasti())
    assert not (tmp_path / 'net-takoj').exists()                                       # папку задания сами не заводим
    fajl = tmp_path / 'fajl'
    fajl.write_text('x')
    with pytest.raises(Z.ZhurnalOshibka):
        Z.zapisat(fajl, 1, chasti())


@pytest.mark.skipif(os.geteuid() == 0, reason='root пишет в любую папку')
def test_papka_tolko_dlya_chteniya_isklyuchenie(zad):
    zad.chmod(0o500)
    try:
        with pytest.raises(Z.ZhurnalOshibka):
            Z.zapisat(zad, 1, chasti())
    finally:
        zad.chmod(0o700)
    assert not (zad / 'dorabotka').exists()


def test_sboj_posredi_zapisi_ne_ostavlyaet_nichego(zad, monkeypatch):
    zvali = []
    nastoyashchij = os.fsync

    def fsync(fd):
        zvali.append(fd)
        if len(zvali) == 3:
            raise OSError(28, 'No space left on device')
        return nastoyashchij(fd)

    monkeypatch.setattr(os, 'fsync', fsync)
    with pytest.raises(Z.ZhurnalOshibka, match='не записан'):
        Z.zapisat(zad, 1, chasti())
    assert list((zad / 'dorabotka').iterdir()) == []                                   # ни номера 01, ни .tmp: «записи нет», а не «половина»
    monkeypatch.setattr(os, 'fsync', nastoyashchij)
    Z.zapisat(zad, 1, chasti())                                                        # диск ожил — тот же номер пишется (прежнего огрызка нет)
    assert (zad / 'dorabotka' / '01').is_dir()


def test_zapis_atomarna_nomer_poyavlyaetsya_srazu_polnym(zad, monkeypatch):
    final = zad / 'dorabotka' / '01'
    nastoyashchij = os.fsync
    videli = []

    def fsync(fd):
        videli.append(final.exists())
        return nastoyashchij(fd)

    monkeypatch.setattr(os, 'fsync', fsync)
    Z.zapisat(zad, 1, chasti())
    assert len(videli) > 3 and not any(videli[:-1]) and videli[-1]                    # пока пишутся файлы, папки номера ещё нет; последний fsync — уже после переименования
    assert len(fajly_papki(final)) == 10


@pytest.mark.parametrize('izm', [
    {'foto_lista': b''}, {'foto_lista': 'строка'}, {'vektor_do': {'x': float('nan')}}, {'vektor_do': {1, 2}}, {'ramki': object()},
    {'kommentarij': 5}, {'prompt': ''}, {'prompt': {'tekst': 'x', 'lishnee': 1}}, {'prompt': {'tekst': 'x', 'kartinka': b''}}, {'otvet_modeli': 7},
    {'vektor_posle': PLAN_POSLE}, {'vektor_posle': {'plan': PLAN_POSLE}}, {'meta': 'сегодня'},
])
def test_plohie_chasti_otkaz_do_zapisi(zad, izm):
    with pytest.raises(Z.ZhurnalOshibka):
        Z.zapisat(zad, 1, chasti(**izm))
    assert not (zad / 'dorabotka').exists()


def test_chasti_rovno_8_bez_lishnih(zad):
    c = chasti()
    del c['meta']
    with pytest.raises(Z.ZhurnalOshibka, match='meta'):
        Z.zapisat(zad, 1, c)
    with pytest.raises(Z.ZhurnalOshibka, match='lishnaya'):
        Z.zapisat(zad, 1, chasti(lishnaya=1))
    with pytest.raises(Z.ZhurnalOshibka):
        Z.zapisat(zad, 1, [1, 2, 3])
    assert not (zad / 'dorabotka').exists()


@pytest.mark.parametrize('nomer', [0, -1, True, '1', 1.0, None, 10000])
def test_plohoj_nomer(zad, nomer):
    with pytest.raises(Z.ZhurnalOshibka):
        Z.zapisat(zad, nomer, chasti())
    assert not (zad / 'dorabotka').exists()


def test_nomer_dve_cifry_i_bolshe(zad):
    assert Z.zapisat(zad, 7, chasti()).name == '07' and Z.zapisat(zad, 12, chasti()).name == '12'


def test_prompt_s_kartinkoj_i_rasshireniya(zad):
    webp = b'RIFF\x10\x00\x00\x00WEBPVP8 ' + b'\x00' * 20
    p = Z.zapisat(zad, 1, chasti(prompt={'tekst': 'ТЕКСТ', 'kartinka': webp}, foto_lista=b'neizvestnyj format'))
    f = fajly_papki(p)
    assert f['05-prompt-kartinka.webp'] == webp and f['05-prompt.txt'] == 'ТЕКСТ'.encode('utf-8') and f['01-foto-lista.bin'] == b'neizvestnyj format'


def test_otvet_modeli_bajty_kak_est(zad):
    syroj = b'\xff\xfe ne utf-8 \x00 obrezannyj otvet'
    assert fajly_papki(Z.zapisat(zad, 1, chasti(otvet_modeli=syroj)))['06-otvet-modeli.txt'] == syroj


def test_prochitat_lovit_ispravlenie_posle_zapisi(zad):
    p = Z.zapisat(zad, 1, chasti())
    assert Z.prochitat(zad, 1)['sostav']['fajly']['02-vektor-do.json']['bajt'] == len((p / '02-vektor-do.json').read_bytes())
    (p / '02-vektor-do.json').write_text('{}')
    with pytest.raises(Z.ZhurnalOshibka, match='изменён'):
        Z.prochitat(zad, 1)
    with pytest.raises(Z.ZhurnalOshibka, match='не читается'):
        Z.prochitat(zad, 5)
