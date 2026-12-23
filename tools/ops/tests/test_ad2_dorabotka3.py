"""AD2 · доработка-3 по аудиту Astra №3 (Z109, `T-20261221-audit17-etap1/astra-audit-3.md`, вердикт «нельзя»): по тесту-отрицанию на каждый критичный пункт
(К1–К5) и на каждую строку «высоких» (В1–…); имена — test_kN_… / test_hN_…. Каждый тест красный на 6bbe7f774 (там пакетная пометка, подмена потолка владельца,
«net» без привязки к действию, граница очереди по дате слова, стенд по метке без пути, срез без времени снятия и т. д.)."""
import ast
import os
import shutil
import subprocess
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dorabotka import (podskazka, AD2, CHAT, COM, DIREKTOR, SEJCHAS, T, arkhiv, c, cep_k6, kontrol_chistyj, ne_dengi, pv, slovo, stend_zakaza, zap)  # noqa: E402,F401
from test_ad2_dorabotka2 import manifest  # noqa: E402
from test_ad2_dva_zhurnala import MSG, baza, pisat  # noqa: E402
from test_ad2_poruchenie import mir1, shapka  # noqa: E402,F401  (фикстура)

import dozapis as dz  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import resources as r11  # noqa: E402
import store as s  # noqa: E402
import vladelec as v  # noqa: E402


def cli(db, *arg, sessiya=None):
    return subprocess.run([sys.executable, '-I', os.path.join(AD2, 'vladelec.py'), str(db), *arg] + (['--sessiya', sessiya] if sessiya else []),
                          capture_output=True, text=True, cwd=AD2)


# ---------- К1: никакой массовой пометки «не деньги»; только точные редакции с отпечатком ----------

def test_k1_massovoj_pometki_net(tmp_path):
    assert not hasattr(v, 'razobrat_do')                                                                 # функции нет
    db = tmp_path / 'k.sqlite'
    s.init(db)
    with s.tx(db, True) as c0:
        sess = s.token(c0)[2]
    r = cli(db, 'vse-do', '2030-01-01T00:00:00Z', '--osnovanie', 'пакет', sessiya=sess)
    assert r.returncode != 0 and 'vse-do' in r.stderr                                                     # и команды нет


def test_k1_slovo_bez_regulyarki_ostayotsya_v_ocheredi_i_nuzhen_otpechatok(c):
    cep_k6(c)
    kontrol_chistyj(c)
    slovo(c, COM, 6001, T(0, 3))
    slovo(c, COM, 6002, T(0, 2))                                                                         # текст без денежных слов: регулярка не сработала бы
    assert [w['mid'] for w in pv.neposmotrennye(c)] == [6001, 6002]
    assert not pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']
    m = v.najti_slovo(c, f'{COM}/{CHAT}/6001/1')
    with pytest.raises(s.Conflict, match='отпечаток'):
        v.razobrat(c, m, 'х', sessiya=s.token(c)[2], otpechatok='не-тот')                                # без верного отпечатка — отказ
    with pytest.raises(s.Conflict, match='отпечаток'):
        v.razobrat(c, m, 'х', sessiya=s.token(c)[2], otpechatok='')
    # старая пометка без отпечатка (пакет прежней версии) не считается
    s.audit(c, v.KIND_RESHENIE, 'staraya', s.token(c)[2], m, msg=m, rev=1, osnovanie='пакет')
    assert [w['mid'] for w in pv.neposmotrennye(c)] == [6001, 6002]
    v.razobrat(c, m, 'прочитал', sessiya=s.token(c)[2], otpechatok=v.otpechatok_inbox(c, m))
    assert [w['mid'] for w in pv.neposmotrennye(c)] == [6002]                                            # снято ровно названное слово


def test_k1_pometka_ne_pereezzhaet_na_drugoj_tekst_pod_tem_zhe_nomerom(c):
    cep_k6(c)
    kontrol_chistyj(c)
    slovo(c, COM, 6100, T(0, 3))
    m = v.najti_slovo(c, f'{COM}/{CHAT}/6100/1')
    s.audit(c, v.KIND_RESHENIE, 'chuzhaya', s.token(c)[2], m, msg=m, rev=1, otpechatok='otpechatok-drugogo-teksta', osnovanie='x')
    assert [w['mid'] for w in pv.neposmotrennye(c)] == [6100]                                            # записанный отпечаток не равен отпечатку слова — пометка не действует


