"""Мост hod.txt → ХОД журнала задач (`tools/direktor/most_hod.py`, очередь 2, 8.1 плана Astra-2): папка с Z и 3 строками → 3 ХОД; без Z → 0 ХОД и «нет Z»; повтор → 0 дублей.
Запуск: `python -m pytest tools/ops/tests/test_most_hod.py -q -p no:cacheprovider`."""
import io
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', '..', 'direktor')]
import zhurnal_zadach as ZZ  # noqa: E402
import most_hod as MH  # noqa: E402

DT = 'KLYUCH-DIREKTORA'
T0 = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc)


class S:
    def __init__(self, tmp):
        self.tmp = tmp
        self.d = str(tmp / 'zz')
        self.logs = tmp / 'logs'
        self.logs.mkdir()
        self.n = 0
        ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), self.d, T0)

    def D(self, cmd, z, **kw):
        self.n += 1
        zs = ZZ.sostoyanie(self.d)[0]['z'].get(z)
        return ZZ.vypolnit(cmd, dict(Z=z, id=f'd{self.n}', dt=DT, ver=zs['ver'] if zs else 0, **kw), self.d, T0)

    def naznachit(self, z='Z1'):
        b = self.tmp / f'b-{z}.md'
        b.write_text(f'[рабочий 1 common] {z} · бриф', encoding='utf-8')
        self.D('novaya', z, tekst='проба')
        return self.D('naznacheno', z, okno='common/рабочий 1', brief=str(b))

    def hod(self, papka, stroki, mtime=NOW):
        p = self.logs / papka
        p.mkdir(exist_ok=True)
        f = p / 'hod.txt'
        f.write_text('\n'.join(stroki) + '\n', encoding='utf-8')
        os.utime(f, (mtime.timestamp(), mtime.timestamp()))

    def idti(self, dni=2, now=NOW):
        return MH.projti([str(self.logs)], DT, self.d, now, dni)

    def sob(self, cmd=None):
        return [e for e in ZZ.chitat(self.d)[0] if not cmd or e['cmd'] == cmd]


@pytest.fixture
def s(tmp_path):
    return S(tmp_path)


def test_папка_с_Z_и_3_строками_даёт_3_ХОД_а_первой_предшествует_ПРИНЯЛ_моста(s):
    s.naznachit('Z1')
    s.hod('T-20261224-a', ['11:00 [р1] Z1 · начал', '24.12 12:15 р1: Z1 тест зелёный', 'Thu 24.12 13:40 · рабочий 1: Z1 сдаю'])
    r = s.idti()
    assert (r['hod'], r['prinyal'], r['bez_z'], r['otkazy']) == (3, 1, [], [])
    assert [e['cmd'] for e in s.sob() if e['cmd'] in ('prinyal', 'hod')] == ['prinyal', 'hod', 'hod', 'hod']
    hods = s.sob('hod')
    assert [e['ts'][11:16] for e in hods] == ['11:00', '12:15', '13:40'] and all(e['kto'] == 'most-hod' for e in hods)     # время — строки, не прохода
    assert all(e['zapisano'] > e['ts'] or e['zapisano'][:16] == e['ts'][:16] for e in hods) and len({e['zapisano'] for e in hods}) == 1       # время ЗАПИСИ — одно, прохода (по нему зреет «нет хода»)
    assert ZZ.sostoyanie(s.d)[0]['z']['Z1']['status'] == 'HOD'


def test_папка_без_Z_ХОД_не_пишет_и_идёт_строка_нет_Z(s, capsys):
    s.naznachit('Z1')
    s.hod('T-20261224-bez', ['11:00 что-то делаю', '12:00 ещё делаю'])
    r = s.idti()
    assert r['hod'] == 0 and r['bez_z'] == ['T-20261224-bez'] and not s.sob('hod')
    x = type('X', (), dict(dt=DT, papka=str(s.logs), dni=2))()
    out = io.StringIO()
    assert MH.komanda(x, s.d, NOW, out) == 0
    assert 'нет Z' in capsys.readouterr().err and '"bez_z": ["T-20261224-bez"]' in out.getvalue()


