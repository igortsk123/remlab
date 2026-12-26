"""Z142 (26.12, директор ❓77): запись диванов divan.ru в копию ПО ПРОБЕ (zapis_iz_proby.py) и перенос дивана в рабочий каталог (perenos_razmerov.py). Без базы и сети."""
import json
import os

import pytest

from tools.scout.konveyer import kopiya_razmerov as K
from tools.scout.konveyer import perenos_razmerov as P
from tools.scout.konveyer import razmer_izgotovitelya as R
from tools.scout.konveyer import zapis_iz_proby as Z

SLUG = 'divan-pryamoj-numo-mini-140-textile-light'
KARTA = 'https://www.divan.ru/product/' + SLUG
PARTNERKA = 'https://xf.gdeslon.ru/cm/d96529b09e/?mid=112923&goto=https%3A%2F%2Fwww.divan.ru%2Fproduct%2F' + SLUG
NAZ = 'Диван прямой divan.ru Нумо-Мини 140 Рогожка Кремовый'
OSN = 'габарит по карточке производителя, оси как указано на странице (мм÷10, см как есть): Высота 78 см; Ширина 87 см; Длина 162 см'
HEAD = 'msid\tназвание\tбыло Ш×Г×В\tисточник было\tстало Ш×Г×В\tрешение\tоснование\n'
STROKA = '112923_1\t' + NAZ + '\t162×87×78\tparam:3\t162×87×78\tявный\t' + OSN


def _t(**kw):
    t = Z.razobrat_tsv(HEAD + STROKA)[0]
    return t | kw


def _z(**kw):
    return dict(name=NAZ, ds='param:3', rol='диван', bylo=(162.0, 87.0, 78.0), url=PARTNERKA) | kw


def _k(**kw):
    return dict(ds='param:3', pusto=True) | kw


# ---------- таблица пробы ----------

def test_razobrat_tsv():
    t = Z.razobrat_tsv(HEAD + STROKA + '\n112923_2\tДиван X\t100×90×80\tparam:3\t—\tконфликт: 1\t\n\n')
    assert len(t) == 2 and t[0]['stalo'] == (162.0, 87.0, 78.0) and t[0]['bylo'] == (162.0, 87.0, 78.0) and t[0]['osn'] == OSN and t[0]['ds'] == 'param:3'
    assert t[1]['stalo'] is None and t[1]['reshenie'].startswith('конфликт')


def test_razobrat_tsv_drobnye_i_musor():
    assert Z._tri('162,5×87×78') == (162.5, 87.0, 78.0) and Z._tri('—') is None and Z._tri('1×2') is None and Z._tri('') is None


# ---------- решение по строке ----------

def test_zapisat_v_norme():
    assert Z.reshenie_zapisi(_t(), _z(), _k()) == ('zapisat', 'ok', KARTA)         # адрес — карточка divan.ru, не партнёрская ссылка


@pytest.mark.parametrize('t, z, k, status, chast', [
    (dict(reshenie='конфликт: ...', stalo=None), {}, {}, 'otkaz', 'в пробе размера не было'),
    (dict(stalo=(162.0, 0.0, 78.0)), {}, {}, 'otkaz', 'в пробе размера не было'),
    ({}, {}, None, 'otkaz', 'нет в копии'),
    ({}, {}, dict(pusto=False), 'uzhe', 'уже записано'),
    ({}, {}, dict(ds='scrape'), 'otkaz', 'настоящий размер'),
    ({}, {}, dict(ds='manual'), 'otkaz', 'настоящий размер'),
    ({}, None, {}, 'otkaz', 'нет в рабочем'),
    ({}, dict(name=NAZ + ' (новый)'), {}, 'otkaz', 'после пробы изменилось'),
    ({}, dict(bylo=(170.0, 87.0, 78.0)), {}, 'otkaz', 'после пробы изменилось'),
    ({}, dict(ds='prior:3'), {}, 'otkaz', 'после пробы изменилось'),
    (dict(name='Диван Чужой бренд'), dict(name='Диван Чужой бренд'), {}, 'otkaz', 'бренд без адреса'),
    (dict(name='Торшер Citilux CL402933 Вена'), dict(name='Торшер Citilux CL402933 Вена', rol='торшер'), {}, 'otkaz', 'бренд без адреса'),     # у торшеров адрес по артикулу — в этом режиме не берём
    ({}, dict(rol='кресло'), {}, 'otkaz', 'не подключена'),
    ({}, dict(url='https://evil.example/product/' + SLUG), {}, 'otkaz', 'не даёт карточку'),
    ({}, dict(url=''), {}, 'otkaz', 'не даёт карточку'),
    (dict(stalo=(900.0, 87.0, 78.0)), dict(bylo=(162.0, 87.0, 78.0)), {}, 'otkaz', 'правдоподобия'),
    (dict(stalo=(100.0, 87.0, 78.0), bylo=(162.0, 87.0, 78.0)), {}, {}, 'otkaz', 'конфликт'),            # сверка с каталогом действует и здесь
])
def test_otkazy(t, z, k, status, chast):
    zz = None if z is None else _z(**z)
    kk = None if k is None else _k(**k)
    s, p, a = Z.reshenie_zapisi(_t(**t), zz, kk)
    assert s == status and chast in p and (status == 'uzhe' or a == '')


