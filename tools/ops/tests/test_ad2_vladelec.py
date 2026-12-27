"""AD2 · аудит 17, этап 1 (Z109): журнал common третьим источником, состояние журналов, события владельца (деньги/разрешения/отмены).
Тексты слов владельца в тестах — условные; номера 3799/3801/3804/3805/4019 — как в сценарии приёмки аудита 17."""
import itertools
import json
import os
import shutil
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dva_zhurnala import MSG, ZAK, baza, pisat  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import dozapis as dz  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import sqlite_vybor  # noqa: E402,F401
import store as s  # noqa: E402
import vladelec as v  # noqa: E402

COM = 'tg-remlab@common'
PAK = 'tg-remlab@pakardev'
CHAT = '95903801'


# ---------- журнал common ----------

def test_tretij_zhurnal_common(tmp_path):
    db, b = baza(tmp_path)
    pisat(b / 'journal-common.jsonl', dict(MSG, id=6256, ts='2026-12-21T10:00:00.000Z'), dict(MSG, id=3799, ts='2026-12-21T10:23:59.000Z'),
          dict(ZAK, id=3799, adres='разобрано — ответ 1'))
    st, res = dz.dozapis(db, b)
    assert res == 'imported' and st['events_msg_D05c'] == 2 and st['routing_reply'] == 1
    with s.tx(db, True) as c:
        боты = {r[0] for r in c.execute("SELECT bot FROM inbox WHERE mid IN ('6256','3799')")}
        assert 'tg-remlab@common' in боты and PAK in боты and 'tg-remlab' in боты          # один номер 6256 — три разных бота, не склеены
        assert c.execute("SELECT count(*) FROM inbox WHERE mid='6256'").fetchone() == (3,)
        assert c.execute("SELECT count(*) FROM routing r JOIN inbox i ON i.id=r.msg WHERE i.bot=? AND i.mid='3799'", (COM,)).fetchone() == (1,)
        assert c.execute("SELECT count(*) FROM routing r JOIN inbox i ON i.id=r.msg WHERE i.bot<>? AND i.mid='6256'", (COM,)).fetchone() == (1,)   # закрытие 6256 algor — своё
    assert dz.proverit(db, b) == []
    st2, res2 = dz.dozapis(db, b)
    assert res2 == 'already_imported'


def test_odin_zhurnal_dvazhdy_pod_raznymi_imenami(tmp_path):
    db, b = baza(tmp_path)
    shutil.copyfile(b / 'journal-pakardev.jsonl', b / 'journal-common.jsonl')
    with pytest.raises(s.Conflict, match='одинаковых'):
        dz.dozapis(db, b)


def test_pozicii_nezavisimy_i_dopisyvanie(tmp_path):
    db, b = baza(tmp_path)
    pisat(b / 'journal-common.jsonl', dict(MSG, id=3801, ts='2026-12-21T10:30:19.000Z'))
    dz.dozapis(db, b)
    c2 = tmp_path / 'c2'
    shutil.copytree(b, c2)
    pisat(c2 / 'journal-common.jsonl', dict(MSG, id=3804, ts='2026-12-21T10:30:43.000Z'))
    st, res = dz.dozapis(db, c2)
    assert res == 'imported' and st['events_msg_D05c'] == 1 and 'events_msg' not in st and 'events_msg_D05p' not in st
    assert dz.proverit(db, c2) == []


# ---------- состояние журналов ----------

