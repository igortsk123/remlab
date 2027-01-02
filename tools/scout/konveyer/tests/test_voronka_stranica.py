"""Z513 · страница «воронка партии» (`tools/scout/voronka_stranica.py`) из json замера Z480. Фикстура — настоящий замер партии 1000 (30.12, 13:35).
Базы, сети и боевых папок нет: всё пишется в tmp_path."""
from __future__ import annotations

import copy
import json
import os
import re

import pytest

from tools.scout import voronka_stranica as S

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURA = os.path.join(HERE, 'fixtures', 'voronka-zamer-z480.json')


def doc() -> dict:
    return json.load(open(FIXTURA, encoding='utf-8'))


def zapisat(tmp_path, d, imya='zamer.json') -> str:
    p = tmp_path / imya
    p.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    return str(p)


def zagruzhennyj(tmp_path, d=None):
    return S.zagruzit(zapisat(tmp_path, d or doc()))


# ---------- вход ----------
def test_фикстура_настоящая_и_сходится(tmp_path):
    z = zagruzhennyj(tmp_path)
    assert z['itog']['n'] == 1000 and z['itog']['nakopitelno'] == [993, 514, 167, 165, 144, 133]
    assert S.proverit(z['itog']) == []


def test_потери_по_шагам_из_воронки(tmp_path):
    assert S.poteri(zagruzhennyj(tmp_path)['itog']) == [7, 479, 347, 2, 21, 11]


@pytest.mark.parametrize('porcha', [
    lambda d: d.update(versiya='voronka-v0'),
    lambda d: d.pop('versiya'),
    lambda d: d.pop('itog'),
    lambda d: d['itog'].update(nakopitelno=[1, 2, 3]),
    lambda d: d['itog'].update(n='1000'),
    lambda d: d['itog'].update(n=True),
    lambda d: d['itog'].update(po_magazinam=[]),
    lambda d: d['itog'].update(pervyj_obryv=None),
    lambda d: d['itog']['po_tipam']['бра'].update(otdelno=[1]),
])
def test_негодный_вход_это_Netakoj(tmp_path, porcha):
    d = doc()
    porcha(d)
    with pytest.raises(S.Netakoj):
        S.zagruzit(zapisat(tmp_path, d))


def test_нет_файла_и_не_json(tmp_path):
    with pytest.raises(S.Netakoj):
        S.zagruzit(str(tmp_path / 'net.json'))
    p = tmp_path / 'bad.json'
    p.write_text('{не json', encoding='utf-8')
    with pytest.raises(S.Netakoj):
        S.zagruzit(str(p))


# ---------- «замер не сходится» ----------
def test_растущая_воронка_красная_строка(tmp_path):
    d = doc()
    d['itog']['nakopitelno'][3] = 999
    z = zagruzhennyj(tmp_path, d)
    err = S.proverit(z['itog'])
    assert any('воронка растёт' in x for x in err)
    assert 'Замер не сходится' in S.stranica(z)


def test_причины_не_дают_в_сумме_партию(tmp_path):
    d = doc()
    d['itog']['pervyj_obryv']['E2: нет хеша фото'] += 5
    assert any('причины потерь' in x for x in S.proverit(zagruzhennyj(tmp_path, d)['itog']))


def test_прошли_16_не_совпадает_с_воронкой(tmp_path):
    d = doc()
    d['itog']['proshli_1_6'] = 134
    d['itog']['pervyj_obryv']['прошёл 1–6'] = 134                   # причины в порядке — ловить должна именно сверка с воронкой
    d['itog']['pervyj_obryv']['E6: нет файла модели'] -= 1
    err = S.proverit(zagruzhennyj(tmp_path, d)['itog'])
    assert err and all('последнем шаге' in x for x in err)


def test_таблицы_магазинов_и_типов_сперва_большие(tmp_path):
    h = S.stranica(zagruzhennyj(tmp_path))
    mag = h[h.index('<h2>По магазинам'):h.index('<h2>По типам')]
    assert mag.index('hoff.ru') < mag.index('tvoydom.ru') < mag.index('divan.ru') < mag.index('sanok.ru') < mag.index('gipfel.ru')
    tipy = h[h.index('<h2>По типам'):h.index('<h2>Что ещё видно')]
    assert tipy.index('люстра') < tipy.index('диван') < tipy.index('ваза')


