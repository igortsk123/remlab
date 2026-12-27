"""AD2 · доработка этапа 1 по аудиту Astra (Z109, владелец TG 4093): 15 обязательных тестов из таблицы «Обязательные дополнительные тесты» аудита
(`T-20261221-audit17-etap1/astra-audit.md`, строки 1–15 — в именах test_NN) плюс защиты от найденных там же дефектов (test_16…).
Каждый тест зелёный на доработке и красный на 72c00116b (там нет proverka.py, одного состояния слов владельца, отпечатка полной правки и т. д.).
Номера слов (3805, 4019, 4076…) — как в сценарии аудита 17; тексты слов условные, суммы — центы."""
import itertools
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dva_zhurnala import MSG, baza, pisat  # noqa: E402
from test_ad2_svodka import NOW, mir  # noqa: E402
AD2 = os.path.join(ROOT, 'tools', 'direktor', 'ad2')
sys.path.insert(0, AD2)
import d_repeticiya as rep  # noqa: E402
import dozapis as dz  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import resources as r11  # noqa: E402
import sqlite_vybor  # noqa: E402,F401
import store as s  # noqa: E402
import vladelec as v  # noqa: E402
from scenarii import v_ready  # noqa: E402

try:
    import proverka as pv  # noqa: E402
except ImportError:                                                  # на 72c00116b модуля нет: тесты падают красными, а не «не собрались»
    pv = None

COM = 'tg-remlab@common'
PAK = 'tg-remlab@pakardev'
CHAT = '95903801'
SEJCHAS = datetime.now(timezone.utc)


def T(chasov=0, minut=0, sek=0):
    """Время слова: «сейчас минус …» в формате inbox (UTC, миллисекунды, Z)."""
    return (SEJCHAS - timedelta(hours=chasov, minutes=minut, seconds=sek)).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def slovo(c, bot, mid, ts, rev=1):
    return s.receive(c, 'legacy', f'{bot}:{mid}:{rev}', bot, CHAT, str(mid), rev, 'text', f'{bot}/{CHAT}/{mid}', ts)


def zap(c, *a, **k):
    return v._zapisat(c, *a, sessiya=s.token(c)[2], **k)


def ne_dengi(c, bot, mid, rev=1):
    """Директор помечает слово «не деньги» (штатная команда razobrat по полной ссылке бот/чат/номер/редакция)."""
    msg = v.najti_slovo(c, f"{bot}/{CHAT}/{mid}/{rev}")
    v.reshit(c, msg, "не деньги: проверено директором", sessiya=s.token(c)[2], otpechatok=v.otpechatok_inbox(c, msg))     # отпечаток — как его показывает `ochered`


def arkhiv(c, papka=None):
    """«Архив до среза» тестовой базы (граница очереди по порядку поступления): всё, что уже в базе, — история; слова, пришедшие позже, в очереди. Срез — завершённая
    пустая папка (как у стенда)."""
    itog = v._zapisat_arkhiv(c, 'srez-testa', 'архив до среза: тест', s.token(c)[2])      # проверки среза (завершён, дозаписан) — в test_ad2_dorabotka3 на настоящих срезах
    for e in [e for e in v.sobytiya(c) if e['arkhiv_mertvo']]:                         # аудит-5 п.1: разрешения по словам до архива после архива не живут — директор вносит их заново
        zap(c, e['msg'], 'razreshenie', e['provajder'], summa=e['summa'], valyuta=e['valyuta'], cel=e['cel'], srok=e['srok'], bez_predela=bool(e.get('bez_predela')),
            zamenyaet=e['zamenyaet'], osnovanie=e['osnovanie'] + ' (после архива: перечитано)', posle_arkhiva=True)
    return itog


