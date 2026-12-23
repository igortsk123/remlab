"""AD2 · доработка-4 по четвёртому разбору Astra (Z109, `T-20261221-audit17-etap1/astra-audit-4.md`, вердикт «нельзя»): по отрицательному тесту на каждый из 8 пунктов
(`brief-dorabotka-4.md`); имена — test_a4_<пункт>_…. Каждый тест, кроме отмеченных «охранных», красный на ea3daa001: подготовка данных идёт только СТАРЫМИ функциями
(`baza`, `pisat`, `dozapis`, `zap`, `slovo`, `order`, `claim`, `mozhno`, `v._zapisat_arkhiv`, `v.reshit`) — новых вспомогательных функций тесты не вызывают."""
import ast
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dorabotka import (podskazka, AD2, CHAT, COM, DIREKTOR, T, c, cep_k6, kontrol_chistyj, pv, slovo, stend_zakaza, zap)  # noqa: E402,F401
from test_ad2_dorabotka3 import _razreshenie_k6  # noqa: E402
from test_ad2_dva_zhurnala import MSG, baza, pisat  # noqa: E402
from test_ad2_poruchenie import mir1, shapka  # noqa: E402,F401  (фикстура)

import dozapis as dz  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import resources as r11  # noqa: E402
import store as s  # noqa: E402
import vladelec as v  # noqa: E402


# ---------- п.1 · К1: архив снимает только слова, НЕ похожие на деньги ----------

def test_a4_k1_slova_posle_razresheniya_ostayutsya_v_ocheredi_nezavisimo_ot_regulyarki(tmp_path):
    db, b = baza(tmp_path)
    pisat(b / 'journal-common.jsonl', dict(MSG, id=3805, ts=T(5)),
          dict(MSG, id=6300, ts=T(0, 10), nachalo='владелец: отмени Salad на к6, не платить'),            # нерешённая отмена ДО первого архива
          dict(MSG, id=6301, ts=T(0, 9), nachalo='ну ладно, посмотрим'))                                  # слово без денежных признаков
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c0:
        _razreshenie_k6(c0)
        kontrol_chistyj(c0)                                                                              # он же записывает первый архив: граница — всё, что уже в базе
        mids = [w['mid'] for w in pv.neposmotrennye(c0)]
        assert 6300 in mids and 6301 in mids, mids                                                       # аудит-5: любое слово ПОСЛЕ действующего разрешения (по времени) не разобрано — регулярка не решает
        r = pv.mozhno(c0, 'salad', 'k6', 100, 'USD')
        assert not r['ok'] and any('не разобрано' in x for x in r['prichiny']), r['prichiny']            # платное стоит
        m = v.najti_slovo(c0, f'{COM}/1/6300/1')
        v.razobrat(c0, m, 'прочитал: решение владельца учтено', sessiya=s.token(c0)[2], otpechatok=v.otpechatok_inbox(c0, m))
        assert 6300 not in [w['mid'] for w in pv.neposmotrennye(c0)]                                     # слово снимается только явным разбором с отпечатком
        assert not pv.mozhno(c0, 'salad', 'k6', 100, 'USD')['ok']                                        # 6301 всё ещё не прочитано


def test_a4_k1_pohozhee_slovo_snimaetsya_zapisyu_resheniya(tmp_path):
    db, b = baza(tmp_path)
    pisat(b / 'journal-common.jsonl', dict(MSG, id=3805, ts=T(5)), dict(MSG, id=6310, ts=T(0, 10), nachalo='закину 5 долл. на Salad'))
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c0:
        _razreshenie_k6(c0)
        kontrol_chistyj(c0)
        assert 6310 in [w['mid'] for w in pv.neposmotrennye(c0)]
        zap(c0, v.najti_slovo(c0, f'{COM}/1/6310/1'), 'popolnenie', 'salad', summa=500, valyuta='USD', osnovanie='слова владельца: пополнит 5 долл.')   # «деньги» — записью решения
        assert 6310 not in [w['mid'] for w in pv.neposmotrennye(c0)]


