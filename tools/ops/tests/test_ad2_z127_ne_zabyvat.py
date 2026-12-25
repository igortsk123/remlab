"""Z127 · AD2 помогает директору ничего не забыть (владелец TG 5465). Разбор 22–25.12 показал четыре дыры; тест на каждую:
1. окна pakardev не видны: сессия рабочих там названа латиницей `rabochie` (с 25.12 13:16), код искал только «рабочие» — 12 рабочих невидимы;
2. рабочий ждёт ответа директора ≥15 мин (диалог/«❓»), а эпизода нет: `vopros` бывает только по ЖДУ в журнале (за всё время — 0), строки сторожа «— порог N мин» отфильтрованы;
3. обещание директора в брифе («ключ nz пришлёт директор») — ПРИНЯЛ без ключа не записать, а тревога говорила «бриф не дошёл»;
4. эпизоды висят вечно: «раздай» про окна, которых уже нет, и 38 эпизодов тени с 24.12."""
import os
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', '..', 'direktor'), os.path.join(HERE, '..', '..', 'direktor', 'ad2'), os.path.join(HERE, '..', '..', 'direktor', 'db')]
from test_zhurnal_epizody import H, T0, DT, m, svobodnoe  # noqa: E402,F401  — стенд журнала задач и снимков окон (без боевых файлов)
import pytest  # noqa: E402
import epizody as E  # noqa: E402
import nablyudeniya as N  # noqa: E402
import rabochie_uzel as U  # noqa: E402


@pytest.fixture
def h(tmp_path, monkeypatch):
    monkeypatch.setitem(E.POROG, 'vopros', 15)
    return H(tmp_path)


# ── 1. видимость окон pakardev ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_sessiya_rabochih_pod_obeimi_imenami():
    paneli = {'%1': ('rabochie', 'c3'), '%2': ('рабочие', 'рабочий 4'), '%3': ('pakardev', 'tg-work')}
    assert U.v_sessii_rabochih('rabochie:@30.%1', '%1', paneli)                        # pakardev: латиница
    assert U.v_sessii_rabochih('рабочие:@3.%2', '%2', paneli)                          # common/router: кириллица, как было
    assert not U.v_sessii_rabochih('pakardev:@3.%3', '%3', paneli)                     # бот/директор — не рабочий
    assert not U.v_sessii_rabochih('rabochie:@30.%1', '%9', paneli)                    # панели нет в tmux
    assert not U.v_sessii_rabochih('rabochie:@30.%2', '%2', paneli)                    # реестр говорит одно имя сессии, tmux — другое: не наша панель
    assert not U.v_sessii_rabochih('', '%1', paneli)


def test_uzel_vidit_okna_sessii_rabochie(tmp_path, monkeypatch):
    sess = tmp_path / '.claude' / 'sessions'
    sess.mkdir(parents=True)
    for i, (tm, pane) in enumerate((('rabochie:@30.%30', '%30'), ('pakardev:@0.%0', '%0'))):
        (sess / f'{i}.json').write_text(f'{{"tmux": "{tm}", "pid": {os.getpid()}, "sessionId": "s{i}", "cwd": "/x", "status": "busy", "statusUpdatedAt": 1}}', encoding='utf-8')
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr(U, 'tmux', lambda *a, **k: '%30\trabochie\tc3\n%0\tpakardev\ttg-remlab')
    monkeypatch.setattr(U, 'zapis', lambda *a, **k: None)
    monkeypatch.setattr(U, 'priznaki', lambda p: {})
    o = U.glavnaya({})
    assert [w['okno'] for w in o['okna']] == ['c3']                                      # окно рабочих — одно, бот pakardev не считается


