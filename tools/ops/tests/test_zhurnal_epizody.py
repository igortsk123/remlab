"""Журнал задач — эпизоды и шаг будильника (план v2.2 § 3–5, § 8, § 9.7): пороги, погашение СВОИМ условием, квитанции, повтор, недоставка, режимы, перенос сторожа. Без боевых файлов."""
import io
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', '..', 'direktor'), os.path.join(HERE, '..', '..', 'direktor', 'ad2'), os.path.join(HERE, '..', '..', 'direktor', 'db')]
import zhurnal_zadach as ZZ  # noqa: E402
import epizody as E  # noqa: E402
import rabochie as R  # noqa: E402
import budilnik as B  # noqa: E402
import most_hod as MH  # noqa: E402

DT = 'KLYUCH-DIREKTORA'
T0 = datetime(2026, 12, 24, 1, 0, tzinfo=timezone.utc)
SHA = 'c' * 40
OKNO = 'common/рабочий 1'


def m(n):
    return T0 + timedelta(minutes=n)


class H:
    def __init__(self, tmp):
        self.tmp = tmp
        self.d = str(tmp / 'zz')
        self.c = R.otkryt(str(tmp / 'rabochie.sqlite'))
        E.zagruzit(self.c)
        self.sent = []
        self.fail = ''
        self.ten = str(tmp / 'ten.jsonl')
        ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), self.d, T0)
        self.n = 0

    def otp(self, msg):
        if self.fail:
            return self.fail
        self.sent.append(msg)
        return ''

    def D(self, cmd, z, now, **kw):
        self.n += 1
        zs = ZZ.sostoyanie(self.d)[0]['z'].get(z)
        return ZZ.vypolnit(cmd, dict(Z=z, id=f'd{self.n}', dt=DT, ver=zs['ver'] if zs else 0, **kw), self.d, now)

    def brief(self):
        p = self.tmp / 'b.md'
        p.write_text('[рабочий 1 common] Z1 · бриф', encoding='utf-8')
        return str(p)

    def rab(self, cmd, W, now, **kw):
        self.n += 1
        return ZZ.vypolnit(cmd, dict(W, id=f'w{self.n}', **kw), self.d, now)

    def v_hod(self, z='Z1', now=T0, okno=OKNO):
        """НОВАЯ → НАЗНАЧЕНА → ПРИНЯЛ в момент now; → W для событий рабочего."""
        self.D('novaya', z, now, tekst='проба задачи')
        o = self.D('naznacheno', z, now, okno=okno, brief=self.brief())
        W = dict(Z=z, nz=o['nz'], poruchenie=o['poruchenie'], kto='р1')
        self.rab('prinyal', W, now, otpechatok=o['otpechatok'][:12])
        return W

    def snim(self, now, okna, mashina='common'):
        """Снимок машины: okna — [(окно, панель, состояние, сессия, zhdyot_s)]."""
        ts = now.isoformat(timespec='seconds')
        with self.c:
            self.c.execute('INSERT OR REPLACE INTO mashiny VALUES(?,?,1,NULL)', (mashina, ts))
            for okno, panel, sost, sid, *zs in okna:
                self.c.execute('INSERT INTO snimki VALUES(?,?,?,?,?,?,?,?,?)', (ts, mashina, panel, okno, sid, sost, None, None, zs[0] if zs else None))

    def shag(self, now, rezh='vkl', **kw):
        kw.setdefault('otpravit', self.otp)
        with self.c:
            return E.shag(self.c, self.d, R.vedomost(self.c), now, rezh, ten_log=self.ten, **kw)

    def eps(self, vid=None, sost=None):
        u = []
        if vid:
            u.append(f"vid='{vid}'")
        if sost:
            u.append(f"sostoyanie='{sost}'")
        return E.stroki_ep(self.c, ('WHERE ' + ' AND '.join(u) if u else '') + ' ORDER BY start_ts, klyuch')

    def kvit(self, ep, vid, arg, now):
        ev, zst, po_z, ved = E._srez(self.c, self.d, now)
        plohie = E.narusheniya_zhurnala(self.d, ev, ZZ.chitat(self.d)[1])               # свежая проверка, как в настоящей команде
        with self.c:
            return E.kvit(self.c, E.eid(ep['klyuch']), vid, arg, now, lambda e: E.ushlo(e, self.c, zst, po_z, ved, now, None, plohie))


@pytest.fixture
def h(tmp_path, monkeypatch):
    monkeypatch.setitem(E.POROG, 'vopros', 5)                                          # механика ответа проверяется на коротком пороге; боевой 15 мин — тест test_vopros_порог_15_мин_боевой
    return H(tmp_path)


def test_vopros_порог_15_мин_боевой(tmp_path):
    assert E.POROG['vopros'] == 15                                                     # решение директора 24.12 (❓7): 5 мин давало до 8 новых строк в час
    h = H(tmp_path)
    W = h.v_hod()
    h.rab('zhdu', W, m(1), kogo='директора: выбор А или Б', do='2026-12-24T03:00Z')
    h.shag(m(15))
    assert h.sent == []                                                                # 14 мин ожидания — тихо
    h.shag(m(17))
    assert len(h.sent) == 1 and 'ждёт ответа директора' in h.sent[0]                   # 16 мин — строка


def fresh(h, name):
    """Второй независимый журнал и база в подпапке (для сравнения двух сценариев в одном тесте)."""
    (h.tmp / name).mkdir()
    return H(h.tmp / name)


# ── пороги и погашение каждого вида ──

def test_bez_hoda_30_min_повтор_15_воскл_55_и_гаснет_ходом(h):
    W = h.v_hod()
    assert h.shag(m(29))['novyh'] == 0 and h.sent == []                               # до порога тихо
    r = h.shag(m(31))
    assert r['novyh'] == 1 and len(h.sent) == 1 and 'нет хода 31 мин' in h.sent[0] and '❗' not in h.sent[0]
    h.shag(m(33))
    assert len(h.sent) == 1                                                            # уже показанное не повторяем (24.12, приёмка vkl)
    h.shag(m(47))
    assert len(h.sent) == 1                                                            # и через 15 мин — тихо: раз в 15 мин тот же список был шумом
    h.shag(m(62))
    assert len(h.sent) == 2 and '❗' in h.sent[1]                                       # с 55 мин простоя — один раз с восклицанием
    h.shag(m(80))
    assert len(h.sent) == 2
    h.rab('hod', W, m(63), tekst='сделал шаг 1')
    r = h.shag(m(64))
    assert r['ushlo'] == 1 and h.eps(sost='otkryt') == []
    assert h.eps()[0]['pogashen_pochemu'] == 'новое ХОД/ЖДУ/СДАЛ'
    h.shag(m(120))
    assert len(h.eps()) == 2 and h.eps(sost='otkryt')[0]['start_n'] != h.eps(sost='pogashen')[0]['start_n']      # новый простой — новый эпизод, прежний не воскресает


def test_эпизод_гаснет_когда_задача_закрыта_или_отменена(h):
    h.v_hod()
    h.shag(m(31))
    assert h.eps('bez_hoda')[0]['sostoyanie'] == 'otkryt'
    h.D('otmenena', 'Z1', m(32), tekst='не задача: отменена во время простоя')
    h.shag(m(33))
    assert h.eps('bez_hoda')[0]['pogashen_pochemu'] == 'задача закрыта/отменена'


def test_bez_hoda_гасит_только_ход_этого_поручения(h):
    W = h.v_hod()
    h.shag(m(31))
    h.D('privyazat', 'Z1', m(40), tg='common/tg-remlab/5086/1')                       # событие директора по Z — не ход рабочего
    h.shag(m(41))
    assert h.eps(sost='otkryt')[0]['vid'] == 'bez_hoda'
    h.rab('hod', W, m(42), tekst='ход')
    h.shag(m(43))
    assert h.eps(sost='otkryt') == []


def test_ne_prinyal_10_мин_гаснет_только_принял(h):
    h.D('novaya', 'Z1', T0, tekst='проба задачи')
    o = h.D('naznacheno', 'Z1', T0, okno=OKNO, brief=h.brief())
    h.shag(m(9))
    assert h.sent == []
    h.shag(m(11))
    assert len(h.sent) == 1 and 'не приняло Z1-n1' in h.sent[0] and 'povtor-brifa Z1' in h.sent[0]
    W = dict(Z='Z1', nz=o['nz'], poruchenie='Z1-n1', kto='р1')
    h.rab('prinyal', W, m(12), otpechatok=o['otpechatok'][:12])
    h.shag(m(13))
    assert h.eps(sost='otkryt') == [] and h.eps()[0]['pogashen_pochemu'] == 'ПРИНЯЛ'


def test_vopros_не_гаснет_ответом_на_другой_вопрос(h):
    W = h.v_hod()
    h.rab('zhdu', W, m(1), kogo='директора', do='2026-12-24T03:00Z')
    h.shag(m(7))
    ZZ.vypolnit('otvet', dict(Z='Z1', id='o-чужой', dt=DT, ver=ZZ.sostoyanie(h.d)[0]['z']['Z1']['ver'], epizod='Eдругой', tekst='про другое'), h.d, m(8))
    ZZ.vypolnit('otvet_vstavlen', dict(Z='Z1', id='o-чужой-v', dt=DT, ver=ZZ.sostoyanie(h.d)[0]['z']['Z1']['ver'], epizod='Eдругой', otvet_id='o-чужой'), h.d, m(8))
    h.shag(m(9))
    assert h.eps('vopros')[0]['sostoyanie'] == 'otkryt'


def test_ne_prinyal_гаснет_снятием_поручения_а_не_чужим_ПРИНЯЛ(h):
    h.D('novaya', 'Z1', T0, tekst='проба задачи')
    h.D('naznacheno', 'Z1', T0, okno=OKNO, brief=h.brief())
    h.shag(m(11))
    assert h.eps('ne_prinyal')
    h.D('osvobodil', 'Z1', m(12), prover_do='2026-12-24T05:00Z')
    h.D('ochered', 'Z1', m(13))
    o2 = h.D('naznacheno', 'Z1', m(14), okno=OKNO, brief=h.brief())
    h.rab('prinyal', dict(Z='Z1', nz=o2['nz'], poruchenie=o2['poruchenie'], kto='р1'), m(15), otpechatok=o2['otpechatok'][:12])
    h.shag(m(16))
    assert h.eps('ne_prinyal')[0]['pogashen_pochemu'] == 'поручение снято'            # n1 так и не приняли: ПРИНЯЛ по n2 — не его погашение


def test_novaya_15_мин_гаснет_очередью_назначением_отменой(h):
    h.D('novaya', 'Z1', T0, tekst='проба задачи')
    h.D('novaya', 'Z2', T0, tekst='вторая проба')
    h.D('novaya', 'Z3', T0, tekst='третья проба')
    h.shag(m(14))
    assert h.sent == []
    h.shag(m(16))
    assert len(h.sent) == 1 and h.sent[0].count('НОВАЯ без решения') == 3                  # ОДНА строка на все открытые эпизоды
    h.D('ochered', 'Z1', m(17))
    h.D('naznacheno', 'Z2', m(17), okno=OKNO, brief=h.brief())
    h.D('otmenena', 'Z3', m(17), tekst='не задача: проверка гашения')
    h.shag(m(18))
    assert h.eps(sost='otkryt') == [] and len(h.eps(sost='pogashen')) == 3


def test_vopros_гаснет_только_ответом_директора(h):
    W = h.v_hod()
    h.rab('zhdu', W, m(1), kogo='директора: выбор А или Б', do='2026-12-24T03:00Z')
    h.shag(m(5))
    assert h.sent == []
    h.shag(m(7))
    ep = h.eps('vopros')[0]
    assert len(h.sent) == 1 and 'ждёт ответа директора' in h.sent[0]
    h.rab('hod', W, m(8), tekst='делаю сам')                                           # ход рабочего вопрос не снимает… но сам ZHDU закончился → эпизод остаётся открытым
    h.shag(m(9))
    assert h.eps('vopros')[0]['sostoyanie'] == 'otkryt'


def test_vopros_otvet_вставка_в_окно_и_событие(h):
    W = h.v_hod()
    h.rab('zhdu', W, m(1), kogo='директора: выбор', do='2026-12-24T03:00Z')
    h.snim(m(7), [('рабочий 1', '%5', 'zhdyot', 's1', m(1).isoformat())])
    h.shag(m(7))
    ep = h.eps('vopros')[0]
    ins = []
    out = io.StringIO()
    x = type('X', (), dict(pos=[E.eid(ep['klyuch']), 'делай вариант', 'А'], dt=DT, kto='директор', id=None))()
    assert E.komanda('otvet', x, h.d, m(8), out, baza=str(h.tmp / 'rabochie.sqlite'), vstavka=lambda mm, p, t: ins.append((mm, p, t)) or '') == 0
    assert ins == [('common', '%5', 'делай вариант А')]
    assert [e['cmd'] for e in ZZ.chitat(h.d)[0][-2:]] == ['otvet', 'otvet_vstavlen']       # «отправляю», затем «вставлен»
    ev = ZZ.chitat(h.d)[0][-2]
    assert ev['cmd'] == 'otvet' and ev['epizod'] == E.eid(ep['klyuch']) and ev['por'] == 'Z1-n1' and ev['vopros'] == ep['start_n']
    h.shag(m(9))
    assert h.eps('vopros')[0]['sostoyanie'] == 'pogashen' and 'ответ директора' in h.eps('vopros')[0]['pogashen_pochemu']


def test_otvet_не_вставлен_значит_нет_отметки_вставлен(h):
    W = h.v_hod()
    h.rab('zhdu', W, m(1), kogo='директора', do='2026-12-24T03:00Z')
    h.snim(m(7), [('рабочий 1', '%5', 'zhdyot', 's1')])
    h.shag(m(7))
    ep = h.eps('vopros')[0]
    n0 = len(ZZ.chitat(h.d)[0])
    x = type('X', (), dict(pos=[E.eid(ep['klyuch']), 'ответ'], dt=DT, kto='д', id=None))()
    with pytest.raises(ZZ.Otkaz, match='не вставлен'):
        E.komanda('otvet', x, h.d, m(8), io.StringIO(), baza=str(h.tmp / 'rabochie.sqlite'), vstavka=lambda *a: 'в окне открыт выбор')
    assert [e['cmd'] for e in ZZ.chitat(h.d)[0][n0:]] == ['otvet'] and h.eps('vopros')[0]['sostoyanie'] == 'otkryt'     # «отправляю» записано, «вставлен» нет — эпизод открыт
    h.shag(m(9))
    assert h.eps('vopros')[0]['sostoyanie'] == 'otkryt'
    x.dt = 'чужой-ключ'
    with pytest.raises(ZZ.Otkaz, match='верный --dt'):
        E.komanda('otvet', x, h.d, m(8), io.StringIO(), baza=str(h.tmp / 'rabochie.sqlite'), vstavka=lambda *a: '')


def _vopros(h):
    W = h.v_hod()
    h.rab('zhdu', W, m(1), kogo='директора', do='2026-12-24T03:00Z')
    h.snim(m(7), [('рабочий 1', '%5', 'zhdyot', 's1', m(1).isoformat())])
    h.shag(m(7))
    ep = h.eps('vopros')[0]
    return ep, type('X', (), dict(pos=[E.eid(ep['klyuch']), 'вариант', 'Б'], dt=DT, kto='д', id=None))()


def test_otvet_отправляю_записано_ДО_вставки(h):
    ep, x = _vopros(h)
    vid = []
    def vstavka(mm, p, t):
        vid.append([e['cmd'] for e in ZZ.chitat(h.d)[0]][-1])                         # что последнее в журнале В МОМЕНТ вставки
        return ''
    assert E.komanda('otvet', x, h.d, m(8), io.StringIO(), baza=str(h.tmp / 'rabochie.sqlite'), vstavka=vstavka) == 0
    assert vid == ['otvet']


def test_otvet_обрыв_между_вставкой_и_отметкой_повтор_не_вставляет_дважды(h, monkeypatch):
    ep, x = _vopros(h)
    ins = []
    kw = dict(baza=str(h.tmp / 'rabochie.sqlite'), vstavka=lambda mm, p, t: ins.append(t) or '')
    nast = ZZ.vypolnit
    def padaet(cmd, *a, **k):
        if cmd == 'otvet_vstavlen':
            raise OSError('обрыв ssh после вставки')
        return nast(cmd, *a, **k)
    monkeypatch.setattr(ZZ, 'vypolnit', padaet)
    with pytest.raises(OSError):
        E.komanda('otvet', x, h.d, m(8), io.StringIO(), **kw)
    monkeypatch.setattr(ZZ, 'vypolnit', nast)
    assert ins == ['вариант Б'] and h.eps('vopros')[0]['sostoyanie'] == 'otkryt'
    out = io.StringIO()
    assert E.komanda('otvet', x, h.d, m(9), out, proverka=lambda mm, p, t: True, **kw) == 0     # повтор: текст уже на экране окна
    assert ins == ['вариант Б']                                                         # второй вставки нет
    assert [e['cmd'] for e in ZZ.chitat(h.d)[0][-2:]] == ['otvet', 'otvet_vstavlen']
    h.shag(m(10))
    assert h.eps('vopros')[0]['sostoyanie'] == 'pogashen'


def test_otvet_повтор_когда_на_экране_нет_вставляет_и_отмечает(h):
    ep, x = _vopros(h)
    ins = []
    kw = dict(baza=str(h.tmp / 'rabochie.sqlite'))
    with pytest.raises(ZZ.Otkaz, match='не вставлен'):
        E.komanda('otvet', x, h.d, m(8), io.StringIO(), vstavka=lambda *a: 'в окне открыт выбор', **kw)
    assert E.komanda('otvet', x, h.d, m(9), io.StringIO(), vstavka=lambda mm, p, t: ins.append(t) or '', proverka=lambda *a: False, **kw) == 0
    assert ins == ['вариант Б']
    assert [e['cmd'] for e in ZZ.chitat(h.d)[0]].count('otvet') == 1                    # «отправляю» одно: тот же ID, не дубль


def test_otvet_повтор_экран_не_прочитан_ничего_не_вставляет(h):
    ep, x = _vopros(h)
    ins = []
    kw = dict(baza=str(h.tmp / 'rabochie.sqlite'), vstavka=lambda mm, p, t: ins.append(t) or '')
    with pytest.raises(ZZ.Otkaz, match='не вставлен'):
        E.komanda('otvet', x, h.d, m(8), io.StringIO(), baza=kw['baza'], vstavka=lambda *a: 'нет связи')
    with pytest.raises(ZZ.Otkaz, match='не знаю, вставлен ли'):
        E.komanda('otvet', x, h.d, m(9), io.StringIO(), proverka=lambda *a: None, **kw)
    assert ins == [] and 'otvet_vstavlen' not in [e['cmd'] for e in ZZ.chitat(h.d)[0]]


def test_otvet_уже_вставленный_не_вставляется_снова(h):
    ep, x = _vopros(h)
    ins = []
    kw = dict(baza=str(h.tmp / 'rabochie.sqlite'), vstavka=lambda mm, p, t: ins.append(t) or '')
    assert E.komanda('otvet', x, h.d, m(8), io.StringIO(), **kw) == 0
    n = len(ZZ.chitat(h.d)[0])
    out = io.StringIO()
    x2 = type('X', (), dict(pos=x.pos, dt=DT, kto='д', id=None))()
    x2.pos = [E.eid(ep['klyuch']), 'вариант', 'Б']
    h.c.execute("UPDATE epizody SET sostoyanie='otkryt', pogashen_pochemu=NULL")      # эпизод ещё не успел погаснуть — повтор команды
    h.c.commit()
    assert E.komanda('otvet', x2, h.d, m(9), out, **kw) == 0
    assert ins == ['вариант Б'] and len(ZZ.chitat(h.d)[0]) == n and json.loads(out.getvalue())['povtor'] is True


def test_otvet_vstavlen_без_отправляю_отказ(h):
    h.v_hod()
    ver = ZZ.sostoyanie(h.d)[0]['z']['Z1']['ver']
    with pytest.raises(ZZ.Otkaz, match='«отправляю»'):
        ZZ.vypolnit('otvet_vstavlen', dict(Z='Z1', id='v1', dt=DT, ver=ver, epizod='Eabcde', otvet_id='нет-такого'), h.d, m(1))
    with pytest.raises(ZZ.Otkaz, match='«отправляю»'):
        ZZ.vypolnit('otvet_vstavlen', dict(Z='Z1', id='v2', dt=DT, ver=ver, epizod='Eabcde', otvet_id=ZZ.chitat(h.d)[0][1]['id']), h.d, m(1))


def test_tekst_na_ekrane():
    assert E.tekst_na_ekrane('вариант Б', '> вариант   Б\n\nещё')
    assert not E.tekst_na_ekrane('вариант Б', '> вариант А')
    assert E.tekst_na_ekrane('вариант\n  Б', '> вариант Б')                                 # в тексте перенос/лишние пробелы — на экране один пробел
    dlinnyj = 'слово ' * 80
    assert E.tekst_na_ekrane(dlinnyj, '> ' + dlinnyj.replace('слово слово', 'слово\n  слово'))      # перенос строк экрана не мешает
    assert not E.tekst_na_ekrane(dlinnyj + 'конец', '> ' + dlinnyj)


