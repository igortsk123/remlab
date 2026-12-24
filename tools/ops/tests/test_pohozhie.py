"""«Уже есть Zn» вместо дубля (владелец 24.12, TG 5355/5356) + сверка таблицы с окнами. Чистые функции и команда на временном журнале; боевых файлов нет."""
import io
import json
import os
import sys
from datetime import datetime, timezone

import pytest

KOREN = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor')
sys.path.insert(0, KOREN)
sys.path.insert(0, os.path.join(KOREN, 'ad2'))
import pohozhie as P  # noqa: E402
import zhurnal_zadach as ZZ  # noqa: E402
import epizody as EP  # noqa: E402

DT = 'KLYUCH-DIREKTORA'
NOW = datetime(2026, 12, 24, 19, 30, tzinfo=timezone.utc)
TG = 'common/tg-remlab/5400/1'
TG2 = 'common/tg-remlab/5401/1'


# ── слова ────────────────────────────────────────────────────────────────────────────────────

def test_основы_падежи_служебные_числа_ё():
    assert P.osnovy('Стены тянутся, стену двигаем') >= {'стен'}
    assert P.osnovy('это что как для при 5341 Z76 Ёлка') == {'елка'}                       # служебные, чистое число и номер Z — не слова; ё → е
    assert P.osnovy('проба k6t товары') == {'проб', 'k6t', 'това'}                          # коды с цифрой остаются, даже короткие
    assert P.osnovy('') == set() and P.osnovy(None) == set()


# ── поиск ─────────────────────────────────────────────────────────────────────────────────────

ZH = {'Z10': dict(status='OCHERED', tekst='кнопка «Добавить стену» в сотне, стены тянутся и двигаются'),
      'Z11': dict(status='PRINYAL', tekst='покраска мешей UltraTex для двух товаров пробы')}


def test_достаточно_общих_слов_находит_и_называет_номер():
    r = P.iskat('сделать кнопку добавить стену в сотне, чтобы стены двигались', ZH)
    assert [i['Z'] for i in r] == ['Z10'] and len(r[0]['obshchih']) >= 3
    assert P.stroka(r[0]).startswith('уже есть Z10 (OCHERED)')


def test_два_общих_слова_мало_а_дальняя_тема_не_находится():
    assert P.iskat('кнопка сотня совсем другое новое дело про логотип сайта', ZH) == []     # 2 общих основы, доля мала
    assert P.iskat('поменять домен и сертификат сервера', ZH) == []
    assert P.iskat('кнопка сотня логотип', ZH) == []                                                  # 2 общих из 3 слов — мало: нужно не меньше трёх общих
    assert P.iskat('кнопка добавить стену, а ещё логотип, шрифт, цвет, баннер, подвал, меню, сайт', ZH) == []     # 3 общих основы, но это треть запроса — другая задача


def test_короткий_запрос_из_двух_слов_находит_если_оба_совпали():
    r = P.iskat('стены сотне', ZH)
    assert [i['Z'] for i in r] == ['Z10']


def test_номер_задачи_в_тексте_это_уже_есть_без_подсчёта_слов():
    r = P.iskat('часть Z11: ещё поправить', ZH)
    assert r and r[0]['Z'] == 'Z11' and r[0]['pryamo'] and r[0]['ocenka'] == 1.0


def test_исключённая_Z_не_считается_и_закрытая_тоже_находится():
    assert P.iskat('часть Z11: ещё', ZH, isklyuchit=('Z11',)) == []
    zh = {'Z10': dict(status='ZAKRYT', tekst=ZH['Z10']['tekst'])}
    assert P.iskat('кнопка добавить стену сотне стены двигаются', zh)[0]['status'] == 'ZAKRYT'


def test_реестр_tsv_читается_и_закрытая_100_процентов_видна(tmp_path):
    p = tmp_path / 'zadachi.tsv'
    p.write_text('# реестр\nZ50\tЭтажи\tостекление балкона лоджии вести окнами\t100\tр1\t7789\t~/x\n'
                 'плохая строка\nZ51\tПроцесс\tкороткая\tне число\tр1\t1\tх\n', encoding='utf-8')
    reestr = P.reestr_stroki(str(p))
    assert set(reestr) == {'Z50', 'Z51'} and reestr['Z50'][2] == 100
    r = P.iskat('остекление балкона и лоджии, вести окнами', None, reestr)
    assert r and r[0]['Z'] == 'Z50' and r[0]['reestr_pct'] == 100 and '100 %' in P.stroka(r[0])
    assert P.reestr_stroki(str(tmp_path / 'нет.tsv')) == {} and P.reestr_stroki(None) == {}