def kontrol_chistyj(c, minut_nazad=5):
    """Свежий чистый контроль журналов — как его пишет дозапись (три журнала приняты, расхождений нет)."""
    zh = [dict(istochnik=i, bot=b, status='ok', strok=1, unikalnyh=1, v_baze=1, propuski=0, propuski_redakcij=0, lishnie_v_baze=0, dubli_v_baze=0,
               prefiks_ok=True, hvost_oborvan=False, poslednij_istochnik=1, poslednij_baza=1)
          for i, b in (('D05', 'tg-remlab'), ('D05p', PAK), ('D05c', COM))]
    s.audit(c, 'ad2.kontrol', 'srez-testa', 'dozapis', srez='srez-testa', snyato=(SEJCHAS - timedelta(minutes=minut_nazad)).isoformat(timespec='seconds'), zaversheno=True, prichina='', zhurnaly=zh)
    if not v.granica_arkhiva(c):                                      # граница очереди — момент поступления: всё, что в базе к срезу, — архив до среза (слова позже — в очереди)
        arkhiv(c)


DIREKTOR = 'директор: P-072, только проба к6'


def cep_k6(c, balans=False):
    """Цепочка аудита 17 после слова директора: разрешение ВЛАДЕЛЬЦА на к6 — слово 3805, до 10 долл.; проба 2 долл. (на запуск и всего), две машины — операционный
    потолок ДИРЕКТОРА (источник «директор», P-072), не слово владельца; слова 4076/4077 денежными не считаются."""
    zap(c, slovo(c, COM, 3805, T(5)), 'razreshenie', 'salad', summa=1000, valyuta='USD', cel='k6', osnovanie='цель к6')
    usl = dict(limit_operacii=200, limit_obshchij=200, mashin=2)
    if balans:
        usl['balans_pered_zapuskom'] = True
    zap(c, None, 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=usl, istochnik=DIREKTOR, na_moment=T(2), osnovanie='потолок директора на пробу (P-072)')


@pytest.fixture
def c(tmp_path):
    db = tmp_path / 'e.sqlite'
    s.init(db)
    with s.tx(db) as con:
        yield con


def stend_zakaza(tmp_path, items=('tovar-1', 'tovar-2')):
    """База с живым директором, готовой задачей и разрешением комплекта на заказ salad — чтобы создавать операции через proverka.order."""
    db, dom = mir(tmp_path)
    nab.sobrat(db, NOW, koren=dom, okna={'algor': [], 'pakardev': []})
    t = rep.aktivirovat_kopiyu(db, 'rab-dir')
    with s.tx(db) as c:
        _, rows = nab.zadachi(c)
        job = next(z for z, f, _ in rows if int(f[3]) < 100)
        vr = v_ready(c, job)
        c.execute("INSERT INTO workers VALUES('rep/p1','rep','рабочий p1',NULL,'available') ON CONFLICT(id) DO NOTHING")
        c.execute("INSERT INTO assignments VALUES('a1',?,1,'rep/p1','tools/x','base','issued')", (job,))
        c.execute("INSERT INTO reservations(assignment,repo,path) VALUES('a1','remlab','tools/direktor/x.py')")
        s.move(c, job, vr, 'running')
        for st in ('acked', 'running'):
            c.execute('UPDATE assignments SET state=? WHERE id=?', (st, 'a1'))
        c.execute("INSERT INTO attempts VALUES('a1-1','a1',1,'started',NULL)")
        c.execute("INSERT INTO grants VALUES('g1','order','salad','owner',?,unixepoch()+3600,0,5)", (t[3],))
        r11.define(c, t, 'kp', 'USD', None, 'проба')
        r11.bind(c, t, 'g1', 'kp', list(items), job, vr + 1, new_trial=False, approved=list(items), preflight=True, not_worse=True, owner_ok=True, evidence='тест')
    return db, t, job, vr + 1


# ---------- 1. разрешение $10 и позднее $2: запрос $5 — отказ ----------