def test_k1_ochered_ne_pechataet_tekst_slova(tmp_path):
    db, b = baza(tmp_path)
    pisat(b / 'journal-common.jsonl', dict(MSG, id=6200, ts=T(0, 4), nachalo='СЕКРЕТНЫЙ-ТЕКСТ-СЛОВА-ВЛАДЕЛЬЦА'))
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    r = cli(db, 'ochered')
    assert r.returncode == 0 and 'СЕКРЕТНЫЙ' not in r.stdout + r.stderr, r.stdout                         # содержание слова очередью не печатается
    stroka = [x.split('\t') for x in r.stdout.splitlines() if '/6200/1@' in x]
    assert stroka, r.stdout                                                                              # номер, редакция и отпечаток — печатаются
    ssylka, otp = stroka[0][2].rsplit('@', 1)
    with s.tx(db, True) as c0:
        sess = s.token(c0)[2]
    assert cli(db, 'razobrat', f'{ssylka}@чужой', '--osnovanie', 'х', sessiya=sess).returncode != 0
    assert cli(db, 'razobrat', ssylka.rsplit('/', 1)[0] + f'@{otp}', '--osnovanie', 'х', sessiya=sess).returncode != 0   # без номера редакции — отказ
    ok = cli(db, 'razobrat', f'{ssylka}@{otp}', '--osnovanie', 'прочитал', sessiya=sess)
    assert ok.returncode == 0, ok.stdout + ok.stderr


# ---------- К2: потолок владельца директор не заменяет ----------

def test_k2_potolok_direktora_ne_zamenyaet_potolok_vladeltsa(c):
    cep_k6(c)
    vlad = zap(c, slovo(c, COM, 3900, T(1)), 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=100, limit_obshchij=100), osnovanie='владелец: до 1 долл.')
    with pytest.raises(s.Conflict, match='не заменяет'):
        zap(c, None, 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=1000, limit_obshchij=1000), istochnik=DIREKTOR,
            na_moment=T(0, 1), zamenyaet=vlad, osnovanie='директор ослабляет потолок владельца')
    u = v.usloviya_celi(v.sostoyanie(c)['salad'], 'k6')
    assert u['limit_operacii'] == 100 and u['limit_obshchij'] == 100                                     # потолок владельца на месте
    # запись, сделанная мимо `zapisat` (прямо в историю), в состоянии тоже не действует
    s.audit(c, v.KIND, 'obhod-1', s.token(c)[2], 'obhod-1', msg=None, tip='ogranichenie', provajder='salad', summa=None, valyuta='USD', cel='k6', srok=None, zamenyaet=vlad,
            na_moment=T(0, 1), osnovanie='мимо', usloviya=dict(limit_operacii=1000, limit_obshchij=1000), istochnik=DIREKTOR)
    st = v.sostoyanie(c)['salad']
    assert v.usloviya_celi(st, 'k6')['limit_operacii'] == 100
    assert st['statusy'][vlad] == 'dejstvuet' and any('директор' in x['prichina'] for x in st['proverit'])
    kontrol_chistyj(c)
    assert not pv.mozhno(c, 'salad', 'k6', 150, 'USD')['ok']                                             # платное по ослабленному потолку не идёт


def test_k2_direktor_mozhet_tolko_uzhestochit(c):
    cep_k6(c)                                                                                            # потолок директора 2 долл. рядом с разрешением владельца 10 долл.
    zap(c, None, 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=50), istochnik=DIREKTOR, na_moment=T(1), osnovanie='ещё строже')
    assert v.usloviya_celi(v.sostoyanie(c)['salad'], 'k6')['limit_operacii'] == 50                       # берётся меньшее


# ---------- К3: проверка поручения/указания привязана к настоящему действию ----------

def _brief(mir, tekst):
    akt, dom, repo, z, mid, kw = mir
    kw['brief'].write_text(shapka(z) + tekst, encoding='utf-8')
    return akt, z, kw


def test_k3_net_bez_obyavleniya_ne_vydayotsya(mir1):
    import poruchenie as p
    akt, z, kw = _brief(mir1, 'сделать X = 2\n')                                                         # строки «ПЛАТНОЕ:» нет
    with pytest.raises(s.Conflict, match='ПЛАТНОЕ'):
        p.vydat(akt, z, 'dir-A', **kw)
    with s.tx(akt, True) as c0:
        assert c0.execute('SELECT count(*) FROM assignments').fetchone()[0] == 0


