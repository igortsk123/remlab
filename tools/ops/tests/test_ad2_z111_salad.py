"""Z111 (директор 22.12, TG: «один GET salad_live за обход, ключ не печатать, при ошибке — честная строка «Salad не прочитался: причина»»):
AD2 читает живые машины и группы Salad одним GET за обход (nablyudeniya.salad_gruppy) и показывает в сводке число машин; не прочиталось —
своей строкой с причиной, без «?» и нулей. Сеть и боевой ключ в тестах не нужны: GET подменён."""
import os
import sys
import urllib.error

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import OKNA, aktivnaya, at  # noqa: E402  (AD2_BEZ_SETI, путь к ad2)
import dostavka as dv  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

KEY = 'sk-test-ne-pokazyvat-123456'


def grp(name, run=1):
    return {'name': name, 'current_state': {'status': 'running', 'instance_status_counts': {'running_count': run}}}


def kak(listing):
    """Подмена GET: список групп, как отдаёт Salad."""
    return lambda k: (listing if k == KEY else (_ for _ in ()).throw(AssertionError('ключ не тот')))


def vyzov(**kw):
    """Ответ salad_gruppy без длительности GET (sek — замер, у каждого вызова свой; проверяется отдельно)."""
    r = nab.salad_gruppy(klyuch=KEY, **kw)
    assert r is None or isinstance(r.get('sek'), float), r
    return r if r is None else {k: v for k, v in r.items() if k != 'sek'}


# ── чтение: что прочиталось и какие причины ──

def test_machiny_i_gruppy_cherez_odin_get(monkeypatch):
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    zvali = []
    listing = {'items': [grp('trial-a', 2), grp('trial-b', 1), {'name': 'stopped-c', 'current_state': {'status': 'stopped', 'instance_status_counts': {'running_count': 0}}}]}
    r = vyzov(fetch=lambda k: zvali.append(k) or listing)
    assert r == dict(mashin=3, grupp=2, gruppy=['trial-a', 'trial-b']) and zvali == [KEY], r        # остановленная группа не в счёте; GET один
    assert vyzov(fetch=lambda k: {'items': []}) == dict(mashin=0, grupp=0, gruppy=[])             # «0 машин» — это ответ, а не «нет данных»


@pytest.mark.parametrize('oshibka, prichina', [
    (urllib.error.HTTPError('https://x/' + KEY, 403, 'Forbidden', {}, None), 'Salad ответил кодом 403'),
    (TimeoutError('timed out'), 'нет ответа за 30 с'),                      # срок — salad_live.FETCH_TIMEOUT_S (Z76 этап 0: было своё 20 с)
    (urllib.error.URLError(TimeoutError('timed out')), 'нет ответа за 30 с'),
    (urllib.error.URLError('Name or service not known ' + KEY), 'нет связи с Salad'),
    (ValueError('битый json ' + KEY), 'ответ Salad не разобран'),
    (RuntimeError('что-то ' + KEY), 'сбой чтения (RuntimeError)'),
])
def test_oshibka_chitaetsya_kak_prichina_bez_klyucha(monkeypatch, oshibka, prichina):
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    def padaet(k):
        raise oshibka
    r = vyzov(fetch=padaet)
    assert r == dict(prichina=prichina), r
    assert KEY not in nab.salad_tekst(r)                                       # текст исключения (с ключом/адресом) не берём вовсе


def test_net_klyucha_i_bez_seti(monkeypatch, tmp_path):
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    monkeypatch.delenv('SALAD_API_KEY', raising=False)
    assert nab.salad_klyuch(path=str(tmp_path / 'net.env')) == ''
    assert nab.salad_gruppy(klyuch='', fetch=lambda k: pytest.fail('без ключа в сеть не ходим')) == dict(prichina='нет ключа SALAD_API_KEY')
    monkeypatch.setenv('AD2_BEZ_SETI', '1')
    assert nab.salad_gruppy(klyuch=KEY, fetch=lambda k: pytest.fail('тесты и CI: без сети')) is None


def test_klyuch_iz_okruzheniya_i_fajla(tmp_path):
    f = tmp_path / 'salad.env'
    f.write_text('# комментарий\nOTHER=1\nexport SALAD_API_KEY="' + KEY + '"\n', encoding='utf-8')
    assert nab.salad_klyuch(env={}, path=str(f)) == KEY
    assert nab.salad_klyuch(env={'SALAD_API_KEY': ' из-окружения '}, path=str(f)) == 'из-окружения'      # окружение первее файла
    assert nab.salad_klyuch(env={}, path=str(tmp_path / 'нет.env')) == ''


def test_tekst_istochnika():
    assert nab.salad_tekst(None) == nab.salad_tekst(False) == 'Salad не прочитан (по слову директора)'   # старый текст: сеть не читалась (тесты)
    assert nab.salad_tekst(dict(mashin=3, grupp=2, gruppy=['a', 'b'])) == 'Salad машин 3 в группах 2 [a,b]'
    assert nab.salad_tekst(dict(prichina='нет ключа SALAD_API_KEY')) == 'Salad не прочитался: нет ключа SALAD_API_KEY'