def test_01_pozdnij_potolok_dva_dollara(c):
    cep_k6(c)
    kontrol_chistyj(c)
    r = pv.mozhno(c, 'salad', 'k6', 500, 'USD')
    assert not r['ok'] and any('потолок' in x or 'больше' in x or 'превыша' in x for x in r['prichiny']), r['prichiny']   # сверх потолка 2 долл., хотя разрешение до 10
    assert not v.mozhno_platit(c, 'salad', 'k6', 500, 'USD')[0]
    assert pv.mozhno(c, 'salad', 'k6', 200, 'USD')['ok']                                     # 2 долл. — можно
    assert not pv.mozhno(c, 'salad', 'dozakraska-18', 100, 'USD')['ok']                      # на другую цель разрешения нет


# ---------- 2. два расхода по $1,50 при общем потолке $2: второй отклонён ----------

def test_02_obshchij_potolok_dva_rashoda(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c:
        cep_k6(c)
        kontrol_chistyj(c)
        pv.order(c, t, job, ver, 'g1', 'tovar-1', 'salad', 1_500_000, cel='k6', external=0)          # 1,50 долл. = 1 500 000 микро
        with pytest.raises(s.Conflict, match='общий потолок'):
            pv.order(c, t, job, ver, 'g1', 'tovar-2', 'salad', 1_500_000, cel='k6', external=0)
        assert c.execute('SELECT count(*) FROM operations').fetchone() == (1,)               # второго заказа в базе нет


# ---------- 3. отмена после постановки в очередь: claim запрещён ----------

def test_03_otmena_posle_postanovki_v_ochered(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c:
        cep_k6(c)
        kontrol_chistyj(c)
        op = pv.order(c, t, job, ver, 'g1', 'tovar-1', 'salad', 1_000_000, cel='k6', external=0)
        assert c.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('queued',)
        zap(c, slovo(c, COM, 4090, T(0, 5)), 'otmena', 'salad', cel='k6', osnovanie='владелец отменил после постановки')
        assert c.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('review',)       # очередь остановлена той же записью
        with pytest.raises(s.Conflict):
            pv.claim(c, t, op, external=0)
        with pytest.raises(s.Conflict):
            r11.claim(c, t, op, external=0)                                                  # и прямым вызовом комплекта: проверка стоит внутри


# ---------- 4. недоступный common при старом разрешении: платное остановлено ----------

def test_04_nedostupnyj_common_ostanavlivaet_platnoe(tmp_path):
    db, b = baza(tmp_path)
    (b / ('journal-common.jsonl' + dz.NEDOSTUPEN)).write_text('нет связи с common', encoding='utf-8')
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db, True) as c:
        r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
        assert not r['ok'] and any('недоступен' in x and 'common' in x for x in r['prichiny']), r['prichiny']
    (b / ('journal-common.jsonl' + dz.NEDOSTUPEN)).unlink()
    (b / 'journal-common.jsonl').write_text('', encoding='utf-8')
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)                                                                        # журнал снова читается — платное открывается
    with s.tx(db) as c:
        arkhiv(c)                                                                            # слова, принятые до этого среза, — архив до среза
        cep_k6(c)                                                                            # слова владельца в порядке, разрешение действует
        assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok'], pv.mozhno(c, 'salad', 'k6', 100, 'USD')['prichiny']


# ---------- 5. новая редакция без изменения первых 80 символов ----------

def test_05_redakciya_posle_80_simvolov(tmp_path):
    db, b = baza(tmp_path)
    nach = 'x' * 80
    pisat(b / 'journal-common.jsonl', dict(MSG, id=900, ts='2026-12-21T10:00:00.000Z', nachalo=nach, dlina=100, sha='h1'))
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    pisat(b / 'journal-common.jsonl', dict(MSG, id=900, ts='2026-12-21T10:05:00.000Z', nachalo=nach, dlina=140, sha='h2'))   # правка после 80-го символа
    pv.zavershit_srez(str(b))
    assert dz.dozapis(db, b)[1] == 'imported'
    with s.tx(db, True) as c:
        assert c.execute('SELECT count(*), max(rev) FROM inbox WHERE bot=? AND mid=?', (COM, '900')).fetchone() == (2, 2)   # обе редакции сохранены
    z = {r['istochnik']: r for r in dz.sostoyanie_zhurnalov(db, b)}['D05c']
    assert z['propuski'] == 0 and z['propuski_redakcij'] == 0 and z['lishnie_v_baze'] == 0


