"""Вход журнала задач (план v2.2 § 2, § 9.1): сверка строк владельца с журналом в обе стороны, закрытие по полному ключу, пороги. Сети нет: ssh подставляется."""
import io
import json
import os
import shlex
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor'))
import kto as KTO  # noqa: E402
import zhurnal_vhod as V  # noqa: E402
import zhurnal_zadach as ZZ  # noqa: E402

NOW = datetime(2026, 12, 24, 1, 0, tzinfo=timezone.utc)
S_TS = '2026-12-23T20:00:00Z'
DT = 'KLYUCH'
MASH = {m: KTO.Mashina(f'u@{m}', '0.0.0.0', f'{m}:tg') for m in ('pakardev', 'common', 'algor')}


def msg(bot, i, ts, nachalo='слово'):
    return dict(t='msg', bot=bot, id=i, ts=ts, nachalo=nachalo)


def zk(bot, i, ts, adres):
    return dict(t='zakryt', bot=bot, id=i, ts=ts, adres=adres)


class Set:
    """Три машины с журналами владельца; ssh-команды разбираются по тексту."""

    def __init__(self, **zhurnaly):
        self.j = {m: list(zhurnaly.get(m, [])) for m in MASH}
        self.upavshie = set()
        self.oshibka = set()                  # машины, на которых сам запуск ssh бросает OSError
        self.zakryt_padaet = False            # команда zakryt отвечает отказом (старая копия скрипта без «задача Zn»)
        self.zvano = []

    def __call__(self, cmd, **kw):
        host, sh = cmd[-2].split('@')[1], cmd[-1]
        self.zvano.append((host, sh))
        r = type('R', (), {})()
        r.stderr, r.stdout, r.returncode = '', '', 0
        if host in self.upavshie:
            r.returncode, r.stderr = 255, 'ssh: connect timed out'
            return r
        if sh.startswith('tail -c'):
            if host in self.oshibka:
                raise OSError('ssh не найден')
            r.stdout = ''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in self.j[host])
        elif self.zakryt_padaet:
            r.returncode, r.stderr = 2, 'адрес закрытия: …'
        else:
            a = shlex.split(sh)
            assert a[0].endswith('zhurnal-vladeltsa') and a[1] == '--bot' and a[3] == 'zakryt', sh
            self.j[host].append(zk(a[2], int(a[4]), '2026-12-24T00:59:00Z', a[5]))
        return r


def sost(tmp_path, *komandy):
    d = str(tmp_path / 'zz')
    ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), d, NOW)
    for cmd, a in komandy:
        ZZ.vypolnit(cmd, dict(dt=DT, **a), d, NOW)
    return ZZ.sostoyanie(d)[0]


def test_razobrat_tg():
    assert V.razobrat_tg('common/tg-remlab/5086/2') == ('common', 'tg-remlab', 5086, 2)
    for plohoj in ('5086', 'common/tg-remlab/5086', 'common/tg-remlab/x/1', ''):
        with pytest.raises(ValueError):
            V.razobrat_tg(plohoj)


def test_zakryt_vhod_komanda_i_otkaz():
    s = Set(common=[msg('tg-remlab', 5086, '2026-12-23T21:00:00Z')])
    assert V.zakryt_vhod('common/tg-remlab/5086/1', 'задача Z1', s, MASH) == ''
    host, sh = s.zvano[0]
    assert host == 'common' and '--bot tg-remlab zakryt 5086' in sh and shlex.split(sh)[-3:] == ['задача Z1', '--rev', '1']       # закрывается именно та редакция, что видел директор
    s.upavshie.add('common')
    assert 'код 255' in V.zakryt_vhod('common/tg-remlab/5086/1', 'задача Z1', s, MASH)
    assert V.zakryt_vhod('нет-такого', 'задача Z1', s, MASH).startswith('ValueError')
    assert V.zakryt_vhod('nomashiny/tg-remlab/1/1', 'задача Z1', s, MASH).startswith('KeyError')


def test_svernut_vladeltsa():
    t = '{"t":"msg","bot":"b","id":1,"ts":"2026-12-24T00:00:00Z","nachalo":"а"}\nмусор\n{"t":"zakryt","bot":"b","id":1,"ts":"2026-12-24T00:10:00Z","adres":"задача Z1"}\n' \
        '{"t":"msg","bot":"b","id":2,"ts":"2026-12-24T00:20:00Z","nachalo":"(voice message)"}\n{"t":"tekst","bot":"b","id":2,"nachalo":"расшифровка"}\n{"t":"zakryt","bot":"b","id":99,"adres":"x"}\n'
    r = V.svernut_vladeltsa(t)
    assert r[('b', 1)]['adres'] == 'задача Z1' and r[('b', 2)]['nachalo'] == 'расшифровка' and r[('b', 2)]['adres'] is None and ('b', 99) not in r