def test_реестр_по_умолчанию_не_читается_в_тестах_с_заданным_каталогом(monkeypatch):
    monkeypatch.delenv('ZADACHI_TSV', raising=False)
    assert P.put_reestra('/tmp/каталог') is None and P.put_reestra(None) == P.REESTR_PO_UMOLCHANIYU
    monkeypatch.setenv('ZADACHI_TSV', '/x/y.tsv')
    assert P.put_reestra('/tmp/каталог') == '/x/y.tsv'


# ── команда: novaya --tg и pohozhaya ──────────────────────────────────────────────────────────

@pytest.fixture
def d(tmp_path, monkeypatch):
    monkeypatch.delenv('ZADACHI_TSV', raising=False)
    dd = str(tmp_path / 'zz')
    ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), dd, NOW)
    return dd


def nov(d, z, id_, tekst, tg=TG, **kw):
    a = dict(Z=z, id=id_, dt=DT, tekst=tekst, ver=0, **kw)
    if tg:
        a['tg'] = tg
    return ZZ.vypolnit('novaya', a, d, NOW)


def test_слово_владельца_похожее_на_существующую_отказ_с_номером_и_кодом_4(d):
    nov(d, 'Z1', 'n1', 'кнопка добавить стену в сотне, стены тянутся и двигаются', tg=None)
    with pytest.raises(ZZ.Otkaz) as ex:
        nov(d, 'Z2', 'n2', 'нужна кнопка добавить стену в сотне и чтобы стены двигались')
    assert ex.value.kod == 4 and 'уже есть Z1' in str(ex.value) and f'zadacha privyazat Z1 --tg {TG}' in str(ex.value) and '--ne-dubl' in str(ex.value)
    assert 'Z2' not in ZZ.sostoyanie(d)[0]['z']                                                   # новая не заведена, журнал не тронут


def test_ne_dubl_с_причиной_заводит_а_короткая_причина_отказ(d):
    nov(d, 'Z1', 'n1', 'кнопка добавить стену в сотне, стены тянутся и двигаются', tg=None)
    with pytest.raises(ZZ.Otkaz, match='не короче 8'):
        nov(d, 'Z2', 'n2', 'кнопка добавить стену в сотне, стены двигаются', ne_dubl='нет')
    nov(d, 'Z2', 'n2', 'кнопка добавить стену в сотне, стены двигаются', ne_dubl='это для планшета, а не для сотни')
    assert ZZ.sostoyanie(d)[0]['z']['Z2']['status'] == 'NOVAYA'


def test_без_tg_проверки_нет_и_другая_тема_проходит(d):
    nov(d, 'Z1', 'n1', 'кнопка добавить стену в сотне, стены тянутся и двигаются', tg=None)
    nov(d, 'Z2', 'n2', 'кнопка добавить стену в сотне, стены тянутся и двигаются', tg=None)         # без слова владельца — задачи заводит директор сам
    nov(d, 'Z3', 'n3', 'перевыпуск сертификата домена', tg=TG)                                      # другая тема — без отказа


def test_повтор_после_обрыва_с_тем_же_id_не_упирается_в_только_что_созданную(d):
    nov(d, 'Z1', 'n1', 'кнопка добавить стену в сотне, стены тянутся и двигаются')
    o = nov(d, 'Z1', 'n1', 'кнопка добавить стену в сотне, стены тянутся и двигаются')
    assert o.get('povtor')


def test_реестр_из_окружения_тоже_ловит_дубль(d, tmp_path, monkeypatch):
    p = tmp_path / 'z.tsv'
    p.write_text('Z90\tЭтажи\tостекление балкона лоджии вести окнами\t10\tр1\t7789\tх\n', encoding='utf-8')
    monkeypatch.setenv('ZADACHI_TSV', str(p))
    with pytest.raises(ZZ.Otkaz) as ex:
        nov(d, 'Z2', 'n2', 'остекление балкона и лоджии: вести окнами')
    assert ex.value.kod == 4 and 'уже есть Z90' in str(ex.value) and '10 %' in str(ex.value)


