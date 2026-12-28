"""Z166-n1 (28.12, Z131): `zadacha import` закрыл Z131 как «сделано до журнала», хотя журнал открыл её возвратом после закрытия (ВОЗВРАТ, ХОД, ОСВОБОДИЛ → ОЧЕРЕДЬ),
а в реестре осталось 100 % и «кто» = «закрыто (журнал задач)». Теперь: история работы/закрытия в журнале и круговое основание — отказ; в спорные; строка сверки «реестр отстал»."""
import os
import sys
from datetime import datetime, timezone

import pytest

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(TESTS, '..', '..', 'direktor'), os.path.join(TESTS, '..', '..', 'direktor', 'ad2')]
import sverka_ucheta as su  # noqa: E402
import zhurnal_zadach as ZZ  # noqa: E402

DT = 'KLYUCH-DIREKTORA'
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def d(tmp_path):
    dd = str(tmp_path / 'zz')
    ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), dd, NOW)
    return dd


def reestr(tmp_path, *stroki):
    p = tmp_path / 'zadachi.tsv'
    p.write_text('# реестр\n' + ''.join(f'{z}\tРаздел\tсуть {z}\t{pct}\t{kto_}\t7000\t~/remlab-logs/{z}\n' for z, pct, kto_ in stroki), encoding='utf-8')
    return str(p)


def st(d, z):
    return ZZ.sostoyanie(d)[0]['z'][z]


def v(d, z):
    return st(d, z)['ver']


def test_import_ne_zakryvaet_zadachu_s_istoriej_raboty(d, tmp_path):
    """Была работа (НАЗНАЧЕНА → ПРИНЯЛ → ОСВОБОДИЛ → ОЧЕРЕДЬ) — это не «сделано до журнала»: отказ, в спорные."""
    b = tmp_path / 'b.md'
    b.write_text('бриф', encoding='utf-8')
    ZZ.vypolnit('novaya', dict(Z='Z131', dt=DT, ver=0, id='n131', tekst='Тест'), d, NOW)
    ZZ.vypolnit('ochered', dict(Z='Z131', dt=DT, ver=v(d, 'Z131'), id='o131'), d, NOW)
    o = ZZ.vypolnit('naznacheno', dict(Z='Z131', dt=DT, ver=v(d, 'Z131'), id='nz131', okno='algor/a6', brief=str(b)), d, NOW)
    ZZ.vypolnit('prinyal', dict(Z='Z131', id='pr131', poruchenie=o['poruchenie'], nz=ZZ.nz_dlya(DT, o['poruchenie']), otpechatok=o['otpechatok'][:16], kto='a6'), d, NOW)
    ZZ.vypolnit('osvobodil', dict(Z='Z131', dt=DT, ver=v(d, 'Z131'), id='os131', prover_do='2026-12-28T16:00Z', tekst='п.2 после выкладки'), d, NOW)
    assert st(d, 'Z131')['status'] == 'OCHERED' and st(d, 'Z131')['rabota'] >= 3
    r = ZZ.import_tsv(reestr(tmp_path, ('Z131', 100, 'сделано в main: 2331c97d3')), dict(dt=DT, kto='д'), d, NOW)
    assert r['zakryto'] == [] and st(d, 'Z131')['status'] == 'OCHERED' and not st(d, 'Z131')['zakryt_importom']
    sp = [x for x in r['spornye'] if x['Z'] == 'Z131']
    assert len(sp) == 1 and 'реестр отстал' in sp[0]['chto'] and 'импортом не закрыта' in sp[0]['chto']                 # одна строка, без дубля «100 % … не закрыта»
    with pytest.raises(ZZ.Otkaz, match='уже есть работа или закрытие'):
        ZZ.vypolnit('import_zakryt', dict(Z='Z131', dt=DT, ver=v(d, 'Z131'), id='zz131', tekst='в реестре 100 %: сделано в main'), d, NOW)


def test_import_krugovoe_osnovanie_otkaz(d, tmp_path):
    """«кто» = «закрыто (журнал задач)» — эхо самого журнала: без настоящего основания не закрываем (даже без истории)."""
    ZZ.vypolnit('import_novaya', dict(Z='Z60', dt=DT, ver=0, id='i60', tekst='импорт из zadachi.tsv'), d, NOW)
    ZZ.vypolnit('ochered', dict(Z='Z60', dt=DT, ver=1, id='o60'), d, NOW)
    r = ZZ.import_tsv(reestr(tmp_path, ('Z60', 100, 'закрыто (журнал задач)')), dict(dt=DT, kto='д'), d, NOW)
    assert r['zakryto'] == [] and st(d, 'Z60')['status'] == 'OCHERED'
    assert any(x['Z'] == 'Z60' and 'основание круговое' in x['chto'] for x in r['spornye'])