def okna_shell(tmp_path, sessii, bez_claude=(), sam=()):
    """Запуск nablyudeniya.OKNA с поддельными tmux и ps. sessii: {имя сессии: [(индекс, имя окна, pid)]}; bez_claude — pid без дочернего claude."""
    tm = tmp_path / 'tmux'
    ветки = ''.join(f' *{ses}) printf "%s\\\\n" {" ".join(repr(f"{i}|{n}|{p}") for i, n, p in ws)};;\n' for ses, ws in sessii.items())
    tm.write_text('#!/bin/sh\ncase "$1" in\n has-session) case "$3" in %s *) exit 1;; esac;;\n list-windows) case "$3" in\n%s esac;;\n capture-pane) echo "esc to interrupt";;\nesac\n'
                  % (''.join(f'"={s}") exit 0;; ' for s in sessii), ветки), encoding='utf-8')
    tm.chmod(tm.stat().st_mode | stat.S_IXUSR)
    ps = tmp_path / 'ps'
    # ps -o comm= -p PID — сам процесс окна (claude, если запущен напрямую: sam); ps -o comm= --ppid PID — дети (claude под shell, кроме bez_claude и sam)
    ps.write_text('#!/bin/sh\nif [ "$3" = -p ]; then case " %s " in *" $4 "*) echo claude;; *) echo bash;; esac; exit; fi\ncase " %s " in *" $4 "*) ;; *) echo claude;; esac\n'
                  % (' '.join(map(str, sam)), ' '.join(map(str, list(bez_claude) + list(sam)))), encoding='utf-8')
    ps.chmod(ps.stat().st_mode | stat.S_IXUSR)
    r = subprocess.run(['sh', '-c', N.OKNA], capture_output=True, text=True, env=dict(os.environ, PATH=f'{tmp_path}:{os.environ["PATH"]}'), timeout=30)
    return r.stdout.split('\n')[:-1]


def test_okna_obe_sessii_i_tolko_s_zhivym_claude(tmp_path):
    """Ошибка владельца 25.12 («Работников: 8 · router — 8», рабочие все на pakardev): на router старая сессия «рабочие» с 8 окнами БЕЗ claude — не считать;
    на pakardev сессия «rabochie» — считать; если на машине обе — окна обеих, без повторов."""
    stara = [(i, f'r{i}', 2000 + i) for i in range(3, 6)]                                   # старая сессия: claude в ней давно нет
    assert okna_shell(tmp_path, {'рабочие': stara}, bez_claude=[2003, 2004, 2005]) == []           # router: 8 окон без claude → 0
    assert okna_shell(tmp_path, {'rabochie': [(0, 'c3', 3001), (1, 'sovetnik', 3002), (2, 'rab2', 3003)]}) == ['рабочий c3', 'рабочий rab2']   # pakardev: советник пропущен
    obe = okna_shell(tmp_path, {'рабочие': [(0, 'рабочий 1', 4001), (1, 'r3', 4002), (2, 'рабочий 2', 4005)], 'rabochie': [(0, 'r3', 4003), (1, 'c6', 4004)]}, bez_claude=[4005])
    assert obe == ['рабочий 1', 'рабочий r3', 'рабочий c6'], obe                              # окна обеих сессий; «рабочий 2» без claude не считается; r3 в обеих — один раз
    napryamuyu = okna_shell(tmp_path, {'rabochie': [(0, 'r3', 5001), (1, 'r4', 5002), (2, 'r5', 5003)]}, sam=[5002], bez_claude=[5003])
    assert napryamuyu == ['рабочий r3', 'рабочий r4'], napryamuyu                              # замечание r5: claude запущен прямо в окне (exec, как на common/algor) — тоже живой


def test_shapka_brifa_c6_rab2_dayot_zadachu():
    """В снимке у окон c3/c6/c7/rab2 pakardev «задача» была пустой: шапку `[c6 pakardev] Z127 · …` узел не узнавал."""
    for shapka in ('[c6 pakardev] Z127 · задача', '[rab2 pakardev] Z127 · задача', '[r4 pakardev] Z127 · задача', '[рабочий 4 router] Z127 · задача', '[р3 common] Z127 · задача'):
        assert U.poruchenie(shapka) == ['brif', 'Z127', []], shapka
    assert U.poruchenie('[директор] Z127 слово') == ['slovo', 'Z127', []]
    assert U.poruchenie('[tg-remlab] просто текст') is None


def test_imena_okon_pakardev_schitayutsya_rabochimi():
    for nm in ('рабочий 4', 'r3', 'c6', 'rab2'):
        assert E.OKNO_RAB.fullmatch(nm), nm
    for nm in ('sovetnik', 'tg-work', '_', 'cc', 'r'):
        assert not E.OKNO_RAB.fullmatch(nm), nm