def test_pust_nedostupen_net_v_srese(tmp_path):
    db, b = baza(tmp_path)
    by = lambda rs: {r['istochnik']: r for r in rs}   # noqa: E731
    r = by(dz.sostoyanie_zhurnalov(db, b))
    assert r['D05c']['status'] == 'net_v_srese' and r['D05']['status'] == 'ok'             # журнала не было и не принимался
    (b / 'journal-common.jsonl').write_text('', encoding='utf-8')
    assert by(dz.sostoyanie_zhurnalov(db, b))['D05c']['status'] == 'pust'                    # достали, пусто
    (b / 'journal-common.jsonl').unlink()
    (b / ('journal-common.jsonl' + dz.NEDOSTUPEN)).write_text('scp: нет связи', encoding='utf-8')
    assert by(dz.sostoyanie_zhurnalov(db, b))['D05c']['status'] == 'nedostupen'              # не достали
    st, res = dz.dozapis(db, b)
    assert st['nedostupen_D05c'] == 1 and 'events_msg_D05c' not in st                         # срез идёт дальше, журнал не читается
    # журнал уже принимался, а теперь файла нет (метки тоже) — не «пуст» и не «нет в срезе», а недоступен
    (b / ('journal-common.jsonl' + dz.NEDOSTUPEN)).unlink()
    pisat(b / 'journal-pakardev.jsonl', dict(MSG, id=9999))                                     # новый срез (иначе повтор прежнего)
    pisat(b / 'journal-common.jsonl', dict(MSG, id=3799, ts='2026-12-21T10:23:59.000Z'))
    dz.dozapis(db, b)
    (b / 'journal-common.jsonl').unlink()
    assert by(dz.sostoyanie_zhurnalov(db, b))['D05c']['status'] == 'nedostupen'
    pisat(b / 'journal-pakardev.jsonl', dict(MSG, id=9998))
    st, _ = dz.dozapis(db, b)
    assert st['net_zhurnala_D05c'] == 1


def test_tablica_kontrolya_po_botam(tmp_path):
    db, b = baza(tmp_path)
    pisat(b / 'journal-common.jsonl',
          dict(MSG, id=10, ts='2026-12-21T10:00:00.000Z'), dict(MSG, id=11, ts='2026-12-21T11:00:00.000Z'),
          dict(MSG, id=11, ts='2026-12-21T11:00:01.000Z'),                                       # повтор того же содержания — строка, не событие
          dict(MSG, id=12, ts='2026-12-21T12:00:00.000Z', nachalo='q'), dict(MSG, id=12, ts='2026-12-21T12:01:00.000Z', nachalo='Q'),   # правка
          dict(MSG, id=13, ts='2026-12-21T14:30:00.000Z'))                                       # после границы контроля
    do = '2026-12-21T14:22:09.392Z'
    до = {r['istochnik']: r for r in dz.sostoyanie_zhurnalov(db, b, do)}['D05c']
    assert (до['strok'], до['unikalnyh'], до['v_baze'], до['propuski'], до['poslednij_istochnik']) == (5, 3, 0, 3, 12)   # до дозаписи: отставание = пропуски
    dz.dozapis(db, b)
    после = {r['istochnik']: r for r in dz.sostoyanie_zhurnalov(db, b, do)}['D05c']
    assert (после['v_baze'], после['propuski'], после['lishnie_v_baze'], после['dubli_v_baze'], после['poslednij_baza']) == (3, 0, 0, 0, 12)
    vse = {r['istochnik']: r for r in dz.sostoyanie_zhurnalov(db, b)}['D05c']
    assert vse['unikalnyh'] == 4 and vse['v_baze'] == 4 and vse['propuski'] == 0
    with s.tx(db, True) as c:
        assert c.execute("SELECT count(*) FROM inbox WHERE bot=? AND mid='12'", (COM,)).fetchone() == (2,)   # две редакции сохранены


# ---------- события владельца ----------

@pytest.fixture
def c(tmp_path):
    db = tmp_path / 'e.sqlite'
    s.init(db)
    with s.tx(db) as con:
        yield con


def zap(c, *a, **k):
    """Событие вносит действующий директор: сессия — из project (аудит Astra В17)."""
    return v._zapisat(c, *a, sessiya=s.token(c)[2], **k)