def test_sverka_zakryvaet_zapisannoe_i_ne_trogaet_chuzhoe(tmp_path):
    st = sost(tmp_path, ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача', tg='common/tg-remlab/5086/1')),
              ('ne_zadacha', dict(id='b', tg='common/tg-remlab/5087/1', tekst='вопрос про время, задачи нет')))
    s = Set(common=[msg('tg-remlab', 5086, '2026-12-23T21:00:00Z'), msg('tg-remlab', 5087, '2026-12-23T21:05:00Z'), msg('tg-remlab', 5088, '2026-12-23T21:10:00Z')])
    r = V.primenit(st, S_TS, NOW, run=s, mashiny=MASH)
    assert sorted(r['zakryto']) == ['common/tg-remlab/5086/1', 'common/tg-remlab/5087/1'] and r['ne_zakryto'] == []
    zak = {e['id']: e['adres'] for e in s.j['common'] if e['t'] == 'zakryt'}
    assert zak == {5086: 'задача Z1', 5087: 'разобрано вопрос про время, задачи нет'}
    assert 5088 not in zak                                                                # без решения — не закрывается
    assert [x['klyuch'] for x in r['sverka']['ne_razobrano']] == ['common/tg-remlab/5088']   # решённые (задача / не-задача) в «неразобранных» не числятся
    r2 = V.primenit(st, S_TS, NOW, run=s, mashiny=MASH)                                   # второй проход — закрывать уже нечего
    assert r2['zakryto'] == [] and [x['klyuch'] for x in r2['sverka']['ne_razobrano']] == ['common/tg-remlab/5088']