def test_srok_iz_salad_live_i_nastrojki(monkeypatch):
    """Z76 этап 0 (22.12, «Salad не прочитался: нет ответа за 20 с»): срок — один с salad_live (30 с), настройка AD2_SALAD_TIMEOUT_S его меняет;
    кривая настройка — прежний срок, а не ноль. Срок доходит до самого GET."""
    monkeypatch.syspath_prepend(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # tools/ops — как в salad_gruppy
    import salad_live
    assert salad_live.FETCH_TIMEOUT_S == 30 and nab.salad_srok(salad_live, env={}) == 30
    assert nab.salad_srok(salad_live, env={nab.SALAD_SROK_ENV: '45'}) == 45
    assert nab.salad_srok(salad_live, env={nab.SALAD_SROK_ENV: '0'}) == nab.salad_srok(salad_live, env={nab.SALAD_SROK_ENV: 'abc'}) == 30
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    monkeypatch.setenv(nab.SALAD_SROK_ENV, '45')
    dali = []
    monkeypatch.setattr(salad_live, 'fetch_groups', lambda k, t: dali.append(t) or (_ for _ in ()).throw(TimeoutError('timed out')))
    assert vyzov() == dict(prichina='нет ответа за 45 с') and dali == [45]


def test_dlitelnost_v_istochnike_ne_vladelcu():
    """Длительность GET пишется в источник цикла (подбирать срок по замерам), но во фразу владельцу не идёт."""
    ok = nab.salad_tekst(dict(mashin=3, grupp=2, gruppy=['a', 'b'], sek=1.2))
    assert ok == 'Salad машин 3 в группах 2 [a,b] (ответ 1.2 с)' and sv.salad_ne_vidno(ok + '; Clore заказов 0 []') == []
    ne = nab.salad_tekst(dict(prichina='нет связи с Salad', sek=3.1))
    assert ne == 'Salad не прочитался: нет связи с Salad; Salad ждали 3.1 с'
    assert sv.salad_ne_vidno('missing: ' + ne + '; Clore заказов 0 []') == ['Salad не прочитался: нет связи с Salad']


@pytest.mark.parametrize('op, ozhid', [
    ('Salad машин 0 в группах 0 []; Clore заказов 1 [5]', []),
    ('Salad машин 4 в группах 2 [a,b]; Clore не прочитан', []),
    ('missing: Salad не прочитался: нет связи с Salad; Clore заказов 0 []', ['Salad не прочитался: нет связи с Salad']),
    ('missing: Salad не прочитан (по слову директора); Clore не прочитан', ['Salad']),     # цикл прежнего кода
    ('', ['Salad']),
])
def test_ne_vidno_po_istochniku(op, ozhid):
    assert sv.salad_ne_vidno(op) == ozhid


# ── обход → база → сводка ──

def obhod(tmp_path, salad, clore=(1, ['5'])):
    akt, dom = aktivnaya(tmp_path, pokazano='')
    with s.tx(akt, True) as c:
        t = dv.token(c, 'dir-A')
    r = nab.sobrat(akt, at('09:02'), okna=OKNA, koren=dom, token=t, clore=clore, salad=salad)
    return akt, r


def test_obhod_s_prochitannym_salad(tmp_path):
    akt, r = obhod(tmp_path, dict(mashin=3, grupp=2, gruppy=['trial-a', 'trial-b']))
    assert r['facts']['operations'] == 'Salad машин 3 в группах 2 [trial-a,trial-b]; Clore заказов 1 [5]'      # ничего не «missing»: оба источника прочитаны
    with s.tx(akt) as c:
        polnaya = '\n'.join(sv.sobrat(c, at('09:20'), md=False)).replace('\\', '')
        st = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('09:20'), shablon=True)]
    assert '🖥 Salad 3 машин · Clore 1' in polnaya, polnaya
    assert not any('Salad' in x for x in st if 'свежих данных' in x or 'не прочитался' in x), st            # про Salad «нет данных» не пишем


def test_obhod_s_nulem_mashin_ne_oshibka(tmp_path):
    akt, r = obhod(tmp_path, dict(mashin=0, grupp=0, gruppy=[]))
    with s.tx(akt) as c:
        polnaya = '\n'.join(sv.sobrat(c, at('09:20'), md=False)).replace('\\', '')
    assert '🖥 Salad 0 машин' in polnaya and 'Salad ?' not in polnaya


def test_obhod_salad_ne_prochitalsya_chestnaya_stroka(tmp_path):
    akt, r = obhod(tmp_path, dict(prichina='нет ключа SALAD_API_KEY'))
    assert r['facts']['operations'].startswith('missing: Salad не прочитался: нет ключа SALAD_API_KEY; ') and r['state'] == 'degraded'
    with s.tx(akt) as c:
        st = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('09:20'), shablon=True)]
        polnaya = '\n'.join(sv.sobrat(c, at('09:20'), md=False)).replace('\\', '')
    i = st.index('⛔️ Что мешает работе')
    assert '❗ Salad не прочитался: нет ключа SALAD_API_KEY' in st[i:i + 6], st
    assert not any(x.startswith('Нет свежих данных') and 'Salad' in x for x in st)                  # не прячется в общий «нет свежих данных»
    assert 'не видно: ' in polnaya and 'Salad не прочитался: нет ключа SALAD_API_KEY' in polnaya and '🖥 Salad ? машин' in polnaya, polnaya


def test_obhod_prezhnij_tekst_bez_seti(tmp_path):
    """Тесты и CI (AD2_BEZ_SETI=1): Salad не читается — прежние слова, прежние строки сводки."""
    akt, r = obhod(tmp_path, None, clore=False)
    assert r['facts']['operations'] == 'missing: Salad не прочитан (по слову директора); Clore не прочитан'
    with s.tx(akt) as c:
        st = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('09:20'), shablon=True)]
    assert 'Нет свежих данных: Salad, Clore' in st


def test_klyuch_ne_popadaet_v_bazu_i_tekst(tmp_path, monkeypatch):
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    akt, r = obhod(tmp_path, vyzov(fetch=lambda k: (_ for _ in ()).throw(RuntimeError('запрос с ' + KEY))))
    with s.tx(akt, True) as c:
        vse = ' '.join(str(x) for row in c.execute('SELECT snapshot FROM cycles').fetchall() for x in row)
    assert KEY not in vse and KEY not in str(r)