def слово(c, bot, mid, ts, rev=1):
    return s.receive(c, 'legacy', f'{bot}:{mid}:{rev}', bot, CHAT, str(mid), rev, 'text', f'{bot}/{CHAT}/{mid}', ts)


def сценарий(c):
    """common 3799 → 3801 → 3804/3805 → 4019 и одноимённый 3799 другого бота; → [(порядок записи как функции)]."""
    m = {n: слово(c, COM, n, t) for n, t in ((3799, '2026-12-21T10:23:59.000Z'), (3801, '2026-12-21T10:30:19.000Z'), (3804, '2026-12-21T10:30:43.000Z'),
                                             (3805, '2026-12-21T10:30:48.000Z'), (4019, '2026-12-21T14:34:18.000Z'))}
    drugoj = слово(c, PAK, 3799, '2026-12-21T09:00:00.000Z')                                      # тот же номер у другого бота — другое слово
    о = 'проба'
    return [
        lambda: zap(c, m[3799], 'namerenie', 'salad', osnovanie=о),
        lambda: zap(c, m[3801], 'popolnenie', 'salad', summa=1000, valyuta='USD', osnovanie=о),
        lambda: zap(c, m[3801], 'razreshenie', 'salad', summa=300, valyuta='USD', cel='dozakraska-18', osnovanie=о),   # старое разрешение
        lambda: zap(c, m[3804], 'otmena', 'salad', cel='dozakraska-18', osnovanie=о),
        lambda: zap(c, m[3805], 'razreshenie', 'salad', summa=1000, valyuta='USD', cel='k6', osnovanie=о),
        lambda: zap(c, m[4019], 'otmena', 'clore', cel='popolnenie', osnovanie=о),
        lambda: zap(c, m[4019], 'otmena', 'clore', cel='vopros-163', osnovanie=о),
        lambda: zap(c, drugoj, 'namerenie', 'hetzner', osnovanie=о),
    ], m, drugoj


def test_cenarij_prijomki(c):
    shagi, m, drugoj = сценарий(c)
    for f in shagi:
        f()
    st = v.deistvuyushchie(c)
    assert [x['cel'] for x in st['salad']['razresheno']] == ['k6']
    assert [x['cel'] for x in st['salad']['otmeneno']] == ['dozakraska-18']
    assert [(x['summa'], x['mid']) for x in st['salad']['popolneniya']] == [(1000, 3801)]
    assert st['salad']['ostatok'] is None and not st['salad']['proverit']                        # остаток неизвестен, пополнение его не задаёт
    assert {x['cel'] for x in st['clore']['otmeneno']} == {'popolnenie', 'vopros-163'} and not st['clore']['razresheno']
    assert st['hetzner']['namereniya'][0]['bot'] == PAK                                           # одноимённый номер другого бота — отдельно
    assert v.mozhno_platit(c, 'salad', 'k6', 100, 'USD')[0]
    assert not v.mozhno_platit(c, 'salad', 'dozakraska-18', 100, 'USD')[0]                      # отменено
    assert not v.mozhno_platit(c, 'salad', 'k6', 1001, 'USD')[0]                                  # сверх потолка
    assert not v.mozhno_platit(c, 'salad', 'k6', 100, 'EUR')[0]
    assert not v.mozhno_platit(c, 'clore', 'popolnenie', 2000, 'USD')[0]                        # Clore не пополняем
    assert not v.mozhno_platit(c, 'vercel', 'fallback', 1, 'USD')[0]                              # о провайдере слов нет — не предполагать
    assert not v.mozhno_platit(c, 'hetzner', 'x', 1, 'USD')[0]                                    # намерение — не разрешение
    r = v.rezyume(c)
    assert 'остаток неизвестен' in r and 'не разрешение' in r and 'tg-remlab@common/95903801/3801' in r