def test_prohod_bez_zakrytiya_ne_zakryvaet_i_otkaz_zapominaetsya(tmp_path):
    st = sost(tmp_path, ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача', tg='common/tg-remlab/5086/1')))
    s = Set(common=[msg('tg-remlab', 5086, '2026-12-23T21:00:00Z')])
    r = V.primenit(st, S_TS, NOW, nuzhno_zakryt=False, run=s, mashiny=MASH)
    assert r['sverka']['zakryt'] == [('common/tg-remlab/5086/1', 'задача Z1')] and r['zakryto'] == [] and all(sh.startswith('tail') for _, sh in s.zvano)
    s.zakryt_padaet = True                                                                # старая копия zhurnal-vladeltsa не знает «задача Zn»
    r = V.primenit(st, S_TS, NOW, run=s, mashiny=MASH)
    assert r['zakryto'] == [] and r['ne_zakryto'] == [('common/tg-remlab/5086/1', 'код 2: адрес закрытия: …')]


def test_oshibka_zapuska_ssh_ne_roni_prohod(tmp_path):
    st = sost(tmp_path)
    s = Set(common=[msg('tg-remlab', 1, '2026-12-24T00:30:00Z')], algor=[msg('tg-remlab', 2, '2026-12-24T00:30:00Z')])
    s.oshibka.add('common')
    r = V.primenit(st, S_TS, NOW, run=s, mashiny=MASH)
    assert list(r['nedostupno']) == ['common'] and [x['klyuch'] for x in r['sverka']['ne_razobrano']] == ['algor/tg-remlab/2']


def test_sverka_ne_zakryla_mashina_ne_otvechaet(tmp_path):
    st = sost(tmp_path, ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача', tg='algor/tg-remlab/7/1')))
    s = Set(algor=[msg('tg-remlab', 7, '2026-12-23T21:00:00Z')])
    s.upavshie.add('algor')
    r = V.primenit(st, S_TS, NOW, run=s, mashiny=MASH)
    assert r['zakryto'] == [] and 'algor' in r['nedostupno'] and r['sverka']['rashozhdeniya'] == []   # недоступная машина — вывода «нет» не делаем
    s.upavshie.clear()
    assert V.primenit(st, S_TS, NOW, run=s, mashiny=MASH)['zakryto'] == ['algor/tg-remlab/7/1']


def test_sverka_zakryto_na_cuzhoe_i_razobrano_bez_ne_zadachi(tmp_path):
    st = sost(tmp_path, ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача', tg='common/tg-remlab/5086/1')),
              ('novaya', dict(Z='Z2', id='b', ver=0, tekst='вторая')),
              ('ne_zadacha', dict(id='c', tg='common/tg-remlab/5090/1', tekst='это вопрос без действия')),
              ('privyazat', dict(Z='Z1', id='d', ver=1, tg='common/tg-remlab/5093/1')),
              ('privyazat', dict(Z='Z2', id='e', ver=1, tg='common/tg-remlab/5094/1')))
    s = Set(common=[msg('tg-remlab', 5086, '2026-12-23T21:00:00Z'), zk('tg-remlab', 5086, '2026-12-23T21:01:00Z', 'задача Z1'),         # верно
                    msg('tg-remlab', 5087, '2026-12-23T21:00:00Z'), zk('tg-remlab', 5087, '2026-12-23T21:01:00Z', 'задача Z2'),         # у Z2 этого TG нет
                    msg('tg-remlab', 5088, '2026-12-23T21:00:00Z'), zk('tg-remlab', 5088, '2026-12-23T21:01:00Z', 'задача Z77'),        # Z77 нет вовсе
                    msg('tg-remlab', 5089, '2026-12-23T21:00:00Z'), zk('tg-remlab', 5089, '2026-12-23T21:01:00Z', 'разобрано просто так, без записи'),
                    msg('tg-remlab', 5090, '2026-12-23T21:00:00Z'), zk('tg-remlab', 5090, '2026-12-23T21:01:00Z', 'разобрано это вопрос без действия'),   # есть НЕ-ЗАДАЧА
                    msg('tg-remlab', 5091, '2026-12-01T21:00:00Z'), zk('tg-remlab', 5091, '2026-12-01T21:01:00Z', 'разобрано до начала журнала задач'),   # историческое
                    msg('tg-remlab', 5092, '2026-12-01T21:00:00Z'), zk('tg-remlab', 5092, '2026-12-01T21:01:00Z', 'задача Z5'),
                    msg('tg-remlab', 5093, '2026-12-23T21:00:00Z'), zk('tg-remlab', 5093, '2026-12-23T21:01:00Z', 'задача Z2'),         # TG привязан к Z1, а закрыто «Z2»
                    msg('tg-remlab', 5094, '2026-12-23T21:00:00Z'), zk('tg-remlab', 5094, '2026-12-23T21:01:00Z', 'разобрано не задача, и всё')])   # TG привязан к Z2 (задача), закрыто «разобрано»
    r = V.primenit(st, S_TS, NOW, nuzhno_zakryt=False, run=s, mashiny=MASH)
    got = sorted((x['vid'], x['klyuch']) for x in r['sverka']['rashozhdeniya'])
    assert got == [('adres_bez_zapisi', 'common/tg-remlab/5087'), ('adres_bez_zapisi', 'common/tg-remlab/5088'), ('adres_bez_zapisi', 'common/tg-remlab/5093'),
                   ('razobrano_bez_ne_zadachi', 'common/tg-remlab/5089'), ('razobrano_bez_ne_zadachi', 'common/tg-remlab/5094')]


def test_sverka_otmenena_po_slovu_vladeltsa_razobrano_zakonno(tmp_path):
    st = sost(tmp_path, ('novaya', dict(Z='Z1', id='a', ver=0, tekst='задача')),
              ('otmenena', dict(Z='Z1', id='b', ver=1, tg='common/tg-remlab/5095/1')),
              ('novaya', dict(Z='Z2', id='c', ver=0, tekst='вторая', tg='common/tg-remlab/5096/1')))
    s = Set(common=[msg('tg-remlab', 5095, '2026-12-23T21:00:00Z'), zk('tg-remlab', 5095, '2026-12-23T21:01:00Z', 'разобрано отменена по слову владельца'),     # ОТМЕНЕНА с этим TG
                    msg('tg-remlab', 5096, '2026-12-23T21:00:00Z'), zk('tg-remlab', 5096, '2026-12-23T21:01:00Z', 'разобрано отменена по слову владельца')])   # у живой Z2 отмены нет
    r = V.primenit(st, S_TS, NOW, nuzhno_zakryt=False, run=s, mashiny=MASH)
    assert [(x['vid'], x['klyuch']) for x in r['sverka']['rashozhdeniya']] == [('razobrano_bez_ne_zadachi', 'common/tg-remlab/5096')]


def test_sverka_ne_razobrano_tolko_posle_starta_zhurnala(tmp_path):
    st = sost(tmp_path)
    s = Set(common=[msg('tg-remlab', 1, '2026-12-23T19:00:00Z'), msg('tg-remlab', 2, '2026-12-24T00:30:00Z', 'новое слово'), msg('tg-remlab', 3, '2026-11-01T00:00:00Z')])
    r = V.primenit(st, S_TS, NOW, run=s, mashiny=MASH)
    assert r['sverka']['ne_razobrano'] == [dict(klyuch='common/tg-remlab/2', vozrast_min=30, nachalo='новое слово')]     # без срока давности, но только после запуска журнала


def test_porog_vhoda():
    assert [V.porog_vhoda(m) for m in (0, 4, 5, 9, 10, 19, 20, 79, 80, 139, 140, 5000)] == [None, None, 5, 5, 10, 10, 20, 20, 80, 80, 140, 5000]


def test_zadacha_zakryvaet_stroku_posle_zapisi(tmp_path, capsys):
    d = str(tmp_path / 'zz')
    ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), d, NOW)
    zvano = []
    ok = lambda tg, adres: zvano.append((tg, adres)) or ''   # noqa: E731
    assert ZZ.main(['novaya', 'Z1', 'проба', '--dt', DT, '--id', 'a', '--ver', '0', '--tg', 'common/tg-remlab/5086/1'], d=d, now=NOW, vhod=ok) == 0
    assert json.loads(capsys.readouterr().out)['vhod'] == 'строка владельца закрыта' and zvano == [('common/tg-remlab/5086/1', 'задача Z1')]
    bad = lambda tg, adres: 'ssh упал'   # noqa: E731
    assert ZZ.main(['ne-zadacha', 'вопрос про время без задачи', '--dt', DT, '--id', 'b', '--tg', 'common/tg-remlab/5087/1'], d=d, now=NOW, vhod=bad) == 0
    assert 'НЕ закрыта (ssh упал)' in json.loads(capsys.readouterr().out)['vhod']
    assert ZZ.main(['ne-zadacha', 'вопрос про время без задачи', '--dt', DT, '--id', 'b', '--tg', 'common/tg-remlab/5087/1'], d=d, now=NOW, vhod=ok) == 0    # повтор того же ID: событие не дублируется, закрытие повторяется
    o = json.loads(capsys.readouterr().out)
    assert o['povtor'] and o['vhod'] == 'строка владельца закрыта' and zvano[-1] == ('common/tg-remlab/5087/1', 'разобрано вопрос про время без задачи')
    assert len(ZZ.chitat(d)[0]) == 3
    assert ZZ.main(['otmenena', 'Z1', '--dt', DT, '--id', 'c', '--ver', '1', '--tg', 'common/tg-remlab/5099/1'], d=d, now=NOW, vhod=ok) == 0
    assert zvano[-1][0] == 'common/tg-remlab/5099/1' and zvano[-1][1].startswith('разобрано ') and len(zvano[-1][1]) >= 20
    capsys.readouterr()
    ZZ.main(['novaya', 'Z2', 'без TG', '--dt', DT, '--id', 'd', '--ver', '0'], d=d, now=NOW, vhod=ok)           # без --tg строка не трогается
    assert 'vhod' not in json.loads(capsys.readouterr().out) and len(zvano) == 3