def test_k3_obyavlennoe_dolzhno_ravnyatsya_proveryaemomu(mir1):
    import poruchenie as p
    akt, z, kw = _brief(mir1, 'ПЛАТНОЕ: salad:k6:200:USD\nпрогнать на Salad\n')
    with pytest.raises(s.Conflict, match='не равно'):
        p.vydat(akt, z, 'dir-A', **dict(kw, platnoe='net'))                                              # платит Salad, а проверено «нет платного»
    akt, z, kw = _brief(mir1, 'ПЛАТНОЕ: нет\nсделать X = 2\n')
    with pytest.raises(s.Conflict, match='не равно'):
        p.vydat(akt, z, 'dir-A', **dict(kw, platnoe=('salad', 'k6', 200, 'USD')))                        # наоборот
    akt, z, kw = _brief(mir1, 'ПЛАТНОЕ: salad:k6:200:USD:5\nпрогнать на Salad\n')
    with pytest.raises(s.Conflict, match='не равно'):
        p.vydat(akt, z, 'dir-A', **dict(kw, platnoe=('salad', 'k6', 200, 'USD')))                        # число машин из брифа (5) ≠ проверенного (1)
    with pytest.raises(s.Conflict, match='не равно'):
        p.vydat(akt, z, 'dir-A', **dict(kw, platnoe=('salad', 'k6', 100, 'USD', 5)))                     # сумма другая
    with pytest.raises(s.Conflict, match='не равно'):
        p.vydat(akt, z, 'dir-A', **dict(kw, platnoe=('clore', 'k6', 200, 'USD', 5)))                     # провайдер другой
    with s.tx(akt, True) as c0:
        assert c0.execute('SELECT count(*) FROM assignments').fetchone()[0] == 0                          # ничего не выдано


def test_k3_odno_obyavlenie_i_odin_provajder(mir1):
    import poruchenie as p
    akt, z, kw = _brief(mir1, 'ПЛАТНОЕ: нет\nПЛАТНОЕ: salad:k6:200:USD\nx\n')
    with pytest.raises(s.Conflict, match='несколько'):                                                   # неоднозначное объявление — блок (проверяется точно)
        p.vydat(akt, z, 'dir-A', **kw)
    akt, z, kw = _brief(mir1, 'ПЛАТНОЕ: salad:k6:200:USD\nа ещё запустить на Clore\n')
    with pytest.raises(s.Conflict, match='не разрешено'):                                                # доработка-9: «два провайдера» — подсказка (см. test_ad2_dorabotka9), блок — mozhno
        p.vydat(akt, z, 'dir-A', **dict(kw, platnoe=('salad', 'k6', 200, 'USD')))


def test_k3_ukazanie_bez_obyavleniya_i_s_raznymi(tmp_path):
    import ukazaniya as uk
    db = tmp_path / 'u.sqlite'
    s.init(db)
    with s.tx(db) as c0:
        op, otkaz = uk.vypustit(c0, 'k1', 'Z1', {'tekst': 'проверь ход'}, 'основание', '2030-01-01T00:00:00', platnoe='net')
        assert op is None and 'ПЛАТНОЕ' in otkaz or 'platnoe' in otkaz.lower() or 'объяв' in otkaz, otkaz       # в указании объявления нет
        op, otkaz = uk.vypustit(c0, 'k2', 'Z1', {'tekst': 'проверь ход', 'platnoe': 'salad:k6:100:USD'}, 'основание', '2030-01-01T00:00:00', platnoe='net')
        assert op is None and 'не равно' in otkaz, otkaz


def _vyzovy_komplekta(modul):
    """Для каждого вызова `issue`/`claim` комплекта в модуле — (функция, способ записи). Видит: store под любым именем (import store as X, from store import …),
    getattr(store, 'issue'), __import__/import_module('store'), вызов через переменную-функцию."""
    dr = ast.parse(open(os.path.join(AD2, modul), encoding='utf-8').read())
    imena_store, imena_f = set(), {}
    for u in ast.walk(dr):
        if isinstance(u, ast.Import):
            imena_store |= {(a.asname or a.name) for a in u.names if a.name == 'store' or a.name.endswith('.store')}
        elif isinstance(u, ast.ImportFrom):
            for a in u.names:
                if u.module and (u.module == 'store' or u.module.endswith('.store')) and a.name in ('issue', 'claim', '*'):
                    imena_f[a.asname or a.name] = a.name
                elif a.name == 'store':
                    imena_store.add(a.asname or a.name)
        elif isinstance(u, ast.Assign) and isinstance(u.value, ast.Call):
            f = u.value.func
            nazv = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ''
            if nazv in ('__import__', 'import_module') and u.value.args and isinstance(u.value.args[0], ast.Constant) and u.value.args[0].value == 'store':
                imena_store |= {t.id for t in u.targets if isinstance(t, ast.Name)}
    nashli = []

    def obojti(uzel, funkciya):
        for ch in ast.iter_child_nodes(uzel):
            f = ch.name if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) else funkciya
            if isinstance(ch, ast.Call):
                fn = ch.func
                if isinstance(fn, ast.Attribute) and fn.attr in ('issue', 'claim') and isinstance(fn.value, ast.Name) and fn.value.id in imena_store:
                    nashli.append((funkciya, f's.{fn.attr}'))
                elif isinstance(fn, ast.Name) and fn.id in imena_f:
                    nashli.append((funkciya, imena_f[fn.id]))
                elif isinstance(fn, ast.Name) and fn.id == 'getattr' and len(ch.args) >= 2 and isinstance(ch.args[1], ast.Constant) and ch.args[1].value in ('issue', 'claim'):
                    nashli.append((funkciya, 'getattr'))
                elif isinstance(fn, (ast.Name, ast.Attribute)) and (fn.id if isinstance(fn, ast.Name) else fn.attr) in ('__import__', 'import_module') and ch.args \
                        and isinstance(ch.args[0], ast.Constant) and ch.args[0].value == 'store':
                    nashli.append((funkciya, 'import-store-dinamicheski'))
            obojti(ch, f)
    obojti(dr, '<modul>')
    return nashli