# ---------- п.2 · К3: текст с признаками платного при «ПЛАТНОЕ: нет» — стоп; платный текст без провайдера — стоп ----------

@pytest.mark.parametrize('tekst', ['Арендуй две машины за 5 долларов', 'снять сервер в аренду', 'запустить 3 машины', 'потратить $5', 'оплатить счёт'])
def test_a4_k3_net_s_platnym_tekstom_stop(c, tekst):
    podskazka(c, lambda: pv.proverit_platnoe(c, 'net', 'net', 'ПЛАТНОЕ: нет\n' + tekst + '\n'))


def test_a4_k3_net_s_chistym_tekstom_prohodit(c):
    assert pv.proverit_platnoe(c, 'net', 'net', 'ПЛАТНОЕ: нет\nсделать X = 2, прогнать тесты узко\n') is None       # сама строка «ПЛАТНОЕ: нет» признаком не считается


def test_a4_k3_platnyj_tekst_bez_provajdera_stop(c):
    cep_k6(c)
    kontrol_chistyj(c)
    zayavka = ('salad', 'k6', 100, 'USD')
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']                                                 # платное по словам владельца разрешено…
    podskazka(c, lambda: pv.proverit_platnoe(c, zayavka, zayavka, 'Арендуй две машины за 5 долларов'))                      # …а текст провайдера не называет — стоп


def test_a4_k3_poruchenie_i_ukazanie_s_platnym_tekstom(mir1, tmp_path):
    import poruchenie as p
    import ukazaniya as uk
    akt, dom, repo, z, mid, kw = mir1
    kw['brief'].write_text(shapka(z) + 'ПЛАТНОЕ: нет\nАрендуй две машины за 5 долларов\n', encoding='utf-8')
    p.otkryt(akt, z, 'dir-A', [mid], 'к')
    p.vydat(akt, z, 'dir-A', **kw)                                                                        # доработка-9: не блок — подсказка директору
    with s.tx(akt, True) as c0:
        assert c0.execute('SELECT count(*) FROM assignments').fetchone()[0] == 1
        assert f'бриф {z}: признак платного действия' in pv.stroki_podozrenij(c0)
    db = tmp_path / 'u.sqlite'
    s.init(db)
    with s.tx(db) as c0:
        op, otkaz = uk.vypustit(c0, 'k9', 'Z1', {'tekst': 'арендуй две машины за 5 долларов', 'platnoe': 'net'}, 'основание', '2030-01-01T00:00:00', platnoe='net')
        assert 'платное' not in (otkaz or ''), otkaz
        assert 'указание Z1: признак платного действия' in pv.stroki_podozrenij(c0)


