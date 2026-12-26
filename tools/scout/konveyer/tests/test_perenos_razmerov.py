"""Z142 (26.12, владелец ❓392): перенос размеров производителя из копии в рабочий каталог теста — perenos_razmerov.py. Без базы: чистые функции и main с подставной базой."""
import json

import pytest

from tools.scout.konveyer import kopiya_razmerov as K
from tools.scout.konveyer import perenos_razmerov as P
from tools.scout.konveyer import razmer_izgotovitelya as R

URL = 'https://citilux.ru/store/cl402933/'


def _ev(url=URL, checked='2026-12-26', basis='габарит по карточке производителя: Высота 1640 мм', metka=False):
    ev = {o: {'raw': 1.0, 'unit': 'cm', 'source': 'page', 'basis': basis, 'url': url, 'checked': checked} for o in 'wdh'}
    if metka:
        for o in ev.values():
            o['istochnik'] = 'izgotovitel'
    return ev


K_ = dict(w=42.0, d=42.0, h=164.0, ds='scrape', ev=_ev())
BYLO = {'w_cm': None, 'd_cm': None, 'h_cm': 164.0, 'dims_source': 'prior:3', 'dims_evidence': None}


def _z(w=None, d=None, h=164.0, ds='prior:3', ev=None):
    return dict(w=w, d=d, h=h, ds=ds, ev=ev)


def test_perenesti_prior_s_nulevoj_osyu():
    assert P.reshenie_perenosa(K_, _z(), BYLO)[0] == 'perenesti'
    assert P.reshenie_perenosa(K_, _z(w=42.0, d=42.0), BYLO | {'w_cm': 42.0, 'd_cm': 42.0})[0] == 'perenesti'      # размер уже верный, но источник «приор» → делаем настоящим


def test_bez_istochnika_otkaz():
    for ev in (_ev(url=''), _ev(checked=''), _ev(basis='')):
        s, p = P.reshenie_perenosa(K_ | {'ev': ev}, _z(), BYLO)
        assert s == 'otkaz' and 'без источника' in p
    assert P.reshenie_perenosa(K_ | {'ev': None}, _z(), BYLO)[0] == 'otkaz'
    assert P.reshenie_perenosa(K_ | {'ev': {k: v for k, v in _ev().items() if k != 'h'}}, _z(), BYLO)[0] == 'otkaz'     # у одной оси источника нет


def test_nepolnyj_razmer_v_kopii_otkaz():
    assert P.reshenie_perenosa(K_ | {'w': 0.0}, _z(), BYLO)[0] == 'otkaz'
    assert P.reshenie_perenosa(K_ | {'h': None}, _z(), BYLO)[0] == 'otkaz'


def test_konflikt_bolshe_20_procentov_ne_perezapisyvaem():
    s, p = P.reshenie_perenosa(K_, _z(w=20.0, d=20.0, h=100.0, ds='manual'), BYLO)
    assert s == 'konflikt' and '%' in p and 'manual' in p
    s, p = P.reshenie_perenosa(K_, _z(w=42.0, d=42.0, h=100.0, ds='scrape'), BYLO)         # одна ось 39 % — достаточно
    assert s == 'konflikt'


def test_nastoyashchij_blizkij_ne_perezapisyvaem_i_ne_konflikt():
    s, p = P.reshenie_perenosa(K_, _z(w=40.0, d=40.0, h=160.0, ds='scrape'), BYLO)        # до 20 %: оставляем размер каталога
    assert s == 'otkaz' and 'не перезаписываем' in p
    assert P.reshenie_perenosa(K_, _z(w=40.0, d=40.0, h=160.0, ds='manual'), BYLO)[0] == 'otkaz'


def test_granica_20_procentov():
    assert P.raskhozhdenie((10, 10, 100), (12.5, 10, 100)) == pytest.approx(0.2)           # ровно 20 % — не конфликт
    s, _ = P.reshenie_perenosa(K_ | {'w': 50.0}, _z(w=40.0, d=42.0, h=164.0, ds='scrape'), BYLO)
    assert s == 'otkaz'
    s, _ = P.reshenie_perenosa(K_ | {'w': 50.1}, _z(w=40.0, d=42.0, h=164.0, ds='scrape'), BYLO)
    assert s == 'konflikt'
    assert P.raskhozhdenie((0, 0, 164), (42, 42, 164)) == 0                                   # нулевая ось — «нет оси», не расхождение