def test_k3_pryamoj_issue_claim_komplekta_tolko_v_dopustimyh_mestah():
    """Структура (все написания): `store.issue/claim` вызывается только там, где перед ним стоит проверка «можно ли»: resources.order/claim, poruchenie.vydat,
    ukazaniya.vypustit, стенды-имитаторы scenarii2 (цель «imitator»). Любое другое место — в том числе `import store as X`, `from store import issue`, getattr и
    динамический импорт — красный тест."""
    dopustimo = {('resources.py', 'order'), ('resources.py', 'claim'), ('poruchenie.py', 'vydat'), ('ukazaniya.py', 'vypustit')}
    chuzhie = []
    for imya in sorted(os.listdir(AD2)):
        if not imya.endswith('.py') or imya == 'scenarii2.py':
            continue
        for funkciya, kak in _vyzovy_komplekta(imya):
            if (imya, funkciya) not in dopustimo:
                chuzhie.append((imya, funkciya, kak))
    assert not chuzhie, chuzhie
    # сам детектор видит все написания (проверка на образцах)
    obrazec = ("import store as X\nfrom store import issue as iss, claim\nimport importlib\nZ = importlib.import_module('store')\n"
               "def a():\n    X.issue(1)\n    iss(2)\n    claim(3)\n    getattr(X, 'claim')\n    Z.issue(4)\n    __import__('store')\n")
    p = os.path.join(AD2, '_obrazec_k3.py')
    try:
        open(p, 'w', encoding='utf-8').write(obrazec)
        kak = sorted(k for _, k in _vyzovy_komplekta('_obrazec_k3.py'))
    finally:
        os.unlink(p)
    assert kak == sorted(['s.issue', 'issue', 'claim', 'getattr', 's.issue', 'import-store-dinamicheski', 'import-store-dinamicheski']), kak


# ---------- К4: граница очереди — момент поступления; «возврат» прежнего текста — в очереди; отпечаток не по 80 символам ----------

def test_k4_bez_arkhiva_ochered_vsya_a_staraya_data_slova_ne_vyvodit(c):
    slovo(c, COM, 7001, '2020-01-01T00:00:00.000Z')                                                      # слово со старой датой
    zap(c, slovo(c, COM, 7002, T(3)), 'namerenie', 'salad', osnovanie='первое событие')                   # прежняя граница — «самое раннее событие» — слово 7001 пропускала
    assert [w['mid'] for w in pv.neposmotrennye(c)] == [7001]                                            # теперь: нет архива — в очереди всё непомеченное
    arkhiv(c)
    assert not pv.neposmotrennye(c)
    slovo(c, COM, 7003, '2019-05-05T00:00:00.000Z')                                                      # пришло ПОСЛЕ границы, хотя дата слова старая
    assert [w['mid'] for w in pv.neposmotrennye(c)] == [7003]
    with pytest.raises(s.Conflict, match='один на базу'):
        arkhiv(c)


def test_k4_arkhiv_trebuet_zavershyonnyj_dozapisannyj_srez(tmp_path):
    db, b = baza(tmp_path)
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c0:
        sess = s.token(c0)[2]
        pisat(b / 'journal-common.jsonl', dict(MSG, id=7100, ts=T(0, 3)))                                # в журнале новое слово, а в базу срез не дозаписан
        manifest(b)
        with pytest.raises(s.Conflict, match='не дозаписан'):
            v.arkhiv_do_sreza(c0, str(b), 'архив', sessiya=sess)
    with s.tx(db) as c0:
        sess = s.token(c0)[2]
        (b / 'SHA256SUMS').unlink()
        with pytest.raises(s.Conflict, match='не завершён'):
            v.arkhiv_do_sreza(c0, str(b), 'архив', sessiya=sess)
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c0:
        sess = s.token(c0)[2]
        gr, n, podsk = v.arkhiv_do_sreza(c0, str(b), 'архив до среза: тест', sessiya=sess)
        assert n >= 1 and not pv.neposmotrennye(c0)
        with pytest.raises(s.Conflict, match='один на базу'):
            v.arkhiv_do_sreza(c0, str(b), 'ещё раз', sessiya=sess)