def test_ravny_s_dopuskom():
    assert Z.ravny((1.0, 2.0, 3.0), (1.04, 2.0, 3.0)) and not Z.ravny((1.0, 2.0, 3.0), (1.2, 2.0, 3.0)) and not Z.ravny(None, (1.0, 2.0, 3.0))


def test_plan_md5_zavisit_ot_chisla_adresa_i_ne_ot_poryadka():
    a = [('1', (1.0, 2.0, 3.0), 'http://a', 'o'), ('2', (4.0, 5.0, 6.0), 'http://b', 'o')]
    assert Z.plan_md5(a) == Z.plan_md5(list(reversed(a)))
    assert Z.plan_md5(a) != Z.plan_md5([a[0], ('2', (4.0, 5.0, 7.0), 'http://b', 'o')])
    assert Z.plan_md5(a) != Z.plan_md5([a[0], ('2', (4.0, 5.0, 6.0), 'http://c', 'o')])
    assert Z.plan_md5(a) != Z.plan_md5(a[:1])


def test_sql_otkata_vozvrashaet_bylo_tolko_svoim_strokam():
    s = Z.sql_otkata(['112923_1', "112923_2'x"], 'products_kopiya_1223')
    assert s.startswith('update public.products_kopiya_1223 set ') and "(bylo->>'w_cm')::real" in s and 'bylo = null' in s and 'stalo_kogda = null' in s
    assert 'bylo is not null' in s and 'stalo_kogda like' in s and R.KTO in s                 # только записанные нами
    assert "nullif(bylo->'dims_evidence', 'null'::jsonb)" in s and "'112923_2''x'" in s        # json null → SQL null; кавычка экранируется


# ---------- main с подставной базой ----------

class _Baza:
    def __init__(self, monkeypatch, tmp_path, kop='112923_1\tparam:3\t1', zh=None, tsv=STROKA):
        self.pisali, self.dump, self.sql = [], [], []
        zh = zh or ('112923_1\tparam:3\tдиван\t' + NAZ + '\t162\t87\t78\t' + PARTNERKA)
        (tmp_path / Z.TSV).write_text(HEAD + tsv + '\n', encoding='utf-8')

        def psql(sql, tuples=True):
            self.sql.append(sql)
            if 'from products where' in sql:
                return zh
            if 'bylo is null)::int' in sql:
                return kop
            return '0' if 'count(*)' in sql else ''

        def dopisat(nov, adresa, osnovaniya, kto, tab=K.TABLICA, kogda=R.KOGDA, istochnik=None):
            self.pisali.append(dict(nov=nov, adresa=adresa, osn=osnovaniya, kto=kto, tab=tab, kogda=kogda, istochnik=istochnik))
            return len(nov)

        def dump(papka, tab):
            self.dump.append(tab)
            return f'{papka}/{tab}-do-zapisi.dump'
        monkeypatch.setattr(K, 'psql', psql)
        monkeypatch.setattr(K, 'dopisat', dopisat)
        monkeypatch.setattr(Z, 'dump_kopii', dump)


def test_proba_nichego_ne_pishet_i_daet_otpechatok(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, tmp_path)
    assert Z.main(['proba', str(tmp_path)]) == 0
    assert b.pisali == [] and b.dump == []
    itog = (tmp_path / 'zapis-itogi.txt').read_text(encoding='utf-8')
    assert 'записать 1' in itog and 'проба: в базу ничего не писали' in itog and (tmp_path / 'zapis-plan.md5').read_text().strip() in itog
    assert KARTA in (tmp_path / 'zapis-plan.tsv').read_text(encoding='utf-8')


def test_vypolnit_dump_potom_zapis_v_kopiyu_s_metkoj_i_dnem_proby(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, tmp_path)
    os.utime(tmp_path / Z.TSV, (1766750000, 1766750000))                                    # 2025-12-26 — день файла пробы
    Z.main(['proba', str(tmp_path)])
    assert Z.main(['vypolnit', str(tmp_path)]) == 0
    assert b.dump == ['products_kopiya_1223']                                               # дамп копии — до записи
    p = b.pisali[0]
    assert p['tab'] == 'products_kopiya_1223' and p['nov'] == {'112923_1': (162.0, 87.0, 78.0)} and p['adresa'] == {'112923_1': KARTA} and p['osn'] == {'112923_1': OSN}
    assert p['istochnik'] == 'izgotovitel' and p['kto'] == R.KTO and p['kogda'] == '2025-12-26'


def test_vypolnit_bez_proby_ili_pri_izmenivshemsya_plane_stop(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, tmp_path)
    with pytest.raises(SystemExit, match='план изменился'):
        Z.main(['vypolnit', str(tmp_path)])                                                 # пробы не было
    Z.main(['proba', str(tmp_path)])
    (tmp_path / Z.TSV).write_text(HEAD + STROKA.replace('162×87×78\tявный', '165×87×78\tявный') + '\n', encoding='utf-8')     # число в таблице поменяли после пробы
    with pytest.raises(SystemExit, match='план изменился'):
        Z.main(['vypolnit', str(tmp_path)])
    assert b.pisali == [] and b.dump == []


