"""AD2 · доработка-2 этапа 1 по повторному аудиту Astra (Z109, владелец TG 4117 «❓230 да»; бриф `brief-dorabotka-2.md`, аудит `astra-audit-2.md`).
Тесты: (1) дописанные по таблице раздела 3 аудита — № 2, 4, 5, 11, 12, 13, 14 в именах test_NN_… (№ 15 — N/A: сжатие контекста директора в тесте не воспроизвести,
остаётся test_15 в test_ad2_dorabotka.py — новый процесс); (2) на новые дефекты Н1–Н4 и Б3, высокие пункты аудита (test_n1…, test_b3…, test_v…).
Нейросеть нигде не вызывается: все пути — код и SQLite (вызовов модели 0 → 0)."""
import itertools
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dorabotka import (podskazka, AD2, CHAT, COM, DIREKTOR, PAK, SEJCHAS, T, arkhiv, c, cep_k6, kontrol_chistyj, ne_dengi, pv, slovo, stend_zakaza, zap)  # noqa: E402,F401
from test_ad2_dva_zhurnala import MSG, baza, pisat  # noqa: E402
from test_ad2_poruchenie import mir1, shapka  # noqa: E402,F401  (фикстура)

import dozapis as dz  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import resources as r11  # noqa: E402
import store as s  # noqa: E402
import vladelec as v  # noqa: E402

OPS = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, OPS)


def manifest(papka):
    """SHA256SUMS руками (как srez.sh: последним, по всем файлам) — для срезов с оборванным хвостом, которые `zavershit_srez` отрезал бы."""
    import hashlib
    with open(os.path.join(papka, 'SHA256SUMS'), 'w', encoding='utf-8') as f:
        for imya in sorted(x for x in os.listdir(papka) if x != 'SHA256SUMS'):
            f.write(f"{hashlib.sha256(open(os.path.join(papka, imya), 'rb').read()).hexdigest()}  {imya}\n")


def postarit(papka, minut):
    t = time.time() - minut * 60
    os.utime(os.path.join(papka, 'SHA256SUMS'), (t, t))


# ---------- № 2: настоящий расход — квитанция, счёт, окончательное списание ----------

def test_02_realnyj_rashod_kvitanciya_i_spisanie(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c:
        cep_k6(c)
        kontrol_chistyj(c)
        op = pv.order(c, t, job, ver, 'g1', 'tovar-1', 'salad', 1_500_000, cel='k6', external=0)          # резерв 1,50 долл. из 2
        pv.claim(c, t, op, external=0)
        s.reconcile(c, op, 'salad', 'ext-1', 'confirmed', 'квитанция провайдера')
        r11.bill(c, op, 'salad', 'schet-1', 1_200_000, 'USD', 'счёт Salad')                              # потрачено 1,20 (резерв съедается тем же счётом)
        pot, zar, neizv = pv.raskhod(c, 'salad', 'k6')
        assert (pot, zar, neizv) == (120, 30, 0)                                                         # 1,20 потрачено + 0,30 остаток резерва
        assert pv.mozhno(c, 'salad', 'k6', 50, 'USD')['ok']                                              # 0,50 влезает (1,20 + 0,30 + 0,50 = 2,00)
        r = pv.mozhno(c, 'salad', 'k6', 60, 'USD')
        assert not r['ok'] and any('общий потолок' in x for x in r['prichiny']), r['prichiny']           # 0,60 — уже 2,10
        r11.closed(c, op, 'salad', 'ext-1', 'остановлено', final_bill='итоговый счёт')                   # окончательное списание: резерв снят, остаётся факт 1,20
        assert pv.raskhod(c, 'salad', 'k6') == (120, 0, 0)
        assert pv.mozhno(c, 'salad', 'k6', 80, 'USD')['ok']                                              # 1,20 + 0,80 = 2,00
        r = pv.mozhno(c, 'salad', 'k6', 90, 'USD')
        assert not r['ok'] and any('общий потолок' in x for x in r['prichiny']), r['prichiny']


# ---------- № 4: недоступен common при УЖЕ записанном разрешении ----------

def test_04_nedostupnyj_common_posle_zapisannogo_razresheniya(tmp_path):
    db, b = baza(tmp_path)
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    pisat(b / 'journal-common.jsonl', dict(MSG, id=3805, ts=T(5)))                                      # слово владельца пришло через настоящий журнал common
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c:
        i = c.execute('SELECT id FROM inbox WHERE bot=? AND mid=?', (COM, '3805')).fetchone()[0]
        arkhiv(c)                                                                                        # принятое к этому срезу — архив до среза
        zap(c, i, 'razreshenie', 'salad', summa=1000, valyuta='USD', cel='k6', osnovanie='цель к6', posle_arkhiva=True)    # слово до границы: после архива разрешение живёт только с флагом (аудит-5 п.1)
        zap(c, None, 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=200, limit_obshchij=200, mashin=2), istochnik=DIREKTOR,
            na_moment=T(2), osnovanie='потолок директора на пробу (P-072)')
    dz.dozapis(db, b)
    with s.tx(db, True) as c:
        assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok'], pv.mozhno(c, 'salad', 'k6', 100, 'USD')['prichiny']
    (b / 'journal-common.jsonl').rename(b / 'journal-common.jsonl.byl')                                  # common пропал из среза
    (b / ('journal-common.jsonl' + dz.NEDOSTUPEN)).write_text('нет связи с common', encoding='utf-8')
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db, True) as c:
        r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')                                                      # разрешение на месте, но журнал common не прочитан — стоп
        assert not r['ok'] and any('недоступен' in x and 'common' in x for x in r['prichiny']), r['prichiny']
    (b / ('journal-common.jsonl' + dz.NEDOSTUPEN)).unlink()
    (b / 'journal-common.jsonl.byl').rename(b / 'journal-common.jsonl')
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db, True) as c:
        assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']                                             # журнал снова читается — открыто


