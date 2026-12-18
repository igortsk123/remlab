"""AD2-5 · пп. 2–3: зависшие задачи, указания из набора, контроль (tools/direktor/ad2/zavisshie.py, ukazaniya.py).
Подставной tmux (окна рабочих — строки экрана, send-keys меняет строку ввода) и временный ход: тень — «кому что сказал бы» без
send-keys, 15 мин без ответа → (б) → эскалация один раз; занятое окно, диалог, чужой текст в строке — не трогаем; вопрос рабочего
20 мин — строка директору; свободный рабочий — только предложение директору; vkl — операция комплекта по разрешению директора,
текст остался в строке — один Enter, не ушёл — строка директору без повтора."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import srez  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import import_tekushchee as imp  # noqa: E402
import resheniya as rs  # noqa: E402
import store as s  # noqa: E402
import ukazaniya as uk  # noqa: E402
import zavisshie as zv  # noqa: E402

REESTR = ('Z1\tНочь\tпокраска\t50\tp6\t1\t~/remlab-logs/T-20261218-a/brif.md\n'
          'Z2\tНочь\tсборка\t40\tp1\t2\t~/remlab-logs/T-20261218-b/brif.md\n'
          'Z3\tНочь\tочередная\t0\t—\t3\t~/remlab-logs/T-20261218-c/brif.md\n')
POLDEN = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)        # днём по Лондону — порог 30 мин
SVOBODEN = '● готово\n\n───\n❯ \n───\n  ? for shortcuts'


class Tmux:
    """Подставной tmux: экраны окон; send-keys C-u/-l/Enter меняют строку ввода; zaliplo — Enter не отправляет."""
    def __init__(self, ekrany):
        self.ekrany, self.vvod, self.zaliplo, self.vyzovy = dict(ekrany), {}, set(), []

    def __call__(self, argv, **kw):
        a = argv[1:]
        out = ''
        if a[0] == 'list-windows':
            out = '\n'.join(o.split(':', 1)[1] for o in self.ekrany)
        elif a[0] == 'capture-pane':
            o = a[a.index('-t') + 1]
            out = self.ekrany[o].replace('❯ ', '❯ ' + self.vvod.get(o, ''), 1) if '❯ ' in self.ekrany[o] else self.ekrany[o]
        elif a[0] == 'send-keys':
            o = a[a.index('-t') + 1]
            self.vyzovy.append(a)
            if a[-1] == 'C-u':
                self.vvod[o] = ''
            elif '-l' in a:
                self.vvod[o] = self.vvod.get(o, '') + a[-1]
            elif a[-1] == 'Enter' and o not in self.zaliplo:
                self.vvod[o] = ''
                self.ekrany[o] = '● Running…\n  esc to interrupt\n❯ '
        return type('R', (), dict(returncode=0, stdout=out, stderr=''))()


@pytest.fixture
def mir(tmp_path, monkeypatch):
    for k, f in (('AD2_RESHENIYA', 'resheniya.jsonl'), ('AD2_REZHIMY', 'rezhimy.json'), ('AD2_STROKI', 'stroki.jsonl')):
        monkeypatch.setenv(k, str(tmp_path / f))
    dom = tmp_path / 'dom'
    hody = {'T-20261218-a': '[11:00] директор → p6: делай покраску\n11:05 p6: взял\n',
            'T-20261218-b': '[11:00] директор → p1: собери\n11:10 p1: ❓ какой лист брать первым?\n'}
    for p, txt in hody.items():
        (dom / 'remlab-logs' / p).mkdir(parents=True)
        f = dom / 'remlab-logs' / p / 'hod.txt'
        f.write_text(txt, encoding='utf-8')
        os.utime(f, (POLDEN.timestamp() - 40 * 60,) * 2)             # хода нет 40 мин
    (dom / 'remlab-logs' / 'T-20261218-c').mkdir(parents=True)
    (dom / 'remlab-logs' / 'T-20261218-c' / 'brif.md').write_text('# бриф\n', encoding='utf-8')
    vhod = srez(tmp_path / 'vhod')
    (vhod / 'zadachi.tsv').write_text(REESTR, encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    tm = Tmux({'рабочие:рабочий p6': SVOBODEN, 'рабочие:рабочий p1': SVOBODEN, 'рабочие:рабочий p7': SVOBODEN + '\n✻ done 10:30 AM'})
    return dict(db=db, dom=str(dom), tmp=tmp_path, tm=tm)


def obhod(m, minut=0, **kw):
    return zv.obhod(m['db'], koren=m['dom'], now=POLDEN + timedelta(minutes=minut), run=m['tm'], pauza=0, **kw)


def zhurnal(m):
    p = m['tmp'] / 'resheniya.jsonl'
    return [json.loads(x) for x in open(p, encoding='utf-8')] if p.exists() else []


def test_ten_a_b_eskalaciya_bez_send_keys(mir):
    r = obhod(mir)
    assert r['porog'] == 30 and [(x[0], x[2]) for x in r['resheniya']] == [('p6', 'ten')]
    assert r['resheniya'][0][1].startswith('[AD2 → p6] напомни отчёт: последний ход') and 'T-20261218-a/hod.txt' in r['resheniya'][0][1]
    assert any('p1 (Z2) ждёт ответа' in x for x in r['stroki'])                 # вопрос 40 мин > 20 — директору, не ответ
    assert any('свободны p7' in x and 'Z3' in x for x in r['stroki'])            # следующая — только предложение директору
    assert obhod(mir, 5)['resheniya'] == []                                       # ждёт подтверждения — не дублирует
    r = obhod(mir, 16)
    assert r['kontrol'] == [(r['kontrol'][0][0], 'p6', 'net_otveta', True)]
    assert r['resheniya'][0][1].startswith('[AD2 → p6] что мешает?')
    r = obhod(mir, 32)
    assert any('после 2 указаний — нужен директор' in x for x in r['stroki'])
    assert obhod(mir, 60)['stroki'] == [] and obhod(mir, 61)['resheniya'] == []   # после эскалации — тишина
    assert mir['tm'].vyzovy == [] and not (mir['tmp'] / 'stroki.jsonl').exists()  # тень: ни send-keys, ни строк
    assert all(z['ten'] for z in zhurnal(mir)) and {z['punkt'] for z in zhurnal(mir)} == {'p2', 'p3'}
    it = zv.itog_teni(mir['db'], '2000-01-01')
    assert it['vsego'] == 2 and it['mozhno_vklyuchat_ab'] is True


def test_novyj_hod_podtverzhdaet(mir):
    obhod(mir)
    f = os.path.join(mir['dom'], 'remlab-logs/T-20261218-a/hod.txt')
    os.utime(f, (POLDEN.timestamp() + 300,) * 2)
    assert obhod(mir, 6)['kontrol'][0][2] == 'podtverzhdeno'


@pytest.mark.parametrize('ekran', ['● Работаю (12s)\n  esc to interrupt\n❯ ', '❯ 1. Yes\n  2. No\n Enter to confirm',
                                   '───\n❯ \x1b[0mнабранный директором черновик\n───'])
def test_zanyato_dialog_chuzhoj_tekst_ne_trogaem(mir, ekran):
    mir['tm'].ekrany['рабочие:рабочий p6'] = ekran
    assert obhod(mir)['resheniya'] == []


def test_seraya_podskazka_ne_chuzhoj_tekst():
    assert uk.sostoyanie('───\n❯ \x1b[2mпринято, жди\x1b[0m\n───') == 'svoboden'
    assert uk.sostoyanie('───\n❯ \x1b[0mпринято\n───') == 'vvod'
    # проба 18.12 на живых окнах: p3/p4 ждали свой monitor/shell — работают, не зависли; «❓5/❓6 директора:» — ответ, не вопрос
    assert uk.sostoyanie('❯ \n───\n  ⏵⏵ auto mode on · 1 monitor · ← for agents') == 'fon'
    assert uk.sostoyanie('❯ \n───\n  ⏵⏵ auto mode on · ← for agents') == 'svoboden'
    assert not zv.VOPROS.search('14:51 p5: ❓5/❓6 директора: 2 коммита перенесены') and zv.VOPROS.search('p1: ❓ какой лист?')


def test_tolko_iz_nabora():
    with pytest.raises(s.Conflict):
        uk.tekst('kill', 'p1')
    with pytest.raises(s.Conflict):
        uk.tekst('b', 'p1', hod='x\nrm -rf /')


def aktivnaya(m):
    with s.tx(m['db']) as c:
        c.execute("UPDATE project SET mode='active',session='dir-A',epoch=epoch+1")
        v = c.execute("SELECT version FROM tasks WHERE id='Z1'").fetchone()[0]
        if c.execute("SELECT state FROM tasks WHERE id='Z1'").fetchone()[0] == 'legacy':
            s.move(c, 'Z1', v, 'ready')


def test_vkl_operaciya_po_razresheniyu(mir):
    aktivnaya(mir)
    rs.vklyuchit(mir['db'], 'p2', 'vkl', 'проба', hod=None)
    r = obhod(mir)
    assert r['resheniya'][0][2] == 'otkaz' and any('нет разрешения' in x for x in r['stroki'])
    assert mir['tm'].vyzovy == []
    g = zv.razreshit(mir['db'], 24, 10, 'TG 8045')
    mir['tm'].ekrany['рабочие:рабочий p6'] = SVOBODEN
    with open(os.path.join(mir['dom'], 'remlab-logs/T-20261218-a/hod.txt'), 'a', encoding='utf-8') as f:
        f.write('[11:20] директор → p6: продолжай\n')
    os.utime(os.path.join(mir['dom'], 'remlab-logs/T-20261218-a/hod.txt'), (POLDEN.timestamp() - 40 * 60,) * 2)
    r = obhod(mir, 1)
    assert r['resheniya'][0][2] == 'ushlo'
    assert [v[-1] for v in mir['tm'].vyzovy] == ['C-u', r['resheniya'][0][1], 'Enter']
    with s.tx(mir['db'], read=True) as c:
        assert c.execute("SELECT status,permit FROM operations").fetchall() == [('inflight', g)]
    r = obhod(mir, 7)
    assert r['kontrol'][0][2] == 'podtverzhdeno'                    # окно занято после Enter
    with s.tx(mir['db'], read=True) as c:
        assert c.execute("SELECT status FROM operations").fetchall() == [('confirmed',)]


def test_vkl_ne_ushlo_odin_enter_bez_povtora(mir):
    aktivnaya(mir)
    rs.vklyuchit(mir['db'], 'p2', 'vkl', 'проба', hod=None)
    zv.razreshit(mir['db'], 24, 10, 'TG 8045')
    mir['tm'].zaliplo.add('рабочие:рабочий p6')
    r = obhod(mir)
    assert r['resheniya'][0][2] == 'ne_ushlo' and any('не ушло' in x and 'без повтора' in x for x in r['stroki'])
    assert [v[-1] for v in mir['tm'].vyzovy].count('Enter') == 2 and 'Up' not in [v[-1] for v in mir['tm'].vyzovy]
    with s.tx(mir['db'], read=True) as c:
        assert c.execute("SELECT status FROM operations").fetchall() == [('failed',)]
    n = len(mir['tm'].vyzovy)
    obhod(mir, 20)
    assert len(mir['tm'].vyzovy) == n        # текст так и стоит в строке — окно «vvod», код его не трогает (директор решает)