def _ssylki_na_komplekt(put):
    """Каждое место, где модуль берёт `issue`/`claim` комплекта: вызов, присваивание функции переменной, передача как значения, getattr, динамический импорт store."""
    dr = ast.parse(open(put, encoding='utf-8').read())
    imena_store, imena_f = set(), {}
    for _ in range(2):                                                                                   # второй проход — присваивания модуля, стоящие в дереве раньше импорта
      for u in ast.walk(dr):
        if isinstance(u, ast.Import):
            imena_store |= {(a.asname or a.name) for a in u.names if a.name == 'store' or a.name.endswith('.store')}
        elif isinstance(u, ast.ImportFrom):
            for a in u.names:
                if u.module and (u.module == 'store' or u.module.endswith('.store')) and a.name in ('issue', 'claim', '*'):
                    imena_f[a.asname or a.name] = a.name
                elif a.name == 'store':
                    imena_store.add(a.asname or a.name)
        elif isinstance(u, ast.Assign) and isinstance(u.value, ast.Name) and u.value.id in imena_store:
            imena_store |= {t.id for t in u.targets if isinstance(t, ast.Name)}                             # аудит-5: «m = store; f = m.issue»
        elif isinstance(u, ast.Assign) and isinstance(u.value, ast.Call):
            f = u.value.func
            nazv = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ''
            if nazv in ('__import__', 'import_module') and u.value.args and isinstance(u.value.args[0], ast.Constant) and u.value.args[0].value == 'store':
                imena_store |= {t.id for t in u.targets if isinstance(t, ast.Name)}
    nashli = []

    def obojti(uzel, funkciya):
        for ch in ast.iter_child_nodes(uzel):
            f = ch.name if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) else funkciya
            if isinstance(ch, ast.Attribute) and ch.attr in ('issue', 'claim') and isinstance(ch.value, ast.Name) and ch.value.id in imena_store:
                nashli.append((funkciya, f's.{ch.attr}'))                                                  # и вызов, и «f = s.issue», и «g(s.claim)»
            elif isinstance(ch, ast.Name) and ch.id in imena_f and isinstance(ch.ctx, ast.Load):
                nashli.append((funkciya, imena_f[ch.id]))
            elif isinstance(ch, ast.Call) and isinstance(ch.func, ast.Name) and ch.func.id == 'getattr' and len(ch.args) >= 2 \
                    and isinstance(ch.args[1], ast.Constant) and ch.args[1].value in ('issue', 'claim'):
                nashli.append((funkciya, 'getattr'))
            elif isinstance(ch, ast.Call) and isinstance(ch.func, (ast.Name, ast.Attribute)) and (ch.func.id if isinstance(ch.func, ast.Name) else ch.func.attr) in ('__import__', 'import_module') \
                    and ch.args and isinstance(ch.args[0], ast.Constant) and ch.args[0].value == 'store':
                nashli.append((funkciya, 'import-store-dinamicheski'))
            obojti(ch, f)
    obojti(dr, '<modul>')
    return nashli


def test_a4_k3_komplekt_issue_claim_tolko_v_dopustimyh_mestah_vo_vseh_podkatalogah(tmp_path):
    """Обход ВСЕХ подкаталогов AD2 (не только верхнего уровня) и ссылок на функцию (присваивание). Определения самого store (`db/store.py`) и стенды-имитаторы scenarii2 — вне проверки."""
    dopustimo = {('resources.py', 'order'), ('resources.py', 'claim'), ('poruchenie.py', 'vydat'), ('ukazaniya.py', 'vypustit')}
    chuzhie = []
    for koren, papki, fajly in os.walk(AD2):
        papki[:] = [p for p in papki if p != '__pycache__']
        for imya in sorted(fajly):
            otn = os.path.relpath(os.path.join(koren, imya), AD2)
            if not imya.endswith('.py') or otn in ('scenarii2.py', os.path.join('db', 'store.py')):
                continue
            for funkciya, kak in _ssylki_na_komplekt(os.path.join(koren, imya)):
                if (otn, funkciya) not in dopustimo:
                    chuzhie.append((otn, funkciya, kak))
    assert not chuzhie, chuzhie
    obrazec = tmp_path / 'obrazec.py'                                                                    # детектор видит присваивание функции и передачу как значения
    obrazec.write_text("import store as X\nfrom store import issue as iss\ndef a():\n    f = X.issue\n    g(X.claim)\n    h = iss\nm = X\ndef b():\n    k = m.issue\n", encoding='utf-8')
    assert sorted(k for _, k in _ssylki_na_komplekt(str(obrazec))) == sorted(['s.issue', 's.claim', 'issue', 's.issue']), _ssylki_na_komplekt(str(obrazec))


# ---------- п.3 · К4: отпечаток правки одинаковой длины после 80-го знака ----------