def test_lyuboj_poryadok_zapisi_odin_itog(c):
    shagi, _, _ = сценарий(c)
    эталон = None
    for k, perm in enumerate(itertools.islice(itertools.permutations(range(len(shagi))), 0, 400, 37)):
        if k == 0:
            for f in shagi:
                f()
            эталон = v.rezyume(c)
            continue
        c.execute('SAVEPOINT p')
        for i in perm:
            shagi[i]()
        assert v.rezyume(c) == эталон, perm                                                      # обратный порядок поступления даёт тот же итог
        c.execute('ROLLBACK TO p')
        c.execute('RELEASE p')


def test_povtor_starogo_razresheniya_posle_otmeny(c):
    shagi, m, _ = сценарий(c)
    for f in shagi:
        f()
    n = c.execute('SELECT count(*) FROM history').fetchone()[0]
    k_a = shagi[2]()                                                                              # то же разрешение снова (повтор доставки)
    assert c.execute('SELECT count(*) FROM history').fetchone()[0] == n                           # новых записей нет
    assert not v.mozhno_platit(c, 'salad', 'dozakraska-18', 100, 'USD')[0]
    # то же слово, записанное ПОСЛЕ отмены другим событием (позднее по записи, раньше по слову) — отмену не отменяет
    zap(c, m[3801], 'razreshenie', 'salad', summa=500, valyuta='USD', cel='dozakraska-18', zamenyaet=k_a, osnovanie='повтор позднее')
    assert not v.mozhno_platit(c, 'salad', 'dozakraska-18', 100, 'USD')[0]
    # новое слово владельца позже отмены — новое решение
    novoe = слово(c, COM, 5000, '2026-12-21T16:00:00.000Z')
    zap(c, novoe, 'razreshenie', 'salad', summa=300, valyuta='USD', cel='dozakraska-18', osnovanie='новое слово')
    assert v.mozhno_platit(c, 'salad', 'dozakraska-18', 100, 'USD')[0]


def test_vtoroj_zapusk_nol_dublej_i_nol_vneshnih(c):
    shagi, _, _ = сценарий(c)
    for f in shagi:
        f()
    до = c.execute('SELECT count(*) FROM history').fetchone()[0]
    for f in shagi:
        f()
    assert c.execute('SELECT count(*) FROM history').fetchone()[0] == до
    for t in ('operations', 'receipts', 'costs', 'grants', 'deliveries'):
        assert c.execute(f'SELECT count(*) FROM {t}').fetchone() == (0,), t                       # внешних действий нет
    assert not c.execute("SELECT name FROM sqlite_master WHERE name LIKE '%vladelec%'").fetchall()   # новых таблиц нет


def test_popolnenie_ne_razreshenie_i_ne_ostatok(c):
    m = слово(c, COM, 3801, '2026-12-21T10:30:19.000Z')
    zap(c, m, 'popolnenie', 'salad', summa=1000, valyuta='USD', osnovanie='проба')
    assert not v.mozhno_platit(c, 'salad', 'k6', 1, 'USD')[0]
    assert v.deistvuyushchie(c)['salad']['ostatok'] is None
    zap(c, None, 'podtverzhdenie', 'salad', summa=250, valyuta='USD', na_moment='2026-12-21T12:00:00Z', istochnik='кабинет Salad, читал директор',
        osnovanie='кабинет провайдера')
    o = v.sostoyanie(c, '2026-12-21T13:00:00Z')['salad']['ostatok']
    assert (o['summa'], o['na_moment']) == (250, '2026-12-21T12:00:00Z')
    assert 'остаток 2.5 USD на 2026-12-21T12:00:00Z' in v.rezyume(c, '2026-12-21T13:00:00Z')