def test_kopiya_ustarela_katalog_izmenilsya_otkaz():
    s, p = P.reshenie_perenosa(K_, _z(h=150.0), BYLO)
    assert s == 'otkaz' and 'изменился после копии' in p
    assert P.reshenie_perenosa(K_, _z(ds='prior:4'), BYLO)[0] == 'otkaz'
    assert P.reshenie_perenosa(K_, _z(), None)[0] == 'otkaz'                                  # нет «было» — не знаем, что откатывать


def test_net_v_rabochem_otkaz():
    assert P.reshenie_perenosa(K_, None, BYLO) == ('otkaz', 'нет такого товара в рабочем каталоге')


def test_povtor_uzhe_perenesyonnoe_ne_trogaem():
    z = _z(w=42.0, d=42.0, h=164.0, ds='scrape', ev=_ev(metka=True))
    assert P.reshenie_perenosa(K_, z, BYLO) == ('uzhe', 'уже перенесено')
    assert P.reshenie_perenosa(K_, z | {'ev': _ev()}, BYLO)[0] == 'otkaz'                      # числа и scrape есть, метки нет: это не наш перенос — настоящий размер каталога
    assert P.reshenie_perenosa(K_, z | {'h': 100.0}, BYLO)[0] != 'uzhe'


def test_real_v_baze_dopusk():
    z = _z(w=42.0000001, d=41.97, h=164.0, ds='scrape', ev=_ev(metka=True))
    assert P.reshenie_perenosa(K_, z, BYLO)[0] == 'uzhe'                                       # real в базе: сравнение по допуску, не по равенству


def test_evidence_rabochej_metka_i_ostalnoe_cheloe():
    e = P.evidence_rabochej(_ev())
    assert set(e) == {'w', 'd', 'h'} and all(o['istochnik'] == 'izgotovitel' and o['url'] == URL and o['checked'] == '2026-12-26' for o in e.values())


def _plan(n=2):
    return [dict(msid=f'99272_{i}', k=K_ | {'ev': _ev(url=f'https://citilux.ru/store/cl{i}/')}, z=_z(w=0.0 if i else None)) for i in range(n)]


def test_sql_perenosa_odna_tranzakciya_s_ohranoj():
    s = P.sql_perenosa(_plan(3))
    assert s.startswith('do $$') and s.count('99272_') == 3 and '"istochnik": "izgotovitel"' in s
    assert 'products_kopiya' not in s and 'public.products p' in s                           # пишем в рабочую, читаем только значения
    assert 'if n <> 3' in s and 'raise exception' in s                                         # число изменённых строк = число плана, иначе откат всего
    assert 'abs(coalesce(p.w_cm,0) - v.ow) < 0.05' in s and "coalesce(p.dims_source,'') = v.ods" in s     # только та же прежняя строка
    assert "|| v.ev" in s and 'coalesce(p.dims_evidence' in s                                  # прочие ключи evidence остаются


def test_sql_perenosa_ekraniruet_kavychki():
    p = _plan(1)
    p[0]['msid'] = "99272_a'b"
    p[0]['k']['ev']['h']['basis'] = "Высота 1640 мм; 'кавычка'"
    s = P.sql_perenosa(p)
    assert "99272_a''b" in s and "''кавычка''" in s


def test_sql_otkata_tolko_nezmenennye():
    s = P.sql_otkata([P.otkat_zapis(p) for p in _plan(2)])
    assert s.startswith('update public.products p set') and 'abs(coalesce(p.w_cm,0) - v.w) < 0.05' in s and "coalesce(p.dims_source,'') = v.ds" in s
    assert "case when v.bev = 'null'::jsonb then null else v.bev end" in s                    # было NULL — вернём NULL, не json null
    assert 'nullif(v.bw,0)' in s


def test_plan_md5_zavisit_ot_razmera_i_ne_ot_poryadka():
    a, b = _plan(2)
    assert P.plan_md5([a, b]) == P.plan_md5([b, a])
    c = json.loads(json.dumps(b))
    c['k']['h'] = 165.0
    assert P.plan_md5([a, b]) != P.plan_md5([a, c])


def test_vybor_tolko_s_proizvoditelya_i_tolko_iz_kopii():
    s = P.sql_vybora('products_kopiya_1223')
    assert 'from products_kopiya_1223 k left join public.products p' in s and "'izgotovitel'" in s and 'производител' in s and 'k.bylo is not null' in s


# ---- main с подставной базой ----

class _Baza:
    def __init__(self, monkeypatch, rows, dump_ok=True):
        self.sql, self.dump = [], []
        monkeypatch.setattr(K, 'psql', self.psql)
        monkeypatch.setattr(P, 'dump_products', self._dump)
        self.rows, self.dump_ok = rows, dump_ok

    def psql(self, sql, tuples=True):
        self.sql.append(sql)
        if sql.startswith('select count'):
            return '0'
        return '\n'.join(json.dumps(r, ensure_ascii=False) for r in self.rows) if sql.startswith('select json_build_object') else ''

    def _dump(self, papka):
        self.dump.append(papka)
        if not self.dump_ok:
            raise SystemExit('pg_dump: нет места')
        return papka + '/products-do-perenosa.dump'