# ── 2. окно ждёт ответа директора ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def ozhidanie(h, now, s, okno='r3', zhdyot_s=None):
    h.snim(now, [(okno, '%6', s, 's3', zhdyot_s)], mashina='pakardev')


def test_vopros_okna_posle_porogа_i_gasnet_otvetom(h):
    ozhidanie(h, m(14), 'zhdyot', zhdyot_s=m(0).isoformat())
    h.shag(m(14))
    assert h.eps('vopros_okna') == []                                                    # 14 мин — тихо
    ozhidanie(h, m(16), 'zhdyot', zhdyot_s=m(0).isoformat())
    h.shag(m(16))
    ep = h.eps('vopros_okna')
    assert len(ep) == 1 and 'pakardev/r3' in ep[0]['tekst'] and 'ждёт ответа директора 16 мин' in ep[0]['tekst']
    assert h.sent and 'ждёт ответа директора' in h.sent[-1]                              # директору ушла строка
    ozhidanie(h, m(18), 'zanyat')                                                        # директор ответил, окно снова в ходе
    h.shag(m(18))
    assert h.eps('vopros_okna')[0]['sostoyanie'] == 'pogashen' and 'директор ответил' in h.eps('vopros_okna')[0]['pogashen_pochemu']


def test_vopros_okna_novoe_ozhidanie_novyj_epizod(h):
    ozhidanie(h, m(20), 'zhdyot', zhdyot_s=m(0).isoformat())
    h.shag(m(20))
    ozhidanie(h, m(21), 'zanyat')
    h.shag(m(21))
    ozhidanie(h, m(60), 'zhdyot', zhdyot_s=m(40).isoformat())
    h.shag(m(60))
    assert [e['sostoyanie'] for e in h.eps('vopros_okna')] == ['pogashen', 'otkryt']


def test_vopros_okna_mashina_ne_prochitana_ne_gasit(h):
    ozhidanie(h, m(20), 'zhdyot', zhdyot_s=m(0).isoformat())
    h.shag(m(20))
    h.shag(m(30))                                                                        # снимка новее нет (машина молчит 10 мин): состояние неизвестно — открыт
    assert h.eps('vopros_okna')[0]['sostoyanie'] == 'otkryt'


def test_vopros_okna_ne_dlya_sovetnika_i_ne_dubliruet_zhdu(h):
    ozhidanie(h, m(20), 'zhdyot', okno='sovetnik', zhdyot_s=m(0).isoformat())
    h.shag(m(20))
    assert h.eps('vopros_okna') == []
    W = h.v_hod('Z1', T0, 'pakardev/r3')
    h.rab('zhdu', W, m(1), kogo='директора: выбор', do='2026-12-24T03:00Z')
    ved = [dict(mashina='pakardev', okno='r3', panel='%6', sostoyanie='zhdyot', zadacha='Z1', zhdyot_s=m(0).isoformat(), ts=m(20).isoformat(), sessiya='s3', osnovanie=None)]
    ev, _ = E.ZZ.chitat(h.d)
    ob = E.obnaruzhit(h.c, E.ZZ.svernut(ev), ev, ved, m(20), 'vkl')
    assert [o['vid'] for o in ob if o['vid'] == 'vopros_okna'] == []                      # то же ожидание уже ведёт `vopros` по журналу
    assert any(o['vid'] == 'vopros' for o in ob)


# ── 3. обещание директора в брифе ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def brief_s(h, tekst):
    p = h.tmp / 'br.md'
    p.write_text(tekst, encoding='utf-8')
    return str(p)


def test_ne_prinyal_s_obeshchaniem_v_brife(h):
    h.D('novaya', 'Z1', T0, tekst='проба')
    h.D('naznacheno', 'Z1', T0, okno='common/рабочий 1', brief=brief_s(h, '[рабочий 1 common] Z1 · задача\nХОД раз в 30 мин, ключ nz пришлёт директор.\n'))
    h.shag(m(11))
    t = h.eps('ne_prinyal')[0]['tekst']
    assert 'директор обещал' in t and 'ключ nz пришлёт директор' in t and 'бриф не дошёл' not in t