def test_neopredelyonnoe_priostanavlivaet_platnoe(c):
    a = слово(c, COM, 1, '2026-12-21T10:00:00.000Z')
    b = слово(c, COM, 2, '2026-12-21T10:00:00.000Z')
    v._zapisat_arkhiv(c, 'srez-testa', 'архив до среза: тест', s.token(c)[2])                  # оба слова приняты до границы очереди
    zap(c, a, 'razreshenie', 'salad', summa=100, valyuta='USD', cel='k6', osnovanie='проба', posle_arkhiva=True)      # слова до границы: после архива — только с флагом
    assert not v.mozhno_platit(c, 'salad', 'k6', 50, 'USD')[0]                                   # слово b после разрешения не разобрано — платное стоит (аудит-5 п.2)
    v.reshit(c, b, 'не деньги: слово прочитано директором', sessiya=s.token(c)[2], otpechatok=v.otpechatok_inbox(c, b))
    assert v.mozhno_platit(c, 'salad', 'k6', 50, 'USD')[0], v.mozhno_platit(c, 'salad', 'k6', 50, 'USD')
    zap(c, b, 'razreshenie', 'salad', summa=900, valyuta='USD', cel='k6', osnovanie='проба', posle_arkhiva=True)   # два разных потолка в одно время
    ok, why = v.mozhno_platit(c, 'salad', 'k6', 50, 'USD')
    assert not ok and 'приостановлено' in why
    # отмена без цели — тоже неясно
    c2 = слово(c, COM, 3, '2026-12-21T11:00:00.000Z')
    zap(c, c2, 'otmena', 'vercel', zamenyaet=None, cel='x', osnovanie='проба')
    with pytest.raises(s.Conflict):
        zap(c, c2, 'otmena', 'vercel', osnovanie='проба')


def test_slovo_perepisano_posle_zapisi_sobytiya(c):
    m = слово(c, COM, 3801, '2026-12-21T10:30:19.000Z')
    zap(c, m, 'razreshenie', 'salad', summa=100, valyuta='USD', cel='k6', osnovanie='проба')
    assert v.mozhno_platit(c, 'salad', 'k6', 1, 'USD')[0]
    слово(c, COM, 3801, '2026-12-21T10:40:00.000Z', rev=2)                                         # владелец поправил слово
    ok, why = v.mozhno_platit(c, 'salad', 'k6', 1, 'USD')
    assert not ok and 'переписано' in why                                                         # решение держится на старой редакции — перечитать


def test_srok_i_zamena_i_proverki_polej(c):
    a = слово(c, COM, 1, '2026-12-21T10:00:00.000Z')
    k = zap(c, a, 'razreshenie', 'salad', summa=100, valyuta='USD', cel='k6', srok='2026-12-21T12:00:00Z', osnovanie='проба')
    assert v.mozhno_platit(c, 'salad', 'k6', 1, 'USD', na='2026-12-21T11:00:00Z')[0]
    assert not v.mozhno_platit(c, 'salad', 'k6', 1, 'USD', na='2026-12-21T13:00:00Z')[0]         # срок вышел
    b = слово(c, COM, 2, '2026-12-21T10:10:00.000Z')
    zap(c, b, 'otmena', 'salad', zamenyaet=k, osnovanie='проба')                              # отмена по ссылке на событие
    assert not v.mozhno_platit(c, 'salad', 'k6', 1, 'USD', na='2026-12-21T11:00:00Z')[0]
    for плохо in (dict(tip='popolnenie', summa=None), dict(tip='razreshenie', cel=None), dict(tip='podtverzhdenie', summa=5, valyuta='USD'),
                  dict(tip='foo'), dict(tip='namerenie', summa=5)):
        with pytest.raises(s.Conflict):
            zap(c, a, provajder='salad', osnovanie='проба', **{'valyuta': None, **плохо})
    with pytest.raises(s.Conflict):
        zap(c, 'net-slova', 'namerenie', 'salad', osnovanie='проба')
    zap(c, a, 'namerenie', 'salad', zamenyaet='net-takogo', osnovanie='ссылка на ещё не пришедшее событие')   # записывается, платное — на проверку
    assert 'которого в базе нет' in v.mozhno_platit(c, 'salad', 'k6', 1, 'USD', na='2026-12-21T11:00:00Z')[1]
    with pytest.raises(s.Conflict, match='действующий директор'):
        v._zapisat(c, a, 'namerenie', 'salad', osnovanie='проба', sessiya='чужая')
    with pytest.raises(s.Conflict):                                                               # то же событие другими полями — только новым событием
        zap(c, a, 'razreshenie', 'salad', summa=999, valyuta='USD', cel='k6', srok='2026-12-21T12:00:00Z', osnovanie='проба')