def test_a4_k4_povtor_s_obrezannym_tekstom_idyot_v_proverku_i_platnoe_stoit(tmp_path):
    db, b = baza(tmp_path)
    nach = 'ж' * 80
    pisat(b / 'journal-common.jsonl', dict(MSG, id=900, ts=T(0, 9), nachalo=nach, dlina=100), dict(MSG, id=3805, ts=T(5)))
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c0:
        _razreshenie_k6(c0)
        kontrol_chistyj(c0)                                                                              # архив: всё, что уже в базе, — история
    pisat(b / 'journal-common.jsonl', dict(MSG, id=900, ts=T(0, 9), nachalo=nach, dlina=100))             # потом пришла строка: то же начало, та же длина — повтор или правка за 80-м знаком, неизвестно
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db) as c0:
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.proverit' AND json_extract(details,'$.kod')='nepolnyj_otpechatok'").fetchone()[0] == 1
        kontrol_chistyj(c0)
        q = pv.neposmotrennye(c0)
        assert any(w['vid'] == 'vozvrat' and w['mid'] == 900 for w in q), q
        r = pv.mozhno(c0, 'salad', 'k6', 100, 'USD')
        assert not r['ok'], r['prichiny']
        sub = next(w['id'] for w in q if w['vid'] == 'vozvrat')
        v.razobrat_vozvrat(c0, sub, 'директор прочитал слово: денег нет', sessiya=s.token(c0)[2])
        assert not [w for w in pv.neposmotrennye(c0) if w['vid'] == 'vozvrat']


def test_a4_k4_otpechatok_polnyj_tekst_i_neodinakovye_sha_pri_odinakovoj_dline():
    nach = 'ж' * 80
    assert imp.otpechatok(dict(MSG, nachalo=nach, dlina=100)).startswith('u')                            # текст обрезан, полного нет — отпечаток «неполный»
    assert not imp.otpechatok(dict(MSG, nachalo='коротко', dlina=7)).startswith('u')                     # весь текст виден — полный
    polnyj1, polnyj2 = 'ж' * 90 + 'А' * 10, 'ж' * 90 + 'Б' * 10                                          # одинаковая длина, правка после 80-го знака
    assert imp.otpechatok(dict(MSG, nachalo=nach, tekst=polnyj1)) != imp.otpechatok(dict(MSG, nachalo=nach, tekst=polnyj2))
    assert imp.otpechatok(dict(MSG, nachalo=nach, tekst=polnyj1)) == imp.otpechatok(dict(MSG, nachalo=nach, tekst=polnyj1, ts='2030-01-01T00:00:00Z'))
    assert imp.otpechatok(dict(MSG, nachalo=nach, dlina=100, sha='h1')) != imp.otpechatok(dict(MSG, nachalo=nach, dlina=100, sha='h2'))       # охранный: хеш и длина


def test_a4_k4_pravka_toj_zhe_dliny_s_sha_i_polnym_tekstom_novaya_redakciya(tmp_path):
    db, b = baza(tmp_path)
    nach = 'ж' * 80
    pisat(b / 'journal-common.jsonl', dict(MSG, id=910, ts=T(0, 9), nachalo=nach, dlina=100, sha='h1'), dict(MSG, id=910, ts=T(0, 9), nachalo=nach, dlina=100, sha='h2'),
          dict(MSG, id=911, ts=T(0, 8), nachalo=nach, tekst='ж' * 90 + 'А' * 10), dict(MSG, id=911, ts=T(0, 8), nachalo=nach, tekst='ж' * 90 + 'Б' * 10))
    pv.zavershit_srez(str(b))
    dz.dozapis(db, b)
    with s.tx(db, True) as c0:
        revs = {mid: [r[0] for r in c0.execute('SELECT rev FROM inbox WHERE mid=? AND bot=? ORDER BY rev', (str(mid), COM))] for mid in (910, 911)}
        assert revs == {910: [1, 2], 911: [1, 2]}, revs                                                  # правка одинаковой длины — вторая редакция, в очереди заново


# ---------- п.4 · К5: метка стенда действует, только если записанный режим == действующему project.mode ----------