def test_ne_prinyal_bez_obeshchaniya_tekst_prezhnij(h):
    h.D('novaya', 'Z1', T0, tekst='проба')
    h.D('naznacheno', 'Z1', T0, okno='common/рабочий 1', brief=brief_s(h, '[рабочий 1 common] Z1 · задача\nЖурнал: ПРИНЯЛ, ХОД, СДАЛ.\n'))
    h.shag(m(11))
    t = h.eps('ne_prinyal')[0]['tekst']
    assert 'бриф не дошёл' in t and 'обещал' not in t


def test_obeshchanie_v_brife_ne_chitaetsya(h):
    assert E.obeshchanie_v_brife('Z99-n1', h.d) is None and E.obeshchanie_v_brife(None, None) is None


# ── 7. автораздача и повтор дня знают окна c-/rab- pakardev ─────────────────────────────────────────────────────────────────────────────

def test_avtorazdacha_okna_cN_rabN():
    import vkl_ochered as V
    import povtor_dnya as P
    for nm in ('c3', 'c6', 'rab2', 'r4', 'рабочий 5'):
        assert V.OKNO.fullmatch(nm), nm
    assert not V.OKNO.fullmatch('sovetnik') and not V.OKNO.fullmatch('tg-remlab')
    assert P._okno_iz('окно pakardev/c6 простой', '') == 'pakardev/c6'
    assert P._okno_iz('router/рабочий 7', '') == 'router/рабочий 7'
    assert [x[0] for x in P.RX_OKNO.findall('простой c3 (pakardev) и rab2, потом r4')] == ['c3', 'rab2', 'r4']


def test_plan_razdachi_prinimaet_okna_pakardev(tmp_path):
    import vkl_ochered as V
    p = tmp_path / 'plan.tsv'
    p.write_text('Z127\tnaznacheno\tpakardev/c6\t\n', encoding='utf-8')
    rows = V.chitat_plan(str(p))
    assert rows[0]['okno'] == 'pakardev/c6'
    p.write_text('Z127\tnaznacheno\tpakardev/sovetnik\t\n', encoding='utf-8')
    with pytest.raises(ValueError, match='нужно «машина/окно»'):
        V.chitat_plan(str(p))


# ── 6. обещание директора: zadacha obeshchal / obeshchanie-sdelano и эпизод «обещание» ───────────────────────────────────────────────────

def test_obeshchal_zapisano_i_srok_po_umolchaniyu(h):
    import zhurnal_zadach as ZZ
    h.D('novaya', 'Z1', T0, tekst='проба')
    h.D('obeshchal', 'Z1', T0, tekst='прислать ключ nz', kogo='c6')
    zs = ZZ.sostoyanie(h.d)[0]['z']['Z1']
    ob = zs['obesh']['d2']                                                               # ID команды = номер обещания
    assert ob['kogo'] == 'c6' and ob['sdelano'] is None and ob['do_utc'] == (T0 + timedelta(minutes=60)).strftime('%Y-%m-%dT%H:%MZ')
    assert zs['status'] == 'NOVAYA'                                                      # статус задачи обещание не меняет


def test_obeshchal_otkazy(h):
    import zhurnal_zadach as ZZ
    with pytest.raises(ZZ.Otkaz, match='в журнале нет'):
        h.D('obeshchal', 'Z9', T0, tekst='x', kogo='c6')
    h.D('novaya', 'Z1', T0, tekst='проба')
    with pytest.raises(ZZ.Otkaz, match='не дальше 48'):
        h.D('obeshchal', 'Z1', T0, tekst='x', kogo='c6', do=(T0 + timedelta(hours=49)).strftime('%Y-%m-%dT%H:%MZ'))
    with pytest.raises(ZZ.Otkaz, match='позже сейчас'):
        h.D('obeshchal', 'Z1', T0, tekst='x', kogo='c6', do=(T0 - timedelta(minutes=5)).strftime('%Y-%m-%dT%H:%MZ'))
    with pytest.raises(ZZ.Otkaz, match='нужно: kogo'):
        h.D('obeshchal', 'Z1', T0, tekst='x')
    with pytest.raises(ZZ.Otkaz, match='нужен верный --dt'):                             # обещание пишет директор, рабочий — нет
        ZZ.vypolnit('obeshchal', dict(Z='Z1', id='чужой', tekst='x', kogo='c6', nz='1'), h.d, T0)