# ---------- 6. повтор старой редакции после новой: актуальная сохранена ----------

def test_06_povtor_staroj_redakcii(tmp_path):
    db, b = baza(tmp_path)
    nach = 'y' * 80
    for ts, h, dl in (('10:00', 'h1', 100), ('10:05', 'h2', 140), ('10:09', 'h1', 100)):
        pisat(b / 'journal-common.jsonl', dict(MSG, id=901, ts=f'2026-12-21T{ts}:00.000Z', nachalo=nach, dlina=dl, sha=h))
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db, True) as c:
        assert c.execute('SELECT count(*), max(rev) FROM inbox WHERE bot=? AND mid=?', (COM, '901')).fetchone() == (2, 2)   # третьей «последней» нет
        assert c.execute("SELECT count(*) FROM history WHERE kind='ad2.proverit'").fetchone()[0] >= 1                       # возврат к старому — на ручную проверку


# ---------- 7. одновременные противоположные решения разных ботов ----------

def test_07_protivopolozhnye_resheniya_raznyh_botov(c):
    a = slovo(c, COM, 4100, T(1))
    o = slovo(c, PAK, 4100, T(0, 59, 40))                                                    # через 20 секунд, другой бот
    zap(c, a, 'razreshenie', 'salad', summa=500, valyuta='USD', cel='k6', osnovanie='разрешил (common)')
    zap(c, o, 'otmena', 'salad', cel='k6', osnovanie='отменил (pakardev)')
    kontrol_chistyj(c)
    r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
    assert not r['ok'], r
    assert v.sostoyanie(c)['salad']['proverit'], 'нет записи для ручной проверки'


# ---------- 8. замена события другого провайдера ----------

def test_08_zamena_sobytiya_drugogo_provajdera(c):
    k = zap(c, slovo(c, COM, 4110, T(3)), 'razreshenie', 'salad', summa=500, valyuta='USD', cel='k6', osnovanie='к6')
    with pytest.raises(s.Conflict):
        zap(c, slovo(c, COM, 4111, T(2)), 'otmena', 'clore', zamenyaet=k, osnovanie='ошибочно: заменяет событие salad')
    ne_dengi(c, COM, 4111)                                                                   # слово без события директор помечает «не деньги» сам (Н2)
    kontrol_chistyj(c)
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']                                     # разрешение salad живо


# ---------- 9. просроченный лимит без явного параметра времени ----------

def test_09_prosrochennoe_razreshenie_bez_parametra_vremeni(c):
    zap(c, slovo(c, COM, 4120, T(30)), 'razreshenie', 'salad', summa=500, valyuta='USD', cel='k6', srok='2020-01-01T00:00:00Z', osnovanie='до 1 января 2020')
    kontrol_chistyj(c)
    ok, why = v.mozhno_platit(c, 'salad', 'k6', 100, 'USD')                                  # время не передано — берётся «сейчас», срок вышел
    assert not ok, why
    assert not pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']
    assert not v.razresheno(c, 'salad', 'k6', None, 'USD')['ok']                             # сумма запроса не указана — отказ
    assert not v.razresheno(c, 'salad', 'k6', -5, 'USD')['ok']                               # отрицательная — отказ


# ---------- 10. старое подтверждение баланса ----------

def test_10_staroe_podtverzhdenie_balansa(c):
    cep_k6(c, balans=True)
    kontrol_chistyj(c)
    staroe = (SEJCHAS - timedelta(days=3)).strftime('%Y-%m-%dT%H:%M:%SZ')
    zap(c, None, 'podtverzhdenie', 'salad', summa=1500, valyuta='USD', na_moment=staroe, istochnik='кабинет Salad, читал директор', osnovanie='остаток 15 долл.')
    r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
    assert not r['ok'] and any('остаток' in x for x in r['prichiny']), r['prichiny']       # баланс перед запуском нужен свежий
    assert 'остаток неизвестен' in v.rezyume(c)
    svezhee = (SEJCHAS - timedelta(minutes=30)).strftime('%Y-%m-%dT%H:%M:%SZ')
    zap(c, None, 'podtverzhdenie', 'salad', summa=1500, valyuta='USD', na_moment=svezhee, istochnik='кабинет Salad, читал директор', osnovanie='остаток 15 долл.')
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']


