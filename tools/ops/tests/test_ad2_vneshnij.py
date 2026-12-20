"""AD2 · внешний сторож директора (infra/server/direktor-deadman.py + tools/direktor/ad2/otmetka.py; аудит 16 п. 4).
Имитатор: время идёт шагами по 5 минут, «дом» присылает отметку или молчит, «Telegram» — список (или отказ). Отключили дом — одна
тревога не позже 35 мин, повтор через час, дальше раз в 3 часа, «снова на связи» один раз. Отметка есть, обходов нет — другая тревога; обходы есть,
сводка не доставлена — третья. Ночью — только связь и без звука. Telegram не принял — повтор. Пауза — молчит, но не дольше 12 ч.
Сторож сам замолчал — ❗ в сводке. Отметка базу не меняет и не содержит текстов."""
import importlib.util
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import OKNA, aktivnaya, at  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
import d_repeticiya as rep  # noqa: E402
import dostavka as dv  # noqa: E402
import otmetka as om  # noqa: E402
import store as s  # noqa: E402
import vosstanovlenie as vs  # noqa: E402

spec = importlib.util.spec_from_file_location('direktor_deadman', os.path.join(ROOT, 'infra', 'server', 'direktor-deadman.py'))
dm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dm)
T = lambda x: datetime.fromisoformat(x + '+00:00')  # noqa: E731


class Mir:
    """Сервер с часами: dom(now) → отметка или None (дом молчит, на сервере остаётся прежняя)."""

    def __init__(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dm, 'PAPKA', str(tmp_path))
        self.p, self.tg, self.otkaz = tmp_path, [], False

    def otpravit(self, text, tiho):
        if self.otkaz:
            raise OSError('нет связи')
        self.tg.append((self.now, text, tiho))
        return len(self.tg)

    def idti(self, ot, do, dom):
        self.now = T(ot)
        while self.now <= T(do):
            z = dom(self.now)
            if z:
                (self.p / 'otmetka.json').write_text(json.dumps(z), encoding='utf-8')
            dm.main(self.now, self.otpravit)
            self.now += timedelta(minutes=5)

    def zhurnal(self):
        return [json.loads(x) for x in (self.p / 'zhurnal.jsonl').read_text(encoding='utf-8').splitlines()]


def slot(now, nazad=0):
    """Последний слот, на который вышло 10 мин, минус nazad."""
    return (dm.sloty(now)[-1] - timedelta(minutes=nazad)).isoformat() if dm.sloty(now) else None


def zdorov(now, **kw):
    return dict(dict(vremya=now.isoformat(), rezhim='active', cikl=slot(now), vypusk=slot(now)), **kw)


def test_dom_otklyuchili(tmp_path, monkeypatch):
    m = Mir(tmp_path, monkeypatch)
    m.idti('2026-12-19T09:00:00', '2026-12-19T11:30:00', zdorov)
    assert m.tg == []
    m.idti('2026-12-19T11:35:00', '2026-12-19T13:10:00', lambda now: None)          # как 19.12: сеть и машина пропали
    assert len(m.tg) == 2 and 'связи нет с 19.12 11:30' in m.tg[0][1] and not m.tg[0][2]
    assert m.tg[0][0] - T('2026-12-19T11:30:00') <= timedelta(minutes=35) and m.tg[1][0] - m.tg[0][0] == timedelta(hours=1)
    m.idti('2026-12-19T13:15:00', '2026-12-19T16:10:00', lambda now: None)
    assert len(m.tg) == 3 and m.tg[2][0] - m.tg[1][0] == timedelta(hours=3)
    m.idti('2026-12-19T16:15:00', '2026-12-19T17:00:00', zdorov)
    assert len(m.tg) == 4 and m.tg[3][1].startswith('🟢')
    zh = m.zhurnal()
    assert {z['verdikt'] for z in zh} == {'ok', 'svyaz'} and all(z['ozhidalsya'] for z in zh) and [z['tg'] for z in zh if 'tg' in z] == [1, 2, 3, 4]


def test_sessiya_stoit_i_svodka_ne_dohodit(tmp_path, monkeypatch):
    m = Mir(tmp_path, monkeypatch)
    m.idti('2026-12-18T18:00:00', '2026-12-18T19:20:00', lambda n: zdorov(n, cikl=slot(T('2026-12-18T18:15:00')), vypusk=slot(T('2026-12-18T18:15:00'))))
    assert len(m.tg) == 1 and 'обходов нет с 18.12 18:02' in m.tg[0][1] and m.tg[0][0] <= T('2026-12-18T18:45:00')
    m2 = Mir(tmp_path, monkeypatch)
    (tmp_path / 'sostoyanie.json').unlink()
    m2.idti('2026-12-18T10:00:00', '2026-12-18T11:00:00', lambda n: zdorov(n, vypusk='2026-12-18T09:47:00+00:00'))
    assert len(m2.tg) == 1 and 'сводка вам не доставлена' in m2.tg[0][1]
    r = dm.reshit(zdorov(T('2026-12-18T10:00:00'), rezhim='recovery'), T('2026-12-18T10:01:00'))
    assert r['verdikt'] == 'baza' and 'recovery' in dm.tekst(r)