def test_повтор_прохода_0_дублей_а_новая_строка_добавляется(s):
    s.naznachit('Z1')
    s.hod('T-20261224-a', ['11:00 Z1 раз', '12:00 Z1 два'])
    assert s.idti()['hod'] == 2
    r = s.idti(now=NOW + timedelta(minutes=10))                                                    # следующий проход — другое «сейчас»
    assert (r['hod'], r['prinyal'], r['povtor']) == (0, 0, 2) and len(s.sob('hod')) == 2
    s.hod('T-20261224-a', ['11:00 Z1 раз', '12:00 Z1 два', '14:00 Z1 три'])
    assert s.idti(now=NOW + timedelta(minutes=20))['hod'] == 1 and len(s.sob('hod')) == 3


def test_Z_из_имени_папки_когда_в_строке_её_нет(s):
    s.naznachit('Z120')
    s.hod('T-20261224-z120', ['11:21 f8e5f1f28: тест 29/29'])
    assert s.idti()['hod'] == 1 and s.sob('hod')[0]['Z'] == 'Z120'


def test_строка_раньше_поручения_и_Z_не_в_работе_пропускаются(s):
    s.naznachit('Z1')
    s.D('novaya', 'Z2', tekst='ещё не выдана')
    s.hod('T-20261224-a', ['09:00 Z1 это было до поручения (10:00)', '11:00 Z1 после', '11:30 Z2 не выдана', '11:40 Z9 нет в журнале'])
    r = s.idti()
    assert r['hod'] == 1 and r['propusheno'] == {'Z2': 'NOVAYA', 'Z9': 'нет в журнале'}


def test_старый_файл_и_старые_строки_не_берутся(s):
    s.naznachit('Z1')
    s.hod('T-20261220-staryj', ['11:00 Z1 давно'], mtime=datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc))
    s.hod('T-20261224-a', ['2026-12-20 11:00 Z1 запись четырёхдневной давности', '14:00 Z1 свежая'])
    assert s.idti()['hod'] == 1


def test_дописывание_файла_не_оживляет_старые_строки_без_времени_и_не_снимает_ЖДУ(s):
    s.naznachit('Z1')
    s.hod('T-20261224-z1', ['начал править Z1', '11:30 Z1 дальше'], mtime=NOW)
    assert s.idti()['hod'] == 2
    st = ZZ.sostoyanie(s.d)[0]['z']['Z1']
    ZZ.vypolnit('zhdu', dict(Z='Z1', nz=ZZ.nz_dlya(DT, st['por']), poruchenie=st['por'], kogo='директора: выбор А или Б', do='2026-12-24T18:00Z', kto='р1', id='zh1'), s.d, NOW + timedelta(minutes=1))
    assert ZZ.sostoyanie(s.d)[0]['z']['Z1']['status'] == 'ZHDU'
    pozzhe = NOW + timedelta(hours=1)
    s.hod('T-20261224-z1', ['начал править Z1', '11:30 Z1 дальше', '12:00 Z1 новая строка с временем'], mtime=pozzhe)                  # файл дописан: у старых строк без времени «время файла» — другое
    r = s.idti(now=pozzhe)
    assert r['hod'] == 1 and r['povtor'] == 2 and len(s.sob('hod')) == 3                                                         # новая только одна; старые — повтор, не новые ХОД
    st = ZZ.sostoyanie(s.d)[0]['z']['Z1']
    assert sorted(e['ts'][11:16] for e in s.sob('hod')) == ['11:30', '12:00', '15:00']                                               # у первой строки время — первой встречи, не нового дописывания