def test_proverit_v_panel_коды_возврата():
    R = lambda rc, out='': (lambda *a, **k: type('P', (), dict(returncode=rc, stdout=out, stderr=''))())
    assert E.proverit_v_panel('common', '%5', 'вариант Б', run=R(0, '> вариант Б')) is True
    assert E.proverit_v_panel('common', '%5', 'вариант Б', run=R(0, '> другое')) is False
    assert E.proverit_v_panel('common', '%5', 'вариант Б', run=R(4, '> вариант Б')) is None         # панели нет / ssh упал — «не знаю», не «вставлено»
    def boom(*a, **k):
        raise OSError('ssh')
    assert E.proverit_v_panel('common', '%5', 'вариант Б', run=boom) is None
    assert E.proverit_v_panel('нет-такой', '%5', 'вариант Б', run=R(0, '> вариант Б')) is None


def test_stop_сразу_и_гаснет_возвратом(h):
    W = h.v_hod()
    h.rab('stop', W, m(1), tekst='тесты красные, дальше не иду')
    r = h.shag(m(1))
    assert r['novyh'] == 1 and len(h.sent) == 1 and 'СТОП рабочего' in h.sent[0] and 'тесты красные' in h.sent[0]
    h.D('vozvrat', 'Z1', m(2))
    h.shag(m(3))
    assert h.eps('stop')[0]['pogashen_pochemu'].startswith('ВОЗВРАТ')


def test_priyomka_30_мин_гаснет_закрытием_или_возвратом(h):
    W = h.v_hod()
    h.rab('sdal', W, m(1), sha=SHA)
    h.shag(m(30))
    assert h.sent == []
    h.shag(m(32))
    assert len(h.sent) == 1 and 'приёмки нет' in h.sent[0] and SHA[:12] in h.sent[0]
    h.D('zakryt', 'Z1', m(33), sha=SHA, proverka='CI: зелёный · живое: SHA и тесты проверил')
    h.shag(m(34))
    assert h.eps(sost='otkryt') == []


def test_приёмка_гаснет_возвратом(h):
    W = h.v_hod()
    h.rab('sdal', W, m(1), sha=SHA)
    h.shag(m(32))
    assert h.eps('priyomka')
    h.D('vozvrat', 'Z1', m(33))
    h.shag(m(34))
    assert h.eps('priyomka')[0]['pogashen_pochemu'] == 'ЗАКРЫТ или ВОЗВРАТ'


def test_zabyta_24_часа_гаснет_любым_событием(h):
    h.D('novaya', 'Z1', T0, tekst='проба задачи')
    h.D('ochered', 'Z1', T0)
    h.shag(m(24 * 60 - 1))
    assert not h.eps('zabyta')
    h.shag(m(24 * 60 + 1))
    assert len(h.eps('zabyta')) == 1
    h.D('privyazat', 'Z1', m(24 * 60 + 2), tg='common/tg-remlab/5086/1')
    h.shag(m(24 * 60 + 3))
    assert h.eps('zabyta')[0]['sostoyanie'] == 'pogashen'


def test_zhdu_молчит_до_срока_плюс_10(h):
    W = h.v_hod()
    h.rab('zhdu', W, m(1), kogo='CI', do='2026-12-24T01:30Z')
    h.shag(m(39))
    assert h.sent == [] and not h.eps()
    h.shag(m(41))
    assert len(h.sent) == 1 and 'ЖДУ «CI» истекло' in h.sent[0]
    assert h.eps('bez_hoda')[0]['start_ts'] == '2026-12-24T01:30:00Z'                 # возраст — от срока, не от проверки


def test_пауза_закрытая_отменённая_молчат(h):
    W = h.v_hod()
    h.D('pauza', 'Z1', m(1), tg='common/tg-remlab/5086/1')
    h.D('novaya', 'Z2', T0, tekst='вторая проба')
    h.D('otmenena', 'Z2', m(2), tekst='не задача: тест молчания')
    h.D('novaya', 'Z3', T0, tekst='третья проба')
    h.D('ochered', 'Z3', T0)
    h.D('naznacheno', 'Z3', T0, okno='common/рабочий 3', brief=h.brief())
    W3 = dict(Z='Z3', nz=ZZ.nz_dlya(DT, 'Z3-n1'), poruchenie='Z3-n1', kto='р3')
    h.rab('prinyal', W3, T0, otpechatok=ZZ.sha(open(h.brief(), 'rb').read())[:12])
    h.rab('sdal', W3, m(1), sha=SHA)
    h.D('zakryt', 'Z3', m(2), sha=SHA, proverka='CI: зелёный · живое: SHA тот же')
    h.shag(m(1500))                                                                    # больше суток: «забыта» не про закрытые, отменённые и приостановленные
    assert h.sent == [] and h.eps() == []


def test_одинаковый_эпизод_не_дублируется(h):
    h.v_hod()
    h.shag(m(31))
    h.shag(m(32))
    h.shag(m(33))
    assert len(h.eps()) == 1


# ── окно: «ушло» и «свободно» (состояние неизвестно ≠ ушло) ──

def test_okno_ushlo_и_неизвестное_состояние_не_гасит(h):
    h.v_hod()
    h.rab('hod', dict(Z='Z1', nz=ZZ.nz_dlya(DT, 'Z1-n1'), poruchenie='Z1-n1', kto='р1'), m(1), tekst='ход')
    h.snim(m(2), [('рабочий 1', '%5', 'zanyat', 's1')])
    h.shag(m(3))
    assert not h.eps('okno_ushlo')
    h.snim(m(10), [('рабочий 1', '%5', 'pusto', 's1')])
    h.shag(m(11))
    assert not h.eps('okno_ushlo')                                                     # очищено 1 мин — рано
    h.snim(m(26), [('рабочий 1', '%5', 'pusto', 's1')])
    h.shag(m(27))
    ep = h.eps('okno_ushlo')[0]
    assert 'окно common/рабочий 1 очищено' in ep['tekst'] and any('очищено' in s for s in h.sent)
    ts_old = ep['start_ts']
    h.snim(m(28), [('рабочий 1', '%5', 'zanyat', 's1')])
    h.shag(m(60))                                                                      # последний снимок — «занято» 32 мин назад (машина не читается): «вернулось» не доказано, эпизод остаётся
    assert h.eps('okno_ushlo')[0]['sostoyanie'] == 'otkryt'
    h.snim(m(101), [('рабочий 1', '%5', 'zanyat', 's2')])                              # занято, но ДРУГОЙ сессией — не вернулось
    h.shag(m(101))
    assert h.eps('okno_ushlo')[0]['sostoyanie'] == 'otkryt'
    h.snim(m(102), [('рабочий 1', '%5', 'zanyat', 's1')])
    h.shag(m(102))
    assert h.eps('okno_ushlo')[0]['sostoyanie'] == 'pogashen' and ts_old


def test_okno_ushlo_несвежий_снимок_не_рождает_эпизод(h):
    h.v_hod()
    h.snim(m(1), [('рабочий 1', '%5', 'pusto', 's1')])
    h.shag(m(40))                                                                      # «очищено» видно со снимка 39 мин назад — машина не читается, не «ушло»
    assert not h.eps('okno_ushlo')


def test_okno_ushlo_гаснет_освободил(h):
    W = h.v_hod()
    h.snim(m(1), [('рабочий 1', '%5', 'pusto', 's1')])
    h.snim(m(20), [('рабочий 1', '%5', 'pusto', 's1')])
    h.shag(m(21))
    assert h.eps('okno_ushlo')
    h.D('osvobodil', 'Z1', m(22), prover_do='2026-12-24T05:00Z')
    h.shag(m(23))
    assert h.eps('okno_ushlo')[0]['pogashen_pochemu'] == 'ОСВОБОДИЛ'


def svobodnoe(h, now, mn=20, **kw):
    """Окно рабочий 2 свободно mn минут; в очереди Z7."""
    h.D('novaya', 'Z7', T0, tekst='очередь')
    h.D('ochered', 'Z7', T0)
    h.snim(now - timedelta(minutes=mn), [('рабочий 2', '%6', 'zhdyot', 's2')])
    h.snim(now, [('рабочий 2', '%6', kw.pop('sost', 'zhdyot'), kw.pop('sid', 's2'), kw.pop('zs', None))])


def test_razdaj_свободное_окно_и_очередь(h):
    svobodnoe(h, m(30))
    h.shag(m(30))
    assert len(h.eps('razdaj')) == 1 and 'свободное окно common/рабочий 2' in h.sent[-1] and 'первая Z7' in h.sent[-1]


def test_razdaj_первая_по_месту_в_очереди_потом_новые_по_номеру(h):
    h.D('novaya', 'Z3', T0, tekst='без места')                                          # NOVAYA без места — после всех с местом
    for z, mesto in (('Z9', 1), ('Z5', 2)):
        h.D('novaya', z, T0, tekst='в очереди')
        h.D('ochered', z, T0, mesto=mesto)
    h.snim(m(10), [('рабочий 2', '%6', 'zhdyot', 's2')])
    h.snim(m(30), [('рабочий 2', '%6', 'zhdyot', 's2')])
    h.shag(m(30))
    assert 'первая Z9' in h.sent[-1] and 'в очереди 3' in h.sent[-1]                   # место 1 главнее номера: не Z3, не Z5


def test_razdaj_закрытые_и_отменённые_в_очередь_не_входят(h):
    h.D('novaya', 'Z1', T0, tekst='отменена')
    h.D('otmenena', 'Z1', T0, tekst='не задача: проба отмены')
    svobodnoe(h, m(30))
    h.shag(m(30))
    assert 'в очереди 1: первая Z7' in h.sent[-1]


def test_для_сводки_при_vkl_назначения_и_ход_из_журнала(h, monkeypatch):
    h.v_hod('Z1', T0, 'common/рабочий 1')                                              # журнал: Z1 у common/рабочий 1, ПРИНЯЛ в T0
    h.D('novaya', 'Z2', T0, tekst='ещё не назначена')                                  # не живая — в назначения не идёт
    naz, hod = R.iz_zhurnala_naznach({'Z1': {'router': 3}, 'Z77': {'algor': 1}}, {'Z1': '2026-12-24T00:00:00+00:00', 'Z77': '2026-12-24T00:30:00+00:00'}, h.d)
    assert naz == {'Z1': {'common': 1, 'router': 3}, 'Z77': {'algor': 1}}             # Z76-n31: известная журналу Z — объединение (машина журнала ≥ 1 + окна других машин); неизвестная журналу Z — как в окнах
    assert R.dt(hod['Z1']) == T0 and hod['Z77'] == '2026-12-24T00:30:00+00:00'      # новее: событие журнала T0 против окон 00:00; чужую Z не трогаем


def test_для_сводки_ход_не_откатывается_к_старому_событию_журнала(h):
    h.v_hod('Z1', T0, 'common/рабочий 1')
    naz, hod = R.iz_zhurnala_naznach({}, {'Z1': '2026-12-24T03:00:00+00:00'}, h.d)
    assert hod['Z1'] == '2026-12-24T03:00:00+00:00'                                    # окна новее журнала — остаётся новее (сравнение моментами, не строками)


def test_для_сводки_закрытые_задачи_в_назначения_не_идут(h):
    W = h.v_hod('Z1', T0, 'common/рабочий 1')
    h.rab('sdal', W, T0, sha='a' * 40)
    h.D('zakryt', 'Z1', T0, sha='a' * 40, proverka='CI: зелёный · живое: проверено вручную')
    naz, _ = R.iz_zhurnala_naznach({}, {}, h.d)
    assert naz == {}                                                                   # у ЗАКРЫТ окно в записи осталось, а в назначениях её нет


def test_для_сводки_ход_сравнивается_моментами_при_разных_часовых_поясах(h):
    h.v_hod('Z1', T0, 'common/рабочий 1')                                              # журнал: 01:00 UTC
    _, hod = R.iz_zhurnala_naznach({}, {'Z1': '2026-12-24T03:00:00+03:00'}, h.d)       # окна: 00:00 UTC, но строкой «03» больше «01»
    assert R.dt(hod['Z1']) == T0                                                       # строками выиграло бы старое время окон


def test_для_сводки_сбой_чтения_журнала_аргументы_как_были(h, monkeypatch):
    def boom(d=None):
        raise OSError('диск')
    monkeypatch.setattr(ZZ, 'sostoyanie', boom)
    a, b = {'Z1': {'router': 1}}, {'Z1': 'x'}
    assert R.iz_zhurnala_naznach(a, b, h.d) == (a, b)                                  # не пустое: сводка при сбое журнала остаётся как по окнам


def test_для_сводки_журнал_не_начат_или_испорчен_аргументы_как_были(tmp_path):
    a, b = {'Z1': {'router': 1}}, {'Z1': 'x'}
    assert R.iz_zhurnala_naznach(a, b, str(tmp_path / 'нет')) == (a, b)
    (tmp_path / 'zhurnal.jsonl').write_bytes(b'\xff\xfe musor\n' * 10)
    assert R.iz_zhurnala_naznach(a, b, str(tmp_path)) == (a, b)


@pytest.mark.parametrize('kw, chto', [
    (dict(zs='2026-12-24T01:00:00+00:00'), 'открытый ❓ (ждёт директора)'),
    (dict(sost='zanyat'), 'окно в ходе'),
    (dict(sid=''), 'нет сессии'),
])
def test_razdaj_нет_если(h, kw, chto):
    svobodnoe(h, m(30), **kw)
    h.shag(m(30))
    assert not h.eps('razdaj'), chto


def test_razdaj_нет_при_фоне_и_старом_снимке_и_коротком_простое(h):
    svobodnoe(h, m(30))
    h.c.execute("INSERT INTO metki(mashina, sessiya, fon_ts) VALUES('common','s2',?)", ((m(30) - timedelta(minutes=20)).isoformat(),))
    h.c.commit()
    h.shag(m(30))
    assert not h.eps('razdaj')                                                         # фон (<180 мин) — не простой
    h.c.execute("UPDATE metki SET fon_ts=?", ((m(30) - timedelta(minutes=300)).isoformat(),))
    h.c.commit()
    h.shag(m(30))
    assert h.eps('razdaj')                                                             # фон старше 3 ч — уже не «ждёт фон»
    h2 = fresh(h, 'x')
    svobodnoe(h2, m(30), mn=10)
    h2.shag(m(30))
    assert not h2.eps('razdaj')                                                        # простой 10 мин < 15
    h3 = fresh(h, 'y')
    svobodnoe(h3, m(30))
    h3.shag(m(33))                                                                     # снимок 3 мин назад — не свежий (≤2 мин)
    assert not h3.eps('razdaj')


def test_razdaj_гаснет_выдачей_с_принял(h):
    svobodnoe(h, m(30))
    h.D('novaya', 'Z8', T0, tekst='вторая в очереди')
    h.D('ochered', 'Z8', T0)
    h.shag(m(30))
    h.D('naznacheno', 'Z7', m(31), okno='common/рабочий 2', brief=h.brief())
    h.shag(m(32))
    assert h.eps('razdaj')[0]['sostoyanie'] == 'otkryt'                                # НАЗНАЧЕНА без ПРИНЯЛ — ещё не принято (Z8 ждёт)
    W = dict(Z='Z7', nz=ZZ.nz_dlya(DT, 'Z7-n1'), poruchenie='Z7-n1', kto='р2')
    h.rab('prinyal', W, m(33), otpechatok=ZZ.sha(open(h.brief(), 'rb').read())[:12])
    h.shag(m(34))
    assert h.eps('razdaj')[0]['pogashen_pochemu'] == 'окно получило НАЗНАЧЕНА+ПРИНЯЛ'


def test_razdaj_гаснет_пустой_очередью(h):
    svobodnoe(h, m(30))
    h.shag(m(30))
    assert h.eps('razdaj')
    h.D('otmenena', 'Z7', m(31), tekst='не задача: очередь опустела')
    h.shag(m(32))
    assert h.eps('razdaj')[0]['pogashen_pochemu'] == 'очередь пуста'


# ── квитанции ──

def test_kvit_dal_гасит_только_принял_за_10_мин(h):
    svobodnoe(h, m(30))
    h.shag(m(30))
    ep = h.eps('razdaj')[0]
    ok, tx = h.kvit(ep, 'dal', 'Z7-n1', m(31))
    assert ok and 'ПРИНЯЛ должен прийти за 10 мин' in tx
    n = len(h.sent)
    h.shag(m(35))
    assert len(h.sent) == n                                                            # по квитанции «выдал» — молчим, ждём ПРИНЯЛ
    h.shag(m(42))                                                                      # 11 мин, ПРИНЯЛ не пришёл
    ep = h.eps('razdaj')[0]
    assert ep['sostoyanie'] == 'otkryt' and 'квитанция без выдачи' in ep['tekst'] and ep['kvit_vid'] is None
    assert len(h.sent) == n + 1 and 'квитанция без выдачи' in h.sent[-1]


def test_kvit_dal_принял_гасит(h):
    svobodnoe(h, m(30))
    h.shag(m(30))
    ep = h.eps('razdaj')[0]
    h.D('naznacheno', 'Z7', m(31), okno='common/рабочий 2', brief=h.brief())
    ok, tx = h.kvit(ep, 'dal', 'Z7-n1', m(31))
    assert ok, tx
    W = dict(Z='Z7', nz=ZZ.nz_dlya(DT, 'Z7-n1'), poruchenie='Z7-n1', kto='р2')
    h.rab('prinyal', W, m(33), otpechatok=ZZ.sha(open(h.brief(), 'rb').read())[:12])
    h.shag(m(34))
    assert h.eps('razdaj')[0]['sostoyanie'] == 'pogashen'
    assert h.eps('razdaj')[0]['pogashen_pochemu'] == 'квитанция dal: ПРИНЯЛ Z7-n1'


def test_kvit_dal_принял_раньше_квитанции_засчитан_старый_нет(h):
    svobodnoe(h, m(30))
    h.shag(m(30))
    ep = h.eps('razdaj')[0]
    o = h.D('naznacheno', 'Z7', m(31), okno='common/рабочий 2', brief=h.brief())
    h.rab('prinyal', dict(Z='Z7', nz=o['nz'], poruchenie='Z7-n1', kto='р2'), m(32), otpechatok=o['otpechatok'][:12])    # принял за секунды — до того как директор послал квитанцию
    assert h.kvit(ep, 'dal', 'Z7-n1', m(33))[0]
    h.shag(m(34))
    assert h.eps('razdaj')[0]['pogashen_pochemu'] == 'квитанция dal: ПРИНЯЛ Z7-n1'
    h2 = fresh(h, 'старый')                                                            # ПРИНЯЛ, что был ДО эпизода, выдачей не считается
    W = h2.v_hod('Z8')
    svobodnoe(h2, m(30))
    h2.shag(m(30))
    ep2 = h2.eps('razdaj')[0]
    assert h2.kvit(ep2, 'dal', 'Z8-n1', m(31))[0]
    h2.shag(m(36))
    assert h2.eps('razdaj')[0]['sostoyanie'] == 'otkryt' and h2.eps('razdaj')[0]['kvit_vid'] == 'dal' and W


def test_kvit_dal_чужое_поручение_не_засчитывается(h):
    svobodnoe(h, m(30))
    h.D('novaya', 'Z8', T0, tekst='вторая в очереди')
    h.D('ochered', 'Z8', T0)
    h.shag(m(30))
    ep = h.eps('razdaj')[0]
    h.D('naznacheno', 'Z7', m(31), okno='common/рабочий 2', brief=h.brief())
    assert h.kvit(ep, 'dal', 'Z7-n1', m(31))[0]
    h.D('osvobodil', 'Z7', m(32), prover_do='2026-12-24T05:00Z')
    h.D('ochered', 'Z7', m(32))
    o2 = h.D('naznacheno', 'Z7', m(33), okno='common/рабочий 2', brief=h.brief())
    h.rab('prinyal', dict(Z='Z7', nz=o2['nz'], poruchenie='Z7-n2', kto='р2'), m(34), otpechatok=o2['otpechatok'][:12])
    h.shag(m(35))
    assert h.eps('razdaj')[0]['pogashen_pochemu'] == 'окно получило НАЗНАЧЕНА+ПРИНЯЛ'       # n1 никто не принимал — квитанция «выдал n1» не засчитана


def test_kvit_dal_формат_поручения(h):
    h.v_hod()
    h.shag(m(31))
    ep = h.eps('bez_hoda')[0]
    ok, tx = h.kvit(ep, 'dal', 'не-поручение', m(32))
    assert not ok and 'Z107-n2' in tx
    assert h.kvit(ep, 'dal', None, m(32))[0] is False
    assert h.kvit(dict(ep, klyuch='нет такого'), 'dal', 'Z1-n1', m(32))[0] is False
    assert h.kvit(ep, 'неведомо', None, m(32))[0] is False