def test_zadacha_обрыв_закрытия_не_молчит_и_повтор_закрывает(tmp_path, capsys):
    d = str(tmp_path / 'zz')
    ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), d, NOW)
    def padaet(tg, adres):
        raise RuntimeError('ssh оборвался')
    a = ['novaya', 'Z1', 'проба', '--dt', DT, '--id', 'a', '--ver', '0', '--tg', 'common/tg-remlab/5086/1']
    assert ZZ.main(a, d=d, now=NOW, vhod=padaet) == 0                                            # решение записано; исключение закрытия не роняет команду без вывода
    o = capsys.readouterr()
    assert 'НЕ закрыта (RuntimeError: ssh оборвался)' in json.loads(o.out)['vhod'] and 'тот же --id' in json.loads(o.out)['vhod']
    assert '❗' in o.err and 'не закрыта' in o.err and 'Z1' in o.err
    assert len(ZZ.chitat(d)[0]) == 2
    zvano = []
    assert ZZ.main(a, d=d, now=NOW, vhod=lambda tg, ad: zvano.append((tg, ad)) or '') == 0       # повтор той же командой: событие не дублируется, строка закрывается
    r = json.loads(capsys.readouterr().out)
    assert r['povtor'] and r['vhod'] == 'строка владельца закрыта' and zvano == [('common/tg-remlab/5086/1', 'задача Z1')] and len(ZZ.chitat(d)[0]) == 2
    ok = ZZ.main(a, d=d, now=NOW, vhod=lambda tg, ad: 'ssh упал')                                # причина без исключения — тоже вслух
    assert ok == 0 and '❗' in capsys.readouterr().err