def test_a4_k5_metka_s_drugim_rezhimom_ne_stend(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)                                                             # база действующая: project.mode = 'active'
    with s.tx(db) as c0:
        inst = c0.execute('SELECT instance FROM project').fetchone()[0]
        assert c0.execute('SELECT mode FROM project').fetchone()[0] == 'active'
        s.audit(c0, 'ad2.stend', 'stend-shadow', 'stend', prichina='метка поставлена на базе в другом режиме', instance=inst, rezhim='shadow', put=pv.put_bazy(c0))
        assert not pv._stend(c0)                                                                         # режим метки ≠ действующему — не стенд
        with pytest.raises(s.Conflict, match='не разрешено|нет ни одного слова'):
            pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 1_000_000, cel='k6', external=0)         # платное проверяется как на боевой


def test_a4_k5_metka_ne_perezhivyot_smenu_rezhima(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        pv.pometit_stend(c0)                                                                             # честная метка: режим и путь записаны
        assert pv._stend(c0)
        c0.execute("UPDATE project SET mode='draining'")                                                  # базу перевели дальше — метка больше не действует
        assert not pv._stend(c0)


# ---------- п.5 · review: резерв пула и машины освобождаются сразу ----------

def test_a4_review_srazu_osvobozhdaet_rezerv_pula_i_mesto(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        cep_k6(c0)
        kontrol_chistyj(c0)
        op = pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 1_500_000, cel='k6', external=0)
        assert r11.balance(c0, 'kp') == (0, 1_500_000, 0) and r11.capacity(c0, 0) == 1                   # пока в очереди — резерв и место заняты
        zap(c0, slovo(c0, COM, 4090, T(0, 5)), 'otmena', 'salad', cel='k6', osnovanie='стоп на время')
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('review',)
        assert r11.balance(c0, 'kp') == (0, 0, 0)                                                         # резерв пула — 0 сразу при переводе в review
        assert r11.capacity(c0, 0) == 0                                                                  # и место в парке не занято


# ---------- п.6 · общий предел 50 машин: внешние + внутренние вместе ----------

def test_a4_predel_50_vneshnie_plyus_vnutrennie(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        zap(c0, slovo(c0, COM, 3805, T(5)), 'razreshenie', 'salad', summa=100000, valyuta='USD', cel='k7', osnovanie='k7')
        kontrol_chistyj(c0)
        with pytest.raises(s.Conflict, match='общий предел 50'):
            pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 100_000, cel='k7', external=49, mashin=2)   # снаружи 49 + заказ 2 = 51
        op = pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 100_000, cel='k7', external=48, mashin=2)  # 48 + 2 = 50 — можно
        with pytest.raises(s.Conflict, match='общий предел 50'):
            pv.claim(c0, t, op, external=49)                                                             # в момент взятия внешний парк вырос до 49 — стоп
        pv.claim(c0, t, op, external=48)


def test_a4_predel_50_cli_vneshnie(tmp_path):
    db = tmp_path / 'p.sqlite'
    s.init(db)
    with s.tx(db) as c0:
        cep_k6(c0)
        kontrol_chistyj(c0)

    def cli(vneshnie):
        return subprocess.run([sys.executable, '-I', os.path.join(AD2, 'proverka.py'), str(db), 'salad', 'k6', '100', '--mashin', '2', '--vneshnie', str(vneshnie)],
                              capture_output=True, text=True, cwd=AD2)
    r = cli(49)
    assert r.returncode == 2 and 'общий предел 50' in r.stdout, r.stdout + r.stderr
    assert cli(48).returncode == 0


# ---------- п.7 · «переписано» снимает только решение по новой редакции того же класса ----------