def test_kvit_zhdat_молчим_возраст_прежний_третий_запрещён(h):
    h.v_hod()
    h.shag(m(31))
    ep = h.eps('bez_hoda')[0]
    n = len(h.sent)
    ok, tx = h.kvit(ep, 'zhdat', '2026-12-24T02:00Z', m(32))
    assert ok and 'перенос 1 из 2' in tx
    h.shag(m(58))
    h.shag(m(59))
    assert len(h.sent) == n                                                            # до 02:00 (m(60)) молчим
    assert h.eps('bez_hoda')[0]['start_ts'] == ep['start_ts']                          # возраст прежний
    h.shag(m(62))
    assert len(h.sent) == n + 1                                                        # срок прошёл — снова говорим
    ok2, tx2 = h.kvit(h.eps('bez_hoda')[0], 'zhdat', '2026-12-24T03:00Z', m(63))
    assert ok2 and 'перенос 2 из 2' in tx2
    ok3, tx3 = h.kvit(h.eps('bez_hoda')[0], 'zhdat', '2026-12-24T04:30Z', m(64))
    assert not ok3 and 'третий перенос запрещён' in tx3
    assert h.eps('bez_hoda')[0]['utro'] == 1 and h.eps('bez_hoda')[0]['otlozhenij'] == 2


def test_kvit_zhdat_срок_только_вперёд_и_до_4_часов_и_в_формате_UTC(h):
    h.v_hod()
    h.shag(m(31))
    ep = h.eps('bez_hoda')[0]
    assert not h.kvit(ep, 'zhdat', '2026-12-24T01:00Z', m(32))[0]
    assert not h.kvit(ep, 'zhdat', '2026-12-24T07:00Z', m(32))[0]
    assert not h.kvit(ep, 'zhdat', 'завтра утром', m(32))[0]
    assert h.eps('bez_hoda')[0]['otlozhenij'] == 0


def test_kvit_zakryt_только_если_причина_ушла(h):
    W = h.v_hod()
    h.shag(m(31))
    ep = h.eps('bez_hoda')[0]
    ok, tx = h.kvit(ep, 'zakryt', None, m(32))
    assert not ok and 'причина не ушла' in tx and h.eps('bez_hoda')[0]['sostoyanie'] == 'otkryt'
    h.rab('hod', W, m(33), tekst='ход')
    ok, tx = h.kvit(ep, 'zakryt', None, m(34))
    assert ok and h.eps('bez_hoda')[0]['pogashen_pochemu'].startswith('квитанция zakryt')


# ── отправка: одна строка, повтор, недоставка, режимы ──

def test_недоставка_повтор_через_2_мин_и_без_повтора_раньше(h):
    h.v_hod()
    h.fail = 'в окне открыт выбор'
    r = h.shag(m(31))
    assert r['nedostavleno'] == 1 and h.sent == [] and h.eps()[0]['nedostavleno'] == 1
    h.fail = ''
    h.shag(m(32))
    assert h.sent == []                                                                # 1 мин — ещё рано, хотя доставка уже работает
    h.shag(m(34))
    assert len(h.sent) == 1 and h.eps()[0]['nedostavleno'] == 0
    h.shag(m(35))
    assert len(h.sent) == 1


def test_одна_строка_на_все_открытые_и_новый_сразу(h):
    W1 = h.v_hod('Z1')
    h.v_hod('Z2', okno='common/рабочий 2')
    h.shag(m(31))
    assert len(h.sent) == 1 and h.sent[0].count('нет хода') == 2 and h.sent[0].startswith('[будильник журнала → директор]')
    h.rab('stop', W1, m(33), tekst='встал')
    h.shag(m(33))
    assert len(h.sent) == 2 and 'СТОП' in h.sent[1]                                    # новый эпизод — сразу, не ждёт 15 мин


def test_режим_ten_ничего_не_шлёт_но_считает(h):
    h.v_hod()
    r = h.shag(m(31), rezh='ten')
    assert h.sent == [] and r['otpravleno'] == 1
    lines = [json.loads(x) for x in open(h.ten, encoding='utf-8')]
    assert len(lines) == 1 and lines[0]['strok'] == 1 and 'нет хода' in lines[0]['tekst']
    assert all(e['rezhim'] == 'ten' for e in h.eps())
    h.shag(m(32), rezh='vkl')                                                         # боевой режим — свои эпизоды, тень не расходует будущую тревогу
    assert len(h.sent) == 1 and {e['rezhim'] for e in h.eps()} == {'ten', 'vkl'}


def test_утренняя_сводка_60_мин_без_квитанции(h):
    h.v_hod()
    h.shag(m(31))
    assert E.utro_stroki(h.c, 'vkl') == []
    h.shag(m(31 + 60))
    s = E.utro_stroki(h.c, 'vkl')
    assert len(s) == 1 and 'без квитанции' in s[0]
    ep = h.eps()[0]
    h2 = fresh(h, 'q')
    h2.v_hod()
    h2.shag(m(31))
    h2.kvit(h2.eps()[0], 'zhdat', '2026-12-24T05:00Z', m(32))
    h2.shag(m(100))
    assert E.utro_stroki(h2.c, 'vkl') == [] and ep                                           # получена квитанция — в утреннюю строку не идёт


# ── вход, журнал, перенос сторожа ──

def vhod(ne=(), rash=(), ned=()):
    return dict(sverka=dict(zakryt=[], rashozhdeniya=list(rash), ne_razobrano=list(ne)), nedostupno=list(ned))


def test_vhod_порог_5_10_20_и_гаснет_закрытием_но_не_при_недоступной_машине(h):
    key = 'common/tg-remlab/501'
    ne = lambda mn: [dict(klyuch=key, vozrast_min=mn, nachalo='сделай то-то')]          # noqa: E731
    h.shag(m(4), vhod=vhod(ne(4)))
    assert h.sent == []
    h.shag(m(6), vhod=vhod(ne(6)))
    assert len(h.sent) == 1 and 'слово владельца common/tg-remlab/501 без разбора 6 мин' in h.sent[0]
    h.shag(m(8), vhod=vhod(ne(8)))
    assert len(h.sent) == 1                                                            # тот же порог — повтор не по 15 мин, а по новому порогу
    h.shag(m(11), vhod=vhod(ne(11)))
    assert len(h.sent) == 2
    h.shag(m(30), vhod=vhod(ne(30)))
    assert len(h.sent) == 3
    h.shag(m(31), vhod=vhod([], ned=['common']))                                       # машина не прочиталась — строки нет, это не «закрыто»
    assert h.eps('vhod')[0]['sostoyanie'] == 'otkryt'
    h.shag(m(32), vhod=None)                                                           # опрос не делался — состояние неизвестно
    assert h.eps('vhod')[0]['sostoyanie'] == 'otkryt'
    h.shag(m(33), vhod=vhod([], ned=[]))
    assert h.eps('vhod')[0]['sostoyanie'] == 'pogashen'


def test_vhod_правка_слова_подсказка_с_ключом_правки_а_не_нулём(h):
    h.shag(m(6), vhod=vhod([dict(klyuch='common/tg-remlab/501/2', vozrast_min=6, nachalo='правка', redakciya=2)]))
    assert len(h.sent) == 1 and 'правка слова владельца (ред. 2)' in h.sent[0] and 'common/tg-remlab/501/2 (не /0' in h.sent[0]
    h.shag(m(8), vhod=vhod([dict(klyuch='common/tg-remlab/502', vozrast_min=8, nachalo='слово')]))
    assert 'не /0' not in h.sent[-1]                                                         # слово без правок — подсказка прежняя


def test_vhod_расхождение_и_гашение(h):
    r = dict(vid='adres_bez_zapisi', klyuch='algor/tg-sup2/77', chto='строка закрыта «задача Z9», а у Z9 в журнале задач этого TG нет')
    h.shag(m(1), vhod=vhod(rash=[r]))
    assert len(h.sent) == 1 and 'вход algor/tg-sup2/77' in h.sent[0]
    h.shag(m(2), vhod=vhod())
    assert h.eps('vhod')[0]['sostoyanie'] == 'pogashen'


def test_журнал_повреждён_эпизод_и_гаснет_починкой(h):
    h.v_hod()
    with open(os.path.join(h.d, 'zhurnal.jsonl'), 'ab') as f:
        f.write(b'{"n": 99, "oborvano')
    h.shag(m(1))
    ep = h.eps('zhurnal')[0]
    assert 'журнал повреждён' in ep['tekst'] and len(h.sent) == 1
    ZZ.pochinit(h.d, m(2))
    h.shag(m(3))
    assert h.eps('zhurnal')[0]['sostoyanie'] == 'pogashen'


def test_запись_мимо_команды_эпизод(h):
    h.v_hod()
    p = os.path.join(h.d, 'zhurnal.jsonl')
    s = open(p, encoding='utf-8').read().replace('проба задачи', 'правлено руками')
    open(p, 'w', encoding='utf-8').write(s)
    h.shag(m(1))
    assert 'запись мимо команды' in h.eps('zhurnal')[0]['tekst']


def test_отложенный_квитанцией_эпизод_не_идёт_в_общую_строку(h):
    h.D('novaya', 'Z1', T0, tekst='первая')
    h.shag(m(16))
    ep1 = h.eps('novaya')[0]
    ok, _ = h.kvit(ep1, 'zhdat', '2026-12-24T03:00Z', m(17))
    assert ok
    h.D('novaya', 'Z2', m(10), tekst='вторая')
    h.shag(m(26))                                                                      # Z2 созрела, Z1 отложена до 03:00
    assert 'Z2' in h.sent[-1] and 'Z1 ' not in h.sent[-1]                              # молчим до срока и в общей строке тоже
    h.shag(m(26 + 15))
    assert len(h.sent) == 2                                                            # Z2 уже показана — не повторяем; Z1 отложена
    h.shag(m(125))                                                                     # срок отсрочки вышел — Z1 возвращается в строку, один раз
    assert len(h.sent) == 3 and 'Z1 ' in h.sent[-1] and 'Z2' not in h.sent[-1]


def test_журнал_повреждён_квитанция_zakryt_не_гасит_живое_нарушение(h):
    h.v_hod()
    with open(os.path.join(h.d, 'zhurnal.jsonl'), 'ab') as f:
        f.write(b'{"n": 99, "oborvano')
    h.shag(m(1))
    ep = h.eps('zhurnal')[0]
    ok, tx = h.kvit(ep, 'zakryt', None, m(2))
    assert not ok and 'причина не ушла' in tx and h.eps('zhurnal')[0]['sostoyanie'] == 'otkryt'      # нарушение на месте — закрыть нельзя
    ZZ.pochinit(h.d, m(3))
    ok, tx = h.kvit(h.eps('zhurnal')[0], 'zakryt', None, m(4))
    assert ok and h.eps('zhurnal')[0]['sostoyanie'] == 'pogashen'                      # ушло — закрыть можно


def test_zadacha_kvit_zakryt_через_main_смотрит_свежее_нарушение_журнала(h, tmp_path):
    h.v_hod()
    with open(os.path.join(h.d, 'zhurnal.jsonl'), 'ab') as f:
        f.write(b'{"n": 99, "oborvano')
    h.shag(m(1))
    k = E.eid(h.eps('zhurnal')[0]['klyuch'])
    kw = dict(baza=str(tmp_path / 'rabochie.sqlite'))
    out = io.StringIO()
    assert ZZ.main(['kvit', k, 'zakryt', '--dt', DT], d=h.d, now=m(2), out=out, epizody_kw=kw) == 2          # настоящая команда: нарушение живое — отказ
    assert 'причина не ушла' in out.getvalue() and h.eps('zhurnal')[0]['sostoyanie'] == 'otkryt'
    ZZ.pochinit(h.d, m(3))
    assert ZZ.main(['kvit', k, 'zakryt', '--dt', DT], d=h.d, now=m(4), out=io.StringIO(), epizody_kw=kw) == 0
    assert h.eps('zhurnal')[0]['sostoyanie'] == 'pogashen'


def test_журнал_нарушение_вернулось_после_ухода_новый_эпизод_и_новая_строка(h):
    h.v_hod()
    p = os.path.join(h.d, 'zhurnal.jsonl')
    for i, mm in enumerate((1, 10)):
        with open(p, 'ab') as f:
            f.write(b'{"n": 99, "oborvano')
        h.shag(m(mm))
        ZZ.pochinit(h.d, m(mm + 1))
        h.shag(m(mm + 2))
        assert len(h.eps('zhurnal')) == i + 1 and h.eps('zhurnal', 'otkryt') == []
    assert len(h.sent) == 2                                                            # второй раз сигнал «журнал правили мимо команды» не молчит
    assert len({e['klyuch'] for e in h.eps('zhurnal')}) == 2


def test_журнал_повторный_шаг_не_плодит_эпизоды_одного_нарушения(h):
    h.v_hod()
    with open(os.path.join(h.d, 'zhurnal.jsonl'), 'ab') as f:
        f.write(b'{"n": 99, "oborvano')
    for mm in (1, 2, 3):
        h.shag(m(mm))
    assert len(h.eps('zhurnal')) == 1


def test_перенос_сторожа_эпизоды_курсор_и_суточная_граница(h, tmp_path):
    zh = str(tmp_path / 'storozh.jsonl')
    with open(zh, 'w', encoding='utf-8') as f:
        f.write(json.dumps(dict(ts='2026-12-24T00:50:00Z', stroki=['common · рабочий 2 не видно (экран/статус)', 'алерт два'])) + '\n')
        f.write(json.dumps(dict(ts='2026-12-22T00:00:00Z', stroki=['старая строка']), ensure_ascii=False) + '\n')           # старше суток — не берём
        f.write('мусор не json\n')
    with h.c:
        assert E.perenos_storozha(h.c, zh, m(1), 'vkl') == 2
        assert h.c.execute("SELECT poz FROM kursor WHERE imya='storozh_ep_vkl'").fetchone()[0] == os.path.getsize(zh)     # курсор — конец прочитанного (включая мусорную строку)
        assert E.perenos_storozha(h.c, zh, m(2), 'vkl') == 0                           # курсор: второй проход ничего нового
    assert {e['vid'] for e in h.eps()} == {'storozh'} and len(h.eps()) == 2
    with open(zh, 'a', encoding='utf-8') as f:
        f.write(json.dumps(dict(ts='2026-12-24T01:03:00Z', stroki=['новая']), ensure_ascii=False) + '\n')
    with h.c:
        assert E.perenos_storozha(h.c, zh, m(4), 'vkl') == 1
    r = h.shag(m(5))
    assert len(h.sent) == 1 and h.sent[0].count('сторож') == 3 and 'алерт два' in h.sent[0]
    with h.c:
        E.pogasit_storozh(h.c, m(6))
        assert len(h.eps(sost='otkryt')) == 3                                          # строка только что была — состояние живо
        E.pogasit_storozh(h.c, m(400))
    assert h.eps(sost='otkryt') == []                                                  # не повторялась больше 75 мин — состояние ушло, гаснет


def _storozh_fajl(tmp_path, *stroki):
    zh = str(tmp_path / 'storozh.jsonl')
    with open(zh, 'w', encoding='utf-8') as f:
        for i, s in enumerate(stroki):
            f.write(json.dumps(dict(ts=f'2026-12-24T00:5{i}:00Z', stroki=[s]), ensure_ascii=False) + '\n')
    return zh


def _kursor(c, imya):
    r = c.execute('SELECT poz FROM kursor WHERE imya=?', (imya,)).fetchone()
    return r[0] if r else None


def test_перенос_сторожа_тень_не_съедает_строки_боевого_режима(h, tmp_path):
    zh = _storozh_fajl(tmp_path, 'тревога один', 'тревога два')
    with h.c:
        assert E.perenos_storozha(h.c, zh, m(1), 'ten') == 2                           # ночью тень прочитала файл целиком…
        assert _kursor(h.c, 'storozh_ep_ten') == os.path.getsize(zh) and _kursor(h.c, 'storozh_ep_vkl') is None
        assert E.perenos_storozha(h.c, zh, m(2), 'vkl') == 2                           # …а при vkl строки всё равно становятся боевыми эпизодами
    assert sorted(e['rezhim'] for e in h.eps('storozh')) == ['ten', 'ten', 'vkl', 'vkl']


def test_перенос_сторожа_первый_раз_с_курсора_обхода_без_повтора_уже_отданного(h, tmp_path):
    zh = _storozh_fajl(tmp_path, 'уже отдана обходом', 'ещё не отдана')
    pervaya = len(open(zh, 'rb').readline())
    with h.c:
        h.c.execute("INSERT INTO kursor VALUES('storozh', ?)", (pervaya,))             # обход дошёл до конца первой строки
        assert E.perenos_storozha(h.c, zh, m(1), 'vkl') == 1
    assert [e['tekst'].split(' · ')[0] for e in h.eps('storozh')] == ['ещё не отдана']


def test_перенос_сторожа_при_vkl_курсор_обхода_идёт_следом_и_не_откатывается(h, tmp_path):
    zh = _storozh_fajl(tmp_path, 'а', 'б')
    razmer = os.path.getsize(zh)
    with h.c:
        E.perenos_storozha(h.c, zh, m(1), 'ten')
        assert _kursor(h.c, 'storozh') is None                                         # тень курсор обхода не двигает: обход ещё сам отдаёт строки
        E.perenos_storozha(h.c, zh, m(2), 'vkl')
        assert _kursor(h.c, 'storozh') == razmer                                       # откат режима не повторит строки за сутки
        h.c.execute("UPDATE kursor SET poz=? WHERE imya='storozh'", (razmer + 1000,))
        with open(zh, 'a', encoding='utf-8') as f:
            f.write(json.dumps(dict(ts='2026-12-24T01:03:00Z', stroki=['в']), ensure_ascii=False) + '\n')
        E.perenos_storozha(h.c, zh, m(4), 'vkl')
        assert _kursor(h.c, 'storozh') == razmer + 1000                                 # назад не идёт: max из двух


def test_перенос_сторожа_без_файла_и_без_полной_строки(h, tmp_path):
    with h.c:
        assert E.perenos_storozha(h.c, str(tmp_path / 'нет.jsonl'), m(1), 'vkl') == 0
    zh = tmp_path / 'z.jsonl'
    zh.write_text(json.dumps(dict(ts='2026-12-24T00:50:00Z', stroki=['x'])), encoding='utf-8')     # без \n — запись ещё идёт
    with h.c:
        assert E.perenos_storozha(h.c, str(zh), m(1), 'vkl') == 0


# ── живой шаг, команды, интеграция ──

def test_шаг_зhivoj_off_и_нет_журнала(h, tmp_path):
    assert E.shag_zhivoj(m(1), d=h.d, baza=str(tmp_path / 'rabochie.sqlite'), rezh='off') == dict(rezhim='off')
    r = E.shag_zhivoj(m(1), d=str(tmp_path / 'нет'), baza=str(tmp_path / 'rabochie.sqlite'), rezh='vkl')
    assert r['zhurnal'] == 'ещё не начат'
    r = E.shag_zhivoj(m(1), d=h.d, baza=str(tmp_path / 'нет.sqlite'), rezh='vkl')
    assert 'рабочих нет' in r['rabochie']


def test_шаг_живой_целиком_и_режим_из_файла(h, tmp_path, monkeypatch):
    h.v_hod()
    f = tmp_path / 'rezhimy.json'
    f.write_text(json.dumps({'budilnik_v1': 'vkl'}), encoding='utf-8')
    monkeypatch.setenv('AD2_REZHIMY', str(f))
    assert E.rezhim() == 'vkl'
    r = E.shag_zhivoj(m(31), d=h.d, baza=str(tmp_path / 'rabochie.sqlite'), otpravit=h.otp, storozh=str(tmp_path / 'нет.jsonl'), v_teni=())          # v_teni=() — вид созрел; умолчание проверяет тест про сутки ХОД
    assert r['rezhim'] == 'vkl' and r['otpravleno'] == 1 and len(h.sent) == 1
    f.write_text(json.dumps({'budilnik_v1': 'predlozhenie'}), encoding='utf-8')
    assert E.rezhim() == 'ten'                                                         # прочие значения — тень
    f.write_text(json.dumps({'budilnik_v1': 'off'}), encoding='utf-8')
    assert E.rezhim() == 'off'
    f.write_text('{}', encoding='utf-8')
    assert E.rezhim() == 'ten'                                                         # по умолчанию — тень


TG = 'common/tg-remlab/5086/1'
KL = 'common/tg-remlab/5086'


def vhod_zakryt_spisok(*par):
    """Сверка видит строки с решением в журнале, но открытые: (tg, адрес)."""
    return dict(sverka=dict(zakryt=list(par), rashozhdeniya=[], ne_razobrano=[]), nedostupno=[])


def test_dozakryt_vkl_закрывает_сама_после_ожидания(h):
    h.D('novaya', 'Z1', T0, tekst='проба', tg=TG)
    ev = ZZ.chitat(h.d)[0]
    zv = []
    v = vhod_zakryt_spisok((TG, 'задача Z1'))
    r = E.dozakryt_vhod(v, ev, m(1), 'vkl', lambda tg, ad: zv.append((tg, ad)) or '')
    assert zv == [] and r['neprikryto'] == []                                         # решению 1 мин: команда сама закрывает — не лезем
    r = E.dozakryt_vhod(v, ev, m(3), 'vkl', lambda tg, ad: zv.append((tg, ad)) or '')
    assert zv == [(TG, 'задача Z1')] and r['neprikryto'] == []
    r = E.dozakryt_vhod(v, ev, m(3), 'vkl', lambda tg, ad: 'код 255: ssh')
    assert r['neprikryto'] == [dict(klyuch=KL, tg=TG, adres='задача Z1', pochemu='код 255: ssh')]
    assert E.dozakryt_vhod(None, ev, m(3), 'vkl') is None