def test_чистый_замер_без_красной_строки(tmp_path):
    assert 'Замер не сходится' not in S.stranica(zagruzhennyj(tmp_path))


# ---------- страница ----------
def test_в_странице_ключевые_числа_и_доли(tmp_path):
    h = S.stranica(zagruzhennyj(tmp_path))
    for must in ('133', '13,3 %', '514', '51,4 %', '479', '347', '1000', 'hoff.ru', 'divan.ru', 'фото не опознано', 'вырезку ещё не делали', 'Открывается на сайте', 'не измерен'):
        assert must in h, must


def test_коротко_считается_из_цифр(tmp_path):
    z = zagruzhennyj(tmp_path)
    k = S.korotko(z['itog'])
    assert 'дошли 133' in k[0] and '13,3 %' in k[0]
    assert 'шаг 2' in k[1] and '479' in k[1]
    z['itog']['nakopitelno'] = [900, 800, 700, 600, 500, 400]
    z['itog']['proshli_1_6'] = 400
    k2 = S.korotko(z['itog'])
    assert 'дошли 400' in k2[0] and '479' not in ' '.join(k2)


def test_магазины_без_прохождений_названы(tmp_path):
    k = ' '.join(S.korotko(zagruzhennyj(tmp_path)['itog']))
    for m in ('hoff.ru (0 из 414)', 'sanok.ru (0 из 52)', 'mdm-complect.ru (0 из 24)', 'gipfel.ru (0 из 3)'):
        assert m in k, m


def test_главный_обрыв_магазина():
    assert S.glavnyj_obryv_magazina({'n': 414, 'nakopitelno': [414, 31, 1, 1, 1, 0], 'otdelno': [0] * 6, 'proshli_1_6': 0}).startswith('шаг 2')
    assert S.glavnyj_obryv_magazina({'n': 5, 'nakopitelno': [5, 5, 5, 5, 5, 5], 'otdelno': [0] * 6, 'proshli_1_6': 5}) == 'потерь нет'


def test_причины_шага_простыми_словами(tmp_path):
    it = zagruzhennyj(tmp_path)['itog']
    assert S.prichiny_shaga(it, 2) == [(479, 'фото не опознано: хеш считается не у всех товаров')]
    s3 = S.prichiny_shaga(it, 3)
    assert s3[0] == (345, 'вырезку ещё не делали') and any('«collage»' in t for _, t in s3)
    it['pervyj_obryv']['E3: что-то новое'] = 4
    assert (4, 'E3: что-то новое') in S.prichiny_shaga(it, 3)             # незнакомая причина не теряется


def test_экранирование_чужих_имён(tmp_path):
    d = doc()
    d['itog']['po_magazinam']['<script>alert(1)</script>'] = {'n': 3, 'nakopitelno': [3, 2, 1, 1, 0, 0], 'otdelno': [3, 2, 1, 1, 0, 0], 'proshli_1_6': 0}
    d['itog']['po_tipam']['"><img src=x onerror=1>'] = {'n': 1, 'nakopitelno': [1, 1, 1, 1, 1, 1], 'otdelno': [1] * 6, 'proshli_1_6': 1}
    d['itog']['pervyj_obryv']['E9: <b>x</b>'] = 0
    h = S.stranica(zagruzhennyj(tmp_path, d))
    assert '<script>' not in h and '<img' not in h and '&lt;script&gt;' in h and '&lt;img' in h


def test_страница_самодостаточна(tmp_path):
    h = S.stranica(zagruzhennyj(tmp_path))
    assert '<script' not in h.lower() and 'http://' not in h and 'https://' not in h and '<link' not in h and '@import' not in h and 'src=' not in h
    assert h.startswith('<!DOCTYPE html>') and h.rstrip().endswith('</html>')


def test_плашка_черновика_по_умолчанию_и_снимается(tmp_path):
    z = zagruzhennyj(tmp_path)
    assert 'ЧЕРНОВИК' in S.stranica(z)
    assert 'ЧЕРНОВИК' not in S.stranica(z, plashka=False)