def test_import_po_prezhnemu_zakryvaet_nastoyashchee_sdelannoe(d, tmp_path):
    """Старое правило цело: ОЧЕРЕДЬ без работы и настоящее «кто» — ЗАКРЫТ импортом."""
    ZZ.vypolnit('import_novaya', dict(Z='Z137', dt=DT, ver=0, id='i137', tekst='импорт из zadachi.tsv'), d, NOW)
    ZZ.vypolnit('ochered', dict(Z='Z137', dt=DT, ver=1, id='o137'), d, NOW)
    r = ZZ.import_tsv(reestr(tmp_path, ('Z137', 100, '27.12 11:50 в main (420c6fb59)')), dict(dt=DT, kto='д'), d, NOW)
    assert r['zakryto'] == ['Z137'] and st(d, 'Z137')['status'] == 'ZAKRYT' and st(d, 'Z137')['rabota'] == 0 and ZZ.proverit(d) == []


def test_zakrytuyu_ranshe_vozvrat_i_import(d, tmp_path):
    """Закрыта импортом → открыта заново (novaya) → ОЧЕРЕДЬ: второй раз по реестру не закрывается (zakryta_ranshe)."""
    ZZ.vypolnit('import_novaya', dict(Z='Z70', dt=DT, ver=0, id='i70', tekst='импорт из zadachi.tsv'), d, NOW)
    ZZ.vypolnit('import_zakryt', dict(Z='Z70', dt=DT, ver=1, id='iz70', tekst='в реестре 100 %: в main'), d, NOW)
    ZZ.vypolnit('novaya', dict(Z='Z70', dt=DT, ver=v(d, 'Z70'), id='n70', tekst='снова открыта'), d, NOW)
    ZZ.vypolnit('ochered', dict(Z='Z70', dt=DT, ver=v(d, 'Z70'), id='o70'), d, NOW)
    assert st(d, 'Z70')['zakryta_ranshe'] and st(d, 'Z70')['rabota'] == 0
    r = ZZ.import_tsv(reestr(tmp_path, ('Z70', 100, 'в main')), dict(dt=DT, kto='д'), d, NOW)
    assert r['zakryto'] == [] and any(x['Z'] == 'Z70' for x in r['spornye'])


def test_sverka_reestr_otstal_stroka(d, tmp_path):
    """Сверка: 100 % в реестре, в журнале ОЧЕРЕДЬ с историей (или открыта после закрытия) — «реестр отстал», не «в журнале не закрыты»; обычная 100 % без истории — по-старому."""
    b = tmp_path / 'b.md'
    b.write_text('бриф', encoding='utf-8')
    ZZ.vypolnit('novaya', dict(Z='Z131', dt=DT, ver=0, id='n131', tekst='Тест'), d, NOW)
    o = ZZ.vypolnit('naznacheno', dict(Z='Z131', dt=DT, ver=1, id='nz131', okno='algor/a6', brief=str(b)), d, NOW)
    ZZ.vypolnit('prinyal', dict(Z='Z131', id='pr131', poruchenie=o['poruchenie'], nz=ZZ.nz_dlya(DT, o['poruchenie']), otpechatok=o['otpechatok'][:16], kto='a6'), d, NOW)
    ZZ.vypolnit('osvobodil', dict(Z='Z131', dt=DT, ver=v(d, 'Z131'), id='os131', prover_do='2026-12-28T16:00Z'), d, NOW)
    ZZ.vypolnit('novaya', dict(Z='Z9', dt=DT, ver=0, id='n9', tekst='обычная'), d, NOW)
    ZZ.vypolnit('ochered', dict(Z='Z9', dt=DT, ver=1, id='o9'), d, NOW)
    # закрыта и снова открыта возвратом
    ZZ.vypolnit('novaya', dict(Z='Z80', dt=DT, ver=0, id='n80', tekst='была закрыта'), d, NOW)
    ZZ.vypolnit('import_zakryt', dict(Z='Z80', dt=DT, ver=1, id='iz80', tekst='в реестре 100 %: в main'), d, NOW)
    ZZ.vypolnit('novaya', dict(Z='Z80', dt=DT, ver=v(d, 'Z80'), id='n80b', tekst='открыта снова'), d, NOW)
    text = open(reestr(tmp_path, ('Z131', 100, 'закрыто (журнал задач)'), ('Z9', 100, 'в main 123456789'), ('Z80', 100, 'в main')), encoding='utf-8').read()
    itog = su.sverit(text, ZZ.sostoyanie(d)[0])
    assert itog['reestr_otstal'] == ['Z80', 'Z131'] and itog['sto_v_reestre'] == ['Z9']
    stroki = su.stroki(itog)
    assert any('реестр отстал' in s and 'Z80, Z131' in s and 'zadachi-zerkalo' in s for s in stroki)
    assert any('в журнале не закрыты: Z9' in s for s in stroki) and not any('Z131' in s and 'не закрыты' in s for s in stroki)


def test_stroki_bez_klyucha_reestr_otstal_v_staryh_itogah():
    """Итог сверки, сохранённый прежним кодом (без ключа reestr_otstal), строки не роняет."""
    itog = dict(otkrytyh_v_reestre=1, net_v_zhurnale=[], bez_statusa=[], zakryta_v_zhurnale=[], sto_v_reestre=['Z1'], net_v_reestre=[], oshibki_reestra=[])
    assert su.stroki(itog) == ['❗ учёт: 100 % в реестре, в журнале не закрыты: Z1']