def test_команда_pohozhaya_печатает_найденное_и_ничего_не_пишет(d, tmp_path):
    nov(d, 'Z1', 'n1', 'кнопка добавить стену в сотне, стены тянутся и двигаются', tg=None)
    n0 = len(ZZ.chitat(d)[0])
    buf = io.StringIO()
    rc = ZZ.main(['pohozhaya', 'добавить', 'стену', 'в', 'сотне', 'кнопка'], d=d, now=NOW, out=buf)
    r = json.loads(buf.getvalue())
    assert rc == 0 and r['uzhe_est'][0].startswith('уже есть Z1') and r['v_zhurnale'] == 1 and r['reestr_zadach'] == 0
    p = tmp_path / 'r.tsv'
    p.write_text('Z7\tПроцесс\tкнопка добавить стену сотне\t50\tр1\t1\tх\n', encoding='utf-8')
    buf = io.StringIO()
    ZZ.main(['pohozhaya', 'добавить', 'стену', 'в', 'сотне', 'кнопка', '--tsv', str(p)], d=d, now=NOW, out=buf)
    r = json.loads(buf.getvalue())
    assert r['reestr_zadach'] == 1 and {i['Z'] for i in r['pohozhie']} == {'Z1', 'Z7'}
    assert len(ZZ.chitat(d)[0]) == n0
    buf = io.StringIO()
    assert ZZ.main(['pohozhaya', 'да'], d=d, now=NOW, out=buf) == 2


# ── сверка таблицы с окнами ──────────────────────────────────────────────────────────────────

def v(mashina, okno, sost='zanyat', z=None):
    return dict(mashina=mashina, okno=okno, sostoyanie=sost, zadacha=z, panel='%1', ts='2026-12-24T19:29:30Z', sessiya='s', osnovanie=None, zhdyot_s=None)


def zst(**zs):
    return dict(z={k: dict(status=s, okno=o) for k, (s, o) in zs.items()})


def test_сверка_окон_совпало_нет_в_таблице_другое_окно_без_брифа():
    t = zst(Z1=('PRINYAL', 'common/рабочий 1'), Z2=('OCHERED', None), Z3=('HOD', 'router/r3'))
    ved = [v('common', 'рабочий 1', z='Z1'), v('common', 'рабочий 2', z='Z2'), v('common', 'рабочий 3', z='Z3'), v('common', 'рабочий 4'),
           v('common', 'рабочий 5', sost='zhdyot', z='Z2'), v('common', 'tg-remlab', z='Z2')]
    strok, vsego, sovpalo = EP.okna_sverka(t, ved, NOW)
    assert (vsego, sovpalo, len(strok)) == (4, 1, 3)                                      # ждущее окно и не-рабочее окно не считаются
    assert 'работает над Z2, а в таблице Z2 — OCHERED без окна' in strok[0] and 'zadacha naznacheno Z2 --okno common/рабочий 2' in strok[0]
    assert 'в таблице Z3 за окном router/r3' in strok[1]
    assert 'задачи по брифу нет' in strok[2]


def test_сверка_окон_задача_не_в_журнале_и_окно_записано_за_другой_задачей():
    t = zst(Z1=('PRINYAL', 'common/рабочий 1'))
    strok, vsego, sovpalo = EP.okna_sverka(t, [v('common', 'рабочий 1', z='Z9'), v('common', 'рабочий 2', z='Z8'), v('common', 'рабочий 3')], NOW)
    assert vsego == 3 and sovpalo == 0
    assert 'работает над Z9, а в таблице Z9 — нет в журнале без окна (за этим окном в таблице Z1)' in strok[0] and 'Z8 — нет в журнале без окна —' in strok[1]
    t2 = zst(Z1=('PRINYAL', 'common/рабочий 3'))
    assert 'в таблице Z1, а по брифу окно делает другое' in EP.okna_sverka(t2, [v('common', 'рабочий 3')], NOW)[0][0]


def test_сверка_окон_машина_без_свежего_снимка_не_считается():
    t = zst(Z1=('PRINYAL', 'common/рабочий 1'))
    старое = dict(v('common', 'рабочий 1', z='Z1'), ts='2026-12-24T15:00:00Z')
    assert EP.okna_sverka(t, [старое], NOW) == ([], 0, 0)


def test_сверка_окон_приёмщик_это_совпадение_а_чужое_окно_приёмки_нет():
    t = zst(Z1=('SDAL', 'common/рабочий 1'))
    t['z']['Z1']['priemki'] = {'common/рабочий 4': 'abc1234'}
    strok, vsego, sovpalo = EP.okna_sverka(t, [v('common', 'рабочий 4', z='Z1'), v('common', 'рабочий 5', z='Z1')], NOW)
    assert (vsego, sovpalo) == (2, 0 + 1) and len(strok) == 1 and 'common/рабочий 5' in strok[0]