def test_vypolnit_ne_pishet_esli_dump_ne_vyshel(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, tmp_path)
    Z.main(['proba', str(tmp_path)])

    def plohoj(papka, tab):
        raise SystemExit('pg_dump: нет доступа')
    monkeypatch.setattr(Z, 'dump_kopii', plohoj)
    with pytest.raises(SystemExit, match='pg_dump'):
        Z.main(['vypolnit', str(tmp_path)])
    assert b.pisali == []


def test_vypolnit_povtor_nichego_ne_menyaet(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, tmp_path, kop='112923_1\tscrape\t0')                             # после записи в копии bylo не пусто
    Z.main(['proba', str(tmp_path)])
    with pytest.raises(SystemExit, match='писать нечего'):
        Z.main(['vypolnit', str(tmp_path)])
    assert b.pisali == [] and 'уже записано 1' in (tmp_path / 'zapis-itogi.txt').read_text(encoding='utf-8')


def test_schet_ne_sovpal_oshibka(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, tmp_path)
    Z.main(['proba', str(tmp_path)])
    monkeypatch.setattr(K, 'dopisat', lambda *a, **kw: 0)
    with pytest.raises(SystemExit, match='записано 0, по плану 1'):
        Z.main(['vypolnit', str(tmp_path)])


@pytest.mark.parametrize('tab', ['products', 'public.products', 'catalog_ready'])
def test_tolko_kopiya(tab, tmp_path, monkeypatch):
    b = _Baza(monkeypatch, tmp_path)
    with pytest.raises(SystemExit, match='только в копию'):
        Z.main(['proba', str(tmp_path), '--tablica', tab])
    assert b.sql == [] and b.pisali == []


def test_otkat_tolko_po_spisku_iz_proby(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, tmp_path, tsv=STROKA + '\n112923_2\tДиван X\t100×90×80\tparam:3\t—\tконфликт: 1\t')
    assert Z.main(['otkat', str(tmp_path)]) == 0
    sql = [s for s in b.sql if s.startswith('begin;')][0]
    assert "'112923_1'" in sql and "'112923_2'" not in sql and 'bylo = null' in sql                  # конфликтный товар не трогаем


# ---------- перенос дивана в рабочий каталог ----------

def _ev_divan(checked='2026-12-26'):
    return K.evidence(162.0, 87.0, 78.0, KARTA, checked, OSN, 'izgotovitel')


def test_perenos_divana_param3_perenesti_i_evidence_so_ssylkoj():
    k = dict(w=162.0, d=87.0, h=78.0, ds='scrape', ev=_ev_divan())
    z = dict(w=162.0, d=87.0, h=78.0, ds='param:3', ev=None)
    bylo = {'w_cm': 162.0, 'd_cm': 87.0, 'h_cm': 78.0, 'dims_source': 'param:3', 'dims_evidence': None}
    assert P.reshenie_perenosa(k, z, bylo) == ('perenesti', 'размер производителя')           # размер тот же, но источник «фид» → становится «карточка производителя»
    ev = P.evidence_rabochej(k['ev'])
    assert all(ev[o]['istochnik'] == 'izgotovitel' and ev[o]['url'] == KARTA and ev[o]['checked'] == '2026-12-26' and 'производител' in ev[o]['basis'] for o in 'wdh')


def test_perenos_divana_posle_perenosa_uzhe():
    ev = P.evidence_rabochej(_ev_divan())
    k = dict(w=162.0, d=87.0, h=78.0, ds='scrape', ev=_ev_divan())
    assert P.reshenie_perenosa(k, dict(w=162.0, d=87.0, h=78.0, ds='scrape', ev=ev), None)[0] == 'uzhe'


def test_perenos_divana_nastoyashchij_razmer_magazina_ne_perezapisyvaem():
    k = dict(w=162.0, d=87.0, h=78.0, ds='scrape', ev=_ev_divan())
    s, p = P.reshenie_perenosa(k, dict(w=160.0, d=85.0, h=80.0, ds='scrape', ev=None), None)
    assert s == 'otkaz' and 'не перезаписываем' in p
    assert P.reshenie_perenosa(k, dict(w=100.0, d=85.0, h=80.0, ds='manual', ev=None), None)[0] == 'konflikt'


def test_perenos_divana_kataloh_izmenilsya_posle_kopii():
    k = dict(w=162.0, d=87.0, h=78.0, ds='scrape', ev=_ev_divan())
    bylo = {'w_cm': 162.0, 'd_cm': 87.0, 'h_cm': 78.0, 'dims_source': 'param:3', 'dims_evidence': None}
    assert P.reshenie_perenosa(k, dict(w=170.0, d=87.0, h=78.0, ds='param:3', ev=None), bylo)[0] == 'otkaz'