# ---------- № 5: настоящий патч журнала Telegram (тот же текст, что кладётся в server.ts), две редакции после 80-го символа ----------

def test_05_nastoyashchij_patch_zhurnala(tmp_path):
    if shutil.which('node') is None:
        pytest.skip('нет node — патч плагина на JS не запустить')
    import tg_patch_zhurnal as tgp
    blok = tgp.BLOCK_MSG.replace('(q: string)', '(q)')                                                   # типы TS снимаем, остальное — как в плагине
    prelude = ("const {readFileSync, writeFileSync, mkdirSync} = require('fs'); const {join, sep} = require('path'); const {homedir} = require('os');\n"
               "const STATE_DIR = '/x/tg-remlab'; const chat_id = '95903801'; const downloadImage = null; const attachment = null;\n"
               "function priyom(msgId, text, date) { const from = {id: 1, username: 'u'}; const ctx = {message: {date}};\n")
    js = prelude + blok + "}\nconst a = process.argv; priyom(Number(a[2]), a[3], Number(a[4]));\n"
    skript = tmp_path / 'priyom.js'
    skript.write_text(js, encoding='utf-8')
    dom = tmp_path / 'home'
    (dom / '.config' / 'zhurnal-vladeltsa').mkdir(parents=True)
    (dom / '.config' / 'zhurnal-vladeltsa' / 'tg-remlab.json').write_text('{"owner":"1","panel":false}', encoding='utf-8')
    nach = 'п' * 80
    for mid, txt, ts in ((900, nach + ' сумма 5', 1766311200), (900, nach + ' сумма 50', 1766311500), (900, nach + ' сумма 50', 1766311500)):     # правка и повтор доставки
        r = subprocess.run(['node', str(skript), str(mid), txt, str(ts)], env=dict(os.environ, HOME=str(dom)), capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    zh = dom / '.local' / 'state' / 'remlab' / 'owner-journal' / 'journal.jsonl'
    stroki = [json.loads(x) for x in zh.read_text(encoding='utf-8').splitlines()]
    assert len(stroki) == 3 and all(x['bot'] == 'tg-remlab' and x.get('sha') and x.get('dlina') for x in stroki)
    assert stroki[0]['nachalo'] == stroki[1]['nachalo'] and stroki[0]['sha'] != stroki[1]['sha'] and stroki[1]['sha'] == stroki[2]['sha']
    db, b = baza(tmp_path)
    with open(b / 'journal-common.jsonl', 'a', encoding='utf-8') as f:                                   # строки журнала — ровно как записал патч
        f.write(zh.read_text(encoding='utf-8'))
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db, True) as c:
        assert c.execute('SELECT count(*), max(rev) FROM inbox WHERE bot=? AND mid=?', (COM, '900')).fetchone() == (2, 2)   # две правки; повтор доставки не третья
    assert dz.proverit(db, b) == []


# ---------- № 11: закрытый вопрос не доходит до выпуска (настоящий выпуск, все форматы) ----------

def test_11_zakrytyj_vopros_v_nastoyashchem_vypuske(tmp_path):
    from test_ad2_dostavka import OKNA, aktivnaya, at
    import dostavka as dv
    akt, dom = aktivnaya(tmp_path)
    with s.tx(akt) as c:
        m = slovo(c, COM, 4019, T(1))
        v._zapisat(c, m, 'otmena', 'clore', cel='vopros-163', osnovanie='владелец закрыл вопрос 163', sessiya='dir-A')
    voprosy = ['❓ 163 · Z1 · у владельца — советую закрыть', '❓ 164 · Z1 · решить — советую да', '❓ 118 · Z2 · ещё — советую нет',
               '❓ 165 · Z3 · третий — советую да']                    # Z104: владельцу идут только вопросы по формату «❓ N · Zn · вопрос — советую …»
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom, voprosy=voprosy)
    for fayl in (r['fayl'], r['fayl_plan']):
        t = open(fayl, encoding='utf-8').read()
        assert not [x for x in t.splitlines() if x.startswith('❓') and '163' in x], t              # закрытого вопроса среди ❓-строк нет
    t = open(r['fayl'], encoding='utf-8').read()
    assert '❓ 164 · решить' in t and '❓ 118 · ещё' in t and '❓ 165 · третий' in t and not any('Z1' in x for x in t.splitlines() if x.startswith('❓'))   # живые вопросы на месте, без номера задачи (Z110 п. 6)
    with s.tx(akt, True) as c:
        zapis = c.execute('SELECT text FROM reports ORDER BY rowid DESC LIMIT 1').fetchone()[0]
        assert not [x for x in zapis.splitlines() if x.startswith('❓') and '163' in x]