# ---------- 11. закрытый вопрос 163 не попадает в выпуск ----------

def test_11_zakrytyj_vopros_163(c):
    zap(c, slovo(c, COM, 4019, T(1)), 'otmena', 'clore', cel='vopros-163', osnovanie='владелец закрыл вопрос 163')
    ostalos, snyato = v.otfiltrovat_voprosy(c, ['❓ 163 — у владельца', '❓ 164 — решить', '❓ 118, 163 — оба'])
    t = '\n'.join(ostalos)
    assert '❓ 163' not in t and '❓ 164' in t and '163' not in t.replace('164', '')
    assert sorted(snyato) == [163, 163]


# ---------- 12. обнулённый или незавершённый журнал при передаче роли ----------

def test_12_obnulyonnyj_zhurnal_peredacha(tmp_path):
    import pereklyuchenie as pk
    import peresmotr as pr
    from test_ad2_dozapis import dva_sreza
    db, b = dva_sreza(tmp_path)
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    st = tmp_path / 'st.tsv'
    st.write_text('Z1\tready\n', encoding='utf-8')
    pr.primenit(db, st)
    pk.aktivirovat(db, 'dir-A', 'TG 1')
    nul = tmp_path / 'nul'
    shutil.copytree(b, nul)
    (nul / 'journal.jsonl').write_text('', encoding='utf-8')                                   # журнал algor обнулён
    pv.zavershit_srez(str(nul))
    with pytest.raises(s.Conflict, match='пуст'):
        pk.peredat(db, 'dir-A', 'dir-B', 'проба', srez=nul)
    nez = tmp_path / 'nez'
    shutil.copytree(b, nez)
    (nez / 'SHA256SUMS').unlink()                                                            # срез не закончен
    with pytest.raises(s.Conflict, match='завершён'):
        pk.peredat(db, 'dir-A', 'dir-B', 'проба', srez=nez)
    with pytest.raises(s.Conflict, match='без среза'):
        pk.peredat(db, 'dir-A', 'dir-B', 'проба')
    assert pk.sostoyanie(db)['sessiya'] == 'dir-A'
    assert pk.peredat(db, 'dir-A', 'dir-B', 'проба', srez=b)[2] == 'dir-B'                     # целый свежий срез — передача идёт


# ---------- 13. два запуска с разными папками: одна согласованная запись ----------

def test_13_dva_zapuska_raznye_papki(tmp_path):
    db, b = baza(tmp_path)
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    a1, a2 = tmp_path / 'a1', tmp_path / 'a2'
    for p, mid in ((a1, 910), (a2, 911)):
        shutil.copytree(b, p)
        pisat(p / 'journal-common.jsonl', dict(MSG, id=mid, ts=f'2026-12-21T11:0{mid - 910}:00.000Z'))
        pv.zavershit_srez(str(p))
    assert dz.dozapis(db, a1)[1] == 'imported'
    with pytest.raises(s.Conflict):                                                          # вторая папка не содержит 910, а он уже в базе → отказ, не порча
        dz.dozapis(db, a2)
    with s.tx(db, True) as c:
        assert c.execute("SELECT count(*) FROM inbox WHERE bot=? AND mid IN ('910','911')", (COM,)).fetchone() == (1,)
    assert dz.proverit(db, a1) == []
    # замок обхода — по базе, а не по папке: test_ad2_odin_obhod.py::test_vtoroj_obhod_uhodit_srazu


# ---------- 14. перестановки на каждой чистой базе: одно конечное состояние ----------