def test_noch_telegram_i_pauza(tmp_path, monkeypatch):
    m = Mir(tmp_path, monkeypatch)
    m.idti('2026-12-18T21:00:00', '2026-12-19T06:55:00', lambda n: zdorov(n, cikl=None, vypusk=None))       # ночью обходов без сводок не ждём
    assert m.tg == []
    m.idti('2026-12-19T07:00:00', '2026-12-19T07:15:00', zdorov)
    assert m.tg == []
    m.idti('2026-12-19T22:00:00', '2026-12-19T22:00:00', zdorov)
    m.idti('2026-12-19T22:05:00', '2026-12-20T00:00:00', lambda n: None)
    assert len(m.tg) == 1 and m.tg[0][2] is True                                                              # беда со связью — и ночью, без звука
    for f in ('sostoyanie.json', 'zhurnal.jsonl'):
        (tmp_path / f).unlink()
    m = Mir(tmp_path, monkeypatch)
    m.otkaz = True
    m.idti('2026-12-20T09:00:00', '2026-12-20T09:05:00', lambda n: None)
    assert all(z['tg_sboj'] == 'OSError' for z in m.zhurnal()) and not (tmp_path / 'sostoyanie.json').exists()
    m.otkaz = False
    m.idti('2026-12-20T09:10:00', '2026-12-20T09:10:00', lambda n: None)
    assert len(m.tg) == 1                                                                                     # повторилась сама
    ot = zdorov(T('2026-12-20T10:00:00'), pauza_do='2026-12-25T00:00:00+00:00')
    assert dm.reshit(ot, T('2026-12-20T21:59:00'))['verdikt'] == 'pauza' and dm.reshit(ot, T('2026-12-20T22:01:00'))['verdikt'] == 'svyaz'
    assert dm.reshit(None, T('2026-12-20T10:00:00'))['verdikt'] == 'svyaz' and 'самого начала' in dm.tekst(dm.reshit(None, T('2026-12-20T10:00:00')))


def test_otmetka_iz_bazy(tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_PAUZA', str(tmp_path / 'pauza'))
    monkeypatch.setenv('AD2_VNESHNIJ', str(tmp_path / 'vneshnij.json'))
    akt, dom = aktivnaya(tmp_path)
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    do = rep.dump(akt)
    ot = om.sobrat(akt)
    assert ot['cikl'].startswith('2026-12-18T09:02') and ot['vypusk'] is None and ot['v_puti'] == [['2026-12-18T09:02:00+00:00', 'inflight']]
    assert rep.dump(akt) == do
    with s.tx(akt) as c:
        dv.d.receipt(c, r['vypusk'], dv.d.TARGET, '7601')
    ot = om.sobrat(akt)
    assert ot['vypusk'].startswith('2026-12-18T09:02') and ot['dostavleno'] and '7601' not in json.dumps(ot) and 'покрасить' not in json.dumps(ot, ensure_ascii=False)
    om.main(['pauza', '--do', '2026-12-18T12:00:00+00:00'])
    assert om.sobrat(akt)['pauza_do'].startswith('2026-12-18T12:00')
    om.main(['pauza', '--snyat'])
    assert dm.reshit(om.sobrat(akt), datetime.now(timezone.utc))['verdikt'] != 'pauza'
    assert 'oshibka' in om.sobrat(tmp_path / 'net.sqlite')


def test_storozh_sam_zamolchal(tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_VNESHNIJ', str(tmp_path / 'vneshnij.json'))
    monkeypatch.setenv('AD2_PAUZA', str(tmp_path / 'pauza'))
    monkeypatch.setenv('AD2_SBOI', str(tmp_path / 'sboi.jsonl'))
    akt, _ = aktivnaya(tmp_path)
    assert om.stroka() is None                                                                                # сторож ещё не поставлен
    now = datetime.now(timezone.utc)
    vyzovy = []

    def ssh(rc, storozh):
        def run(cmd, **kw):
            vyzovy.append((cmd, json.loads(kw['input'])))
            return subprocess.CompletedProcess(cmd, rc, json.dumps(dict(vremya=storozh.isoformat())) + '\n', '')
        return run

    om.poslat(akt, run=ssh(0, now))
    assert om.stroka() is None and vyzovy[0][0][0] == 'ssh' and vyzovy[0][1]['rezhim'] == 'active'
    om.poslat(akt, run=ssh(0, now - timedelta(minutes=40)))
    assert 'сторож на сервере не работает' in om.stroka()
    om.poslat(akt, run=ssh(255, now), now=now + timedelta(minutes=5))
    assert om.stroka(now + timedelta(minutes=30)) == '❗ AD2: отметки внешнему сторожу не уходят'
    with s.tx(akt, True) as c:
        assert any('внешний сторож' in x for x in vs.stroki_svodki(c, '2026-12-18T00:00:00+00:00'))