def _razreshenie_k6(c0):
    """Как `cep_k6`, но по слову 3805, принятому настоящим журналом (в базе нет слов вне журнала — сверка дозаписи их не видела бы)."""
    i = c0.execute('SELECT id FROM inbox WHERE bot=? AND mid=?', (COM, '3805')).fetchone()[0]
    gr = v.granica_arkhiva(c0)
    zap(c0, i, 'razreshenie', 'salad', summa=1000, valyuta='USD', cel='k6', osnovanie='цель к6',
        posle_arkhiva=bool(gr and c0.execute('SELECT rowid FROM inbox WHERE id=?', (i,)).fetchone()[0] <= gr[0]))     # слово до границы архива: после архива разрешение живёт только с флагом (аудит-5 п.1)
    zap(c0, None, 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=200, limit_obshchij=200, mashin=2), istochnik=DIREKTOR, na_moment=T(2),
        osnovanie='потолок директора на пробу (P-072)')


def test_k4_vozvrat_prezhnego_teksta_v_ocheredi_i_stop_platnogo(tmp_path):
    db, b = baza(tmp_path)
    nach = 'ж' * 80
    pisat(b / 'journal-common.jsonl', dict(MSG, id=900, ts=T(6, 9), nachalo=nach, dlina=100, sha='h1'), dict(MSG, id=900, ts=T(6, 8), nachalo=nach, dlina=140, sha='h2'),
          dict(MSG, id=3805, ts=T(5)))
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c0:
        arkhiv(c0)
        _razreshenie_k6(c0)
        kontrol_chistyj(c0)
        assert pv.mozhno(c0, 'salad', 'k6', 100, 'USD')['ok']
    pisat(b / 'journal-common.jsonl', dict(MSG, id=900, ts=T(0, 7), nachalo=nach, dlina=100, sha='h1'))   # вернулся прежний текст
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c0:
        kontrol_chistyj(c0)
        q = pv.neposmotrennye(c0)
        assert [w['vid'] for w in q] == ['vozvrat'], q
        r = pv.mozhno(c0, 'salad', 'k6', 100, 'USD')
        assert not r['ok'] and any('возврат' in x for x in r['prichiny']), r['prichiny']
        v.razobrat_vozvrat(c0, q[0]['id'], 'директор прочитал: действует новая редакция', sessiya=s.token(c0)[2])
        assert not pv.neposmotrennye(c0) and pv.mozhno(c0, 'salad', 'k6', 100, 'USD')['ok']


def test_k4_otpechatok_bez_sha_uchityvaet_vsyu_stroku_a_ne_80_znakov():
    a = dict(MSG, id=1, nachalo='ж' * 80, dlina=100)
    b = dict(a, dlina=140)                                                                               # то же начало, длина другая — это правка
    assert imp.otpechatok(a) != imp.otpechatok(b)
    assert imp.otpechatok(a) == imp.otpechatok(dict(a, ts='2030-01-01T00:00:00Z'))                       # время доставки — не содержание
    assert imp.otpechatok(dict(a, sha='h1')) != imp.otpechatok(dict(a, sha='h2'))
    assert dz.soderzhanie(__import__('json').dumps(a)) == imp.otpechatok(a)                              # дозапись и первичный импорт считают одинаково


# ---------- К5: стенд — запись с режимом и путём ----------