def test_dozakryt_ten_только_видит_и_ничего_не_закрывает(h):
    h.D('novaya', 'Z1', T0, tekst='проба', tg=TG)
    ev = ZZ.chitat(h.d)[0]
    zv = []
    r = E.dozakryt_vhod(vhod_zakryt_spisok((TG, 'задача Z1')), ev, m(5), 'ten', lambda tg, ad: zv.append(tg) or '')
    assert zv == [] and [x['klyuch'] for x in r['neprikryto']] == [KL] and 'ten' in r['neprikryto'][0]['pochemu']


def test_neprikryta_эпизод_поднимается_и_гаснет_когда_строка_закрыта(h):
    h.D('novaya', 'Z1', T0, tekst='проба', tg=TG)
    npk = dict(vhod_zakryt_spisok(), neprikryto=[dict(klyuch=KL, tg=TG, adres='задача Z1', pochemu='код 255: ssh')])
    h.shag(m(6), vhod=npk)
    ep = h.eps('vhod')
    assert len(ep) == 1 and 'решение «задача Z1» в журнале задач есть, а строка владельца открыта' in ep[0]['tekst'] and 'код 255' in ep[0]['tekst'] and any('открыта' in s for s in h.sent)
    h.shag(m(7), vhod=npk)
    assert h.eps('vhod')[0]['sostoyanie'] == 'otkryt'
    h.shag(m(8), vhod=None)                                                           # опроса не было — состояние неизвестно
    assert h.eps('vhod')[0]['sostoyanie'] == 'otkryt'
    h.shag(m(9), vhod=vhod())                                                         # опрос: строки закрыты
    assert h.eps('vhod')[0]['sostoyanie'] == 'pogashen'


def test_шаг_живой_закрывает_строку_в_vkl_и_только_видит_в_ten(h, tmp_path):
    h.D('novaya', 'Z1', T0, tekst='проба', tg=TG)
    zv = []
    for rezh, ozhid in (('vkl', 0), ('ten', 1)):
        sub = tmp_path / rezh
        sub.mkdir()
        hh = H(sub)
        hh.D('novaya', 'Z1', T0, tekst='проба', tg=TG)
        E.shag_zhivoj(m(10), d=hh.d, baza=str(sub / 'rabochie.sqlite'), rezh=rezh, otpravit=hh.otp, storozh=str(sub / 'нет.jsonl'), ten_log=hh.ten,
                      vhod_chitat=lambda: vhod_zakryt_spisok((TG, 'задача Z1')), vhod_zakryt=lambda tg, ad: zv.append((rezh, tg)) or '')
        assert len(hh.eps('vhod')) == ozhid, rezh
    assert zv == [('vkl', TG)]


def test_шаг_живой_vkl_закрыть_не_вышло_эпизод(h, tmp_path):
    h.D('novaya', 'Z1', T0, tekst='проба', tg=TG)
    E.shag_zhivoj(m(10), d=h.d, baza=str(tmp_path / 'rabochie.sqlite'), rezh='vkl', otpravit=h.otp, storozh=str(tmp_path / 'нет.jsonl'), ten_log=h.ten,
                  vhod_chitat=lambda: vhod_zakryt_spisok((TG, 'задача Z1')), vhod_zakryt=lambda tg, ad: 'код 2: старая копия')
    ep = h.eps('vhod')
    assert len(ep) == 1 and 'код 2: старая копия' in ep[0]['tekst'] and ep[0]['rezhim'] == 'vkl'


def test_утро_только_текущий_режим_и_пометка_тени(h, monkeypatch):
    h.v_hod()
    h.shag(m(31), rezh='ten')
    h.shag(m(31), rezh='vkl')
    h.shag(m(31 + 60), rezh='ten')
    h.shag(m(31 + 60), rezh='vkl')
    ten = E.utro_stroki(h.c, 'ten')
    assert len(ten) == 1 and ten[0].startswith('тень: ')
    vkl = E.utro_stroki(h.c, 'vkl')
    assert len(vkl) == 1 and not vkl[0].startswith('тень') and 'без квитанции' in vkl[0]
    assert E.utro_stroki(h.c, 'off') == []
    monkeypatch.setattr(E, 'rezhim', lambda: 'vkl')
    assert E.utro_stroki(h.c) == vkl                                                  # без режима в вызове — по budilnik_v1
    monkeypatch.setattr(E, 'rezhim', lambda: 'ten')
    assert E.utro_stroki(h.c) == ten


def test_утро_нет_таблицы_пусто(tmp_path):
    import sqlite3
    c = sqlite3.connect(str(tmp_path / 'x.sqlite'))
    assert E.utro_stroki(c, 'vkl') == []


def test_утро_в_сводке_директору_по_режиму(h, tmp_path, monkeypatch):
    import sqlite3
    import svodka_iz_bazy as sb
    h.v_hod()
    h.shag(m(31), rezh='ten')
    h.shag(m(31 + 60), rezh='ten')
    h.shag(m(31), rezh='vkl')
    h.shag(m(31 + 60), rezh='vkl')
    h.c.commit()
    ad2 = sqlite3.connect(str(tmp_path / 'ad2.sqlite'))                                # база AD2 лежит рядом с rabochie.sqlite
    monkeypatch.setattr(E, 'rezhim', lambda: 'vkl')
    s = sb.stroki_utro_zhurnala(ad2)
    assert len(s) == 1 and s[0].startswith('журнал задач, без квитанции: ') and 'тень' not in s[0]
    monkeypatch.setattr(E, 'rezhim', lambda: 'ten')
    s = sb.stroki_utro_zhurnala(ad2)
    assert len(s) == 1 and 'тень: ' in s[0]
    monkeypatch.setattr(E, 'rezhim', lambda: 'off')
    assert sb.stroki_utro_zhurnala(ad2) == []
    assert sb.stroki_utro_zhurnala(None) == [] and R.utro_dlya_svodki(str(tmp_path / 'net' / 'ad2.sqlite')) == []


def test_утро_в_настоящей_сводке_директору_только_текущего_режима(tmp_path, monkeypatch):
    import sqlite3
    from test_ad2_razbor_obhodov import podgotovit, svodka
    db = podgotovit(tmp_path, monkeypatch)
    c = sqlite3.connect(str(tmp_path / 'rabochie.sqlite'))
    E.zagruzit(c)
    for rezh, tekst in (('ten', 'теневая тревога'), ('vkl', 'боевая тревога')):
        c.execute('INSERT INTO epizody(klyuch, vid, z, por, start_n, start_ts, rezhim, tekst, okno, sessiya, porog, utro) VALUES(?,?,?,?,?,?,?,?,?,?,?,1)',
                  (f'k|{rezh}', 'bez_hoda', 'Z1', 'Z1-n1', 1, '2026-12-24T01:00:00Z', rezh, tekst, None, None, 30))
    c.commit()
    c.close()
    for rezh, est, net in (('vkl', 'боевая тревога', 'теневая'), ('ten', 'теневая тревога', 'боевая')):
        monkeypatch.setattr(E, 'rezhim', lambda rezh=rezh: rezh)
        proch = {}
        svodka(db, tmp_path, 'off', proch=proch)
        stroki = [x for x in proch['direktoru'] if x.startswith('журнал задач, без квитанции: ')]
        assert len(stroki) == 1 and est in stroki[0] and net not in stroki[0], (rezh, proch['direktoru'])
    monkeypatch.setattr(E, 'rezhim', lambda: 'off')
    proch = {}
    svodka(db, tmp_path, 'off', proch=proch)
    assert not [x for x in proch['direktoru'] if 'журнал задач' in x]


def test_утро_сбои_файла_и_базы_сводку_не_роняют(tmp_path, monkeypatch):
    import svodka_iz_bazy as sb
    (tmp_path / 'rabochie.sqlite').write_bytes(b'ne sqlite ' * 100)
    assert R.utro_dlya_svodki(str(tmp_path / 'ad2.sqlite')) == []                    # испорченный файл рабочих — пусто, не исключение
    assert sb.stroki_utro_zhurnala(object()) == []                                    # база AD2 не отвечает — пусто


def test_dozakryt_ожидание_для_каждого_вида_решения(h):
    ZZ.vypolnit('ne_zadacha', dict(id='nz1', dt=DT, tekst='вопрос про время', tg=TG), h.d, T0)
    ev = ZZ.chitat(h.d)[0]
    zv = []
    E.dozakryt_vhod(vhod_zakryt_spisok((TG, 'разобрано вопрос про время')), ev, m(1), 'vkl', lambda tg, ad: zv.append(tg) or '')
    assert zv == []                                                                  # 1 мин: команда ne-zadacha закрывает сама
    E.dozakryt_vhod(vhod_zakryt_spisok((TG, 'разобрано вопрос про время')), ev, m(3), 'vkl', lambda tg, ad: zv.append(tg) or '')
    assert zv == [TG]


def test_шаг_живой_vhod_читается_не_чаще_5_мин(h, tmp_path):
    h.v_hod()
    n = []
    kw = dict(d=h.d, baza=str(tmp_path / 'rabochie.sqlite'), rezh='ten', otpravit=h.otp, storozh=str(tmp_path / 'нет.jsonl'), ten_log=h.ten,
              vhod_chitat=lambda: n.append(1) or vhod())
    E.shag_zhivoj(m(1), **kw)
    E.shag_zhivoj(m(3), **kw)
    assert len(n) == 1
    E.shag_zhivoj(m(7), **kw)
    assert len(n) == 2


def test_zadacha_epizody_и_kvit_через_main(h, tmp_path):
    h.v_hod()
    h.shag(m(31))
    ep = h.eps()[0]
    out = io.StringIO()
    kw = dict(baza=str(tmp_path / 'rabochie.sqlite'))
    assert ZZ.main(['epizody', '--dt', DT], d=h.d, now=m(32), out=out, epizody_kw=kw) == 0
    assert E.eid(ep['klyuch']) in out.getvalue() and 'нет хода' in out.getvalue()
    out = io.StringIO()
    assert ZZ.main(['kvit', E.eid(ep['klyuch']), 'zhdat', '2026-12-24T02:30Z', '--dt', DT], d=h.d, now=m(32), out=out, epizody_kw=kw) == 0
    assert json.loads(out.getvalue())['ok'] is True
    assert ZZ.main(['kvit', E.eid(ep['klyuch']), 'zhdat', '2026-12-24T03:00Z', '--dt', 'чужой'], d=h.d, now=m(32), out=io.StringIO(), epizody_kw=kw) == 2     # без ключа директора — отказ
    assert h.eps('bez_hoda')[0]['otlozhenij'] == 1                                     # и перенос не записан
    out = io.StringIO()
    assert ZZ.main(['kvit', 'E00000', 'zakryt', '--dt', DT], d=h.d, now=m(33), out=out, epizody_kw=kw) == 2


def test_zadacha_otvet_через_main(h, tmp_path):
    W = h.v_hod()
    h.rab('zhdu', W, m(1), kogo='директора', do='2026-12-24T03:00Z')
    h.snim(m(7), [('рабочий 1', '%5', 'zhdyot', 's1', m(1).isoformat())])
    h.shag(m(7))
    ep = h.eps('vopros')[0]
    ins = []
    kw = dict(baza=str(tmp_path / 'rabochie.sqlite'), vstavka=lambda mm, p, tx: ins.append((mm, p, tx)) or '')
    out = io.StringIO()
    assert ZZ.main(['otvet', E.eid(ep['klyuch']), 'вариант', 'Б', '--dt', DT], d=h.d, now=m(8), out=out, epizody_kw=kw) == 0
    assert ins == [('common', '%5', 'вариант Б')] and ZZ.chitat(h.d)[0][-1]['cmd'] == 'otvet_vstavlen'
    assert json.loads(out.getvalue())['vstavleno'] == 'common/рабочий 1'


def test_budilnik_шаг_журнала_не_ломает_сторожа_и_не_шлёт_в_proba(tmp_path):
    called = []
    def shag(now, **kw):
        called.append(kw)
        return dict(rezhim='vkl', stroka='[будильник] x', nedostavleno=0)
    argv_state = str(tmp_path / 'st.json')
    kod = B.main([], now=T0, state=argv_state, rezhim='off', otpr=lambda m_: '', zhurnal_shag=shag)
    assert kod == 0 and len(called) == 1
    called.clear()
    B.main(['--proba'], now=T0, state=argv_state, rezhim='off', zhurnal_shag=shag)
    assert called == []                                                                # --proba ничего не отправляет и не пишет
    called.clear()
    B.main([], now=T0, state=argv_state, rezhim='off')
    assert called == []                                                                # по умолчанию (в тестах) шаг журнала не вызывается
    def упал(now, **kw):
        raise RuntimeError('база заблокирована')
    assert B.main([], now=T0, state=argv_state, rezhim='off', zhurnal_shag=упал) == 1  # упавший шаг журнала — код 1 и сообщение, но без исключения наружу
    def не_дошло(now, **kw):
        return dict(rezhim='vkl', stroka='x', nedostavleno=1)
    assert B.main([], now=T0, state=argv_state, rezhim='off', zhurnal_shag=не_дошло) == 1


def test_rabochie_zz_iz_zhurnala_и_обход_не_дублирует(h, monkeypatch, tmp_path):
    assert R.zz_iz_zhurnala(str(tmp_path / 'нет')) is None                              # журнала нет — реестр, как было
    h.v_hod('Z1')
    h.D('novaya', 'Z2', T0, tekst='вторая')
    h.D('otmenena', 'Z2', m(1), tekst='не задача: отменена в тесте')
    zj = R.zz_iz_zhurnala(h.d)
    assert zj == [dict(id='Z1', gde='', pr=0)]
    monkeypatch.setattr(R, 'budilnik_vkl', lambda: True)
    monkeypatch.setattr(R, 'dostavka_storozha', lambda *a, **k: (_ for _ in ()).throw(AssertionError('обход не должен звать при vkl')))
    out = R.obhod(str(tmp_path / 'a.sqlite'), m(5), otvety=dict(okna=[], zhurnal=None, oshibki=[]), rabochie=str(tmp_path / 'r2.sqlite'), dostavit=True)
    assert out['stroki'] is not None
    monkeypatch.setattr(R, 'budilnik_vkl', lambda: False)
    called = []
    monkeypatch.setattr(R, 'dostavka_storozha', lambda *a, **k: called.append(1) or [])
    R.obhod(str(tmp_path / 'a.sqlite'), m(6), otvety=dict(okna=[], zhurnal=None, oshibki=[]), rabochie=str(tmp_path / 'r3.sqlite'), dostavit=True)
    assert called == [1]                                                               # при ten/off старый путь доставки работает как раньше


def test_rabochie_без_окна_берёт_открытые_из_журнала(h, monkeypatch, tmp_path):
    h.v_hod('Z1')
    monkeypatch.setattr(ZZ, 'DIR', h.d)
    monkeypatch.setattr(R, 'budilnik_vkl', lambda: True)
    rf = str(tmp_path / 'r4.sqlite')
    c = R.otkryt(rf)
    c.execute("INSERT INTO porucheniya VALUES('common','sA',?,'brif','Z1','[]')", ((m(300) - timedelta(minutes=300)).isoformat(),))
    c.execute("INSERT INTO sessii VALUES('common','sA',?,?,0)", ((m(300) - timedelta(minutes=300)).isoformat(), (m(300) - timedelta(minutes=90)).isoformat()))
    c.commit()
    c.close()
    ot = dict(okna=[], zhurnal=None, oshibki=[])
    out = R.obhod(str(tmp_path / 'a.sqlite'), m(300), otvety=ot, rabochie=rf, dostavit=False)
    assert any(x.startswith('Z1 (в реестре 0 %) без окна') for x in out['stroki'])            # реестра нет (a.sqlite пуст), открытая Z — из журнала


def test_приёмка_возраст_от_статуса_а_не_от_привязки_TG(h):
    W = h.v_hod()
    h.rab('sdal', W, m(1), sha=SHA)
    h.D('privyazat', 'Z1', m(29), tg='common/tg-remlab/5086/1')                       # событие директора по Z не «двигает» срок приёмки
    h.shag(m(32))
    assert len(h.eps('priyomka')) == 1 and 'сдано 31 мин назад' in h.eps('priyomka')[0]['tekst']


def test_otvet_чужая_сессия_в_окне_не_вставляется(h):
    W = h.v_hod()
    h.rab('zhdu', W, m(1), kogo='директора', do='2026-12-24T03:00Z')
    h.snim(m(7), [('рабочий 1', '%5', 'zhdyot', 's1', m(1).isoformat())])
    h.shag(m(7))
    ep = h.eps('vopros')[0]
    h.snim(m(8), [('рабочий 1', '%5', 'zhdyot', 's-другая')])                          # окно очищено и занято другой сессией
    x = type('X', (), dict(pos=[E.eid(ep['klyuch']), 'ответ'], dt=DT, kto='д', id=None))()
    ins = []
    with pytest.raises(ZZ.Otkaz, match='другая сессия'):
        E.komanda('otvet', x, h.d, m(8), io.StringIO(), baza=str(h.tmp / 'rabochie.sqlite'), vstavka=lambda *a: ins.append(a) or '')
    assert ins == []


def test_otvet_только_на_открытый_вопрос_и_с_текстом(h):
    W = h.v_hod()
    h.shag(m(31))
    ep = h.eps('bez_hoda')[0]
    x = type('X', (), dict(pos=[E.eid(ep['klyuch']), 'ответ'], dt=DT, kto='д', id=None))()
    with pytest.raises(ZZ.Otkaz, match='вопрос рабочего'):
        E.komanda('otvet', x, h.d, m(32), io.StringIO(), baza=str(h.tmp / 'rabochie.sqlite'), vstavka=lambda *a: '')
    x2 = type('X', (), dict(pos=[], dt=DT, kto='д', id=None))()
    with pytest.raises(ZZ.Otkaz, match='номер эпизода'):
        E.komanda('otvet', x2, h.d, m(32), io.StringIO(), baza=str(h.tmp / 'rabochie.sqlite'))


def test_otvet_в_журнале_только_при_действующем_поручении(h):
    h.D('novaya', 'Z1', T0, tekst='без поручения')
    with pytest.raises(ZZ.Otkaz, match='нет действующего поручения'):
        ZZ.vypolnit('otvet', dict(Z='Z1', id='o1', dt=DT, ver=1, epizod='Eabcde', tekst='да'), h.d, m(1))
    with pytest.raises(ZZ.Otkaz, match='верный --dt'):
        ZZ.vypolnit('otvet', dict(Z='Z1', id='o2', dt='чужой', ver=1, epizod='Eabcde', tekst='да'), h.d, m(1))


def test_budilnik_vkl_читает_режим(monkeypatch, tmp_path):
    f = tmp_path / 'rezhimy.json'
    monkeypatch.setenv('AD2_REZHIMY', str(f))
    f.write_text(json.dumps({'budilnik_v1': 'vkl'}), encoding='utf-8')
    assert R.budilnik_vkl() is True
    f.write_text(json.dumps({'budilnik_v1': 'ten'}), encoding='utf-8')
    assert R.budilnik_vkl() is False
    f.write_text('сломано', encoding='utf-8')
    assert R.budilnik_vkl() is False                                                   # ошибка — «нет», обход как был


def test_режим_budilnik_v1_зарегистрирован():
    import resheniya
    assert 'budilnik_v1' in resheniya.PUNKTY


def test_vstavit_v_panel_идёт_через_puls_по_id_панели():
    import puls
    zvano = []

    class R_:
        def __init__(self, kod):
            self.returncode, self.stdout, self.stderr = kod, '', 'err'

    def run(cmd, **kw):
        zvano.append((cmd, kw))
        return R_(3)
    assert E.vstavit_v_panel('common', '%7', 'ответ\nв две строки', run=run) == puls.KODY[3]       # окно выбора — отказ тем же текстом, что у пульса
    cmd, kw = zvano[0]
    sh = cmd[-1]
    assert kw['input'] == 'ответ\nв две строки' and '#{pane_id}' in sh and 'paste-buffer -p -d' in sh and "p=%7;" in sh
    assert 'send-keys -t "$p" -l' not in sh                                            # без шапки пульса: ответ вставляется как есть
    assert E.vstavit_v_panel('common', '%7', 'x', run=lambda c, **k: R_(0)) == ''


def test_в_epizody_нет_своего_tmux():
    src = open(os.path.join(HERE, '..', '..', 'direktor', 'ad2', 'epizody.py'), encoding='utf-8').read()
    for chto in ('send-keys', 'paste-buffer', 'load-buffer', 'capture-pane'):
        assert chto not in src, f'{chto}: вставка и чтение окна — только через puls'


def test_puls_ekran_paneli_чтение():
    import puls

    class R_:
        def __init__(self, kod, out=''):
            self.returncode, self.stdout = kod, out
    assert puls.ekran_paneli('common', '%5', run=lambda c, **k: R_(0, 'экран')) == 'экран'
    assert puls.ekran_paneli('common', '%5', run=lambda c, **k: R_(4, 'экран')) is None
    assert puls.ekran_paneli('нет-такой', '%5', run=lambda c, **k: R_(0, 'x')) is None


# ── настоящая команда `zadacha` подпроцессом из чужой папки (приёмка р8, п. 2) ──────────────────────────────────────────────────────────

REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
BIN = os.path.join(REPO, 'tools', 'direktor', 'bin', 'zadacha')