def test_11b_formaty_zakrytogo_voprosa(c):
    zap(c, slovo(c, COM, 4019, T(1)), 'otmena', 'clore', cel='vopros-163', osnovanie='закрыт 163')
    ost, sn = v.otfiltrovat_voprosy(c, ['❓ №163', '❓ 164 — A, ❓ 163 — B', '❓ 163, 164 — вместе', 'без вопроса'])
    assert ost == ['❓ 164 — A', '❓ 164 — вместе', 'без вопроса'] and sorted(sn) == [163, 163, 163], (ost, sn)


# ---------- № 12: срез при передаче роли — оборванный журнал с верным манифестом, просроченный, неполный список ----------

def _k_peredache(tmp_path):
    import peresmotr as pr
    import pereklyuchenie as pk
    from test_ad2_dozapis import dva_sreza
    db, b = dva_sreza(tmp_path)
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    st = tmp_path / 'st.tsv'
    st.write_text('Z1\tready\n', encoding='utf-8')
    pr.primenit(db, st)
    pk.aktivirovat(db, 'dir-A', 'TG 1')
    return pk, db, b


def test_12_srez_oborvannyj_prosrochennyj_nepolnyj(tmp_path):
    pk, db, b = _k_peredache(tmp_path)
    obr = tmp_path / 'obr'
    shutil.copytree(b, obr)
    with open(obr / 'journal.jsonl', 'a', encoding='utf-8') as f:
        f.write('{"t": "msg", "bot": "tg-remlab", "id": 77')                                              # журнал оборван на середине строки
    manifest(obr)                                                                                        # манифест при этом верный
    assert dz.srez_zaversheno(obr)[0] is True
    with pytest.raises(s.Conflict, match='не дописана'):
        pk.peredat(db, 'dir-A', 'dir-B', 'проба', srez=obr)
    star = tmp_path / 'star'
    shutil.copytree(b, star)
    postarit(star, 180)                                                                                  # срезу три часа
    with pytest.raises(s.Conflict, match='нужен свежий'):
        pk.peredat(db, 'dir-A', 'dir-B', 'проба', srez=star)
    nep = tmp_path / 'nep'
    shutil.copytree(b, nep)
    lines = (nep / 'SHA256SUMS').read_text(encoding='utf-8').splitlines()
    (nep / 'SHA256SUMS').write_text('\n'.join(lines[:-1]) + '\n', encoding='utf-8')                      # манифест не перечисляет один файл
    assert dz.srez_zaversheno(nep)[0] is False
    with pytest.raises(s.Conflict, match='завершён'):
        pk.peredat(db, 'dir-A', 'dir-B', 'проба', srez=nep)
    lishnij = tmp_path / 'lishnij'
    shutil.copytree(b, lishnij)
    (lishnij / 'chuzhoj.txt').write_text('не из среза', encoding='utf-8')                                 # файл есть, а в манифесте его нет
    assert dz.srez_zaversheno(lishnij)[0] is False
    assert pk.sostoyanie(db)['sessiya'] == 'dir-A'
    assert pk.peredat(db, 'dir-A', 'dir-B', 'проба', srez=b)[2] == 'dir-B'


# ---------- № 13: настоящая конкуренция двух процессов с разными папками среза ----------