def test_k5_perenesyonnaya_baza_s_metkoj_ne_stend(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        pv.pometit_stend(c0)
        assert pv._stend(c0)
    kopiya = tmp_path / 'drugoe-mesto.sqlite'
    shutil.copyfile(db, kopiya)                                                                          # действующую базу с меткой унесли в другое место
    with s.tx(kopiya) as c1:
        assert not pv.metka_stenda(c1) and not pv._stend(c1)
        with pytest.raises(s.Conflict, match='не разрешено|нет ни одного слова'):
            pv.order(c1, t, job, ver, 'g1', 'tovar-1', 'salad', 1_000_000, cel='k6', external=0)         # платное проверяется как у боевой базы


def test_k5_metka_bez_rezhima_ili_bez_puti_ne_stend(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        inst = c0.execute('SELECT instance FROM project').fetchone()[0]
        s.audit(c0, 'ad2.stend', 'stend', 'stend', prichina='без режима', instance=inst, put=pv.put_bazy(c0))
        assert not pv._stend(c0)
        s.audit(c0, 'ad2.stend', 'stend2', 'stend', prichina='без пути', instance=inst, rezhim='shadow')
        assert not pv._stend(c0)
        s.audit(c0, 'ad2.stend', 'stend3', 'stend', prichina='чужой путь', instance=inst, rezhim='shadow', put='/tmp/drugoj/ad2.sqlite')
        assert not pv._stend(c0)
        pv.pometit_stend(c0)                                                                             # а честная метка — режим и путь записаны
        assert pv._stend(c0)


# ---------- В1: срез без записанного времени снятия ----------

def test_h1_srez_bez_vremeni_snyatiya_stop_i_kopiya_ne_molodeet(tmp_path):
    db, b = baza(tmp_path)
    pv.zavershit_srez(str(b))
    assert dz.vremya_snyatiya(b) is not None
    snyato = (SEJCHAS - timedelta(hours=3)).strftime('%Y-%m-%dT%H:%M:%SZ')
    (b / dz.SNYATO).write_text(snyato + '\n', encoding='utf-8')
    manifest(b)                                                                                          # манифест и имя папки — свежие, время снятия в SNYATO — три часа назад
    novaya = tmp_path / 'proizvolnoe-imya'
    shutil.copytree(b, novaya)                                                                           # копия: mtime новый, имя произвольное
    assert (SEJCHAS - dz.vremya_snyatiya(novaya)).total_seconds() > 170 * 60
    (novaya / dz.SNYATO).unlink()
    assert dz.vremya_snyatiya(novaya) is None                                                            # нет SNYATO — нет времени
    (novaya / dz.SNYATO).write_text('не время\n', encoding='utf-8')
    assert dz.vremya_snyatiya(novaya) is None
    dz.dozapis(db, b)
    with s.tx(db, True) as c0:
        why = pv.kontrol_prichiny(c0)
        assert why and any('старый' in x or 'без времени' in x for x in why), why


def test_h1_poslednyaya_zapis_kontrolya_bez_vremeni_stop(c):
    cep_k6(c)
    kontrol_chistyj(c)
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']
    s.audit(c, 'ad2.kontrol', 'srez-bez-vremeni', 'dozapis', srez='srez-bez-vremeni', snyato=None, zaversheno=True, prichina='', zhurnaly=[])    # более поздняя запись без времени
    r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
    assert not r['ok'] and any('без времени снятия' in x for x in r['prichiny']), r['prichiny']          # не «пропускается» в пользу более ранней со временем


# ---------- В2: оборванный хвост журнала — стоп платного ----------

def test_h2_oborvannyj_hvost_ostanavlivaet_platnoe(tmp_path):
    db, b = baza(tmp_path)
    pisat(b / 'journal-common.jsonl', dict(MSG, id=3805, ts=T(5)))
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c0:
        arkhiv(c0)
        _razreshenie_k6(c0)
    with open(b / 'journal-common.jsonl', 'a', encoding='utf-8') as f:
        f.write('{"t": "msg", "bot": "tg-remlab", "id": 72')                                              # недописанная строка
    manifest(b)
    dz.dozapis(db, b)
    with s.tx(db, True) as c0:
        r = pv.mozhno(c0, 'salad', 'k6', 100, 'USD')
        assert not r['ok'] and any('не дописана' in x for x in r['prichiny']), r['prichiny']


# ---------- В3: валюты не складываются ----------

def _evro_zakaz(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        c0.execute("INSERT INTO grants VALUES('g2','order','salad','owner',?,unixepoch()+3600,0,5)", (t[3],))
        r11.define(c0, t, 'ke', 'EUR', None, 'проба в евро')
        r11.bind(c0, t, 'g2', 'ke', ['tovar-e'], job, ver, new_trial=False, approved=['tovar-e'], preflight=True, not_worse=True, owner_ok=True, evidence='тест')
    return db, t, job, ver


def test_h3_potrachennoe_v_evro_ne_skladyvaetsya_s_zaprosom_v_dollarah(tmp_path):
    db, t, job, ver = _evro_zakaz(tmp_path)
    with s.tx(db) as c0:
        zap(c0, slovo(c0, COM, 3805, T(5)), 'razreshenie', 'salad', summa=1000, valyuta='EUR', cel='ke', osnovanie='разрешение в евро')
        kontrol_chistyj(c0)
        op = pv.order(c0, t, job, ver, 'g2', 'tovar-e', 'salad', 1_500_000, cel='ke', external=0)        # настоящая операция через пул в евро
        pv.claim(c0, t, op, external=0)
        s.reconcile(c0, op, 'salad', 'ext-e', 'confirmed', 'квитанция провайдера')
        r11.bill(c0, op, 'salad', 'schet-e', 1_200_000, 'EUR', 'счёт Salad в евро')
        assert pv.raskhod(c0, 'salad', 'ke', valyuta='EUR')[:2] == (120, 30)                              # в своей валюте считается
        zap(c0, slovo(c0, COM, 4100, T(1)), 'razreshenie', 'salad', summa=200, valyuta='USD', cel='ke', osnovanie='теперь в долларах: 2 долл.')
        pot, zar, neizv = pv.raskhod(c0, 'salad', 'ke', valyuta='USD')
        assert (pot, zar) == (0, 0) and neizv == 1                                                        # евро в долларовые центы не складывается
        r = pv.mozhno(c0, 'salad', 'ke', 50, 'USD')
        assert not r['ok'] and any('валют' in x for x in r['prichiny']), r['prichiny']                    # раньше: 120 + 30 + 50 = 200 ≤ 200 — «можно»


def test_h3_valyuta_ogranicheniya_i_obshchego_potolka(c):
    zap(c, slovo(c, COM, 3805, T(5)), 'razreshenie', 'salad', summa=1000, valyuta='USD', cel='k6', osnovanie='цель к6')
    zap(c, slovo(c, COM, 3950, T(1)), 'ogranichenie', 'salad', valyuta='EUR', cel='k6', usloviya=dict(limit_obshchij=200), osnovanie='общий потолок в евро')
    kontrol_chistyj(c)
    r = v.razresheno(c, 'salad', 'k6', 100, 'USD')
    assert not r['ok'] and any('валют' in x for x in r['prichiny']), r['prichiny']           # потолок только общий, но валюта проверяется и у него
    p = dict(ogranicheniya=[dict(cel='k6', usloviya=dict(limit_operacii=100), valyuta='USD'), dict(cel='k6', usloviya=dict(mashin=1), valyuta=None)])
    assert v.usloviya_celi(p, 'k6')['valyuta'] == 'USD'                                                  # ограничение «только машины» валюту не затирает
    p['ogranicheniya'].append(dict(cel='k6', usloviya=dict(limit_obshchij=5), valyuta='EUR'))
    assert v.usloviya_celi(p, 'k6').get('valyuta_konflikt')                                              # разные валюты потолков — конфликт, не сравнение


# ---------- В4: операция на проверке после временного стопа ----------

def test_h4_review_vozvrashchaetsya_i_rezerv_osvobozhdaetsya(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        cep_k6(c0)
        kontrol_chistyj(c0)
        op = pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 1_500_000, cel='k6', external=0)         # резерв 1,50 из 2
        assert pv.raskhod(c0, 'salad', 'k6')[1] == 150
        zap(c0, slovo(c0, COM, 4090, T(0, 5)), 'otmena', 'salad', cel='k6', osnovanie='стоп на время')
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('review',)
        assert pv.raskhod(c0, 'salad', 'k6') == (0, 0, 0) and pv.mashin_zanyato(c0, 'salad', 'k6') == 0   # на проверке резерв и машины не держатся
        zap(c0, slovo(c0, COM, 4091, T(0, 4)), 'razreshenie', 'salad', summa=1000, valyuta='USD', cel='k6', osnovanie='владелец вернул к6')      # стоп снят
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('cancelled',)  # из review комплект выпускает только в cancelled
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.plat.vozvrat' AND subject=?", (op,)).fetchone()[0] == 1
        assert r11.balance(c0, 'kp') == (0, 0, 0)                                                         # резерв пула освобождён
        with pytest.raises(s.Conflict, match='new approved attempt'):
            pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 1_500_000, cel='k6', external=0)           # заново — только новой попыткой (новый ключ)
        assert pv.order(c0, t, job, ver, 'g1', 'tovar-2', 'salad', 1_500_000, cel='k6', external=0)


# ---------- В5: исправленное слово про деньги снимает стоп штатно ----------

def test_h5_ispravlennoe_slovo_snimaet_stop_novym_resheniem(c):
    k1 = zap(c, slovo(c, COM, 3805, T(5)), 'razreshenie', 'salad', summa=1000, valyuta='USD', cel='k6', osnovanie='цель к6')
    zap(c, None, 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=200, limit_obshchij=200, mashin=2), istochnik=DIREKTOR, na_moment=T(2), osnovanie='потолок')
    kontrol_chistyj(c)
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']
    m2 = slovo(c, COM, 3805, T(2), rev=2)                                                                # владелец поправил слово
    r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
    assert not r['ok'] and any('переписано' in x for x in r['prichiny']), r['prichiny']
    zap(c, m2, 'razreshenie', 'salad', summa=200, valyuta='USD', cel='k6', zamenyaet=k1, osnovanie='исправлено: до 2 долл.')
    r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
    assert r['ok'], r['prichiny']                                                                        # новая редакция прочитана и записана — стоп снят
    assert not pv.mozhno(c, 'salad', 'k6', 300, 'USD')['ok']                                             # а действует уже исправленный потолок


def test_h5_pometka_ne_dengi_perepisannoe_razreshenie_ne_snimaet_a_novoe_reshenie_snimaet(c):
    zap(c, slovo(c, COM, 3805, T(5)), 'razreshenie', 'salad', summa=1000, valyuta='USD', cel='k6', osnovanie='цель к6')
    zap(c, None, 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=200, limit_obshchij=200), istochnik=DIREKTOR, na_moment=T(2), osnovanie='потолок')
    kontrol_chistyj(c)
    slovo(c, COM, 3805, T(2), rev=2)
    assert not pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']
    ne_dengi(c, COM, 3805, rev=2)                                                                        # «не деньги» признак «переписано» НЕ снимает (аудит-5 п.3): очередь разобрана, разрешение — нет
    r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
    assert not r['ok'] and any('переписано' in x for x in r['prichiny']), r['prichiny']
    zap(c, v.najti_slovo(c, f'{COM}/{CHAT}/3805/2'), 'razreshenie', 'salad', summa=1000, valyuta='USD', cel='k6', osnovanie='правка прочитана: решение прежнее')    # снимает только решение по новой редакции
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']