def test_obeshchanie_sdelano_tolko_svoe_i_odin_raz(h):
    import zhurnal_zadach as ZZ
    h.D('novaya', 'Z1', T0, tekst='проба')
    h.D('obeshchal', 'Z1', T0, tekst='ключ', kogo='c6')
    with pytest.raises(ZZ.Otkaz, match='нет'):
        h.D('obeshchanie_sdelano', 'Z1', T0, obeshchanie='нет-такого', tekst='сделал')
    h.D('obeshchanie_sdelano', 'Z1', T0, obeshchanie='d2', tekst='ключ отправлен')
    assert ZZ.sostoyanie(h.d)[0]['z']['Z1']['obesh']['d2']['sdelano']
    with pytest.raises(ZZ.Otkaz, match='уже отмечено'):
        h.D('obeshchanie_sdelano', 'Z1', T0, obeshchanie='d2', tekst='ещё раз')


def test_epizod_obeshchanie_srok_vyshel_i_gasnet_vypolneniem(h):
    h.D('novaya', 'Z1', T0, tekst='проба')
    h.D('obeshchal', 'Z1', T0, tekst='прислать ключ nz', kogo='c6', do=(T0 + timedelta(minutes=30)).strftime('%Y-%m-%dT%H:%MZ'))
    h.shag(m(29))
    assert h.eps('obeshchanie') == []                                                    # срок не вышел — тихо
    h.shag(m(40))
    ep = h.eps('obeshchanie')
    assert len(ep) == 1 and 'обещание директора «прислать ключ nz» (c6)' in ep[0]['tekst'] and 'obeshchanie-sdelano Z1 --obeshchanie d2' in ep[0]['tekst']
    assert any('обещание директора' in s for s in h.sent)                                # директору ушла строка
    h.D('obeshchanie_sdelano', 'Z1', m(41), obeshchanie='d2', tekst='отправил')
    h.shag(m(42))
    assert h.eps('obeshchanie')[0]['sostoyanie'] == 'pogashen' and h.eps('obeshchanie')[0]['pogashen_pochemu'] == 'обещание выполнено'


def test_epizod_obeshchanie_gasnet_zakrytiem_zadachi(h):
    h.D('novaya', 'Z1', T0, tekst='проба')
    h.D('obeshchal', 'Z1', T0, tekst='ключ', kogo='c6', do=(T0 + timedelta(minutes=10)).strftime('%Y-%m-%dT%H:%MZ'))
    h.shag(m(20))
    assert h.eps('obeshchanie')[0]['sostoyanie'] == 'otkryt'
    h.D('otmenena', 'Z1', m(21), tekst='не задача: дубль')
    h.shag(m(22))
    assert h.eps('obeshchanie')[0]['pogashen_pochemu'] == 'задача закрыта/отменена'


def test_cli_obeshchal(h, tmp_path, capsys):
    import zhurnal_zadach as ZZ
    h.D('novaya', 'Z1', T0, tekst='проба')
    assert ZZ.main(['obeshchal', 'Z1', 'прислать', 'ключ', '--kogo', 'c6', '--dt', DT, '--id', 'cli-1'], d=h.d, now=T0) == 0
    assert ZZ.main(['obeshchanie-sdelano', 'Z1', 'готово', '--obeshchanie', 'cli-1', '--dt', DT, '--id', 'cli-2'], d=h.d, now=T0) == 0
    assert ZZ.sostoyanie(h.d)[0]['z']['Z1']['obesh']['cli-1']['sdelano']


# ── 5. хвост «❗ стоит N ч» в /plan считается тем же счётом, что и шапка ───────────────────────────────────────────────────────────────────

def test_hvost_stoit_v_plane_po_tomu_zhe_schetu_chto_shapka(tmp_path, monkeypatch):
    """Было: хвост — только возраст hod.txt («Z99 стоит 71 ч»), а свежий ход в реестре/коммите/журнале его не гасил. Стало: общий счёт hod_zadachi.ocenit."""
    from datetime import datetime, timezone
    import hod_zadachi as hz
    import store as s
    import svodka_iz_bazy as sv
    import test_ad2_svodka as tsv
    db, dom = tsv.mir(tmp_path)
    tsv.nab.sobrat(db, tsv.NOW, koren=dom, okna={'algor': ['рабочий 1'], 'pakardev': ['рабочий p1']})
    with s.tx(db, True) as c:
        t = sv.sobrat(c, tsv.NOW, md=False)
    assert '⏳ 1. покрасить сотню — 5 % · ❗ стоит 5 ч' in t                                # свежего хода нигде нет — стоит, как и было
    monkeypatch.setattr(hz, 'vremya_reestra', lambda kto, now: datetime(2026, 12, 17, 21, 0, tzinfo=timezone.utc))    # в реестре ход 44 мин назад
    with s.tx(db, True) as c:
        t = sv.sobrat(c, tsv.NOW, md=False)
    assert '⏳ 1. покрасить сотню — 5 %' in t and not any('стоит' in x for x in t if x.startswith('⏳ 1.'))