def test_fakty_iz_bazy_proizvodnye(c):
    shagi, _, _ = сценарий(c)
    for f in shagi:
        f()
    t = v.vyvesti_fakty(c, '# выведено из базы AD2; править — только событием в базе\n')
    строки = t.splitlines()
    assert строки[0].startswith('# ') and len(строки) == 1 + 8 and строки[1].split('\t')[0] == '2026-12-21 09:00'
    assert all(len(x.split('\t')) == 4 for x in строки[1:])


# ---------- srez.sh: журнал common ----------

SCP_HOSTY = ('#!/bin/bash\nprintf "%s\\n" "$*" >> "$FAKE_SCP_LOG"\n'
             'n=$#; dst="${!n}"; for a in "$@"; do case "$a" in common@*:*) src="$FAKE_COMMON/${a#*:}";; *@*:*) src="$FAKE_ALGOR/${a#*:}";; esac; done\n'
             'cp "$src" "$dst"\n')


def _srez_s_common(tmp_path, est_zhurnal):
    import subprocess
    from test_ad2_dva_zhurnala import SREZ, mir_sreza
    env = mir_sreza(tmp_path)
    scp = tmp_path / 'bin' / 'scp'
    scp.write_text(SCP_HOSTY, encoding='utf-8')
    common = tmp_path / 'common'
    if est_zhurnal is not None:
        (common / '.local/state/remlab/owner-journal').mkdir(parents=True)
        (common / '.local/state/remlab/owner-journal/journal.jsonl').write_text(est_zhurnal, encoding='utf-8')
    r = subprocess.run([SREZ, str(tmp_path / 'koren')], env=dict(env, FAKE_COMMON=str(common)), capture_output=True, text=True, timeout=60)
    return r, env, tmp_path


def test_srez_zhurnal_common_so_svoej_mashiny(tmp_path):
    r, env, _ = _srez_s_common(tmp_path, '{"t":"msg","zhurnal":"common"}\n')
    assert r.returncode == 0, r.stderr
    v = r.stdout.strip().splitlines()[-1]
    assert 'common' in open(os.path.join(v, 'journal-common.jsonl'), encoding='utf-8').read()
    assert 'algor' in open(os.path.join(v, 'journal.jsonl'), encoding='utf-8').read()               # algor — как раньше, со своей машины
    assert not os.path.exists(os.path.join(v, 'journal-common.jsonl.nedostupen'))
    import kto
    assert f'{kto.MASHINY["common"].ssh}:.local/state/remlab/owner-journal/journal.jsonl' in (tmp_path / 'scp.log').read_text(encoding='utf-8')


def test_srez_common_nedostupen_ne_valit_srez(tmp_path):
    r, env, _ = _srez_s_common(tmp_path, None)                                                      # на common журнала не достать
    assert r.returncode == 0, r.stderr                                                              # срез идёт: журнал common — необязательный
    v = r.stdout.strip().splitlines()[-1]
    assert not os.path.exists(os.path.join(v, 'journal-common.jsonl'))
    assert os.path.getsize(os.path.join(v, 'journal-common.jsonl.nedostupen')) > 0                  # причина есть: «недоступен», не «пуст»
    assert 'journal-common.jsonl.nedostupen' in open(os.path.join(v, 'SHA256SUMS'), encoding='utf-8').read()