# ---------- В6: общий предел 50 — машины, не операции ----------

def test_h6_obshchij_predel_mashin(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        zap(c0, slovo(c0, COM, 3805, T(5)), 'razreshenie', 'salad', summa=100000, valyuta='USD', cel='k7', osnovanie='k7')
        kontrol_chistyj(c0)
        pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 100_000, cel='k7', external=0, mashin=30)     # 30 машин в одной операции: комплект видит «1 операция»
        with pytest.raises(s.Conflict, match='общий предел 50'):
            pv.order(c0, t, job, ver, 'g1', 'tovar-2', 'salad', 100_000, cel='k7', external=0, mashin=30)  # 30 + 30 > 50 — стоп, хотя операций две
        assert pv.order(c0, t, job, ver, 'g1', 'tovar-2', 'salad', 100_000, cel='k7', external=0, mashin=20)   # 30 + 20 = 50 — можно


# ---------- В17: CLI не подставляет сессию директора молча ----------

def test_h17_cli_bez_sessii_ne_pishet(tmp_path):
    db = tmp_path / 'k.sqlite'
    s.init(db)
    r = cli(db, 'zapisat', '--tip', 'namerenie', '--provajder', 'salad', '--osnovanie', 'х')
    assert r.returncode != 0 and 'sessiya' in r.stdout + r.stderr
    with s.tx(db, True) as c0:
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.vladelec'").fetchone()[0] == 0
    r = cli(db, 'arkhiv', str(tmp_path), '--osnovanie', 'х')
    assert r.returncode != 0 and 'sessiya' in r.stdout + r.stderr