def test_строка_только_с_часами_на_следующий_день_не_получает_новую_дату(s):
    s.naznachit('Z1')
    s.hod('T-20261224-z1', ['11:30 Z1 вчерашний ход'], mtime=NOW)
    assert s.idti()['hod'] == 1
    sleduyushchij = datetime(2026, 12, 25, 14, 0, tzinfo=timezone.utc)
    s.hod('T-20261224-z1', ['11:30 Z1 вчерашний ход', '13:50 Z1 сегодняшний'], mtime=sleduyushchij - timedelta(hours=1))        # дописали на следующий день: «11:30» без даты
    r = s.idti(now=sleduyushchij)
    assert r['hod'] == 1 and r['povtor'] == 1 and sorted(e['ts'][:16] for e in s.sob('hod')) == ['2026-12-24T11:30', '2026-12-25T13:50']
    r = s.idti(now=sleduyushchij + timedelta(minutes=10))
    assert (r['hod'], r['povtor']) == (0, 2)


def test_такая_же_строка_без_времени_дописана_позже_это_новый_ход(s):
    s.naznachit('Z1')
    s.hod('T-20261224-z1', ['делаю Z1 дальше'], mtime=NOW)
    assert s.idti()['hod'] == 1
    pozzhe = NOW + timedelta(hours=1)
    s.hod('T-20261224-z1', ['делаю Z1 дальше', 'делаю Z1 дальше'], mtime=pozzhe)
    r = s.idti(now=pozzhe)
    assert (r['hod'], r['povtor']) == (1, 1) and sorted(e['ts'][11:16] for e in s.sob('hod')) == ['15:00', '16:00']        # вторая такая же — своя запись со своим временем


def test_формат_времени_строки():
    mt = datetime(2026, 12, 24, 15, 19, tzinfo=timezone.utc)
    v = lambda t: MH.vremya_stroki(t, mt, NOW)  # noqa: E731
    assert v('2026-12-24 10:48 AD2') == datetime(2026, 12, 24, 10, 48, tzinfo=timezone.utc)
    assert v('Thu 24.12 14:36 · рабочий 7: Z116') == datetime(2026, 12, 24, 14, 36, tzinfo=timezone.utc)
    assert v('24.12 15:18 rab-5: Z116') == datetime(2026, 12, 24, 15, 18, tzinfo=timezone.utc)
    assert v('11:17 [р3] Z76') == datetime(2026, 12, 24, 11, 17, tzinfo=timezone.utc)
    assert v('23:50 вчера') == datetime(2026, 12, 23, 23, 50, tzinfo=timezone.utc)                    # время позже «сейчас» — это вчера
    assert v('r5: 24.12 Z113 дельта') == mt                                                            # только дата, день файла — время файла
    assert v('r5: 22.12 Z113') == datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    assert v('без времени') is None


def test_номер_Z_из_строки_и_папки():
    assert MH.nomer_z('11:00 [р3] Z76 · очередь', '/x/T-1-a') == 'Z76'
    assert MH.nomer_z('Z60б держим', '/x/T-1-a') == 'Z60б'
    assert MH.nomer_z('AZ76 не номер', '/x/T-1-a') is None and MH.nomer_z('без', '/x/T-1-z120') == 'Z120'
    assert MH.nomer_z('без', '/x/T-1-azure') is None


def test_команда_только_с_ключом_директора(s):
    s.naznachit('Z1')
    x = type('X', (), dict(dt='чужой', papka=str(s.logs), dni=2))()
    with pytest.raises(ZZ.Otkaz):
        MH.komanda(x, s.d, NOW, io.StringIO())
    out = io.StringIO()
    assert ZZ.main(['most-hod', '--dt', DT, '--papka', str(s.logs)], d=s.d, now=NOW, out=out) == 0 and '"hod": 0' in out.getvalue()