def test_13_dva_processa_odnovremenno(tmp_path):
    db, b = baza(tmp_path)
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    papki = []
    for i, mid in enumerate((910, 911)):
        p = tmp_path / f'k{i}'
        shutil.copytree(b, p)
        pisat(p / 'journal-common.jsonl', dict(MSG, id=mid, ts=f'2026-12-21T11:0{i}:00.000Z'))
        pv.zavershit_srez(str(p))
        papki.append(p)
    start = tmp_path / 'start'
    kod = ("import os, sys, time\nsys.path.insert(0, sys.argv[1])\nimport dozapis as dz, store as s\n"
           "while not os.path.exists(sys.argv[4]):\n    time.sleep(0.0005)\n"
           "try:\n    print('OK', dz.dozapis(sys.argv[2], sys.argv[3])[1])\n"
           "except s.Conflict as e:\n    print('CONFLICT', e)\n")
    pr = [subprocess.Popen([sys.executable, '-I', '-c', kod, AD2, str(db), str(p), str(start)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
          for p in papki]
    time.sleep(0.5)
    start.write_text('go')                                                                               # оба процесса стартуют вместе
    vyvod = [x.communicate(timeout=120) for x in pr]
    for (o, e), x in zip(vyvod, pr):
        assert x.returncode == 0 and 'locked' not in e and 'Traceback' not in e, (o, e)
    itogi = [o.split()[0] for o, _ in vyvod]
    assert sorted(itogi) == ['CONFLICT', 'OK'], vyvod                                                    # несовместимые папки: принята ровно одна, вторая отклонена (обе — нельзя)
    with s.tx(db, True) as c:
        assert c.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        est = {m for (m,) in c.execute("SELECT mid FROM inbox WHERE bot=? AND mid IN ('910','911')", (COM,))}
        assert est in ({'910'}, {'911'})                                                                 # одна папка целиком, не обе и не половинки
        assert c.execute("SELECT count(*) FROM inbox WHERE bot=? AND mid IN ('910','911')", (COM,)).fetchone()[0] == len(est)
    prinyatye = [p for p, o in zip(papki, itogi) if o == 'OK']
    assert len(prinyatye) == len(est)                                                                    # сколько папок принято — столько слов и в базе
    assert dz.proverit(db, prinyatye[-1]) == [] or len(est) == 2                                         # по последней принятой папке база согласована


# ---------- № 14: перестановки — связанные замены и приход журнальных редакций в разном порядке ----------

def test_14_perestanovki_svyazannye_zameny(tmp_path):
    def sobytiya(c):
        a, b2, d, e = (slovo(c, COM, 3801, T(6)), slovo(c, COM, 3802, T(5)), slovo(c, COM, 3803, T(4)), slovo(c, COM, 3804, T(3)))
        kl = {}

        def razr():
            kl['a'] = zap(c, a, 'razreshenie', 'salad', summa=300, valyuta='USD', cel='k6', osnovanie='к6 до 3 долл.')

        def zam():
            zap(c, b2, 'razreshenie', 'salad', summa=500, valyuta='USD', cel='k6', zamenyaet=kl['a'], osnovanie='к6 теперь до 5 долл. (замена)')

        def otm():
            zap(c, d, 'otmena', 'salad', cel='k6', zamenyaet=kl['a'], osnovanie='первое разрешение отменено ссылкой')

        def vopr():
            zap(c, e, 'otmena', 'clore', cel='vopros-163', osnovanie='вопрос 163 закрыт')
        return [razr, zam, otm, vopr]
    etalon = None
    sovpalo = 0
    for n, perm in enumerate(itertools.permutations(range(4))):
        db = tmp_path / f'p{n}.sqlite'
        s.init(db)
        with s.tx(db) as c:
            shagi = sobytiya(c)
            ochered = [shagi[i] for i in perm]
            for _ in range(len(ochered) + 1):                                                            # шаг, которому ещё нет первого разрешения, ждёт своей очереди
                ostalos = []
                for f in ochered:
                    try:
                        f()
                    except (s.Conflict, KeyError):
                        ostalos.append(f)
                ochered = ostalos
                if not ochered:
                    break
            assert not ochered, perm
            reshenie = [v.razresheno(c, 'salad', 'k6', summa, 'USD') for summa in (100, 400, 600)]          # итоговые решения на трёх суммах
            itog = (v.rezyume(c), v.kratko(c), repr(v.vyvesti_fakty(c)), sorted(v.voprosy_zakrytye(c)),
                    tuple((r['ok'], tuple(r['prichiny'])) for r in reshenie), v.usloviya_celi(v.sostoyanie(c)['salad'], 'k6'))
        etalon = etalon or itog
        assert itog == etalon, perm
        sovpalo += 1
    assert sovpalo == 24
    assert len(etalon[4]) == 3                                                                           # эталон содержит три итоговых решения «можно ли», а не только число записей


def test_14b_zhurnalnye_redakcii_v_raznom_poryadke(tmp_path):
    nach = 'ж' * 80
    ev = [dict(MSG, id=900, ts='2026-12-21T10:00:00.000Z', nachalo=nach, dlina=100, sha='h1'),
          dict(MSG, id=900, ts='2026-12-21T10:05:00.000Z', nachalo=nach, dlina=140, sha='h2'),
          dict(MSG, id=901, ts='2026-12-21T10:06:00.000Z', nachalo='другое', dlina=7, sha='h3'),
          dict(MSG, id=900, ts='2026-12-21T10:09:00.000Z', nachalo=nach, dlina=100, sha='h1')]            # повтор старой редакции
    itogi = set()
    for n, perm in enumerate(itertools.permutations(range(4))):
        dom = tmp_path / f'r{n}'
        dom.mkdir()
        db, b = baza(dom)
        pisat(b / 'journal-common.jsonl', *[ev[i] for i in perm])
        pv.zavershit_srez(str(b))
        dz.dozapis(db, b)
        assert dz.proverit(db, b) == [], perm
        with s.tx(db, True) as c:
            sost = c.execute('SELECT mid, count(*), count(DISTINCT body_ref) FROM inbox WHERE bot=? GROUP BY mid ORDER BY mid', (COM,)).fetchall()
            # СОДЕРЖАНИЕ последней редакции каждого слова (отпечаток) и число записей «вернулся прежний текст» — а не только число записей
            posledn = {}
            for rid, mid in c.execute('SELECT id, mid FROM inbox i WHERE bot=? AND rev=(SELECT max(rev) FROM inbox j WHERE j.bot=i.bot AND j.chat=i.chat AND j.mid=i.mid)', (COM,)):
                posledn[mid] = v.otpechatok_inbox(c, rid)
            vozvratov = sum(1 for (raw,) in c.execute("SELECT details FROM history WHERE kind='ad2.proverit'") if json.loads(raw).get('kod') == 'staraya_redakciya')
        itogi.add(tuple(sost))
        assert all(k <= 2 for _, k, _ in sost), (perm, sost)                                             # третьей редакции из повтора старой не появилось
        # модель порядка прихода: та же строка подряд — повтор доставки; уже виденная, но не последняя — возврат (в очередь директору), иначе — новая редакция
        ozh, ozh_vozvratov = {}, 0
        videno, poslednyaya = {}, {}
        for i in perm:
            e = ev[i]
            otp = imp.otpechatok(e)
            if poslednyaya.get(e['id']) == otp:
                continue
            if otp in videno.setdefault(e['id'], set()):
                ozh_vozvratov += 1
                continue
            videno[e['id']].add(otp)
            poslednyaya[e['id']] = otp
        assert vozvratov == ozh_vozvratov, (perm, vozvratov, ozh_vozvratov)
        assert {str(m): o for m, o in posledn.items()} == {str(m): o for m, o in poslednyaya.items()}, (perm, posledn, poslednyaya)   # итоговый текст слова — как по модели
    assert len(itogi) == 1, itogi                                                                        # любой порядок прихода — одни и те же сообщения и число редакций


# ---------- Н1: свежесть среза — по времени СНЯТИЯ ----------

def test_n1_staryj_srez_stop_a_povtor_ne_vozvrashchaet(c):
    cep_k6(c)
    kontrol_chistyj(c, minut_nazad=100)                                                                  # срез снят 100 мин назад, контроль записан сейчас
    r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
    assert not r['ok'] and any('старый' in x for x in r['prichiny']), r['prichiny']
    kontrol_chistyj(c, minut_nazad=100)                                                                  # повтор того же старого среза свежести не даёт
    assert not pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']
    s.audit(c, 'ad2.kontrol', 'bez-vremeni', 'dozapis', srez='x', zaversheno=True, prichina='', zhurnaly=[])
    assert not pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']                                             # запись без времени снятия права не даёт
    kontrol_chistyj(c, minut_nazad=10)
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']                                                 # настоящий свежий срез — открыто


def test_n1_vremya_snyatiya_iz_manifesta_i_imeni_papki(tmp_path):
    db, b = baza(tmp_path)
    pv.zavershit_srez(str(b))
    postarit(b, 150)                                                                                     # манифест снят 150 мин назад, потом файл «обновили» копированием
    dz.dozapis(db, b)
    with s.tx(db, True) as c:
        r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
        assert not r['ok'] and any('старый' in x for x in r['prichiny']), r['prichiny']
    sv = tmp_path / 'vhod' / (SEJCHAS - timedelta(minutes=200)).strftime('%Y%m%dT%H%MZ')               # имя папки старое, mtime манифеста — свежий (копия)
    shutil.copytree(b, sv)
    t = os.path.join(sv, 'SHA256SUMS')
    os.utime(t, None)
    assert (SEJCHAS - dz.vremya_snyatiya(sv)).total_seconds() > 190 * 60                                 # берётся раннее: время из имени


# ---------- Н2: каждое слово владельца помечено директором, иначе платное стоит ----------

def test_n2_otmena_bez_pometki_stop(c):
    cep_k6(c)
    kontrol_chistyj(c)
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']
    slovo(c, COM, 4200, T(0, 3))                                                                         # новое слово без денег по регулярке (текст «не надо больше»)
    r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
    assert not r['ok'] and any('не разобрано' in x for x in r['prichiny']), r['prichiny']                 # закрыто по умолчанию, регулярка ни при чём
    assert not v.mozhno_platit(c, 'salad', 'k6', 100, 'USD')[0]
    ne_dengi(c, COM, 4200)                                                                               # директор: «не деньги»
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']
    m = slovo(c, COM, 4201, T(0, 2))                                                                     # реальная отмена, но слова «деньги» в тексте нет
    assert not pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']
    zap(c, m, 'otmena', 'salad', cel='k6', osnovanie='владелец отменил к6')                              # «деньги»: событие — тоже пометка, и платное стоит уже по отмене
    assert not pv.neposmotrennye(c)
    assert not pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']


def test_n2_pometka_otnositsya_k_tochnoj_redakcii(c):
    cep_k6(c)
    kontrol_chistyj(c)
    slovo(c, COM, 4300, T(0, 4), rev=1)
    ne_dengi(c, COM, 4300, rev=1)
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']
    slovo(c, COM, 4300, T(0, 2), rev=2)                                                                  # владелец поправил слово
    r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
    assert not r['ok'] and [w['rev'] for w in pv.neposmotrennye(c)] == [2], r['prichiny']                # пометка старой редакции на новую не переносится
    m2 = v.najti_slovo(c, f'{COM}/{CHAT}/4300/2')
    with pytest.raises(s.Conflict):
        v.reshit(c, m2, 'х', sessiya=s.token(c)[2], rev=1, otpechatok=v.otpechatok_inbox(c, m2))         # и чужой номер редакции не принимается
    with pytest.raises(s.Conflict, match='отпечаток'):
        v.reshit(c, m2, 'х', sessiya=s.token(c)[2], otpechatok='чужой-отпечаток')                        # и пометка без верного отпечатка редакции (аудит-3 К1)
    ne_dengi(c, COM, 4300, rev=2)
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']


def test_n2_polnyj_id_s_chatom_i_paket(c):
    cep_k6(c)
    kontrol_chistyj(c)
    a = s.receive(c, 'legacy', 'a', COM, '111', '5000', 1, 'text', f'{COM}/111/5000', T(0, 5))
    s.receive(c, 'legacy', 'b', COM, '222', '5000', 1, 'text', f'{COM}/222/5000', T(0, 4))               # тот же номер в другом чате
    with pytest.raises(s.Conflict, match='чат'):
        v.najti_slovo(c, f'{COM}/5000')                                                                  # чат не угадывается
    assert v.najti_slovo(c, f'{COM}/111/5000') == a
    v.reshit(c, a, 'не деньги', sessiya=s.token(c)[2], otpechatok=v.otpechatok_inbox(c, a))
    assert [w['chat'] for w in pv.neposmotrennye(c)] == ['222']                                          # помечено ровно слово чата 111
    assert not hasattr(v, 'razobrat_do')                                                                 # пакетной пометки «всё до даты» нет вовсе (аудит-3 К1)


def test_n2_komanda_zapisi_dengi_odnoj_tranzakciej(tmp_path):
    db = tmp_path / 'z.sqlite'
    s.init(db)
    with s.tx(db) as c:
        slovo(c, COM, 3805, T(5))
        slovo(c, COM, 3806, T(4))
    sess = None
    with s.tx(db, True) as c:
        sess = s.token(c)[2]

    def cli(*arg):
        return subprocess.run([sys.executable, '-I', os.path.join(AD2, 'vladelec.py'), str(db), *arg, '--sessiya', sess], capture_output=True, text=True, cwd=AD2)
    with s.tx(db, True) as c:
        otp5 = v.otpechatok_inbox(c, v.najti_slovo(c, f'{COM}/{CHAT}/3805/1'))
    r = cli('zapisat', '--slovo', f'{COM}/{CHAT}/3805/1@{otp5}', '--tip', 'razreshenie', '--provajder', 'salad', '--summa', '1000', '--valyuta', 'USD', '--cel', 'k6',
            '--osnovanie', 'к6 до 10 долл.')
    assert r.returncode == 0 and r.stdout.startswith('событие:'), r.stdout + r.stderr
    with s.tx(db, True) as c:
        otp = v.otpechatok_inbox(c, v.najti_slovo(c, f'{COM}/{CHAT}/3806/1'))
    r2 = cli('razobrat', f'{COM}/{CHAT}/3806/1@{otp}', '--osnovanie', 'не деньги: прочитано')             # вторая пометка — штатной командой: редакция и отпечаток названы явно
    assert r2.returncode == 0, r2.stdout + r2.stderr
    with s.tx(db, True) as c:
        assert c.execute("SELECT count(*) FROM history WHERE kind='ad2.vladelec'").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM history WHERE kind='ad2.vladelec.reshenie'").fetchone()[0] == 1
        assert not pv.neposmotrennye(c)                                                                  # очередь пуста: обе пометки на месте


# ---------- Н3: машины занимаются до r11.stopped ----------

def test_n3_mashiny_do_stopped_i_chislo_v_sobytii(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c:
        cep_k6(c)
        kontrol_chistyj(c)
        with pytest.raises(s.Conflict, match='машин'):
            pv.order(c, t, job, ver, 'g1', 'tovar-1', 'salad', 100_000, cel='k6', external=0, mashin=3)    # больше двух — стоп
        op = pv.order(c, t, job, ver, 'g1', 'tovar-1', 'salad', 100_000, cel='k6', external=0, mashin=2)
        ev = [e for e in pv.plat_sobytiya(c, 'salad', 'k6') if e['op'] == op]
        assert ev and ev[0]['mashin'] == 2 and ev[0]['valyuta'] == 'USD'                                  # число машин и валюта — в событии
        pv.claim(c, t, op, external=0)                                                                   # claim число не подменяет единицей
        s.reconcile(c, op, 'salad', 'ext-9', 'confirmed', 'квитанция')
        c.execute("UPDATE operations SET status='confirmed' WHERE id=? AND status='inflight'", (op,))
        assert c.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone()[0] in ('confirmed', 'inflight')
        assert pv.mashin_zanyato(c, 'salad', 'k6') == 2                                                  # подтверждённая машина работает — занята
        with pytest.raises(s.Conflict, match='машин'):
            pv.order(c, t, job, ver, 'g1', 'tovar-2', 'salad', 100_000, cel='k6', external=0)
        r11.closed(c, op, 'salad', 'ext-9', 'остановлено')                                               # остановлена — машины свободны
        assert pv.mashin_zanyato(c, 'salad', 'k6') == 0
        pv.order(c, t, job, ver, 'g1', 'tovar-2', 'salad', 100_000, cel='k6', external=0)


# ---------- Н4: метка стенда — только на стенде ----------

def test_n4_metka_stenda_tolko_na_stende(tmp_path, monkeypatch):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c:
        assert not pv.metka_stenda(c)
        pv.pometit_stend(c)                                                                              # стенд: платное — имитатор, слов владельца не нужно
        assert pv.metka_stenda(c) and pv._stend(c)
        pv.order(c, t, job, ver, 'g1', 'tovar-1', 'salad', 100_000, cel='k6', external=0)
    monkeypatch.setenv('AD2_BOEVAYA_BAZA', str(db))                                                      # та же база объявлена боевой
    with s.tx(db) as c:
        assert pv.boevaya(c) and not pv._stend(c)                                                        # метка на боевой — игнор
        r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
        assert not r['ok'] and any('❗' in x for x in r['preduprezhdeniya']), r                          # проверка идёт по-боевому, ❗ показано
        with pytest.raises(s.Conflict):
            pv.order(c, t, job, ver, 'g1', 'tovar-2', 'salad', 100_000, cel='k6', external=0)
        with pytest.raises(s.Conflict, match='боевой'):
            pv.pometit_stend(c)
        ostalas = c.execute("SELECT count(*) FROM history WHERE kind='ad2.stend'").fetchone()[0]
        assert ostalas == 1


def test_n4_metka_chuzhogo_ekzemplyara_ne_dejstvuet(tmp_path):
    db = tmp_path / 'm.sqlite'
    s.init(db)
    with s.tx(db) as c:
        s.audit(c, 'ad2.stend', 'stend', 'stend', prichina='чужая метка', instance='drugoj-ekzemplyar', rezhim='active')
        assert not pv.metka_stenda(c) and not pv._stend(c)


# ---------- Б3: проверка «можно ли» обязательна для поручений и указаний ----------

def test_b3_vydat_bez_platnogo_ne_vyzyvaetsya(mir1):
    import poruchenie as p
    akt, dom, repo, z, mid, kw = mir1
    bez = {k: x for k, x in kw.items() if k != 'platnoe'}
    with pytest.raises(TypeError):                                                                       # параметр обязателен: тихого «без проверки» нет
        p.vydat(akt, z, 'dir-A', **bez)


def test_b3_platnoe_v_tekste_trebuet_nazvannoj_proverki(mir1, tmp_path):
    import poruchenie as p
    akt, dom, repo, z, mid, kw = mir1
    (tmp_path / 'brief.md').write_text(shapka(z) + 'ПЛАТНОЕ: нет\nпрогнать 20 нод на Salad под цель k6\n', encoding='utf-8')
    p.otkryt(akt, z, 'dir-A', [mid], 'к')
    p.vydat(akt, z, 'dir-A', **kw)                                                                       # доработка-9: «net», а в брифе Salad — не блок, подсказка директору
    with s.tx(akt, True) as c:
        assert f'бриф {z}: назван платный провайдер «salad»' in pv.stroki_podozrenij(c)
    (tmp_path / 'brief.md').write_text(shapka(z) + 'ПЛАТНОЕ: salad:k6:200:USD\nпрогнать 20 нод на Salad под цель k6\n', encoding='utf-8')
    with pytest.raises(s.Conflict, match='не разрешено'):
        p.vydat(akt, z, 'dir-A', **dict(kw, platnoe=('salad', 'k6', 200, 'USD')))                        # названо, но слов владельца и контроля нет — отказ (mozhno остаётся блоком)
    with s.tx(akt, True) as c:
        assert c.execute("SELECT count(*) FROM assignments").fetchone()[0] == 1                          # выдано только первое


def test_b3_ukazanie_trebuet_platnoe(tmp_path):
    import ukazaniya as uk
    db = tmp_path / 'u.sqlite'
    s.init(db)
    with s.tx(db) as c:
        with pytest.raises(TypeError):
            uk.vypustit(c, 'k', 'Z1', {'tekst': 'x'}, 'основание', '2030-01-01T00:00:00')
        op, otkaz = uk.vypustit(c, 'k', 'Z1', {'tekst': 'запусти salad k6', 'platnoe': 'net'}, 'основание', '2030-01-01T00:00:00', platnoe='net')
        assert 'платное' not in (otkaz or ''), otkaz                                                     # доработка-9: слово провайдера в тексте — не блок
        assert 'указание Z1: назван платный провайдер' in pv.stroki_podozrenij(c)
        op, otkaz = uk.vypustit(c, 'k', 'Z1', {'tekst': 'проверь ход', 'platnoe': 'salad:k6:100:USD'}, 'основание', '2030-01-01T00:00:00', platnoe=('salad', 'k6', 100, 'USD'))
        assert op is None and 'не разрешено' in otkaz, otkaz                                              # mozhno остаётся блоком


def test_b3_pryamoj_zakaz_platnogo_tolko_cherez_resources():
    """Структура: платный `s.issue(… 'order' …)` — только в resources.py (там стоит проверка) и в стендах-имитаторах; остальным модулям прямой заказ не нужен."""
    import re
    dopustimo = {'resources.py', 'scenarii2.py'}
    for imya in sorted(os.listdir(AD2)):
        if imya.endswith('.py') and imya not in dopustimo:
            t = open(os.path.join(AD2, imya), encoding='utf-8').read()
            assert not re.search(r"\bs\.issue\([^)]*,\s*'order'\s*,", t), imya


# ---------- высокие пункты ----------

def test_v_pervichnyj_import_odna_tranzakciya(tmp_path, monkeypatch):
    from test_ad2_dva_zhurnala import srez
    a = srez(tmp_path / 'a')
    pisat(a / 'journal-pakardev.jsonl', dict(MSG, id=7000))
    pv.zavershit_srez(str(a))
    db = tmp_path / 'ad2.sqlite'

    def upal(*_a, **_k):
        raise s.Conflict('сбой дозаписи журналов')
    monkeypatch.setattr(dz, 'dozapis', upal)
    with pytest.raises(s.Conflict):
        imp.import_folder(db, a)
    if os.path.exists(db):
        with s.tx(db, True) as c:
            assert c.execute('SELECT count(*) FROM imports').fetchone() == (0,)                         # половинчатого импорта нет: ни записи об импорте, ни слов
            assert c.execute('SELECT count(*) FROM inbox').fetchone() == (0,)
    monkeypatch.undo()
    st = imp.import_folder(db, a)
    assert imp.import_folder(db, a)[0] == st[0]                                                                # повтор — та же статистика


def test_v_tolko_zhurnaly_bez_sverki_reestra(tmp_path, monkeypatch):
    db, b = baza(tmp_path)
    pv.zavershit_srez(str(b))
    zvali = []
    nastoyashchaya = dz.proverit_c
    monkeypatch.setattr(dz, 'proverit_c', lambda *a, **k: zvali.append((a[2:], k)) or nastoyashchaya(*a, **k))
    dz.dozapis(db, b, tolko_zhurnaly=True)
    assert zvali and all(k.get('tolko_zhurnaly') or (a and a[-1] is True) for a, k in zvali), zvali        # сверка реестра после фиксации не запускалась
    zvali.clear()
    dz.proverit(db, b, True)
    assert zvali and all(k.get('tolko_zhurnaly') or (a and a[-1] is True) for a, k in zvali), zvali


def test_v_manifest_nepolnyj_nezavershen(tmp_path):
    db, b = baza(tmp_path)
    pv.zavershit_srez(str(b))
    assert dz.srez_zaversheno(b) == (True, '') or dz.srez_zaversheno(b)[0] is True
    lines = (b / 'SHA256SUMS').read_text(encoding='utf-8').splitlines()
    (b / 'SHA256SUMS').write_text('\n'.join(lines + [lines[0]]) + '\n', encoding='utf-8')                # повторная строка
    assert dz.srez_zaversheno(b)[0] is False
    (b / 'SHA256SUMS').write_text('\n'.join(lines[1:]) + '\n', encoding='utf-8')                         # не хватает файла
    assert dz.srez_zaversheno(b)[0] is False
    pv.zavershit_srez(str(b))
    obyaz = os.path.join(str(b), dz.OBYAZATELNYE[0])
    os.rename(obyaz, obyaz + '.x')                                                                       # обязательный файл исчез
    manifest(b)
    assert dz.srez_zaversheno(b)[0] is False


def test_v_valyuta_iz_pula_a_ne_vsegda_usd(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c:
        cep_k6(c)
        kontrol_chistyj(c)
        op = pv.order(c, t, job, ver, 'g1', 'tovar-1', 'salad', 100_000, cel='k6', external=0)
        ev = [e for e in pv.plat_sobytiya(c, 'salad', 'k6') if e['op'] == op][0]
        assert ev['valyuta'] == 'USD'                                                                    # из пула kp
        assert not pv.mozhno(c, 'salad', 'k6', 100, 'EUR')['ok']                                         # разрешение владельца в USD, в евро — нет
        pot, zar, neizv = pv.raskhod(c, 'salad', 'k6', valyuta='EUR')
        assert neizv == 1                                                                                # операцию в другой валюте в евро не сложить — неизвестный расход


def test_v_kratko_pokazyvaet_vse_ogranicheniya_celi(c):
    cep_k6(c)                                                                                            # потолок директора: 2 долл., 2 машины
    zap(c, slovo(c, COM, 3900, T(1)), 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=100, mashin=1), osnovanie='слово владельца: строже')
    t = v.kratko(c)
    assert 'потолок 1 USD на запуск, машин 1' in t and 'потолок 2 USD на запуск' in t and 'потолок директора' in t, t   # видны ОБА ограничения цели, не одно