# ---------- тесты 13 и 14: содержание и итоговое решение, а не число записей ----------

def test_13b_nesovmestimye_papki_ne_prohodyat_kontrol(tmp_path):
    """Две папки от одной базы с разными новыми словами (910 / 911) — несовместимы: принять обе нельзя. После приёма обеих по папке, которая принята раньше,
    контроль показывает расхождение (лишнее слово в базе), и платное стоит."""
    db, b = baza(tmp_path)
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    papki = []
    for i, mid in enumerate((910, 911)):
        p = tmp_path / f'k{i}'
        shutil.copytree(b, p)
        pisat(p / 'journal-common.jsonl', dict(MSG, id=mid, ts=T(0, 3 - i)))
        pv.zavershit_srez(str(p))
        papki.append(p)
    dz.dozapis(db, papki[0])
    with pytest.raises(s.Conflict, match='переписан или откачен'):
        dz.dozapis(db, papki[1])                                                                         # вторая — не продолжение принятой: обе принять нельзя
    with s.tx(db) as c0:
        mids = sorted(r[0] for r in c0.execute('SELECT mid FROM inbox WHERE mid IN (910,911)'))
        assert mids == ['910'] or mids == [910], mids                                                    # в базе только слова первой папки
        rows = dz.kontrol(c0, papki[1])
        kom = [r for r in rows if r['istochnik'] == 'D05c'][0]
        assert not kom.get('prefiks_ok', True) or kom['lishnie_v_baze'] >= 1 or kom['propuski'], kom    # а итоговая сверка по второй папке расхождение видит