def zapusk(h, *argv, bin_=BIN, **env):
    import subprocess
    e = dict(os.environ, ZHURNAL_ZADACH_DIR=h.d, AD2_RABOCHIE=str(h.tmp / 'rabochie.sqlite'), AD2_BEZ_SETI='1', **env)
    e.pop('PYTHONPATH', None)                                                          # путь не должен браться из окружения теста — только из самого файла
    return subprocess.run([sys.executable, bin_, *argv], cwd=str(h.tmp), env=e, capture_output=True, encoding='utf-8', timeout=120)


def test_bin_zadacha_epizody_kvit_otvet_подпроцессом_из_другой_папки(h):
    h.D('novaya', 'Z1', T0, tekst='проба задачи')
    h.shag(m(20))
    k = h.eps('novaya')[0]['klyuch']
    r = zapusk(h, 'epizody', '--dt', DT)
    assert r.returncode == 0 and E.eid(k) in r.stdout and 'ModuleNotFoundError' not in r.stderr, r.stderr[-400:]
    do = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime('%Y-%m-%dT%H:%MZ')
    r = zapusk(h, 'kvit', E.eid(k), 'zhdat', do, '--dt', DT)
    assert r.returncode == 0 and '"ok": true' in r.stdout and 'ModuleNotFoundError' not in r.stderr, r.stdout + r.stderr[-400:]
    r = zapusk(h, 'otvet', 'Eнет', 'да', '--dt', DT)
    assert r.returncode == 2 and 'ModuleNotFoundError' not in r.stderr and 'Traceback' not in r.stderr, r.stderr[-400:]      # отказ по делу, не падение запуска


def test_bin_zadacha_копия_вне_репо_берёт_репозиторий_из_REMLAB_REPO(h, tmp_path):
    kopiya = tmp_path / 'bin-kopiya' / 'zadacha'
    kopiya.parent.mkdir()
    kopiya.write_bytes(open(BIN, 'rb').read())                                         # как «cp -p в ~/.local/bin»: рядом репозитория нет
    r = zapusk(h, 'epizody', '--dt', DT, bin_=str(kopiya), REMLAB_REPO=REPO, HOME=str(tmp_path))      # ~/igor/remlab здесь нет — репозиторий только из переменной
    assert r.returncode == 0 and 'Traceback' not in r.stderr, r.stderr[-400:]
    r = zapusk(h, 'epizody', '--dt', DT, bin_=str(kopiya), REMLAB_REPO=str(tmp_path / 'нет-репо'), HOME=str(tmp_path))
    assert r.returncode != 0 and 'REMLAB_REPO' in (r.stderr + r.stdout) and 'Traceback' not in r.stderr          # нет репозитория — понятный отказ


def test_пинок_много_одного_типа_схлопывается_в_тип_на_число_и_без_повторов(h):
    for i in range(1, 7):
        h.D('novaya', f'Z{i}', T0, tekst=f'проба {i}')
    h.shag(m(16))
    assert len(h.sent) == 1 and "novaya × 6" in h.sent[0] and h.sent[0].count("[E") == 4 and "и ещё 2" in h.sent[0] and "новых 6" in h.sent[0]      # не 6 строк, а «тип × число»
    for mn in (20, 31, 46, 80):
        h.shag(m(mn))
    assert len(h.sent) == 1                                                            # показанное не повторяется, пока не сменилось


def test_строк_в_пинке_не_больше_десяти_и_порог_вырос_одной_строкой(h):
    eps = [dict(vid=f'v{i}', klyuch=f'k{i}|vkl', tekst=f'тип {i}', start_ts='2026-12-24T01:00:00Z', otpravok=0, porog_otpr=None, porog=None) for i in range(13)]
    chasti = E.stroki_gruppy(eps, T0)
    assert len(chasti) == E.MAX_GRUPP + 1 and chasti[-1].startswith("ещё 3 ")        # десять строк и хвост «ещё N»
    ep = dict(vid='vhod', klyuch='vhod|x|vkl', tekst='ждёт 15 мин', start_ts='2026-12-24T01:00:00Z', otpravok=1, porog_otpr=5, porog=15)
    assert E.stroki_gruppy([ep], T0) == [f"[{E.eid(ep["klyuch"])}] порог 5→15 мин"]


def test_порог_5_5_не_пишется_после_срока_жду_идёт_обычная_строка(h):
    """r5: после срока «жду» эпизод слова владельца уходил строкой «порог 5→5 мин» — порог не вырос, строка должна быть обычной."""
    ep = dict(vid='vhod', klyuch='vhod|x|vkl', tekst='слово владельца без решения 5 мин', start_ts=E.iso(T0), otpravok=1, porog_otpr=5, porog=5)
    (s,) = E.stroki_gruppy([ep], T0 + timedelta(minutes=20))
    assert '5→5' not in s and 'слово владельца без решения' in s
    ep['porog'] = 15                                                                   # порог вырос — прежняя короткая строка
    assert E.stroki_gruppy([ep], T0 + timedelta(minutes=20)) == [f'[{E.eid(ep["klyuch"])}] порог 5→15 мин']


def test_воскл_55_мин_не_теряется_в_группе_тип_на_число(h):
    """r5: в «тип × N» (больше 3 одного типа) терялся ❗ простоя с 55-й минуты: такие номера идут первыми и с ❗, свежие — без."""
    now = T0 + timedelta(minutes=60)
    ep = lambda i, start_min: dict(vid='bez_hoda', klyuch=f'bez_hoda|{i}|vkl', tekst=f'нет хода {i}', start_ts=E.iso(T0 + timedelta(minutes=start_min)), otpravok=0, porog_otpr=None, porog=None)
    eps = [ep(i, 40) for i in range(5)] + [ep(9, 0)]                                    # пять свежих (20 мин) и один давний (60 мин)
    (s,) = E.stroki_gruppy(eps, now)
    assert s.startswith('bez_hoda × 6: ❗[' + E.eid('bez_hoda|9|vkl') + ']') and s.count('❗') == 1 and 'и ещё 2' in s       # давний — первым и с ❗
    assert '❗' not in E.stroki_gruppy(eps[:5], now)[0]                                  # у свежих ❗ нет
    assert len([x for x in E.stroki_gruppy(eps[:1] + eps[5:], now) if '❗' in x]) == 1  # ≤3 — полные строки: ❗ только у давнего
    assert E.stroka_ep(ep(9, 0), now).startswith(f'[{E.eid("bez_hoda|9|vkl")}] ❗ ')


def test_команда_квитанции_из_пинка_существует_по_указанному_пути(h):
    h.D("novaya", "Z1", T0, tekst="проба")
    h.shag(m(16))
    assert len(h.sent) == 1 and re.search(r'zadacha kvit E[0-9a-f]{5,6} dal', h.sent[0]) and '<E…>' not in h.sent[0].split('квитанция:')[1].split(' · ')[0]      # номер настоящий, не заготовка
    assert E.KVIT_PODSKAZKA.split('<E…>')[1] in h.sent[0]
    put = E.KVIT_PODSKAZKA.split()[1]                                  # «tools/direktor/bin/zadacha» — от корня проекта; голого «zadacha» в PATH нет
    assert put.startswith("tools/") and os.path.isfile(os.path.join(REPO, put)) and "--dt @" in E.KVIT_PODSKAZKA
    assert "квитанция: zadacha" not in h.sent[0]


def test_лимит_по_экрану_только_настоящий_контекст_и_слова_работника_не_лимит():
    import rabochie_uzel as U
    stroka = "  Opus 5.5 · 5ч 26% · 7д 78% · контекст 88%"
    assert not U.est_limit(stroka)                                                  # 24.12: «рабочий 1 — лимит» при 5ч 26 %, контекст 88 %
    assert not U.est_limit("  Opus 5.5 · 5ч 26% · 7д 78% · контекст 100%")           # контекст 100 % — не лимит
    assert not U.est_limit("● Проверил weekly limit и usage limit: запас есть, 5-hour limit не достигнут\n" + stroka)
    assert not U.est_limit("  ⎿  $ r 'git grep -n \"limit reached\"'\n" + stroka)
    assert not U.est_limit("  5-hour limit: 26% used · weekly limit: 78% used\n" + stroka)     # вывод /usage
    assert U.est_limit("  5-hour limit reached ∙ resets 3pm\n" + stroka)
    assert U.est_limit("  You've hit your limit · resets 4pm\n" + stroka)
    assert U.est_limit("  Opus 5.5 · 5ч 100% · 7д 78% · контекст 10%")                   # строка состояния: пять часов исчерпаны
    assert U.est_limit("  Opus 5.5 · 5ч 26% · 7д 100% · контекст 10%")


def test_пинок_со_словом_владельца_даёт_команду_не_задача_а_без_слова_владельца_не_даёт(h):
    h.shag(m(6), vhod=vhod([dict(klyuch="common/tg-remlab/5209", vozrast_min=6, nachalo="голос")]))
    assert len(h.sent) == 1 and E.NZ_PODSKAZKA in h.sent[0]
    assert "tools/direktor/bin/zadacha ne-zadacha" in h.sent[0] and "--tg <машина>/<бот>/<N>/0" in h.sent[0]
    assert "privyazat.sh <Z>" in h.sent[0] and "zadacha privyazat <Z>" in h.sent[0] and "--ver <ver" in h.sent[0] and "ne-zadacha.sh <N" in h.sent[0]
    # пинок без «входа» команды НЕ-ЗАДАЧА не несёт
    h.D("novaya", "Z9", m(7), tekst="проба")
    h.shag(m(30))
    assert len(h.sent) == 2 and "ne-zadacha" not in h.sent[1]


def test_сторож_одно_состояние_три_часа_один_эпизод_а_свои_виды_не_переносятся(h, tmp_path):
    zh = str(tmp_path / 'storozh.jsonl')
    with open(zh, 'w', encoding='utf-8') as f:
        for k in range(4):                                                              # сторож повторяет раз в час: 00:50, 01:50, 02:50, 03:50
            f.write(json.dumps(dict(ts=f'2026-12-24T0{k}:50:00Z', stroki=[
                f'common · рабочий 4 — не видно (экран/статус) (Z101) · сторож 0{k}:50',
                f'common · рабочий 3 простаивает {30 + 60 * k} мин (Z76) — порог {30 + 60 * k} мин',                # свой эпизод razdaj
                f'common · рабочий 2 ждёт директора {5 + 60 * k} мин — порог {5 + 60 * k} мин',                    # свой эпизод vopros
                f'владелец ждёт ответа {5 + k} мин (common/tg-remlab/5209@628000) — порог 5 мин',                # свой эпизод vhod
                f'справка: бывают задачи без кода {k}',
                f'common · рабочий 8 (Z101): {3 + k} ч без удавшегося коммита (с последнего), окно в ходе'], ), ensure_ascii=False) + '\n')
    with h.c:
        assert E.perenos_storozha(h.c, zh, m(1), 'vkl') == 1
    es = h.eps('storozh')
    assert len(es) == 1 and 'не видно' in es[0]['tekst'] and es[0]['sostoyanie'] == 'otkryt'      # четыре часа одного состояния = один эпизод, свои виды и справка не переносятся
    with h.c:
        E.pogasit_storozh(h.c, m(1))
    assert len(h.eps(sost='otkryt')) == 1                                              # повторялось — живо
    with h.c:
        E.pogasit_storozh(h.c, m(1 + 24 * 60))                                         # через сутки молчания сторожа состояние погашено
    assert h.eps(sost='otkryt') == []
    with open(zh, 'a', encoding='utf-8') as f:
        f.write(json.dumps(dict(ts='2026-12-24T05:50:00Z', stroki=['common · рабочий 4 — не видно (экран/статус) (Z101) · сторож 05:50']), ensure_ascii=False) + '\n')
    with h.c:
        assert E.perenos_storozha(h.c, zh, m(2), 'vkl') == 1                           # вернулось после погашения — новый эпизод
    assert len(h.eps('storozh')) == 2


# ── экраны рабочих: контекст ≠ лимит, лимит только внизу и не в ходе, фон = в ходе, «❓ у владельца» не ждёт директора (24.12, советник пп. 4–5) ──

PODVAL = "  Opus 5.5 · 5ч 26% · 7д 78% · контекст 88%\n  ⏵⏵ auto mode on (shift+tab to cycle)"
POLE = "──────────\n❯ \n──────────\n"


def _ekran(monkeypatch, tekst, status='idle'):
    import rabochie_uzel as U
    import rabochie as R
    monkeypatch.setattr(U, 'tmux', lambda *a: tekst)
    e = U.priznaki('%1')
    return R.sostoyanie(dict(ekran=e, status=status)), e


def test_экран_контекст_полон_это_compact_а_не_лимит(monkeypatch):
    sost, e = _ekran(monkeypatch, "● работаю\n  ⎿  Context limit reached · /compact or /clear to continue\n" + POLE + PODVAL)
    assert sost == 'kontekst' and e['kontekst'] and not e['limit']
    sost, e = _ekran(monkeypatch, "  Context limit reached · /compact or /clear to continue\n" + POLE + PODVAL)                       # и без ⎿ в начале строки
    assert sost == 'kontekst' and not e['limit']


def test_экран_настоящий_лимит_внизу_и_сообщение_с_временем_сброса(monkeypatch):
    assert _ekran(monkeypatch, "● готово\n  5-hour limit reached ∙ resets 3pm\n" + POLE + PODVAL)[0] == 'limit'
    assert _ekran(monkeypatch, "● готово\n  ⎿  5-hour limit reached ∙ resets 3pm\n" + POLE + PODVAL)[0] == 'limit'
    assert _ekran(monkeypatch, "● готово\n" + POLE + "  Opus 5.5 · 5ч 100% · 7д 78% · контекст 10%")[0] == 'limit'       # 100 % в строке состояния


def test_экран_слова_usage_limit_в_выводе_посреди_экрана_не_лимит(monkeypatch):
    seredina = "  Error: usage limit reached (codex)\n● разбираю вывод\n● пишу отчёт\n● ещё строка\n● ещё строка\n● ещё строка\n"
    sost, e = _ekran(monkeypatch, seredina + POLE + PODVAL)
    assert sost == 'zhdyot' and not e['limit']
    assert _ekran(monkeypatch, "  ⎿  $ r 'git grep \"limit reached\"'\n" + POLE + PODVAL)[0] == 'zhdyot'                    # строка команды, без времени сброса


def test_экран_окно_в_ходе_с_лимитом_на_экране_всё_равно_в_ходе(monkeypatch):
    assert _ekran(monkeypatch, "  5-hour limit reached ∙ resets 3pm\n✢ Misting… (22m 12s)\n" + POLE + PODVAL + " · esc to interrupt")[0] == 'zanyat'
    assert _ekran(monkeypatch, "  5-hour limit reached ∙ resets 3pm\n" + POLE + PODVAL, status='busy')[0] == 'zanyat'


def test_экран_фоновые_задачи_в_подвале_окно_в_ходе_а_не_ждёт_ввода(monkeypatch):
    sost, e = _ekran(monkeypatch, "● запустил прогон\n" + POLE + "  Opus 5.5 · 5ч 26% · 7д 78% · контекст 40%\n  ⏵⏵ auto mode on · 2 background tasks")
    assert sost == 'zanyat' and e['fon']
    assert _ekran(monkeypatch, "● запустил прогон\n" + POLE + PODVAL)[0] == 'zhdyot'                                          # без фона — ждёт ввода


def test_ждёт_директора_только_вопрос_директору_в_последнем_абзаце():
    import rabochie_uzel as U
    assert U.zhdu("Сделал, тесты зелёные.\n\n❓ 1\\. оставить vkl — советую да")
    assert not U.zhdu("Сводка: ❓18 у владельца, остальное готово.\n\n❓18 у владельца — ждёт ответа")
    assert not U.zhdu("Вопрос был: ❓ 2. брать ли ветку?\n\nРешил сам, готово, SHA abc123")
    assert U.zhdu("Готово.\n\nжду слова: вливать?")


# ── сверка журнала с ведомостью окон (24.12, советник пп. 6–7): «нет хода» только при окне не в ходе; «раздай» только по свободному окну ──

def test_нет_хода_ложь_если_окно_в_ходе_одна_строка_журнал_не_ведётся_и_тревога_возвращается(h):
    W = h.v_hod()
    h.snim(m(31), [('рабочий 1', '%5', 'zanyat', 's1')])
    r = h.shag(m(31))
    assert h.eps('bez_hoda') == [] and len(h.eps('zhurnal_molchit')) == 1                    # окно работает — «нет хода» не звучит
    assert len(h.sent) == 1 and 'работает, а журнал 31 мин молчит' in h.sent[0] and 'нет хода' not in h.sent[0]
    h.snim(m(45), [('рабочий 1', '%5', 'zanyat', 's1')])
    h.shag(m(45))
    h.snim(m(62), [('рабочий 1', '%5', 'zanyat', 's1')])
    h.shag(m(62))
    assert len(h.sent) == 1                                                                    # одна строка на поручение, не повторяется
    h.snim(m(70), [('рабочий 1', '%5', 'zhdyot', 's1')])
    h.shag(m(70))
    assert [e['vid'] for e in h.eps()] == ['zhurnal_molchit'] and len(h.sent) == 1                  # окно встало только что — вид прежний (выдержка 10 мин, 25.12)
    h.snim(m(81), [('рабочий 1', '%5', 'zhdyot', 's1')])
    h.shag(m(81))
    assert [(e['vid'], e['sostoyanie']) for e in h.eps()] == [('bez_hoda', 'otkryt')] and len(h.sent) == 2 and 'нет хода' in h.sent[1]     # тот же эпизод: окно встало без ХОДа — вот теперь тревога
    h.rab('hod', W, m(91), tekst='шаг')
    h.shag(m(92))
    assert h.eps('bez_hoda')[0]['pogashen_pochemu'] == 'новое ХОД/ЖДУ/СДАЛ'


def test_свободное_окно_с_задачей_по_брифу_не_раздай_а_запиши_назначение(h):
    svobodnoe(h, m(30))
    with h.c:
        h.c.execute("UPDATE snimki SET zadacha='Z101' WHERE okno='рабочий 2'")              # ведомость: у окна по брифу Z101, журнал о нём не знает
    h.shag(m(30))
    assert not h.eps('razdaj')
    es = h.eps('zhurnal_otstal')
    assert len(es) == 1 and 'работает над Z101 (по брифу)' in es[0]['tekst'] and 'zadacha naznacheno Z101 --okno common/рабочий 2' in h.sent[-1]
    h.D('novaya', 'Z101', m(31), tekst='задача окна')                                           # назначение записали в журнал
    h.D('naznacheno', 'Z101', m(31), okno='common/рабочий 2', brief=h.brief())
    h.snim(m(32), [('рабочий 2', '%6', 'zhdyot', 's2')])
    h.shag(m(32))
    assert h.eps('zhurnal_otstal')[0]['pogashen_pochemu'] == 'назначение записано в журнал'


def _zadacha_u_ispolnitelya(h):
    h.D('novaya', 'Z101', T0, tekst='задача исполнителя')
    h.D('naznacheno', 'Z101', T0, okno='common/рабочий 5', brief=h.brief())                      # исполнитель — в другом окне


def test_приёмщик_zadacha_priemka_до_тревоги_ни_раздай_ни_запиши_назначение(h):
    _zadacha_u_ispolnitelya(h)
    svobodnoe(h, m(30))
    with h.c:
        h.c.execute("UPDATE snimki SET zadacha='Z101' WHERE okno='рабочий 2'")                  # r6-подобное окно: бриф про Z101, а исполнитель — не оно
    h.D('priemka', 'Z101', m(29), okno='common/рабочий 2', sha='a' * 40)
    h.shag(m(30))
    assert not h.eps('zhurnal_otstal') and not h.eps('razdaj')


def test_приёмщик_без_zadacha_priemka_тревога_есть_а_запись_её_гасит(h):
    _zadacha_u_ispolnitelya(h)
    svobodnoe(h, m(30))
    with h.c:
        h.c.execute("UPDATE snimki SET zadacha='Z101' WHERE okno='рабочий 2'")
    h.shag(m(30))
    assert len(h.eps('zhurnal_otstal')) == 1                                                    # раньше всех приёмщиков звали «запиши назначение» — а naznacheno отказывает
    h.D('priemka', 'Z101', m(31), okno='common/рабочий 2', sha='b' * 40)
    h.shag(m(32))
    assert h.eps('zhurnal_otstal')[0]['pogashen_pochemu'] == 'приёмка записана в журнал'


def test_приёмка_другого_окна_тревогу_этого_не_гасит(h):
    _zadacha_u_ispolnitelya(h)
    svobodnoe(h, m(30))
    with h.c:
        h.c.execute("UPDATE snimki SET zadacha='Z101' WHERE okno='рабочий 2'")
    h.D('priemka', 'Z101', m(29), okno='common/рабочий 3', sha='c' * 40)
    h.shag(m(30))
    assert len(h.eps('zhurnal_otstal')) == 1


# ── «оплата»: подписка не работает — беда машины, владельцу кодом (24.12 11:30–14:13 вся common стояла 3 ч молча) ──