def test_a4_perepisano_ne_snimaetsya_namereniem(c):
    k1 = zap(c, slovo(c, COM, 3805, T(5)), 'razreshenie', 'salad', summa=1000, valyuta='USD', cel='k6', osnovanie='цель к6')
    zap(c, None, 'ogranichenie', 'salad', valyuta='USD', cel='k6', usloviya=dict(limit_operacii=200, limit_obshchij=200, mashin=2), istochnik=DIREKTOR, na_moment=T(2), osnovanie='потолок')
    kontrol_chistyj(c)
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']
    m2 = slovo(c, COM, 3805, T(2), rev=2)                                                                # владелец поправил слово
    zap(c, m2, 'namerenie', 'salad', osnovanie='новая редакция прочитана как «намерение»')
    r = pv.mozhno(c, 'salad', 'k6', 100, 'USD')
    assert not r['ok'] and any('переписано' in x for x in r['prichiny']), r['prichiny']                  # намерение прежнее разрешение не подтверждает
    zap(c, m2, 'popolnenie', 'salad', summa=500, valyuta='USD', osnovanie='и пополнение — тоже не решение')
    assert not pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']
    zap(c, m2, 'razreshenie', 'salad', summa=200, valyuta='USD', cel='k6', zamenyaet=k1, osnovanie='разрешение по новой редакции: до 2 долл.')
    assert pv.mozhno(c, 'salad', 'k6', 100, 'USD')['ok']                                                 # решение того же типа по новой редакции — признак снят


# ---------- п.8 · денежное решение — только по ссылке с редакцией и отпечатком ----------

def test_a4_dengi_tolko_po_ssylke_s_redakciej_i_otpechatkom(c):
    sess = s.token(c)[2]
    slovo(c, COM, 3805, T(5))
    pol = dict(tip='razreshenie', provajder='salad', summa=1000, valyuta='USD', cel='k6', osnovanie='цель к6')
    for plokhaya in (f'{COM}/{CHAT}/3805', f'{COM}/{CHAT}/3805/1', f'{COM}/{CHAT}/3805/1@', f'{COM}/{CHAT}/3805@abc'):
        with pytest.raises(s.Conflict, match='отпечат'):
            v.zapisat_slovom(c, plokhaya, sessiya=sess, **dict(pol))
    with pytest.raises(s.Conflict, match='отпечаток'):
        v.zapisat_slovom(c, f'{COM}/{CHAT}/3805/1@чужой', sessiya=sess, **dict(pol))
    assert not c.execute("SELECT 1 FROM history WHERE kind='ad2.vladelec'").fetchone()                  # ничего не записано
    otp1 = v.otpechatok_inbox(c, v.najti_slovo(c, f'{COM}/{CHAT}/3805/1'))
    slovo(c, COM, 3805, T(2), rev=2)                                                                     # между чтением и записью слово поправили
    with pytest.raises(s.Conflict, match='отпечаток'):
        v.zapisat_slovom(c, f'{COM}/{CHAT}/3805/2@{otp1}', sessiya=sess, **dict(pol))                    # отпечаток старой редакции к новой не привязывается
    assert v.zapisat_slovom(c, f'{COM}/{CHAT}/3805/1@{otp1}', sessiya=sess, **dict(pol))                # точная редакция + её отпечаток — записано


def test_a4_dengi_cli_bez_otpechatka_otkaz(tmp_path):
    db = tmp_path / 'z.sqlite'
    s.init(db)
    with s.tx(db) as c0:
        slovo(c0, COM, 3805, T(5))
        sess = s.token(c0)[2]
    r = subprocess.run([sys.executable, '-I', os.path.join(AD2, 'vladelec.py'), str(db), 'zapisat', '--slovo', f'{COM}/{CHAT}/3805/1', '--tip', 'razreshenie', '--provajder', 'salad',
                        '--summa', '1000', '--valyuta', 'USD', '--cel', 'k6', '--osnovanie', 'х', '--sessiya', sess], capture_output=True, text=True, cwd=AD2)
    assert r.returncode != 0 and 'отпечат' in r.stdout + r.stderr, r.stdout + r.stderr
    with s.tx(db, True) as c0:
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.vladelec'").fetchone()[0] == 0