def _row(i=1, z=None, bylo=BYLO, k=K_):
    return dict(msid=f'99272_{i}', name='Торшер Citilux CL402933', rol='торшер', k=k, z=_z() if z is None else z, bylo=bylo)


def _pisali(b):
    return [s for s in b.sql if s.startswith('do $$') or s.startswith('begin;') or s.startswith('update')]


def test_proba_nichego_ne_pishet_i_pishet_otchet(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, [_row(1), _row(2, z=_z(w=20.0, d=20.0, h=100.0, ds='manual')), _row(3, k=K_ | {'ev': _ev(url='')})])
    assert P.main(['proba', str(tmp_path)]) == 0
    assert _pisali(b) == [] and b.dump == []
    itog = (tmp_path / 'perenos-proba.txt').read_text(encoding='utf-8')
    assert 'перенести = 1' in itog and 'конфликт (не перезаписываем) = 1' in itog and 'отказ = 1' in itog and 'без источника' in itog
    assert 'msid' in (tmp_path / 'perenos-proba.tsv').read_text(encoding='utf-8') and (tmp_path / 'perenos-plan.md5').exists()


def test_vypolnit_bez_proby_ne_pishet(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, [_row(1)])
    with pytest.raises(SystemExit, match='сначала proba'):
        P.main(['vypolnit', str(tmp_path)])
    assert _pisali(b) == [] and b.dump == []


def test_vypolnit_snachala_dump_potom_zapis_i_otkat_fajl(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, [_row(1), _row(2)])
    P.main(['proba', str(tmp_path)])
    assert P.main(['vypolnit', str(tmp_path)]) == 0
    assert b.dump == [str(tmp_path)]
    assert len(_pisali(b)) == 1 and b.sql.index(_pisali(b)[0]) > 0
    otkat = json.load(open(tmp_path / 'perenos-otkat.json', encoding='utf-8'))
    assert [r['msid'] for r in otkat] == ['99272_1', '99272_2'] and otkat[0]['bylo']['h'] == 164.0 and otkat[0]['stalo']['ds'] == 'scrape'


def test_dump_ne_vyshel_zapisi_net(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, [_row(1)], dump_ok=False)
    P.main(['proba', str(tmp_path)])
    with pytest.raises(SystemExit, match='pg_dump'):
        P.main(['vypolnit', str(tmp_path)])
    assert _pisali(b) == [] and not (tmp_path / 'perenos-otkat.json').exists()


def test_plan_izmenilsya_s_proby_ne_pishem(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, [_row(1)])
    P.main(['proba', str(tmp_path)])
    b.rows = [_row(1), _row(2)]
    with pytest.raises(SystemExit, match='план изменился'):
        P.main(['vypolnit', str(tmp_path)])
    assert _pisali(b) == [] and b.dump == []


def test_povtornyj_vypolnit_nichego_ne_menyaet(tmp_path, monkeypatch):
    uzhe = _z(w=42.0, d=42.0, h=164.0, ds='scrape', ev=_ev(metka=True))
    b = _Baza(monkeypatch, [_row(1, z=uzhe), _row(2, z=uzhe)])
    P.main(['proba', str(tmp_path)])
    assert P.main(['vypolnit', str(tmp_path)]) == 0
    assert _pisali(b) == [] and b.dump == []                                                  # нечего переносить — ни дампа, ни записи


@pytest.mark.parametrize('iz', ['products', 'public.products', 'catalog_ready', 'products_kopiya'])
def test_istochnik_tolko_kopiya(tmp_path, monkeypatch, iz):
    b = _Baza(monkeypatch, [_row(1)])
    with pytest.raises(SystemExit, match='только копия'):
        P.main(['proba', str(tmp_path), '--iz', iz])
    assert b.sql == []


def test_otkat_vypolnyaetsya_iz_fajla(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, [_row(1)])
    P.main(['proba', str(tmp_path)])
    P.main(['vypolnit', str(tmp_path)])
    b.sql.clear()
    assert P.main(['otkat', str(tmp_path)]) == 0
    assert any(s.startswith('begin;\nupdate public.products p set') for s in b.sql)


def test_kontejner_tolko_dev():
    assert P.KONTEJNER == 'remlab-devdb' and K.psql.__module__ == K.__name__               # прод недостижим: тот же канал, что у всех шагов копии