def test_экран_оплата_подписки_это_состояние_оплата_а_слова_посреди_экрана_нет(monkeypatch):
    for msg in ("  ⎿  API Error: Your account can't use your Claude subscription right now", "  Your payment is past due — update billing to continue", "  payment past due"):
        sost, e = _ekran(monkeypatch, "● готово\n" + msg + "\n" + POLE + PODVAL)
        assert sost == 'oplata' and e['oplata'], msg
    sost, e = _ekran(monkeypatch, "● читаю письмо: payment is past due у клиента\n  ⎿  ok\n" * 4 + "● дальше\n  работаю\n" + POLE + PODVAL)          # слова работника посреди экрана
    assert not e['oplata'] and sost != 'oplata'
    sost, e = _ekran(monkeypatch, "  в логе клиента: payment is past due\n" + "  x\n" * 3 + "\n".join(["  y"]*6) + "\n" + POLE + PODVAL)
    assert not e["oplata"]
    sost, e = _ekran(monkeypatch, "$ grep 'payment is past due' log\n" + "  x\n" * 8 + POLE + PODVAL)
    assert not e['oplata']


def _oplata(h, now, okna=('рабочий 1', 'рабочий 2'), sost='oplata', mashina='common'):
    h.snim(now, [(o, f'%{i}', sost, f's{i}') for i, o in enumerate(okna, 1)], mashina=mashina)


def test_оплата_один_эпизод_на_машину_владельцу_кодом_мимо_директора_и_гаснет(h):
    otvety = []
    vl = lambda m, t: otvety.append((m, t)) or ''
    _oplata(h, m(1))
    r = h.shag(m(1), vladelcu_vkl=True, vladelcu=vl)
    assert len(h.eps('oplata')) == 1 and h.eps('oplata')[0]['okno'] == 'common'              # на машину, не на окно
    assert len(otvety) == 1 and otvety[0][0] == 'common' and 'рабочий 1, рабочий 2' in otvety[0][1] and 'проверь оплату' in otvety[0][1]
    assert h.sent == [] and r['oplata'] == 1                                                    # директору — ничего: он той же учётки, тоже стоит
    _oplata(h, m(3))
    h.shag(m(3), vladelcu_vkl=True, vladelcu=vl)
    h.shag(m(30), vladelcu_vkl=True, vladelcu=vl)
    assert len(otvety) == 1                                                                     # повторно не шлём, пока держится
    _oplata(h, m(32), sost='zhdyot')
    h.shag(m(32), vladelcu_vkl=True, vladelcu=vl)
    assert h.eps('oplata')[0]['sostoyanie'] == 'pogashen' and 'оплата прошла' in h.eps('oplata')[0]['pogashen_pochemu']
    _oplata(h, m(60))
    h.shag(m(60), vladelcu_vkl=True, vladelcu=vl)
    assert len(h.eps('oplata')) == 2 and len(otvety) == 2                                       # вернулась беда — новая строка


def test_оплата_не_доставлена_повторяется_а_в_тени_не_уходит(h, tmp_path):
    otv = []
    plokho = lambda m, t: 'Telegram не принял'
    _oplata(h, m(1), okna=('рабочий 1',))
    r = h.shag(m(1), vladelcu_vkl=True, vladelcu=plokho)
    assert h.eps('oplata')[0]['nedostavleno'] == 1 and r['oplata'] == 0
    h.shag(m(4), vladelcu_vkl=True, vladelcu=lambda m_, t: otv.append(t) or '')
    assert len(otv) == 1 and h.eps('oplata')[0]['nedostavleno'] == 0                           # повтор через 2 мин доставил
    (tmp_path / 'ten').mkdir()
    h2 = H(tmp_path / 'ten')
    _oplata(h2, m(1), okna=('рабочий 1',))
    h2.shag(m(1), rezh='ten', vladelcu=lambda m_, t: otv.append('ТЕНЬ') or '')
    assert 'ТЕНЬ' not in otv and 'vladelcu' in open(h2.ten, encoding='utf-8').read()


def test_vladelcu_бот_машины_потом_pakardev_токен_не_в_аргументах():
    import vladelcu as VL
    zv = []

    def run(cmd, input=None, **kw):
        zv.append((cmd, input))
        return type('R', (), dict(returncode=6 if len(zv) == 1 else 0, stdout='', stderr=''))()
    assert VL.soobshchit('common', 'беда', run=run) == ''
    assert len(zv) == 2 and zv[0][0][0] == 'ssh' and zv[0][1] == 'беда' and zv[1][0][0] == 'bash'                # common по ssh, затем pakardev локально
    assert 'TELEGRAM_BOT_TOKEN' in zv[0][0][-1] and 'беда' not in ' '.join(zv[0][0])
    assert VL.soobshchit('common', 'x', run=lambda *a, **k: type('R', (), dict(returncode=7, stdout='', stderr=''))()).startswith('common: Telegram не принял')


def test_будильник_передаёт_шагу_отправку_владельцу_ботом_машины(monkeypatch):
    uvideno = {}
    monkeypatch.setattr(E, 'shag_zhivoj', lambda now, **kw: uvideno.update(kw) or dict(rezhim='vkl'))
    monkeypatch.setattr(E, 'ten_put', lambda: None)
    zv = []
    def run(cmd, input=None, **kw):
        zv.append((cmd, input))
        return type('R', (), dict(returncode=0, stdout='', stderr=''))()
    assert B.shag_zhurnala(T0, run=run) == 0
    assert uvideno['vladelcu']('common', 'беда') == '' and zv and zv[0][1] == 'беда'


def test_ЖДУ_ПАУЗА_ВОЗВРАТ_возвращает_срок_и_не_роняет_проход_а_соседняя_тревога_идёт(h):
    W = h.v_hod()
    h.v_hod('Z2', okno='common/рабочий 2')
    h.rab('zhdu', W, m(1), kogo='CI', do='2026-12-24T01:30Z')
    h.D('pauza', 'Z1', m(2), tg='common/tg-remlab/5086/1')
    h.D('vozvrat', 'Z1', m(3))
    zs = ZZ.sostoyanie(h.d)[0]['z']['Z1']
    assert zs['status'] == 'ZHDU' and zs['do_utc'] == '2026-12-24T01:30Z' and zs['kogo'] == 'CI'      # срок и адресат вернулись
    h.shag(m(41))
    assert any('Z1: ЖДУ «CI» истекло 2026-12-24T01:30Z' in e['tekst'] for e in h.eps('bez_hoda'))
    assert any(e['z'] == 'Z2' for e in h.eps('bez_hoda'))                                      # соседняя тревога не пропала


def test_пустой_успешный_опрос_машины_это_ноль_окон_а_не_старый_uzel(h):
    h.snim(m(1), [('*', '*', 'uzel', None)], mashina='algor')                          # 23.12 19:36: машина не ответила
    h.snim(m(2), [('рабочий 1', '%5', 'zhdyot', 's1')], mashina='common')
    assert {v['mashina'] for v in R.vedomost(h.c)} == {'algor', 'common'}
    with h.c:                                                                           # позже algor ответил, окон нет: строк снимка нет, в mashiny — ok=1
        h.c.execute('INSERT OR REPLACE INTO mashiny VALUES(?,?,1,NULL)', ('algor', m(10).isoformat(timespec='seconds')))
    assert {v['mashina'] for v in R.vedomost(h.c)} == {'common'}
    h.shag(m(11))
    assert not any('algor' in e['tekst'] for e in h.eps('storozh'))
    with h.c:                                                                           # а неудавшийся опрос (ok=0) старую строку «не видно» не прячет
        h.c.execute('INSERT OR REPLACE INTO mashiny VALUES(?,?,0,NULL)', ('algor', m(20).isoformat(timespec='seconds')))
    assert {v['mashina'] for v in R.vedomost(h.c)} == {'algor', 'common'}


def test_перепроверка_свежим_экраном_окно_уже_в_ходе_тревогу_не_шлём_эпизод_остаётся(h):
    svobodnoe(h, m(30))
    r = h.shag(m(30), perepro=lambda eps: {e['klyuch']: 'свежий экран: окно в ходе' for e in eps})
    assert h.sent == [] and r["snyato"] == 1 and h.eps("razdaj")[0]["sostoyanie"] == "otkryt" and h.eps("razdaj")[0]["otpravok"] == 0
    h.shag(m(32))
    assert len(h.sent) == 1                                                                    # окно так и стоит — следующий проход сказал


def test_перепроверка_читает_свежий_экран_окна_и_не_снимает_если_экран_не_прочитался(h):
    svobodnoe(h, m(30))
    h.shag(m(30), perepro=lambda eps: {})
    ep = h.eps('razdaj')[0]
    ved = R.vedomost(h.c)
    ekran = lambda tekst, rc=0: (lambda cmd, **kw: type('R', (), dict(returncode=rc, stdout=tekst, stderr=''))())
    zhdyot = '● готово\n' + '❯ \n  Opus 5.5 · 5ч 17% · 7д 40% · контекст 10%'
    rabotaet = '● работаю\n✻ Думаю… (12s · esc to interrupt)\n' + '❯ \n  Opus 5.5 · 5ч 17% · 7д 40% · контекст 10%'
    assert E.perepro_zhivoj([ep], ved, run=ekran(rabotaet)) == {ep['klyuch']: 'свежий экран: окно в ходе'}
    assert E.perepro_zhivoj([ep], ved, run=ekran(zhdyot)) == {}
    assert E.perepro_zhivoj([ep], ved, run=ekran('', rc=4)) == {}                              # панели нет/не ответила — состояние неизвестно, не «в ходе»


def test_просроченный_сторож_гаснет_ДО_отправки_а_не_уходит_строкой(h, tmp_path):
    zh = str(tmp_path / 'storozh.jsonl')
    with open(zh, 'w', encoding='utf-8') as f:
        f.write(json.dumps(dict(ts='2026-12-24T00:50:00Z', stroki=['common · рабочий 2 не видно (экран/статус)']), ensure_ascii=False) + '\n')
    h.c.close()
    E.shag_zhivoj(m(400), d=h.d, baza=str(h.tmp / 'rabochie.sqlite'), otpravit=h.otp, rezh='vkl', storozh=zh, ten_log=h.ten)
    assert h.sent == []                                                                         # строке 7 ч — состояние давно ушло: не слать пачку старья (09:46)
    c = R.otkryt(str(h.tmp / 'rabochie.sqlite'))
    assert c.execute("SELECT sostoyanie FROM epizody WHERE vid='storozh'").fetchone()[0] == 'pogashen'


def test_склейка_вид_плюс_объект_без_времени_смена_состояния_окна_не_плодит_эпизоды(h):
    svobodnoe(h, m(30))
    h.shag(m(30))
    h.snim(m(31), [('рабочий 2', '%6', 'pusto', 's2')])
    h.snim(m(60), [('рабочий 2', '%6', 'pusto', 's2')])
    h.shag(m(60))
    assert len(h.eps('razdaj')) == 1 and len(h.sent) == 1                                      # то же окно, та же беда — один эпизод и одна строка, сколько бы ни менялось начало состояния
    assert h.c.execute("SELECT poz FROM kursor WHERE imya='skleeno_2026-12-24'").fetchone()[0] == 1     # склеенное считается за сутки — СОБЫТИЯМИ: ещё проходы с тем же состоянием счёт не растят
    h.shag(m(61))
    h.shag(m(62))
    assert h.c.execute("SELECT poz FROM kursor WHERE imya='skleeno_2026-12-24'").fetchone()[0] == 1
    with h.c:
        h.c.execute("UPDATE epizody SET sostoyanie='pogashen', pogashen_ts='x' WHERE vid='razdaj'")
    h.snim(m(90), [('рабочий 2', '%6', 'pusto', 's2')])
    h.shag(m(90))
    assert len(h.eps('razdaj')) == 2 and h.eps('razdaj')[1]['klyuch'].split('|')[2] == '1'     # погас и вернулся — следующий номер, новая строка



def test_квитанция_ложная_закрывает_эпизод_с_причиной_и_та_же_тревога_молчит_6_часов(h):
    svobodnoe(h, m(30))
    h.shag(m(30))
    ep = h.eps('razdaj')[0]
    ok, t = h.kvit(ep, 'lozhnaya', 'коротко', m(31))
    assert not ok and 'не короче 10' in t and h.eps('razdaj')[0]['sostoyanie'] == 'otkryt'          # причина обязательна
    ok, t = h.kvit(ep, 'lozhnaya', 'окно работало, снимок опоздал', m(31))
    e = h.eps('razdaj')[0]
    assert ok and e['sostoyanie'] == 'pogashen' and e['kvit_vid'] == 'lozhnaya' and e['pogashen_pochemu'].startswith('ложная: окно работало')
    n = len(h.sent)
    h.snim(m(45), [('рабочий 2', '%6', 'zhdyot', 's2')])
    h.shag(m(45))
    assert len(h.eps('razdaj')) == 1 and len(h.sent) == n                                          # беда та же, окно то же — нового эпизода и строки нет
    h.snim(m(60 * 7), [('рабочий 2', '%6', 'zhdyot', 's2')])
    h.shag(m(60 * 7))
    assert len(h.eps('razdaj')) == 2                                                               # через 6 часов вернулась — новая строка