def test_zadacha_vhod_sverka_cli(tmp_path, capsys):
    d = str(tmp_path / 'zz')
    ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), d, NOW)
    ZZ.vypolnit('novaya', dict(dt=DT, Z='Z1', id='a', ver=0, tekst='проба', tg='common/tg-remlab/5086/1'), d, NOW + timedelta(hours=1))
    got = []
    assert ZZ.main(['vhod-sverka', '--dt', DT], d=d, now=NOW, vhod_primenit=lambda st, s_ts, now: got.append((sorted(st['z']), s_ts)) or dict(ok=1)) == 0
    assert got == [(['Z1'], '2026-12-24T01:00:00Z')] and json.loads(capsys.readouterr().out) == dict(ok=1)
    assert ZZ.main(['vhod-sverka', '--dt', 'нет'], d=d, now=NOW, vhod_primenit=lambda *a: dict()) == 2


def test_zakryt_vhod_staraya_komanda_bez_rev_tolko_dlya_slova_bez_pravok():
    zv = []

    def staraya(cmd, **kw):
        zv.append(cmd[-1])
        r = type('R', (), {})()
        r.returncode, r.stdout, r.stderr = (2, '', 'zhurnal-vladeltsa: error: unrecognized arguments: --rev 0') if '--rev' in cmd[-1] else (0, '', '')
        return r
    assert V.zakryt_vhod('common/tg-remlab/5086/0', 'задача Z1', staraya, MASH) == ''
    assert len(zv) == 2 and '--rev' in zv[0] and '--rev' not in zv[1]                                  # слово без правок: повтор старой командой
    zv.clear()
    assert 'unrecognized' in V.zakryt_vhod('common/tg-remlab/5086/2', 'задача Z1', staraya, MASH) and len(zv) == 1                  # правка (ред. 2): старой командой не закрываем — она закрыла бы последнюю редакцию вслепую


def test_zakryt_vhod_prishla_pravka_komanda_otkazyvaet():
    def novaya(cmd, **kw):
        r = type('R', (), {})()
        r.returncode, r.stdout, r.stderr = 3, '', 'пришла правка (ред. 2): перечитай'
        return r
    assert 'код 3' in V.zakryt_vhod('common/tg-remlab/5086/1', 'задача Z1', novaya, MASH) and 'перечитай' in V.zakryt_vhod('common/tg-remlab/5086/1', 'задача Z1', novaya, MASH)


def test_sverka_privyazano_k_zadache_zakryto_zadacha_Zn_trevogi_net_a_razobrano_est(tmp_path):
    """25.12, тревога E613db (5410 к Z113): строку, привязанную к задаче, закрывали «разобрано …» — адреса «задача Zn» не было. С адресом — тревоги нет."""
    st = sost(tmp_path, ('novaya', dict(Z='Z113', id='a', ver=0, tekst='задача', tg='common/tg-remlab/5410/1')),
              ('novaya', dict(Z='Z114', id='b', ver=0, tekst='вторая', tg='common/tg-remlab/5411/1')))
    s = Set(common=[msg('tg-remlab', 5410, '2026-12-23T21:00:00Z'), zk('tg-remlab', 5410, '2026-12-23T21:01:00Z', 'задача Z113'),
                    msg('tg-remlab', 5411, '2026-12-23T21:00:00Z'), zk('tg-remlab', 5411, '2026-12-23T21:01:00Z', 'разобрано привязано к задаче, закрыто словом')])
    r = V.primenit(st, S_TS, NOW, nuzhno_zakryt=False, run=s, mashiny=MASH)
    assert [(x['vid'], x['klyuch']) for x in r['sverka']['rashozhdeniya']] == [('razobrano_bez_ne_zadachi', 'common/tg-remlab/5411')]