def test_srez_common_pustoj_zhurnal_eto_pust(tmp_path):
    r, env, _ = _srez_s_common(tmp_path, '')
    assert r.returncode == 0, r.stderr
    v = r.stdout.strip().splitlines()[-1]
    assert os.path.getsize(os.path.join(v, 'journal-common.jsonl')) == 0 and not os.path.exists(os.path.join(v, 'journal-common.jsonl.nedostupen'))


# ---------- передача роли и сводка ----------

def zaverit(b):
    import proverka
    proverka.zavershit_srez(str(b))


def test_peredacha_trebuet_dostupnye_dopisannye_zhurnaly(tmp_path):
    import pereklyuchenie as pk
    import peresmotr as pr
    from test_ad2_dozapis import dva_sreza
    db, b = dva_sreza(tmp_path)
    dz.dozapis(db, b)
    t = tmp_path / 'st.tsv'
    t.write_text('Z1\tready\n', encoding='utf-8')
    pr.primenit(db, t)
    pk.aktivirovat(db, 'dir-A', 'TG 1')
    pisat(b / 'journal-common.jsonl', dict(MSG, id=77, ts='2026-12-21T10:00:00.000Z'))              # в срезе есть, в базе нет — отставание
    zaverit(b)
    with pytest.raises(s.Conflict, match=r'D05c.*отстаёт на 1'):
        pk.peredat(db, 'dir-A', 'dir-B', 'проба', srez=b)
    nd = tmp_path / 'nd'
    shutil.copytree(b, nd)
    (nd / 'journal-common.jsonl').unlink()
    (nd / ('journal-common.jsonl' + dz.NEDOSTUPEN)).write_text('нет связи', encoding='utf-8')
    zaverit(nd)
    with pytest.raises(s.Conflict, match=r'D05c.*недоступен'):
        pk.peredat(db, 'dir-A', 'dir-B', 'проба', srez=nd)
    with pytest.raises(s.Conflict, match='без среза'):
        pk.peredat(db, 'dir-A', 'dir-B', 'проба')                                                    # срез обязателен (Astra Б4)
    assert pk.sostoyanie(db)['sessiya'] == 'dir-A'                                                  # отказ ничего не менял
    dz.dozapis(db, b)                                                                                # дописали — передача проходит
    assert pk.peredat(db, 'dir-A', 'dir-B', 'проба', srez=b)[2] == 'dir-B'
    with s.tx(db, True) as c:
        k = json.loads(c.execute("SELECT details FROM history WHERE kind='ad2.peredacha_kontrol'").fetchone()[0])        # результат записан вместе с передачей
        assert k['srez'] == 'b' and {z['istochnik'] for z in k['zhurnaly']} == {'D05', 'D05p', 'D05c', 'D05r'}


def test_stroka_deneg_v_svodke(c):
    import svodka_iz_bazy as sv
    assert sv.stroka_deneg(c) == ''                                                                  # событий нет — строки нет
    m = слово(c, COM, 3801, '2026-12-21T10:30:19.000Z')
    zap(c, m, 'popolnenie', 'salad', summa=1000, valyuta='USD', osnovanie='проба')
    r = sv.stroka_deneg(c)
    assert r.startswith('💰') and 'salad остаток неизвестен' in r and 'разрешено' not in r
    assert '⛔' in r and 'контроль журналов ни разу не записан' in r                                  # платное стоит и сводка это говорит


def test_porog_peredat_cli_trebuet_srez():
    import subprocess
    r = subprocess.run([sys.executable, '-B', os.path.join(ROOT, 'tools', 'direktor', 'ad2', 'pereklyuchenie.py'), 'peredat', 'x.sqlite',
                        '--staraya', 'a', '--novaya', 'b', '--osnovanie', 'o'], capture_output=True, text=True)
    assert r.returncode != 0 and '--srez' in r.stderr