def test_14_perestanovki_na_chistyh_bazah(tmp_path):
    def shagi(c):
        a, b2 = slovo(c, COM, 3801, T(6)), slovo(c, COM, 3804, T(5))
        d, e = slovo(c, COM, 3805, T(4)), slovo(c, COM, 4019, T(1))
        return [lambda: zap(c, a, 'razreshenie', 'salad', summa=300, valyuta='USD', cel='dozakraska-18', osnovanie='дозакраска 18'),
                lambda: zap(c, b2, 'otmena', 'salad', cel='dozakraska-18', osnovanie='отмена дозакраски 18'),
                lambda: zap(c, d, 'razreshenie', 'salad', summa=1000, valyuta='USD', cel='k6', osnovanie='к6'),
                lambda: zap(c, e, 'otmena', 'clore', cel='vopros-163', osnovanie='вопрос 163 закрыт')]
    etalon = None
    for n, perm in enumerate(itertools.permutations(range(4))):
        db = tmp_path / f'p{n}.sqlite'
        s.init(db)
        with s.tx(db) as c:
            ops = shagi(c)
            for i in perm:
                ops[i]()
            reshenie = v.razresheno(c, 'salad', 'k6', 100, 'USD')                                         # итоговое решение «можно ли», не только число записей
            itog = (v.rezyume(c), v.kratko(c), repr(v.vyvesti_fakty(c)), sorted(v.voprosy_zakrytye(c)),
                    reshenie['ok'], tuple(reshenie['prichiny']), v.usloviya_celi(v.sostoyanie(c)['salad'], 'k6'))
        etalon = etalon or itog
        assert itog == etalon, perm


# ---------- 15. восстановление после сжатия контекста: новый процесс ----------

def test_15_vosstanovlenie_v_novom_processe(tmp_path):
    db = tmp_path / 'k.sqlite'
    s.init(db)
    with s.tx(db) as c:
        zap(c, slovo(c, COM, 3801, T(6)), 'razreshenie', 'salad', summa=300, valyuta='USD', cel='dozakraska-18', osnovanie='дозакраска')
        zap(c, slovo(c, COM, 3804, T(5)), 'otmena', 'salad', cel='dozakraska-18', osnovanie='отмена дозакраски 18')
        cep_k6(c)
        kontrol_chistyj(c)

    def cli(*arg):
        return subprocess.run([sys.executable, '-I', os.path.join(AD2, 'proverka.py'), str(db), *arg], capture_output=True, text=True, cwd=AD2)
    assert cli('salad', 'k6', '500').returncode == 2                                         # 5 долл. на к6 при потолке 2 долл. — отказ после «перезапуска»
    ok = cli('salad', 'k6', '200')
    assert ok.returncode == 0 and ok.stdout.startswith('можно'), ok.stdout + ok.stderr
    assert cli('salad', 'dozakraska-18', '100').returncode == 2                              # отмена дозакраски 18 сохранилась


# ---------- защиты от остальных дефектов аудита ----------

def test_16_finansovoe_slovo_bez_razbora_ostanavlivaet_platnoe(tmp_path):
    db, b = baza(tmp_path)
    pisat(b / 'journal-common.jsonl', dict(MSG, id=1000, ts='2026-12-21T10:00:00.000Z', nachalo='закину 10 долларов на salad'))
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c:
        i = c.execute('SELECT id FROM inbox WHERE bot=? AND mid=?', (COM, '1000')).fetchone()[0]
        zap(c, i, 'namerenie', 'salad', osnovanie='намерение')                               # начало контроля — это событие
        arkhiv(c)                                                                            # всё принятое до сих пор — архив до среза; слово 1002 придёт позже — в очереди
    pisat(b / 'journal-common.jsonl', dict(MSG, id=1002, ts=T(0, 1), nachalo='оплатил salad, 5 долл'))
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c:
        cep_k6(c)
        kontrol_chistyj(c)
        sl = pv.finansovye_slova(c, 'salad')
        assert [w['mid'] for w in sl] == [1002]
        r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
        assert not r['ok'], r
        v.razobrat(c, sl[0]['id'], 'директор прочитал: решения нет', sessiya=s.token(c)[2], otpechatok=sl[0]['otpechatok'])
        assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']