# ── 4. эпизоды не висят вечно ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_razdaj_gasnet_kogda_okna_bolshe_net(h):
    svobodnoe(h, m(30))
    h.shag(m(30))
    assert h.eps('razdaj')[0]['sostoyanie'] == 'otkryt'
    h.snim(m(31), [('рабочий 5', '%7', 'zanyat', 's5')])                                   # окна «рабочий 2» в свежем снимке машины больше нет (рабочих перевели)
    h.shag(m(31))
    e = h.eps('razdaj')[0]
    assert e['sostoyanie'] == 'pogashen' and e['pogashen_pochemu'] == 'окна больше нет'


def test_razdaj_gasnet_kogda_okno_v_hode(h):
    svobodnoe(h, m(30))
    h.shag(m(30))
    h.snim(m(31), [('рабочий 2', '%6', 'zanyat', 's2')])
    h.shag(m(31))
    assert h.eps('razdaj')[0]['pogashen_pochemu'] == 'окно уже в ходе'


def test_stary_epizod_teni_gasnet_pri_vkl_a_svezhij_net(h):
    for kl, start in (('staryj', T0 - timedelta(hours=30)), ('svezhij', T0 - timedelta(minutes=5))):
        h.c.execute("INSERT INTO epizody(klyuch, vid, z, por, start_n, start_ts, rezhim, tekst) VALUES(?,'razdaj',NULL,NULL,0,?,'ten','x')", (kl, start.isoformat()))
    h.c.commit()
    h.shag(m(1), rezh='vkl')
    sost = dict(h.c.execute("SELECT klyuch, sostoyanie FROM epizody WHERE rezhim='ten'").fetchall())
    assert sost == {'staryj': 'pogashen', 'svezhij': 'otkryt'}                                # тень рядом с боевым (минуты) не трогаем
    assert 'тень закончилась' in h.c.execute("SELECT pogashen_pochemu FROM epizody WHERE klyuch='staryj'").fetchone()[0]


SVOBODEN = '● готово\n\n───\n❯ \n───\n  ? for shortcuts'
POLDEN = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)                                   # днём по Лондону — порог 30 мин