def test_детерминированно(tmp_path):
    z = zagruzhennyj(tmp_path)
    assert S.stranica(z) == S.stranica(copy.deepcopy(z))


def test_пустая_партия_без_деления_на_ноль(tmp_path):
    z = zagruzhennyj(tmp_path)
    it = z['itog']
    it.update(n=0, nakopitelno=[0] * 6, otdelno=[0] * 6, proshli_1_6=0, pervyj_obryv={S.PROSHEL: 0}, po_magazinam={}, po_tipam={},
              ozhidayut_zapuska=0, ed_ugadana=0, ed_ugadana_sredi_E4=0)
    h = S.stranica(z)
    assert '<html' in h and '—' in h


def test_было_стало_только_с_prev(tmp_path):
    z = zagruzhennyj(tmp_path)
    assert 'Было → стало' not in S.stranica(z)
    prev = copy.deepcopy(z['itog'])
    prev['nakopitelno'] = [993, 514, 160, 160, 140, 130]
    h = S.stranica(z, prev)
    assert 'Было → стало' in h and '130 → 133 (+3)' in h and '160 → 167 (+7)' in h and '514 → 514' in h


def test_время_замера_читается():
    assert S.kogda('20261230-133546') == '30.12.2026 13:35 (UTC)'
    assert S.kogda('кривое') == 'кривое' and S.kogda('') == 'время не указано'


# ---------- командная строка ----------
def test_main_пишет_один_файл_и_ничего_больше(tmp_path, capsys):
    zam = zapisat(tmp_path, doc())
    out = tmp_path / 'sub' / 'voronka.html'
    before = set(os.listdir(tmp_path))
    assert S.main(['--zamer', zam, '--out', str(out)]) == 0
    assert out.read_text(encoding='utf-8').startswith('<!DOCTYPE html>')
    assert set(os.listdir(tmp_path)) == before | {'sub'} and os.listdir(tmp_path / 'sub') == ['voronka.html']
    assert open(zam, encoding='utf-8').read() == json.dumps(doc(), ensure_ascii=False)       # вход не тронут
    assert 'страница записана' in capsys.readouterr().out


def test_main_негодный_вход_код_2_и_файла_нет(tmp_path, capsys):
    d = doc()
    d['versiya'] = 'старая'
    out = tmp_path / 'x.html'
    assert S.main(['--zamer', zapisat(tmp_path, d), '--out', str(out)]) == 2
    assert not out.exists() and 'ОШИБКА' in capsys.readouterr().err
    assert S.main(['--zamer', str(tmp_path / 'нет.json'), '--out', str(out)]) == 2


def test_main_prev_и_без_плашки(tmp_path):
    zam, prev = zapisat(tmp_path, doc()), zapisat(tmp_path, doc(), 'prev.json')
    out = tmp_path / 'v.html'
    assert S.main(['--zamer', zam, '--out', str(out), '--prev', prev, '--bez-plashki']) == 0
    h = out.read_text(encoding='utf-8')
    assert 'Было → стало' in h and 'ЧЕРНОВИК' not in h


def test_в_коде_нет_базы_сети_и_боевых_путей():
    src = open(S.__file__, encoding='utf-8').read()
    for bad in ('subprocess', 'urllib', 'socket', 'psql', 'docker', 'requests', 'remlab-logs', '/home/'):
        assert bad not in src, bad


def test_prichiny_e5_na_stranice_prostymi_slovami(tmp_path):
    """Z4421: новые причины этапа 5 — не сырой ключ; шаг 5 назван «запускался», старая очередь и спрос — не запуск"""
    it = zagruzhennyj(tmp_path)['itog']
    it['pervyj_obryv']['E5: не запускался (спрос есть)'] = 7
    it['pervyj_obryv']['E5: не запускался'] = 3
    s5 = dict((t, c) for c, t in S.prichiny_shaga(it, 5))
    assert s5['модель не запускали, хотя спрос есть (старая очередь не в счёт)'] == 7 and s5['модель не запускали, спроса нет'] == 3
    assert S.ETAPY[4][1] == 'Запускался или уже обработан' and 'не считаются' in S.ETAPY[4][2]