def test_17_razreshenie_bez_summy_tolko_yavno(c):
    a = slovo(c, COM, 3968, T(3))
    with pytest.raises(s.Conflict):
        zap(c, a, 'razreshenie', 'vercel', cel='fallback', osnovanie='без суммы и без явного «без предела»')
    zap(c, a, 'razreshenie', 'vercel', cel='fallback', bez_predela=True, osnovanie='Vercel-фоллбэк без предела (явно)')
    kontrol_chistyj(c)
    assert pv.mozhno(c, 'vercel', 'fallback', 100, 'USD')['ok']
    assert not pv.mozhno(c, 'vercel', 'fallback', None, 'USD')['ok']                         # без суммы запроса — отказ
    with pytest.raises(s.Conflict):                                                          # дата без пояса/не дата — отказ
        zap(c, slovo(c, COM, 3969, T(2)), 'razreshenie', 'vercel', summa=1, valyuta='USD', cel='x', srok='завтра', osnovanie='плохая дата')


def test_18_kontrol_pishetsya_i_pri_povtore_sreza(tmp_path):
    db, b = baza(tmp_path)
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    st, res = dz.dozapis(db, b)
    assert res == 'already_imported'
    with s.tx(db, True) as c:
        k = [json.loads(x[0]) for x in c.execute("SELECT details FROM history WHERE kind='ad2.kontrol' ORDER BY seq")]
        assert k and k[-1]['zaversheno'] is True and {z['istochnik'] for z in k[-1]['zhurnaly']} == {'D05', 'D05p', 'D05c', 'D05r'}


def test_19_sverka_do_fiksacii_otkatyvaet(tmp_path, monkeypatch):
    db, b = baza(tmp_path)
    pisat(b / 'journal-common.jsonl', dict(MSG, id=1100, ts='2026-12-21T10:00:00.000Z'))
    pv.zavershit_srez(str(b))
    monkeypatch.setattr(dz, 'proverit_c', lambda *a, **k: ['подставное расхождение'])
    with pytest.raises(s.Conflict):
        dz.dozapis(db, b)
    with s.tx(db, True) as c:
        assert c.execute("SELECT count(*) FROM inbox WHERE mid='1100'").fetchone() == (0,)      # в базе ничего нет: сверка шла до фиксации


def test_20_tolko_zhurnaly_ne_trogaet_reestr(tmp_path):
    from test_ad2_dozapis import dva_sreza
    db, b = dva_sreza(tmp_path)
    pv.zavershit_srez(str(b))
    with s.tx(db, True) as c:
        do = (c.execute('SELECT count(*) FROM tasks').fetchone()[0], c.execute("SELECT count(*) FROM legacy WHERE source='D03'").fetchone()[0])
    assert dz.dozapis(db, b, tolko_zhurnaly=True)[1] == 'imported'
    with s.tx(db, True) as c:
        assert (c.execute('SELECT count(*) FROM tasks').fetchone()[0], c.execute("SELECT count(*) FROM legacy WHERE source='D03'").fetchone()[0]) == do


def test_21_vse_puti_platnogo_cherez_proverku():
    """Структура: платное создаётся и берётся в работу только через proverka.order/claim; прямые r.order/r.claim — лишь в самом модуле и в стендах
    комплекта (имитатор провайдера: f_ispolnenie.py, scenarii.py)."""
    import re
    dopustimo = {'proverka.py', 'f_ispolnenie.py', 'scenarii.py', 'resources.py', 'store.py'}
    for imya in sorted(os.listdir(AD2)):
        if imya.endswith('.py') and imya not in dopustimo:
            t = open(os.path.join(AD2, imya), encoding='utf-8').read()
            assert not re.search(r'\b(?:r|r11|resources)\.(?:order|claim)\(', t), imya