def obhod_zh(tmp_path, monkeypatch, *, okno='pakardev/r9', hod_minut_nazad=40, konec=None, mashina='pakardev', okna=None, minut=0):
    """Обход указаний с поручением ТОЛЬКО из журнала задач (hod.txt и реестра нет). → (h, db, результат обхода)."""
    import resheniya  # noqa: F401
    import store as s
    import import_tekushchee as imp
    from test_ad2_import import srez
    import zavisshie as zv
    for k, f in (('AD2_RESHENIYA', 'resheniya.jsonl'), ('AD2_REZHIMY', 'rezhimy.json'), ('AD2_STROKI', 'stroki.jsonl')):
        monkeypatch.setenv(k, str(tmp_path / f))
    (tmp_path / 'zh').mkdir(exist_ok=True)
    h = H(tmp_path / 'zh')
    W = h.v_hod('Z9', POLDEN - timedelta(minutes=hod_minut_nazad), okno=okno)
    if konec:
        konec(h, W)
    vhod = srez(tmp_path / 'vhod')
    (vhod / 'zadachi.tsv').write_text('Z9\tРаздел\tсуть\t10\t—\t1\t~/remlab-logs/net/brif.md\n', encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    return h, W, db, lambda mn=0: zv.obhod(db, koren=str(tmp_path / 'dom'), now=POLDEN + timedelta(minutes=mn), pauza=0, zhurnal_dir=h.d, mashina=mashina,
                                           okna=okna or {'r9': 'rabochie:r9'}, pane=lambda o: SVOBODEN)


def test_ukazanie_po_porucheniyu_iz_zhurnala_zadach_bez_hod_txt(tmp_path, monkeypatch):
    h, W, db, run = obhod_zh(tmp_path, monkeypatch)
    r = run()
    assert [(x[0], x[2]) for x in r['resheniya']] == [('r9', 'ten')], r
    t = r['resheniya'][0][1]
    assert t.startswith('[AD2 → r9] напомни отчёт') and 'журнал задач (zadacha hod)' in t and 'hod.txt' not in t, t
    assert run(5)['resheniya'] == []                                                           # ждёт подтверждения — не дублирует
    h.rab('hod', W, POLDEN + timedelta(minutes=6), tekst='сделал шаг')                         # ход рабочего в журнале = подтверждение указания
    assert run(7)['kontrol'][0][1:3] == ('r9', 'podtverzhdeno')


def test_ukazanie_iz_zhurnala_staroe_okno_rabochij_N_daet_klyuch_pN(tmp_path, monkeypatch):
    h, W, db, run = obhod_zh(tmp_path, monkeypatch, okno='pakardev/рабочий 6', okna={'p6': 'рабочие:рабочий p6'})
    assert [x[0] for x in run()['resheniya']] == ['p6']


@pytest.mark.parametrize('kw', [
    dict(okno='common/r9'),                                                                    # окно на другой машине — не наше
    dict(hod_minut_nazad=5),                                                                   # ход свежий
    dict(konec=lambda h, W: h.rab('sdal', W, POLDEN - timedelta(minutes=30), sha='a' * 40)),     # СДАЛ — ждёт директора
    dict(konec=lambda h, W: h.rab('zhdu', W, POLDEN - timedelta(minutes=30), kogo='директора', do='2026-12-18T13:00Z')),   # ЖДУ — рабочий ждёт другого
    dict(okna={'r3': 'rabochie:r3'}),                                                          # окна r9 на машине нет
], ids=['drugaya-mashina', 'svezhij-hod', 'sdal', 'zhdu', 'net-okna'])
def test_ukazanie_iz_zhurnala_ne_shlyotsya_kogda_ne_nado(tmp_path, monkeypatch, kw):
    h, W, db, run = obhod_zh(tmp_path, monkeypatch, **kw)
    assert run()['resheniya'] == []


def test_obeshchal_direktora_ne_dvigaet_hod_rabochego(tmp_path, monkeypatch):
    """Команда директора по задаче (obeshchal) — не ход рабочего: иначе зависшего напоминание бы не коснулось."""
    h, W, db, run = obhod_zh(tmp_path, monkeypatch, konec=lambda h, W: h.D('obeshchal', 'Z9', POLDEN - timedelta(minutes=2), tekst='пришлю кадры', kogo='r9'))
    assert [x[0] for x in run()['resheniya']] == ['r9']


def test_ukazaniya_vidyat_okna_r_c_rab_sessii_rabochie_i_staroe_ne_slomano():
    """ukazaniya.okna: pakardev — сессия «rabochie», окна rN/cN/rabN (ключ — имя окна); common/router — «рабочие», «рабочий pN» (ключ 'pN'); чужие окна — нет."""
    import ukazaniya as uk
    okna = {'rabochie': ['r3', 'c6', 'rab2', 'bot', 'shell', 'r10'], 'рабочие': ['рабочий p7', 'рабочий р1', 'sovetnik', 'r2x']}

    def run(argv, **kw):
        ses = argv[argv.index('-t') + 1]
        if ses not in okna:
            return type('R', (), dict(returncode=1, stdout='', stderr='no session'))()
        return type('R', (), dict(returncode=0, stdout='\n'.join(okna[ses]), stderr=''))()
    r = uk.okna(run=run)
    assert r == {'r3': 'rabochie:r3', 'c6': 'rabochie:c6', 'rab2': 'rabochie:rab2', 'r10': 'rabochie:r10',
                 'p7': 'рабочие:рабочий p7', 'р1': 'рабочие:рабочий р1'}, r
    okna.pop('рабочие')                                                                       # на pakardev сессии «рабочие» нет — tmux вернул ошибку, не падаем
    assert sorted(uk.okna(run=run)) == ['c6', 'r10', 'r3', 'rab2']