def test_мост_через_bin_zadacha_без_каталога_и_без_papka_не_падает(s, tmp_path):
    """Живой вызов: `zadacha most-hod --dt @ключ` — каталога журнала в аргументах нет (d=None), --papka нет: раньше TypeError в videno_put/progony_put (os.path.join(None, …))."""
    import subprocess
    s.naznachit('Z1')
    kf = tmp_path / 'direktor.klyuch'
    kf.write_text(DT, encoding='utf-8')
    kf.chmod(0o600)
    dom = tmp_path / 'dom'
    (dom / 'remlab-logs' / 'T-1-z1').mkdir(parents=True)
    f = dom / 'remlab-logs' / 'T-1-z1' / 'hod.txt'
    f.write_text('11:00 [р1] Z1 · сделал шаг\n', encoding='utf-8')
    env = dict(os.environ, ZHURNAL_ZADACH_DIR=s.d, HOME=str(dom))
    r = subprocess.run([sys.executable, os.path.join(HERE, '..', '..', 'direktor', 'bin', 'zadacha'), 'most-hod', '--dt', '@' + str(kf)], env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and 'TypeError' not in r.stderr and '"hod"' in r.stdout, (r.stdout, r.stderr[-600:])
    assert os.path.isfile(os.path.join(s.d, 'most-hod-videno.json'))


def test_пути_моста_при_d_None_берут_боевой_каталог(monkeypatch, tmp_path):
    monkeypatch.setattr(ZZ, 'DIR', str(tmp_path / 'zz-boevoj'))
    assert MH.videno_put(None) == str(tmp_path / 'zz-boevoj' / 'most-hod-videno.json')


def test_naznacheno_печатает_блок_для_брифа_с_настоящими_номерами_и_ключом(s, tmp_path):
    b = tmp_path / 'b.md'
    b.write_text('[рабочий 1 common] Z5 · бриф', encoding='utf-8')
    s.D('novaya', 'Z5', tekst='проба')
    out = io.StringIO()
    assert ZZ.main(['naznacheno', 'Z5', '--id', 'n5', '--dt', DT, '--ver', '1', '--okno', 'common/рабочий 1', '--brief', str(b)], d=s.d, now=T0, out=out) == 0
    o = __import__('json').loads(out.getvalue())
    r = o['rabochemu']
    assert o['poruchenie'] == 'Z5-n1' and o['nz'] in r and 'zadacha prinyal Z5 --poruchenie Z5-n1' in r and o['otpechatok'][:12] in r
    assert 'zadacha hod Z5' in r and 'zadacha zhdu Z5' in r
    st = ZZ.sostoyanie(s.d)[0]['z']['Z5']
    assert st['status'] == 'NAZNACHENA' and 'rabochemu' not in str(ZZ.chitat(s.d)[0])                  # блок — только в ответе, в журнал не пишется


def test_каждый_проход_моста_оставляет_отметку_и_сутки_считаются_по_ним(tmp_path):
    import json as _j
    d = str(tmp_path / 'd')
    os.makedirs(d)
    t0 = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)
    assert not MH.nablyudenie_sutki(d, t0)                                                       # файла нет
    MH.projti([str(tmp_path / 'нет')], 'x', d, t0)                                               # пустой проход всё равно отмечается
    r = _j.load(open(os.path.join(d, 'most-hod-progony.json'), encoding='utf-8'))
    assert r['pervyj'].startswith('2026-12-24T00:00') and len(r['progony']) == 1
    for k in range(1, 49):
        MH.progon_zapisat(d, t0 + timedelta(minutes=30 * k))
    assert MH.nablyudenie_sutki(d, t0 + timedelta(hours=24))
    assert not MH.nablyudenie_sutki(d, t0 + timedelta(hours=23))                                 # первому проходу нет суток
    assert not MH.nablyudenie_sutki(d, t0 + timedelta(hours=24, minutes=30 + 3 * 60))            # потом молчание больше 3 ч
    MH.progon_zapisat(d, t0 + timedelta(hours=60))
    r = _j.load(open(os.path.join(d, 'most-hod-progony.json'), encoding='utf-8'))
    assert r['pervyj'].startswith('2026-12-24T00:00') and len(r['progony']) < 49                  # старые проходы (>36 ч) убраны, первый помнится