def test_22_proverka_vnutri_komplekta_obhoda_net(tmp_path):
    """❓29 директора: прямой resources.order / resources.claim проверку не обходят."""
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c:
        with pytest.raises(s.Conflict):                                                      # цель не названа
            r11.order(c, t, job, ver, 'g1', 'tovar-1', 'salad', 100_000, external=0)
        with pytest.raises(s.Conflict):                                                      # слов владельца нет → разрешения нет
            r11.order(c, t, job, ver, 'g1', 'tovar-1', 'salad', 100_000, external=0, cel='k6')
        cep_k6(c)
        kontrol_chistyj(c)
        with pytest.raises(s.Conflict):                                                      # верхней границы нет
            r11.order(c, t, job, ver, 'g1', 'tovar-1', 'salad', None, external=0, cel='k6')
        with pytest.raises(s.Conflict):                                                      # 3 долл. > потолка директора 2 долл.
            r11.order(c, t, job, ver, 'g1', 'tovar-1', 'salad', 3_000_000, external=0, cel='k6')
        op = r11.order(c, t, job, ver, 'g1', 'tovar-1', 'salad', 1_000_000, external=0, cel='k6')     # 1 долл. — проходит, запись ad2.plat сделана внутри
        assert c.execute("SELECT count(*) FROM history WHERE kind='ad2.plat' AND subject=?", (op,)).fetchone() == (1,)
        r11.claim(c, t, op, external=0)
        assert c.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('inflight',)


def test_23_potolok_direktora_ne_slovo_vladelca(c):
    with pytest.raises(s.Conflict):                                                          # без источника «директор» потолок без слова не пишется
        zap(c, None, 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=200), istochnik='кто-то', na_moment=T(1), osnovanie='x')
    cep_k6(c)
    kontrol_chistyj(c)
    r = v.rezyume(c)
    assert 'потолок директора, не слово владельца' in r and 'до 10 USD' in r              # разрешение владельца 10 долл. и потолок директора 2 долл. — раздельно
    assert any(e['bot'] == 'direktor' for e in v.sobytiya(c))
    assert not pv.finansovye_slova(c)                                                        # потолок директора не делает «слов владельца»
    assert pv.mozhno(c, 'salad', 'k6', 200, 'USD')['ok'] and not pv.mozhno(c, 'salad', 'k6', 201, 'USD')['ok']
    # потолок директора может только ужесточать: слово владельца о потолке 1 долл. строже
    zap(c, slovo(c, COM, 4200, T(0, 10)), 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=100), osnovanie='потолок владельца 1 долл.')
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok'] and not pv.mozhno(c, 'salad', 'k6', 150, 'USD')['ok']


def test_24_pometka_stenda_tolko_u_stendov():
    import re
    dopustimo = {'proverka.py', 'f_ispolnenie.py', 'scenarii.py'}
    for imya in sorted(os.listdir(AD2)):
        if imya.endswith('.py') and imya not in dopustimo:
            assert 'pometit_stend' not in open(os.path.join(AD2, imya), encoding='utf-8').read(), imya


def podskazka(c, f):
    """Доработка-9: текст при «ПЛАТНОЕ: …» больше НЕ стопорит — `proverit_platnoe` не бросает Conflict, а пишет подсказку директору (`proverka._podozrenie` с непустым списком).
    Вызывает `f()`; Conflict из него — провал теста. → список подсказок последнего вызова."""
    zvali = []
    nastoyashchaya = pv._podozrenie

    def zapis(c_, subekt, vid, objavleno, podskazki, telo):
        zvali.append(list(podskazki))
        return nastoyashchaya(c_, subekt, vid, objavleno, podskazki, telo)
    pv._podozrenie = zapis
    try:
        f()
    finally:
        pv._podozrenie = nastoyashchaya
    assert zvali and zvali[-1], 'ожидалась подсказка директору (ad2.podozrenie), а её нет'
    return zvali[-1]