def test_доля_ложных_10_эпизодов_2_отмечены_20_процентов_в_утренней_строке(h):
    now = m(60)
    with h.c:
        for i in range(10):
            h.c.execute("INSERT INTO epizody(klyuch, vid, z, por, start_n, start_ts, rezhim, tekst, otpravok, kvit_vid, sostoyanie) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (f'k{i}|vkl', 'razdaj' if i < 6 else 'storozh', None, None, 0, E.iso(now - timedelta(hours=2)), 'vkl', 'т', 1, 'lozhnaya' if i in (1, 7) else None, 'pogashen'))
        h.c.execute("INSERT INTO epizody(klyuch, vid, z, por, start_n, start_ts, rezhim, tekst, otpravok, sostoyanie) VALUES('старый|vkl','razdaj',NULL,NULL,0,?,'vkl','т',1,'pogashen')",
                    (E.iso(now - timedelta(hours=30)),))                                           # вне суток
        h.c.execute("INSERT INTO epizody(klyuch, vid, z, por, start_n, start_ts, rezhim, tekst, otpravok, sostoyanie) VALUES('тихий|vkl','razdaj',NULL,NULL,0,?,'vkl','т',0,'otkryt')",
                    (E.iso(now - timedelta(hours=1)),))                                            # директору не уходил — не считается
    d = E.dolya_lozhnyh(h.c, now, 'vkl')
    assert (d['vsego'], d['lozhnyh'], d['proc']) == (10, 2, 20) and d['po_vidam'] == {'razdaj': (6, 1), 'storozh': (4, 1)}
    t = E.stroka_lozhnyh(h.c, now, 'vkl')
    assert t.startswith('ложных тревог за сутки: 20 % (2 из 10)') and 'razdaj 1/6' in t
    h.c.execute('DELETE FROM epizody')
    assert E.stroka_lozhnyh(h.c, now, 'vkl') == ''                                                  # считать нечего — строки нет


def test_строка_ложных_в_сводке_директору(h, tmp_path, monkeypatch):
    import sqlite3
    import svodka_iz_bazy as sb
    now = datetime.now(timezone.utc)
    with h.c:
        h.c.execute("INSERT INTO epizody(klyuch, vid, z, por, start_n, start_ts, rezhim, tekst, otpravok, kvit_vid, sostoyanie) VALUES('a|vkl','razdaj',NULL,NULL,0,?,'vkl','т',1,'lozhnaya','pogashen')",
                    (E.iso(now - timedelta(hours=1)),))
    ad2 = sqlite3.connect(str(tmp_path / 'ad2.sqlite'))                                # база AD2 лежит рядом с rabochie.sqlite
    monkeypatch.setattr(E, 'rezhim', lambda: 'vkl')
    assert sb.stroki_lozhnye_zhurnala(ad2) == ['журнал задач, ложных тревог за сутки: 100 % (1 из 1) · razdaj 1/1']
    assert sb.stroki_lozhnye_zhurnala(None) == [] and sb.stroki_lozhnye_zhurnala(object()) == []



def test_нет_хода_в_тени_пока_нет_суток_записей_ХОД_потом_идёт(h):
    W = h.v_hod()
    h.shag(m(31), v_teni=('bez_hoda',))
    assert h.sent == [] and len(h.eps('bez_hoda', 'otkryt')) == 1                                  # эпизод считается, директору не идёт
    assert any('v_teni' in json.loads(x) for x in open(h.ten, encoding='utf-8'))                  # след — в теневом журнале
    h.shag(m(32), v_teni=())
    assert len(h.sent) == 1 and 'нет хода' in h.sent[0]                                            # вид созрел — та же строка уходит


def test_ХОД_суточной_давности_делает_нет_хода_зрелым(h):
    W = h.v_hod()
    ev = lambda: ZZ.chitat(h.d)[0]  # noqa: E731
    assert not E.hod_zrelyj(ev(), m(60 * 30))                                                      # ХОДа нет совсем
    h.rab('hod', W, m(5), tekst='шаг 1')
    assert not E.hod_zrelyj(ev(), m(5 + 60 * 23))                                                  # прошло 23 ч
    assert E.hod_zrelyj(ev(), m(5 + 60 * 25))                                                      # прошло 25 ч


def test_живой_шаг_по_умолчанию_держит_нет_хода_в_тени_без_суток_ХОД(h):
    h.v_hod()
    h.c.close()
    E.shag_zhivoj(m(31), d=h.d, baza=str(h.tmp / 'rabochie.sqlite'), otpravit=h.otp, rezh='vkl', ten_log=h.ten)
    assert h.sent == []
    c = R.otkryt(str(h.tmp / 'rabochie.sqlite'))
    assert c.execute("SELECT count(*) FROM epizody WHERE vid='bez_hoda' AND sostoyanie='otkryt'").fetchone()[0] == 1


def test_оплата_без_слова_не_уходит_владельцу_а_идёт_обычной_строкой_директору(h):
    otvety = []
    _oplata(h, m(1))
    r = h.shag(m(1), vladelcu=lambda m_, t: otvety.append(t) or '')                         # vkl, пункт budilnik_vladelcu не включён
    assert otvety == [] and r['oplata'] == 0 and len(h.sent) == 1 and 'оплат' in h.sent[0]       # вне плана: владельцу кодом не шлём, директор услышит как всякий эпизод
    h.shag(m(3), vladelcu=lambda m_, t: otvety.append(t) or '')
    assert otvety == [] and len(h.sent) == 1                                                  # и не повторяется каждый проход


def test_живой_шаг_отправка_владельцу_включается_только_пунктом_budilnik_vladelcu(h, tmp_path, monkeypatch):
    import resheniya
    otvety = []
    _oplata(h, m(1))
    h.c.close()
    beda = "● готово\n  ⎿  API Error: Your account can't use your Claude subscription right now\n" + POLE + PODVAL                 # перепроверка оплаты читает свежий экран окна
    kw = dict(d=h.d, baza=str(h.tmp / 'rabochie.sqlite'), otpravit=h.otp, rezh='vkl', ten_log=h.ten, storozh=str(tmp_path / 'нет.jsonl'), vladelcu=lambda m_, t: otvety.append(t) or '',
              run=lambda cmd, **k: type('R', (), dict(returncode=0, stdout=beda, stderr=''))())
    E.shag_zhivoj(m(1), **kw)
    assert otvety == [] and len(h.sent) == 1                                                  # по умолчанию (пункта нет в rezhimy.json) — выключено
    monkeypatch.setattr(resheniya, 'rezhimy', lambda: {'budilnik_vladelcu': 'vkl'})
    c = R.otkryt(str(h.tmp / 'rabochie.sqlite'))
    with c:
        c.execute("UPDATE epizody SET otpravok=0, nedostavleno=0 WHERE vid='oplata'")
    c.close()
    E.shag_zhivoj(m(3), **kw)
    assert len(otvety) == 1                                                                   # включили словом — ушло владельцу


def test_ХОД_моста_внесённый_задним_числом_зрелым_не_делает(h):
    W = h.v_hod()
    ev = lambda: ZZ.chitat(h.d)[0]  # noqa: E731
    h.n += 1
    ZZ.vypolnit('hod', dict(W, id=f'w{h.n}', tekst='шаг из hod.txt'), h.d, m(5), otkuda='most_hod', zapisano=m(60 * 30))          # строка двухдневной давности, записана только что
    e = [x for x in ev() if x['cmd'] == 'hod'][0]
    assert e['ts'] != e['zapisano'] and e['otkuda'] == 'most_hod'
    assert not E.hod_zrelyj(ev(), m(60 * 30 + 60 * 23))                                           # от ЗАПИСИ прошло 23 ч
    assert E.hod_zrelyj(ev(), m(60 * 30 + 60 * 25))                                               # 25 ч


# ── Astra, п.4 (24.12): сутки наблюдения моста, перепроверка оплаты, вывод команды не оплата ──

def test_вывод_команды_с_стрелкой_про_оплату_не_оплата_а_системная_ошибка_API_да(monkeypatch):
    sost, e = _ekran(monkeypatch, "● grep по логу\n  ⎿  payment past due\n" + POLE + PODVAL)
    assert not e['oplata'] and sost != 'oplata'                                                  # вывод команды внизу экрана
    sost, e = _ekran(monkeypatch, "● готово\n  ⎿  API Error: Your account can't use your Claude subscription right now\n" + POLE + PODVAL)
    assert sost == 'oplata' and e['oplata']                                                      # настоящее сообщение системы


def test_hod_zrelyj_с_каталогом_требует_сутки_работы_моста_без_перерыва(h):
    import most_hod as MH
    W = h.v_hod()
    ev = lambda: ZZ.chitat(h.d)[0]  # noqa: E731
    h.rab('hod', W, m(5), tekst='шаг 1')
    teper = m(5 + 60 * 25)
    assert E.hod_zrelyj(ev(), teper) and not E.hod_zrelyj(ev(), teper, h.d)                      # старый ХОД есть, а моста в журнале прогонов нет — не созрело
    for k in range(0, 25 * 60 + 1, 30):                                                          # мост работает каждые полчаса 25 ч подряд
        MH.progon_zapisat(h.d, m(5 + k))
    assert E.hod_zrelyj(ev(), teper, h.d)
    assert not E.hod_zrelyj(ev(), m(5 + 60 * 25 + 5 * 60), h.d)                                   # потом мост 5 ч молчал — перерыв больше 3 ч
    assert not E.hod_zrelyj(ev(), m(5 + 60 * 22), h.d)                                            # и до суток ещё не дошло (и ХОДу нет суток)


def test_hod_zrelyj_дыра_в_середине_суток_держит_тень(h, tmp_path):
    import most_hod as MH
    W = h.v_hod()
    h.rab('hod', W, m(5), tekst='шаг 1')
    teper = m(5 + 60 * 26)
    for k in range(0, 26 * 60 + 1, 30):
        if not (10 * 60 < k < 14 * 60):                                                          # перерыв 4 ч посреди суток
            MH.progon_zapisat(h.d, m(5 + k))
    assert not E.hod_zrelyj(ZZ.chitat(h.d)[0], teper, h.d)
    MH.progon_zapisat(h.d, m(5 + 12 * 60))                                                       # дыру закрыли отметкой — теперь ≤3 ч везде? (10–12 ч и 12–14 ч по 2 ч)
    assert E.hod_zrelyj(ZZ.chitat(h.d)[0], teper, h.d)


def test_hod_zrelyj_битый_файл_прогонов_не_созрело(h):
    W = h.v_hod()
    h.rab('hod', W, m(5), tekst='шаг 1')
    open(os.path.join(h.d, 'most-hod-progony.json'), 'w', encoding='utf-8').write('{не json')
    assert not E.hod_zrelyj(ZZ.chitat(h.d)[0], m(5 + 60 * 26), h.d)


def test_перепроверка_оплаты_свежим_экраном(h):
    _oplata(h, m(1))
    h.shag(m(1), vladelcu_vkl=False)
    ep = h.eps('oplata')[0]
    ved = R.vedomost(h.c)
    ekran = lambda tekst, rc=0: (lambda cmd, **kw: type('R', (), dict(returncode=rc, stdout=tekst, stderr=''))())  # noqa: E731
    beda = "● готово\n  ⎿  API Error: Your account can't use your Claude subscription right now\n" + POLE + PODVAL
    norma = "● работаю\n" + POLE + PODVAL
    assert E.perepro_zhivoj([ep], ved, run=ekran(beda)) == {}                                      # подтверждено — отправка идёт
    assert 'оплата прошла' in E.perepro_zhivoj([ep], ved, run=ekran(norma))[ep['klyuch']]          # экран читается, беды нет — не шлём
    assert 'не подтверждена' in E.perepro_zhivoj([ep], ved, run=ekran('', rc=4))[ep['klyuch']]     # экран не прочитался — не шлём владельцу вслепую


def test_оплата_не_отправляется_владельцу_если_перепроверка_сняла_но_эпизод_открыт(h):
    otvety = []
    _oplata(h, m(1))
    r = h.shag(m(1), vladelcu_vkl=True, vladelcu=lambda mm, t: otvety.append(t) or '', perepro=lambda eps: {e['klyuch']: 'свежий экран: оплата прошла' for e in eps if e['vid'] == 'oplata'})
    assert otvety == [] and r['oplata'] == 0 and h.eps('oplata')[0]['sostoyanie'] == 'otkryt'
    r = h.shag(m(4), vladelcu_vkl=True, vladelcu=lambda mm, t: otvety.append(t) or '', perepro=lambda eps: {})
    assert len(otvety) == 1 and r['oplata'] == 1                                                  # следующий проход подтвердил — ушло


def test_vladelcu_токен_не_в_аргументах_ни_одного_процесса_а_файл_настроек_удаляется(tmp_path):
    """Astra, п.5: скрипт отправки владельцу запускается на настоящем bash с подставным curl; смотрим, что curl и кто угодно видит в аргументах."""
    import vladelcu as VL
    home = tmp_path / 'home'
    (home / '.claude' / 'channels' / 'tg-remlab').mkdir(parents=True)
    (home / '.claude' / 'channels' / 'tg-remlab' / '.env').write_text('TELEGRAM_BOT_TOKEN=СЕКРЕТНЫЙ-ТОКЕН\n', encoding='utf-8')
    bin_ = tmp_path / 'bin'
    bin_.mkdir()
    fake = '#!/bin/sh\necho "ARGV: $*" >> "$LOG"\nfor a; do case "$a" in -K) k=1;; *) [ "$k" = 1 ] && cfg="$a" && k=0;; esac; done\n[ -n "$cfg" ] && { echo "CFG: $(cat "$cfg")" >> "$LOG"; echo "$cfg" > "$LOG.cfg"; ls -l "$cfg" >> "$LOG"; }\n' \
           'for a; do case "$a" in text@*) echo "TEXT: $(cat "${a#text@}")" >> "$LOG";; esac; done\n[ "$ISXOD" = timeout ] && exit 28\n[ "$ISXOD" = fail ] && { echo \'{"ok":false}\'; exit 0; }\necho \'{"ok":true}\'\n'
    (bin_ / 'curl').write_text(fake, encoding='utf-8')
    (bin_ / 'curl').chmod(0o755)
    log = tmp_path / 'log'
    log.write_text('', encoding='utf-8')

    def go(isxod='ok', tekst='беда\nвторая строка'):
        env = dict(os.environ, HOME=str(home), PATH=f'{bin_}{os.pathsep}{os.environ["PATH"]}', LOG=str(log), ISXOD=isxod)
        return subprocess.run(['bash', '-c', VL.SKRIPT], input=tekst, capture_output=True, text=True, env=env).returncode
    assert go() == 0
    t = log.read_text(encoding='utf-8')
    arg = [x for x in t.splitlines() if x.startswith('ARGV:')][0]
    assert 'СЕКРЕТНЫЙ-ТОКЕН' not in arg and 'api.telegram.org' not in arg                       # в аргументах curl — ни токена, ни адреса с ним
    assert 'CFG: url = "https://api.telegram.org/botСЕКРЕТНЫЙ-ТОКЕН/sendMessage"' in t           # токен — в файле настроек
    assert 'TEXT: беда\nвторая строка' in t.replace('\n', '\n') or ('TEXT: беда' in t and 'вторая строка' in t)
    assert '-rw-------' in t                                                                   # файл настроек 0600
    assert not os.path.exists((tmp_path / 'log.cfg').read_text(encoding='utf-8').strip())      # временная папка удалена
    assert go('fail') == 7 and go('timeout') == 8                                              # Telegram отказал / ответа нет
    (home / '.claude' / 'channels' / 'tg-remlab' / '.env').write_text('', encoding='utf-8')
    assert go() == 6                                                                           # бота нет


def test_vladelcu_запасной_бот_только_если_первый_заведомо_не_доставил():
    import vladelcu as VL
    for kod, vtoroj in ((6, True), (7, True), (8, False), (1, False)):
        zv = []

        def run(cmd, input=None, _k=kod, **kw):
            zv.append(cmd)
            return type('R', (), dict(returncode=_k if len(zv) == 1 else 0, stdout='', stderr=''))()
        pr = VL.soobshchit('common', 'беда', run=run)
        assert (len(zv) == 2) is vtoroj, kod
        assert (pr == '') is vtoroj, kod                                                       # 8 (ответ не пришёл) — второй бот не пробуем: мог уйти дубль


def test_ekran_limita_команда_и_epizody_показывают_строку_экрана(h):
    W = h.v_hod()
    h.rab('zhdu', W, m(1), kogo='директора: выбор', do='2026-12-24T03:00Z')
    h.snim(m(7), [('рабочий 1', '%5', 'zhdyot', 's1', m(1).isoformat())])
    h.shag(m(7))
    ep = h.eps('vopros')[0]
    with h.c:
        h.c.execute("UPDATE epizody SET tekst='common · рабочий 1 — лимит' WHERE klyuch=?", (ep['klyuch'],))
        h.c.execute("INSERT INTO ekran_limita VALUES(?,?,?,?,?,?)", (m(7).isoformat(timespec='seconds'), 'common', '%5', 'рабочий 1', 'zanyat', '5ч 100 %'))
    kw = dict(baza=str(h.tmp / 'rabochie.sqlite'))
    out = io.StringIO()
    assert ZZ.main(['ekran-limita', E.eid(ep['klyuch']), '--dt', DT], d=h.d, now=m(8), out=out, epizody_kw=kw) == 0          # настоящая точка входа: команда зарегистрирована
    x = type('X', (), dict(pos=[E.eid(ep['klyuch'])], dt=DT, kto='директор', id=None))()
    assert E.komanda('ekran_limita', x, h.d, m(8), out, **kw) == 0
    assert 'итог «в ходе»: «5ч 100 %»' in out.getvalue() and 'common/рабочий 1' in out.getvalue()
    out = io.StringIO()
    x0 = type('X', (), dict(pos=[], dt=DT, kto='директор', id=None))()
    assert E.komanda('epizody', x0, h.d, m(8), out, **kw) == 0
    assert 'экран: «5ч 100 %»' in out.getvalue()
    out = io.StringIO()
    with h.c:
        h.c.execute('DELETE FROM ekran_limita')
    assert E.komanda('ekran_limita', x, h.d, m(8), out, **kw) == 0 and 'строка экрана не сохранена' in out.getvalue()
    with pytest.raises(ZZ.Otkaz):
        E.komanda('ekran_limita', type('X', (), dict(pos=['E000000'], dt=DT, kto='д', id=None))(), h.d, m(8), io.StringIO(), **kw)


def test_perenos_гасит_тревогу_про_старое_окно_и_новой_не_рождает(h):
    h.v_hod()
    h.rab('hod', dict(Z='Z1', nz=ZZ.nz_dlya(DT, 'Z1-n1'), poruchenie='Z1-n1', kto='р1'), m(1), tekst='ход')
    h.snim(m(2), [('рабочий 1', '%5', 'zanyat', 's1')])
    h.shag(m(3))
    h.snim(m(10), [('рабочий 1', '%5', 'pusto', 's1')])
    h.snim(m(26), [('рабочий 1', '%5', 'pusto', 's1')])
    h.shag(m(27))
    assert len(h.eps('okno_ushlo')) == 1 and h.eps('okno_ushlo')[0]['sostoyanie'] == 'otkryt'      # окно закрыли при переезде — журнал об этом не знает
    h.D('perenos', 'Z1', m(28), okno='router/r7')
    h.snim(m(29), [('рабочий 1', '%5', 'pusto', 's1')])
    h.shag(m(30))
    ep = h.eps('okno_ushlo')[0]
    assert ep['sostoyanie'] == 'pogashen' and 'перенесена' in ep['pogashen_pochemu']
    h.snim(m(60), [('рабочий 1', '%5', 'pusto', 's1')])
    h.shag(m(61))
    assert len(h.eps('okno_ushlo')) == 1                                                 # старое окно задачу больше не держит: новой тревоги нет


# ── мост hod.txt в будильнике и «не принял» только при молчащем hod.txt (директор 24.12: E3b0d9 «r8 не принял Z101» — ложная) ─────────────────────────────

@pytest.mark.parametrize('posl,ozhid', [
    (False, ''),                                                    # проверка выключена (прямой вызов шага)
    (None, ' (мост hod.txt ещё не ходил — не проверено)'),
    (T0 + timedelta(minutes=9), 'zhdem'),                           # мост смотрел за минуту до срока — ждём его следующего прохода
    (T0 + timedelta(minutes=10), ''),                               # смотрел ровно на сроке — hod.txt молчит
])
def test_most_prover_все_ветки(posl, ozhid):
    assert E.most_prover(posl, E.iso(T0), m(12)) == ozhid


def test_most_prover_мост_стоит_дольше_30_мин_честно_не_проверено():
    r = E.most_prover(T0 + timedelta(minutes=12), E.iso(T0), m(50))
    assert r.startswith(' (мост hod.txt не ходил 38 мин') and 'не проверено' in r


def _naznacheno(h):
    h.D('novaya', 'Z1', T0, tekst='проба задачи')
    return h.D('naznacheno', 'Z1', T0, okno=OKNO, brief=h.brief())


def test_не_принял_ждёт_прохода_моста_и_говорит_что_hod_txt_пуст(h):
    _naznacheno(h)
    h.shag(m(11), most_posl=m(5))                                   # 11 мин, но мост смотрел до срока: молчим
    assert h.sent == [] and h.eps('ne_prinyal') == []
    h.shag(m(13), most_posl=m(12))                                  # мост смотрел после срока — hod.txt пуст: тревога
    assert len(h.sent) == 1 and 'не приняло Z1-n1' in h.sent[0] and 'в hod.txt по Z1 пусто' in h.sent[0] and 'не проверено' not in h.sent[0]


def test_не_принял_без_моста_идёт_с_пометкой_не_проверено(h):
    _naznacheno(h)
    h.shag(m(11), most_posl=None)
    assert len(h.sent) == 1 and 'не проверено' in h.sent[0]


def test_мост_в_будильнике_пишет_ПРИНЯЛ_из_hod_txt_и_не_принял_не_открывается(h, tmp_path):
    _naznacheno(h)
    logs = tmp_path / 'logs'
    (logs / 'T-20261224-z1').mkdir(parents=True)
    f = logs / 'T-20261224-z1' / 'hod.txt'
    f.write_text('24.12 01:08 р1: Z1 начал, читаю бриф\n', encoding='utf-8')
    os.utime(f, (m(11).timestamp(), m(11).timestamp()))
    kf = tmp_path / 'direktor.klyuch'
    kf.write_text(DT, encoding='utf-8')
    kf.chmod(0o600)
    itog = B.most_hoda(m(12), klyuch=str(kf), korni=[str(logs)], d=h.d)
    assert 'ПРИНЯЛ 1' in itog and 'ХОД 1' in itog and ZZ.sostoyanie(h.d)[0]['z']['Z1']['status'] == 'HOD'
    h.shag(m(12), most_posl=MH.poslednij_progon(h.d))
    assert h.sent == [] and h.eps('ne_prinyal') == []


def test_мост_в_будильнике_не_чаще_раза_в_10_мин_и_без_ключа_молчит(h, tmp_path):
    _naznacheno(h)
    kf = tmp_path / 'direktor.klyuch'
    kf.write_text(DT, encoding='utf-8')
    kf.chmod(0o600)
    kw = dict(klyuch=str(kf), korni=[str(tmp_path / 'net-takoj')], d=h.d)
    assert B.most_hoda(m(1), **kw).startswith('мост hod.txt')
    assert B.most_hoda(m(9), **kw) == ''                            # прошло 8 мин — рано
    assert B.most_hoda(m(11), **kw).startswith('мост hod.txt')      # прошло 10 — снова
    assert B.most_hoda(m(40), klyuch=str(tmp_path / 'нет-ключа'), korni=kw['korni'], d=h.d) == ''
    assert MH.poslednij_progon(h.d) == m(11)


def test_будильник_зовёт_мост_до_эпизодов_сбой_моста_шаг_не_гасит(capsys):
    poryadok = []
    def most(now):
        poryadok.append('most')
        raise RuntimeError('мост упал')
    def shag(now, **kw):
        poryadok.append('shag')
        return dict(rezhim='vkl', nedostavleno=0)
    assert B.shag_zhurnala(T0, shag=shag, most=most) == 0
    assert poryadok == ['most', 'shag'] and 'мост hod.txt упал: RuntimeError' in capsys.readouterr().err


def test_будильник_мост_только_на_боевом_входе(monkeypatch, tmp_path):
    zv = []
    monkeypatch.setattr(B, 'shag_zhurnala', lambda now, run, otpr, shag, most=False: zv.append((shag, most)) or 0)
    B.main([], now=T0, state=str(tmp_path / 's.json'), rezhim='off', otpr=lambda m_: '', zhurnal_shag=lambda now, **kw: {})
    B.main([], now=T0, state=str(tmp_path / 's2.json'), rezhim='off', otpr=lambda m_: '', zhurnal_shag=True)
    assert zv[0][1] is False and zv[1] == (None, B.most_hoda)       # подставной шаг (тесты) живых папок не трогает; боевой — зовёт мост


def test_мост_в_будильнике_пустой_ключ_не_запускает_мост(h, tmp_path):
    _naznacheno(h)
    kf = tmp_path / "direktor.klyuch"
    kf.write_text("  \n", encoding="utf-8")
    assert B.most_hoda(m(30), klyuch=str(kf), korni=[str(tmp_path)], d=h.d) == "" and MH.poslednij_progon(h.d) is None


# ── участники окон (24.12 вечер: 12 ложных из 20): метка роли в шапке, «помощь», квитанция вместо упоминания, «очищено» после нового поручения; связка «отметка моста → тревога» ──

def _poruchenie_okna(h, vid, z, sid='s2', ts=None, mashina='common'):
    with h.c:
        h.c.execute('INSERT INTO porucheniya VALUES(?,?,?,?,?,?)', (mashina, sid, ts or m(1).isoformat(timespec='seconds'), vid, z, '[]'))


def _okno_s_zadachej(h, z='Z101'):
    _zadacha_u_ispolnitelya(h)
    svobodnoe(h, m(30))
    with h.c:
        h.c.execute("UPDATE snimki SET zadacha=? WHERE okno='рабочий 2'", (z,))


def test_метка_роли_в_брифе_участнику_не_зовут_запиши_назначение_а_свободному_раздай(h):
    _okno_s_zadachej(h)
    _poruchenie_okna(h, 'rol', 'Z101')
    h.shag(m(30))
    assert not h.eps('zhurnal_otstal') and len(h.eps('razdaj')) == 1                    # приёмка/помощь — окно участвует в чужой Z; простаивает — «раздай»


def test_без_метки_роли_тревога_и_подсказка_про_перенос_приёмку_помощь(h):
    _okno_s_zadachej(h)
    _poruchenie_okna(h, 'brif', 'Z101')
    h.shag(m(30))
    t = h.eps('zhurnal_otstal')[0]['tekst']
    assert 'в журнале Z101 за окном common/рабочий 5' in t and 'zadacha perenos Z101 --okno common/рабочий 2' in t and 'zadacha pomoshch Z101 --okno common/рабочий 2' in t and 'zadacha priemka Z101' in t


def test_метка_роли_а_Z_журналу_неизвестна_тревога_остаётся(h):
    _zadacha_u_ispolnitelya(h)
    svobodnoe(h, m(30))
    with h.c:
        h.c.execute("UPDATE snimki SET zadacha='Z55' WHERE okno='рабочий 2'")
    _poruchenie_okna(h, 'rol', 'Z55')
    h.shag(m(30))
    assert len(h.eps('zhurnal_otstal')) == 1 and 'журнал о назначении не знает' in h.eps('zhurnal_otstal')[0]['tekst']      # роль гасит только когда Z у другого окна журнала


def test_метка_роли_у_исполнителя_не_мешает_роль_про_другую_Z_тоже(h):
    _okno_s_zadachej(h)
    _poruchenie_okna(h, 'rol', 'Z999', ts=m(0).isoformat(timespec='seconds'))                       # роль была про другую задачу, текущая Z101 — по обычному брифу
    _poruchenie_okna(h, 'brif', 'Z101', ts=m(1).isoformat(timespec='seconds'))
    h.shag(m(30))
    assert len(h.eps('zhurnal_otstal')) == 1


def test_помощь_zadacha_pomoshch_гасит_запиши_назначение(h):
    _okno_s_zadachej(h)
    _poruchenie_okna(h, 'brif', 'Z101')
    h.shag(m(30))
    assert len(h.eps('zhurnal_otstal')) == 1
    h.D('pomoshch', 'Z101', m(31), okno='common/рабочий 2')
    h.shag(m(32))
    assert h.eps('zhurnal_otstal')[0]['pogashen_pochemu'] == 'приёмка записана в журнал' and not h.eps('zhurnal_otstal', 'otkryt')


def _kvit(h, ts, okno_nm, z, sid='s9', mashina='common'):
    with h.c:
        h.c.execute('INSERT INTO sobytiya VALUES(?,?,?,?,?,?,?,?)', (f'k-{ts}-{z}', ts.isoformat(timespec='seconds'), mashina, sid, okno_nm, z, 'prinyal', f'{z}-r1-1 abcdef123456'))


def _ochishcheno(h, do):
    h.v_hod()
    h.rab('hod', dict(Z='Z1', nz=ZZ.nz_dlya(DT, 'Z1-n1'), poruchenie='Z1-n1', kto='р1'), m(1), tekst='ход')
    h.snim(m(2), [('рабочий 1', '%5', 'zanyat', 's1')])
    h.snim(m(10), [('рабочий 1', '%5', 'pusto', 's1')])
    h.snim(m(26), [('рабочий 1', '%5', 'pusto', 's1')])


def test_очищено_но_окно_получило_квитанцию_по_другой_Z_не_тревога(h):
    _ochishcheno(h, m(26))
    _kvit(h, m(12), 'рабочий 1', 'Z9')
    h.shag(m(27))
    assert not h.eps('okno_ushlo')                                                      # окно освободили и дали Z9 — это не потеря работы Z1 (Z99/Z101 24.12)


@pytest.mark.parametrize('z, kogda', [('Z1', 12), ('Z9', -5)])
def test_очищено_квитанция_той_же_Z_или_старше_события_журнала_тревогу_не_гасит(h, z, kogda):
    _ochishcheno(h, m(26))
    _kvit(h, T0 + timedelta(minutes=kogda), 'рабочий 1', z)
    h.shag(m(27))
    assert len(h.eps('okno_ushlo')) == 1


def test_очищено_квитанция_пришла_после_тревоги_гасит_эпизод(h):
    _ochishcheno(h, m(26))
    h.shag(m(27))
    assert len(h.eps('okno_ushlo', 'otkryt')) == 1
    _kvit(h, m(30), 'рабочий 1', 'Z9')
    h.shag(m(31))
    ep = h.eps('okno_ushlo')[0]
    assert ep['sostoyanie'] == 'pogashen' and 'новое поручение по другой задаче' in ep['pogashen_pochemu']


def test_связка_отметка_моста_тревога_через_живой_шаг(h, tmp_path):
    """Мост записал отметку прохода (budilnik.most_hoda → most_hod.projti) → живой шаг (shag_zhivoj) сам читает её и решает про «не принял»: смотрел после срока — тревога, до срока — ждём."""
    _naznacheno(h)
    kf = tmp_path / 'direktor.klyuch'
    kf.write_text(DT, encoding='utf-8')
    kf.chmod(0o600)
    pusto = str(tmp_path / 'logs-pusto')
    os.makedirs(pusto)
    kw = dict(d=h.d, baza=str(tmp_path / 'rabochie.sqlite'), otpravit=h.otp, storozh=str(tmp_path / 'нет.jsonl'), v_teni=(), rezh='vkl', vladelcu_vkl=False, ten_log=h.ten)
    assert B.most_hoda(m(5), klyuch=str(kf), korni=[pusto], d=h.d)                       # проход моста в m(5): до срока «не принял» (10 мин)
    E.shag_zhivoj(m(12), **kw)
    assert h.sent == [] and h.eps('ne_prinyal') == []                                    # мост смотрел до срока — ждём его следующего прохода
    assert B.most_hoda(m(13), klyuch=str(kf), korni=[pusto], d=h.d) == '' and MH.poslednij_progon(h.d) == m(5)       # 8 мин с прошлого прохода — рано, отметка прежняя
    E.shag_zhivoj(m(13), **kw)
    assert h.sent == []
    assert B.most_hoda(m(16), klyuch=str(kf), korni=[pusto], d=h.d)                      # проход после срока, hod.txt пуст
    E.shag_zhivoj(m(16), **kw)
    assert len(h.sent) == 1 and 'в hod.txt по Z1 пусто' in h.sent[0]


def test_связка_мост_после_срока_и_hod_txt_пуст_тревога_с_текстом(h, tmp_path):
    _naznacheno(h)
    kf = tmp_path / 'direktor.klyuch'
    kf.write_text(DT, encoding='utf-8')
    kf.chmod(0o600)
    pusto = str(tmp_path / 'logs-pusto')
    os.makedirs(pusto)
    kw = dict(d=h.d, baza=str(tmp_path / 'rabochie.sqlite'), otpravit=h.otp, storozh=str(tmp_path / 'нет.jsonl'), v_teni=(), rezh='vkl', vladelcu_vkl=False, ten_log=h.ten)
    assert B.most_hoda(m(12), klyuch=str(kf), korni=[pusto], d=h.d)
    E.shag_zhivoj(m(13), **kw)
    assert len(h.sent) == 1 and 'в hod.txt по Z1 пусто' in h.sent[0] and 'не проверено' not in h.sent[0]


def test_связка_без_отметки_моста_тревога_с_пометкой_не_проверено(h, tmp_path):
    _naznacheno(h)
    kw = dict(d=h.d, baza=str(tmp_path / 'rabochie.sqlite'), otpravit=h.otp, storozh=str(tmp_path / 'нет.jsonl'), v_teni=(), rezh='vkl', vladelcu_vkl=False, ten_log=h.ten)
    E.shag_zhivoj(m(13), **kw)
    assert len(h.sent) == 1 and 'мост hod.txt ещё не ходил — не проверено' in h.sent[0]


def test_окно_пропало_квитанция_по_другой_Z_тревогу_не_гасит(h):
    h.v_hod()
    h.snim(m(2), [("рабочий 1", "%5", "zanyat", "s1"), ("рабочий 3", "%7", "zanyat", "s3")])
    h.snim(m(10), [("рабочий 3", "%7", "zanyat", "s3")])
    h.snim(m(26), [("рабочий 3", "%7", "zanyat", "s3")])
    _kvit(h, m(12), "рабочий 1", "Z9")
    h.shag(m(27))
    assert len(h.eps("okno_ushlo")) == 1 and "пропало" in h.eps("okno_ushlo")[0]["tekst"]          # перенацеливание знает только «очищено»; исчезнувшая панель — по-прежнему тревога


# ── ❓22/❓23 (25.12): «нет хода»/«журнал молчит» — один эпизод на поручение; «влито в main, а в журнале в работе» ──

def _vid_eps(h):
    return [(e['vid'], e['sostoyanie']) for e in h.eps()]


def test_нет_хода_и_журнал_молчит_один_эпизод_вид_меняется_вслед_за_окном_с_выдержкой_10_мин(h):
    W = h.v_hod()
    h.snim(m(31), [('рабочий 1', '%5', 'zanyat', 's1')])
    h.shag(m(31))
    k0 = h.eps()[0]['klyuch']
    assert _vid_eps(h) == [('zhurnal_molchit', 'otkryt')] and len(h.sent) == 1
    h.snim(m(70), [('рабочий 1', '%5', 'zhdyot', 's1')])
    h.shag(m(70))
    assert _vid_eps(h) == [('zhurnal_molchit', 'otkryt')] and len(h.sent) == 1                   # окно встало только что (< 10 мин) — вид прежний
    h.snim(m(81), [('рабочий 1', '%5', 'zhdyot', 's1')])
    h.shag(m(81))
    assert _vid_eps(h) == [('bez_hoda', 'otkryt')] and h.eps()[0]['klyuch'] == k0               # тот же эпизод, тот же номер
    assert len(h.sent) == 2 and 'нет хода' in h.sent[1]                                         # «встало без ХОДа» — строка заново
    h.snim(m(86), [('рабочий 1', '%5', 'zanyat', 's1')])
    h.shag(m(86))
    assert _vid_eps(h) == [('bez_hoda', 'otkryt')] and len(h.sent) == 2                         # окно вернулось только что — дребезг не плодит строки
    h.snim(m(97), [('рабочий 1', '%5', 'zanyat', 's1')])
    h.shag(m(97))
    e = h.eps()[0]
    assert (e['vid'], e['sostoyanie']) == ('zhurnal_molchit', 'otkryt') and 'работает, а журнал' in e['tekst'] and len(h.sent) == 2      # опять «работает» — вид и текст по окну, строк нет
    h.rab('hod', W, m(98), tekst='шаг')
    h.shag(m(99))
    assert h.eps()[0]['pogashen_pochemu'] == 'новое ХОД/ЖДУ/СДАЛ' and len(h.eps()) == 1


def test_нет_хода_прежняя_открытая_строка_из_пары_подхватывается_без_дубля(h):
    h.v_hod()
    h.snim(m(31), [('рабочий 1', '%5', 'zanyat', 's1')])
    h.shag(m(31))
    with h.c:                                                                                   # как в боевой базе до 25.12: молчит — закрыт «окно уже не в ходе», рядом открыт bez_hoda
        h.c.execute("UPDATE epizody SET sostoyanie='pogashen', pogashen_pochemu='окно уже не в ходе'")
        h.c.execute("INSERT INTO epizody(klyuch, vid, z, por, start_n, start_ts, rezhim, tekst, okno) SELECT replace(klyuch, 'zhurnal_molchit', 'bez_hoda'), 'bez_hoda', z, por, start_n, start_ts, rezhim, 'x', okno FROM epizody")
    n0 = len(h.eps())
    for t in (60, 71):
        h.snim(m(t), [('рабочий 1', '%5', 'zhdyot', 's1')])
        h.shag(m(t))
    assert len(h.eps()) == n0 == 2 and [e['vid'] for e in h.eps('bez_hoda', 'otkryt')] == ['bez_hoda'] and h.eps('bez_hoda', 'otkryt')[0]['tekst'].startswith('Z1: нет хода')      # новой строки нет, открытую подхватили (текст обновлён)


def _sha_sobytie(h, z, sha, okno='рабочий 1', mashina='common', ts=None):
    with h.c:
        h.c.execute('INSERT OR IGNORE INTO sobytiya VALUES(?,?,?,?,?,?,?,?)', (f'sha-{z}-{sha}', E.iso(ts or m(5)), mashina, 's1', okno, z, 'sha', sha))


def _vlito(h, sha, otvety):
    """otvety — [(минута, ответ vlito)]: на каждой минуте шаг с этим ответом."""
    for t, r in otvety:
        h.shag(m(t), vlito=lambda s, r=r: r)


def test_vlito_был_вне_main_потом_в_main_задача_в_работе_строка_после_30_мин_от_момента_увидели(h):
    h.v_hod()
    _sha_sobytie(h, 'Z1', 'abc1234def56')
    _vlito(h, 'abc1234def56', [(10, False), (20, True), (40, True)])
    assert h.eps('vlito') == []                                                                 # в main увидели в 20-й минуте: до 30 мин (на 40-й — 20) тихо
    h.shag(m(51), vlito=lambda s: True)
    es = h.eps('vlito')
    assert len(es) == 1 and es[0]['sostoyanie'] == 'otkryt' and 'коммит abc1234de' in es[0]['tekst'] and 'уже в main 31 мин' in es[0]['tekst'] and 'zadacha sdal Z1' in es[0]['tekst']
    assert any('уже в main' in s for s in h.sent) and 'ПРИНЯЛ' in es[0]['tekst']
    h.shag(m(60), vlito=lambda s: True)
    assert len(h.eps('vlito')) == 1                                                             # одна строка на (Z, SHA)


def test_vlito_коммит_всегда_был_в_main_упоминание_старого_коммита_не_тревога(h):
    h.v_hod()
    _sha_sobytie(h, 'Z1', 'abc1234def56')
    _vlito(h, 'abc1234def56', [(10, True), (50, True), (90, True)])
    assert h.eps('vlito') == []


def test_vlito_неизвестно_или_проверка_не_включена_ничего_не_пишет(h):
    h.v_hod()
    _sha_sobytie(h, 'Z1', 'abc1234def56')
    _vlito(h, 'abc1234def56', [(10, None), (50, None)])
    h.shag(m(60))                                                                               # vlito не передан (проверка не включена)
    assert h.eps('vlito') == [] and h.c.execute("SELECT count(*) FROM kursor WHERE imya LIKE 'sha_%'").fetchone()[0] == 0


def test_vlito_гаснет_когда_задача_сдана_и_не_рождается_у_сданной(h):
    W = h.v_hod()
    _sha_sobytie(h, 'Z1', 'abc1234def56')
    _vlito(h, 'abc1234def56', [(10, False), (20, True), (51, True)])
    assert len(h.eps('vlito', 'otkryt')) == 1
    h.rab('sdal', W, m(52), sha=SHA, tekst='сдал')
    h.shag(m(53), vlito=lambda s: True)
    assert h.eps('vlito')[0]['pogashen_pochemu'] == 'в журнале задача уже не «в работе» (сдана/закрыта)' and len(h.eps('vlito')) == 1


def test_vlito_чужая_задача_и_не_hex_не_считаются(h):
    h.v_hod()
    _sha_sobytie(h, 'Z7', 'abc1234def56')
    _sha_sobytie(h, 'Z1', 'не-хеш-совсем')
    _vlito(h, 'abc1234def56', [(10, False), (20, True), (60, True)])
    assert h.eps('vlito') == []


@pytest.mark.parametrize('cat_rc, anc_rc, ozhid', [(0, 0, True), (0, 1, False), (0, 128, None), (1, 0, None)])
def test_vlito_main_коды_git(cat_rc, anc_rc, ozhid):
    vyz = []

    def run(argv, **kw):
        vyz.append(argv)
        return subprocess.CompletedProcess(argv, cat_rc if 'cat-file' in argv else anc_rc, b'', b'')
    assert E.vlito_main('abc1234def56', repo='/r', run=run) is ozhid
    assert all(a[:3] == ['git', '-C', '/r'] for a in vyz) and not any(x in ('push', 'fetch', 'checkout', 'reset', 'commit') for a in vyz for x in a)       # только чтение


def test_vlito_main_git_не_ответил_неизвестно():
    def run(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 15)
    assert E.vlito_main('abc1234def56', repo='/r', run=run) is None


def test_vlito_git_спрашивают_только_про_настоящие_хеши(h):
    h.v_hod()
    _sha_sobytie(h, 'Z1', '--upload-pack=x')
    _sha_sobytie(h, 'Z1', 'не-хеш-совсем')
    _sha_sobytie(h, 'Z1', 'abc1234def56')
    asked = []
    h.shag(m(10), vlito=lambda s: asked.append(s))
    assert asked == ['abc1234def56']


def test_vlito_по_сданной_задаче_git_не_спрашивают_и_строки_нет(h):
    W = h.v_hod()
    _sha_sobytie(h, 'Z1', 'abc1234def56')
    _vlito(h, 'abc1234def56', [(10, False)])
    h.rab('sdal', W, m(12), sha=SHA, tekst='сдал')
    asked = []
    h.shag(m(20), vlito=lambda s: asked.append(s) or True)
    h.shag(m(60), vlito=lambda s: True)
    assert asked == [] and h.eps('vlito') == []


def test_нет_хода_окно_встало_до_55_й_минуты_строка_заново_а_повтор_с_воскл_не_причина(h):
    h.v_hod()
    h.snim(m(31), [('рабочий 1', '%5', 'zanyat', 's1')])
    h.shag(m(31))
    assert len(h.sent) == 1
    h.snim(m(35), [('рабочий 1', '%5', 'zhdyot', 's1')])
    h.snim(m(46), [('рабочий 1', '%5', 'zhdyot', 's1')])
    h.shag(m(46))                                                                               # 46 мин от ПРИНЯЛ — повтора «❗ с 55» ещё нет: строка уходит из-за смены вида
    assert h.eps()[0]['vid'] == 'bez_hoda' and len(h.sent) == 2 and 'нет хода 46 мин' in h.sent[1]


def test_vlito_ХОД_после_влития_гасит_а_второй_влитый_коммит_при_ХОДе_не_тревожит(h):
    W = h.v_hod()
    _sha_sobytie(h, 'Z1', 'abc1234def56')
    _vlito(h, 'abc1234def56', [(10, False), (20, True), (51, True)])
    assert len(h.eps('vlito', 'otkryt')) == 1                                                   # забытая сдача: 31 мин в main, ХОДа нет
    h.rab('hod', W, m(52), tekst='ХОД: дальше второй шаг')
    h.shag(m(53), vlito=lambda s: True)
    es = h.eps('vlito')
    assert len(es) == 1 and es[0]['sostoyanie'] != 'otkryt' and es[0]['pogashen_pochemu'] == 'после влития пришло ХОД/ЖДУ — работа идёт дальше'
    _sha_sobytie(h, 'Z1', 'fff1234aaaa9', ts=m(60))                                             # второй коммит той же Z, влит уже при ХОДе
    _vlito(h, 'fff1234aaaa9', [(61, False), (70, True)])
    h.shag(m(110), vlito=lambda s: True)
    assert len(h.eps('vlito')) == 1 and h.eps('vlito', 'otkryt') == []                          # новой строки нет


def test_vlito_ЖДУ_после_влития_тоже_гасит_до_рождения(h):
    W = h.v_hod()
    _sha_sobytie(h, 'Z1', 'abc1234def56')
    _vlito(h, 'abc1234def56', [(10, False), (20, True)])
    h.rab('zhdu', W, m(25), kogo='директора: выбор А или Б', do='2026-12-24T03:00Z')
    h.shag(m(60), vlito=lambda s: True)
    assert h.eps('vlito') == []


def test_vlito_ХОД_до_влития_не_гасит(h):
    W = h.v_hod()
    h.rab('hod', W, m(8), tekst='ХОД: делаю')
    _sha_sobytie(h, 'Z1', 'abc1234def56')
    _vlito(h, 'abc1234def56', [(10, False), (20, True)])
    h.shag(m(51), vlito=lambda s: True)
    assert len(h.eps('vlito', 'otkryt')) == 1                                                   # ХОД был раньше влития — сдача всё равно забыта


# ── Z180-n14: «нет хода» — по окну, а не по одному номеру Z ──

def zadachi_bez_hoda(h):
    return sorted(e['z'] for e in h.eps('bez_hoda'))


def z1_zhdet_okno_svobodno(h):
    """Z1 принята в окне и ждёт (ЖДУ, срок 01:05 вышел) — ЖДУ окно не держит, новая выдача в него проходит; «нет хода» по Z1 набегает с 01:15."""
    W = h.v_hod('Z1', T0, OKNO)
    h.rab('zhdu', W, m(1), kogo='машину cpu1', do='2026-12-24T01:05Z')
    return W


def test_n14_novaya_vydacha_okna_zakryvaet_staruyu_nuzhnoj_net_hoda_ne_pishetsya(h):
    z1_zhdet_okno_svobodno(h)
    h.v_hod('Z2', m(10), OKNO)                                                          # в том же окне новая выдача: Z1 больше не про окно
    h.shag(m(31))
    assert zadachi_bez_hoda(h) == [] and h.sent == []                                   # по Z1 хода нет 30 мин, но окно работает по Z2; у Z2 только 21 мин
    h.shag(m(41))
    assert zadachi_bez_hoda(h) == ['Z2'] and 'Z2: нет хода' in h.sent[0] and 'Z1' not in h.sent[0]      # а по Z2 молчать окно уже нельзя


def test_n14_kontrol_bez_novoj_vydachi_net_hoda_po_z1_pishetsya(h):
    z1_zhdet_okno_svobodno(h)
    h.shag(m(31))
    assert zadachi_bez_hoda(h) == ['Z1']


def test_n14_hod_po_drugoj_z_togo_zhe_okna_gasit_nuzhnoe_hoda_ne_pishetsya(h):
    z1_zhdet_okno_svobodno(h)
    W2 = h.v_hod('Z2', m(10), OKNO)
    h.rab('hod', W2, m(25), tekst='ход по новой Z')
    h.shag(m(31))
    assert 'Z1' not in zadachi_bez_hoda(h)


def test_n14_otkrytyj_epizod_gasnet_kogda_okno_poluchilo_novuyu_vydachu(h):
    z1_zhdet_okno_svobodno(h)
    h.shag(m(31))
    assert zadachi_bez_hoda(h) == ['Z1'] and h.eps('bez_hoda')[0]['sostoyanie'] == 'otkryt'
    h.v_hod('Z2', m(35), OKNO)
    h.shag(m(36))
    ep = h.eps('bez_hoda')[0]
    assert ep['sostoyanie'] == 'pogashen' and ep['pogashen_pochemu'] == 'окно получило новое поручение/ход по другой задаче (Z2)'


def test_n14_drugoe_okno_staruyu_ne_gasit(h):
    z1_zhdet_okno_svobodno(h)
    h.v_hod('Z2', m(10), 'common/рабочий 2')                                            # другое окно: Z1 по-прежнему молчит
    h.shag(m(31))
    assert zadachi_bez_hoda(h) == ['Z1']


def test_n14_poslednej_dvigala_okno_z1_molchit_a_vydacha_z2_do_eyo_hoda_zakryta(h):
    W1 = z1_zhdet_okno_svobodno(h)
    h.v_hod('Z2', m(10), OKNO)
    h.rab('hod', W1, m(20), tekst='ход Z1 позже выдачи Z2')                              # Z1 снова движет окно и после этого молчит
    h.shag(m(60))
    assert zadachi_bez_hoda(h) == ['Z1']


def test_n14_kvitanciya_okna_po_drugoj_z_gasit_nuzhnoe_hoda_a_staraya_kvitanciya_net(h):
    h.v_hod('Z1', T0, OKNO)
    _kvit(h, m(-5), 'рабочий 1', 'Z2')                                                  # квитанция ДО последнего события Z1 — старая история окна
    h.shag(m(31))
    assert zadachi_bez_hoda(h) == ['Z1']
    _kvit(h, m(32), 'рабочий 1', 'Z2')                                                  # окно приняло Z2 после — это уже другое поручение окна
    h.shag(m(33))
    ep = h.eps('bez_hoda')[0]
    assert ep['sostoyanie'] == 'pogashen' and ep['pogashen_pochemu'] == 'окно получило новое поручение/ход по другой задаче'
