"""AD2 · выпуск строго по 6 направлениям владельца (TG 5830/5841; `tools/direktor/ad2/napravleniya6.py`, план r6-ad2-napravleniya-plan.md).

Источник списка — шапка glavnye-zadachi.txt; раскладка — 9-е необязательное поле реестра zadachi.tsv; режим — пункт napravleniya6 (по умолчанию тень: текст прежний).
Запуск: `python -m pytest tools/ops/tests/test_ad2_napravleniya6.py -q -p no:cacheprovider`."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
from test_ad2_import import srez  # noqa: E402
from test_ad2_napravleniya import NOW  # noqa: E402
from test_ad2_napravleniya_vid import sostav9  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import napravleniya6 as n6  # noqa: E402
import progress  # noqa: E402
import rabochie as R  # noqa: E402
import reestr as rst  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

SHAPKA = ('# НАПРАВЛЕНИЯ сводки (владелец TG 5830, 26.12 11:45): 1 ИИ директор · 2 покраска моделей · 3 ЛК (партнёров и админа сервиса) · 4 API · '
          '5 новый try (= /try в новом механизме тест→прод; старый /try — по старой схеме, не ломать, TG 5833/5834) · 6 Azure контроль расходов. '
          'Стенд (тестовый сайт) — в «5 новый try»; копии прода — механика, в сводку только при поломке (TG 5835).')
ШЕСТЬ = [(1, 'ИИ директор'), (2, 'покраска моделей'), (3, 'ЛК'), (4, 'API'), (5, 'новый try'), (6, 'Azure контроль расходов')]


# ── 1. шапка: один источник списка ───────────────────────────────────────────────────────────────────────────────────────────────
def test_shapka_26_12_ровно_шесть_направлений():
    assert n6.spisok_iz_shapki('# Главные задачи\n' + SHAPKA + '\n1 · ПРАВКА ПЛАНА /try\n') == ШЕСТЬ        # скобки и пояснение про стенд и копии прода — не направления


@pytest.mark.parametrize('tekst, prichina', [
    ('# Главные задачи\n1 · план\n', 'нет строки'),
    ('# НАПРАВЛЕНИЯ сводки (х): 1 ИИ директор\n', 'меньше двух'),
    ('# НАПРАВЛЕНИЯ сводки (х): 1 ИИ · 3 ЛК · 4 API\n', 'не 1…N подряд'),
    ('# НАПРАВЛЕНИЯ сводки (х): 1 API · 2 api\n', 'повторяется'),
    ('# НАПРАВЛЕНИЯ сводки (х): 1 ИИ · директор · 3 API\n', 'не вида «N название»'),
    ('', 'нет строки'),
])
def test_shapka_сломана_отказ_с_причиной(tekst, prichina):
    with pytest.raises(n6.Oshibka, match=prichina):
        n6.spisok_iz_shapki(tekst)


# ── 2. реестр: 9-е поле ──────────────────────────────────────────────────────────────────────────────────────────────────────────
STR = 'Z5\tПроцесс\tсуть\t40\tр1\t5830\t-'


@pytest.mark.parametrize('line, dop, napr, polej', [
    (STR, None, None, 7), (STR + '\tчто делаем', 'что делаем', None, 8), (STR + '\tчто делаем\t5', 'что делаем', '5', 9), (STR + '\t\t5', '', '5', 9), (STR + '\tx\t', 'x', '', 9)])
def test_реестр_7_8_9_полей(line, dop, napr, polej):
    x = rst.stroka(line)
    assert (x['dop'], x['napr'], x['polej']) == (dop, napr, polej)
    assert polej == 9 or '\t'.join(rst.polya(x)) == line                                                # 7 и 8 полей — байт в байт
    assert rst.stroka('\t'.join(rst.polya(x)))['napr'] == napr                                          # 9-е не теряется при пересборке


def test_реестр_9_е_не_номер_ошибочная_строка_файл_цел():
    tekst = STR + '\tчто\tabc\nZ6\tП\tс\t10\tр\t1\t-\n'
    r = rst.razobrat(tekst)
    assert [x['vid'] for x in r] == ['oshibka', 'zadacha'] and 'направление не номер' in r[0]['prichina']
    with pytest.raises(rst.OshibkaStroki, match='от 7 до 9'):
        rst.stroka(STR + '\ta\t1\tлишнее')


def test_запись_процента_не_теряет_9_е_поле(tmp_path):
    """Скрипт записи % в реестр (progress.ZAPIS_NA_ALGOR): строка из 9 полей принимается и 9-е остаётся на месте (порча: `(7, 8)` вместо `(7, 8, 9)` — красный)."""
    import hashlib
    home = tmp_path / 'h'
    (home / '.local/share/remlab').mkdir(parents=True)
    f = home / '.local/share/remlab/zadachi.tsv'
    f.write_bytes(('# шапка\n' + STR + '\tчто делаем\t5\nZ6\tП\tс\t10\tр\t1\t-\n').encode())
    d = dict(sha=hashlib.sha256(f.read_bytes()).hexdigest(), pct={'Z5': 70, 'Z6': 20}, bylo={'Z5': 40, 'Z6': 10})
    r = subprocess.run([sys.executable, '-I', '-c', progress.ZAPIS_NA_ALGOR], input=json.dumps(d), capture_output=True, text=True, env={'HOME': str(home), 'PATH': os.environ['PATH']})
    assert r.stdout.startswith('ЗАПИСАНО') and 'не записаны' not in r.stdout, (r.stdout, r.stderr)
    out = f.read_text(encoding='utf-8').splitlines()
    assert out[1] == 'Z5\tПроцесс\tсуть\t70\tр1\t5830\t-\tчто делаем\t5' and out[2].split('\t')[3] == '20'


# ── 3. раскладка и блоки ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def zad(i, pr, napr='', chto=''):
    return dict(id=f'Z{i}', pr=pr, napr=napr, sut=f'суть {i}', chto=chto)


def test_раскладка_по_9_му_полю_и_без_направления():
    zz = [zad(1, 40, '1'), zad(2, 100, '1'), zad(3, 10, '5'), zad(4, 20, ''), zad(5, 30, '9'), zad(6, 100, ''), zad(7, 50, 'x')]
    po, bez = n6.raskladka(zz, ШЕСТЬ)
    assert [z['id'] for z in po[1]] == ['Z1', 'Z2'] and [z['id'] for z in po[5]] == ['Z3'] and po[2] == po[3] == po[4] == po[6] == []
    assert [z['id'] for z in bez] == ['Z4', 'Z5', 'Z7']                                                  # нет номера / номера нет в шапке; закрытая без номера не просится


def test_блоки_всегда_шесть_по_номерам_пустое_честно():
    """Коротко (владельцу, Astra 26.12): «N. Название» + «Делаем: …» + работники; без процентов, без «принято A из B», без номеров задач. Порча: проценты вернулись — красный."""
    zz = [zad(1, 40, '1', 'делаем раз'), zad(2, 100, '1'), zad(3, 10, '5', 'делаем три'), zad(4, 20, ''), zad(8, 70, '1', 'делаем восемь'), zad(9, 90, '1', 'делаем девять')]
    t = n6.stroki(zz, ШЕСТЬ, lambda ids: '👷 ' + ','.join(ids))
    zagl = [x for x in t if x[:1].isdigit()]
    assert [x.split('.')[0] for x in zagl] == ['1', '2', '3', '4', '5', '6']
    assert zagl[0] == '1. ИИ директор' and not any('%' in x or 'принято' in x for x in t)
    assert zagl[1] == '2. покраска моделей — задач пока нет' and zagl[5] == '6. Azure контроль расходов — задач пока нет'
    assert 'Делаем: делаем девять; делаем восемь … ещё 1.' in t                                          # две открытые, ближайшая к концу первой; номеров задач нет
    assert '👷 Z1,Z2,Z8,Z9' in t and t[-1].startswith('❗ Без направления') and 'Z4' in t[-1] and '1 шт.' in t[-1]


def test_подробно_для_директора_с_процентами_и_номерами():
    zz = [zad(1, 40, '1', 'делаем раз'), zad(2, 100, '1'), zad(8, 70, '1', 'делаем восемь'), zad(9, 90, '1', 'делаем девять')]
    t = n6.stroki(zz, ШЕСТЬ, lambda ids: '👷', podrobno=True)
    assert '1. ИИ директор — 75% · принято 1 из 4' in t                                                  # (40+100+70+90)/4 = 75
    assert 'Делаем: Z9 делаем девять; Z8 делаем восемь; Z1 делаем раз.' in t                             # /plan — все открытые, с номерами


def test_все_принято():
    t = n6.stroki([zad(1, 100, '3')], ШЕСТЬ, lambda ids: '👷')
    assert '3. ЛК' in t and 'Всё принято.' in t


def test_короткий_вид_не_длиннее_предела_иначе_по_одной_задаче():
    """6 направлений × (название, делаем, 👷) = 18 строк — укладывается с двумя задачами; лишняя строка («Без направления») выталкивает за предел — «Делаем» по одной (порча: сжатие не работает — красный)."""
    zz = [zad(i, 10 + i, str(1 + i % 6), f'дело {i}') for i in range(12)]
    t = n6.stroki(zz, ШЕСТЬ, lambda ids: '👷 x')
    assert len(t) == 18 and all(x.count(';') == 1 for x in t if x.startswith('Делаем'))
    t = n6.stroki(zz + [zad(40, 5, '', 'без номера')], ШЕСТЬ, lambda ids: '👷 x')
    assert all(';' not in x and '… ещё 1.' in x for x in t if x.startswith('Делаем')) and t[-1].startswith('❗ Без направления') and len(t) == 19


def test_простои_строки():
    assert n6.prostoi([]) == ['Заметных простоев не было']
    assert n6.prostoi([('router', 'c6', 'свободен без задачи', 12), ('pakardev', 'r4', 'лимит', None)]) == [
        '⏸ Потери:', '• c6 (router) — свободен без задачи 12 мин', '• r4 (pakardev) — лимит']


def test_вопрос_окна_без_ответа_директора_первой_строкой_потерь():
    """Владелец TG 5914: «❓ в хвосте окна без ответа директора > 10 мин» — строка потерь с окном и минутами, и не дважды в простоях. Порча: строки нет или порог не тот — красный."""
    vopr = [('router', 'c6', 14, 'Z5', '%1', 'x'), ('pakardev', 'r4', 12, None, '%2', 'y')]
    t = n6.prostoi([('router', 'c6', 'ждёт ответа директора', 14), ('router', 'c7', 'свободен без задачи', 30)], vopr)
    assert t == ['⏸ Потери:', '❓ Вопрос окна без ответа директора > 10 мин: c6 (router) 14 мин, r4 (pakardev) 12 мин', '• c7 (router) — свободен без задачи 30 мин']
    assert n6.prostoi([('router', 'c6', 'ждёт ответа директора', 14)], []) == ['Заметных простоев не было']                  # свежие данные есть, вопросов нет, дублем из простоев — тоже нет
    assert n6.prostoi([('router', 'c6', 'ждёт ответа директора', 20)], None) == ['⏸ Потери:', '• c6 (router) — ждёт ответа директора 20 мин']   # вопросы не считали — прежний путь
    assert n6.VOPROS_MIN == R.VOPROS_BEZ_OTVETA_MIN == 10


def test_вопрос_окна_из_снимка_рабочих_в_выпуске(tmp_path, monkeypatch):
    """Сквозь обход: c6 написал ❓ 13 минут назад и директор не отвечал, r4 — 7 минут назад: в выпуске только c6 (порог 10), с минутами."""
    from test_ad2_svobodnye import idle, prohod
    from test_ad2_z76_rabochie import zap
    db = baza6(tmp_path, monkeypatch, dop_rezhimy={'workers_v2': 'vkl'})
    f = str(tmp_path / 'rabochie.sqlite')
    monkeypatch.setenv('AD2_RABOCHIE', f)
    monkeypatch.setattr(R, 'chitat_reestr', lambda ad2: [dict(id='Z5', gde='', pr=40)])

    def iso(m):
        return (NOW - timedelta(minutes=m)).strftime('%Y-%m-%dT%H:%M:%SZ')
    okna = [idle('%1', 'c6', 's1', zapis=zap(poruch=[(iso(60), 'brif', 'Z5', [])], vvod_ts=iso(60), otvet_ts=iso(13), otvet_vopros=True)),
            idle('%2', 'r4', 's2', zapis=zap(poruch=[(iso(60), 'brif', 'Z5', [])], vvod_ts=iso(60), otvet_ts=iso(7), otvet_vopros=True))]
    prohod(tmp_path, NOW - timedelta(minutes=1), okna, f=f)
    t = tekst(db)
    i = t.index('⏸ Потери:')
    assert t[i + 1].startswith('❓ Вопрос окна без ответа директора > 10 мин: c6 (router) 1') and 'r4' not in t[i + 1]


def test_простои_владельцу_порог_три_строки_мелочь_суммой():
    sp = [('router', 'c6', 'свободен без задачи', 9), ('router', 'c7', 'свободен без задачи', 30), ('router', 'c8', 'ждёт ответа директора', 14),
          ('router', 'r3', 'ждёт ответа директора', 20), ('router', 'r4', 'свободен без задачи', 11), ('router', 'r5', 'свободен без задачи', 25),
          ('router', 'r6', 'ждёт ввода, задача Z5', None), ('router', 'r7', 'свободен без задачи (меньше 5 мин)', None)]
    t = n6.prostoi(sp)
    assert t[:4] == ['⏸ Потери:', '• c7 (router) — свободен без задачи 30 мин', '• r5 (router) — свободен без задачи 25 мин', '• r3 (router) — ждёт ответа директора 20 мин']
    assert t[4] == 'и ещё 5 мелких' and len(t) == 5                                                      # r4 (11 мин, четвёртый над порогом) + c6, c8 (ниже порога) + r6, r7 (простой не доказан)
    assert n6.prostoi([('router', 'c6', 'свободен без задачи', 9)]) == ['Заметных простоев не было (мелких: 1)']
    assert n6.prostoi([('router', 'c6', 'причина не определена', None)]) == ['⏸ Потери:', '• c6 (router) — причина не определена']        # честно: не спрятано



# ── 4. «простои с причиной» из окон рабочих ──────────────────────────────────────────────────────────────────────────────────────
def v(okno, sost, zad=None, zhdyot_s=None, mashina='router'):
    return dict(mashina=mashina, okno=okno, sostoyanie=sost, zadacha=zad, zhdyot_s=zhdyot_s)


def test_prostoi_okon_prichiny():
    now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    ved = [v('c6', 'zhdyot'), v('rab2', 'zhdyot', 'Z77'), v('r3', 'zhdyot', zhdyot_s=(now - timedelta(minutes=8)).isoformat()), v('r4', 'limit'), v('r5', 'zanyat', 'Z1'),
           v('r7', 'pusto'), v('c7', 'ne_vidno'), v('sovetnik-remlab', 'zhdyot'), v('c8', 'uzel')]
    sp = [dict(rabochij='router · c6', minut=12, otkryt=True), dict(rabochij='router · r9', minut=3, otkryt=False)]
    out = {o: (p, mn) for _, o, p, mn in R.prostoi_okon(ved, now, sp)}
    assert out['c6'] == ('свободен без задачи', 12) and out['rab2'] == ('ждёт ввода, задача Z77', None) and out['r3'] == ('ждёт ответа директора', 8)
    assert out['r4'] == ('лимит', None) and out['r7'][0] == 'свободен без задачи (меньше 5 мин)'
    assert 'r5' not in out and 'sovetnik-remlab' not in out and 'c8' not in out                          # в ходе, чужое окно, машина не видна — не простой


def test_prostoi_okon_zakrytyj_epizod_mezhdu_vypuskami():
    """Простой, закончившийся между выпусками (Astra п.3): закрытый эпизод за последние 35 мин попадает с минутами; старый, или окно сейчас уже в списке — нет. Порча: закрытые игнорируются — красный."""
    now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    ved = [v('c6', 'zanyat', 'Z1')]
    sp = [dict(rabochij='router · c6', minut=18, otkryt=False, zakryto=(now - timedelta(minutes=10)).isoformat()),
          dict(rabochij='router · c7', minut=40, otkryt=False, zakryto=(now - timedelta(minutes=50)).isoformat())]
    assert R.prostoi_okon(ved, now, sp) == [('router', 'c6', 'был свободен без задачи, уже занят', 18)]
    ved2 = [v('c6', 'zhdyot')]
    assert [x[2] for x in R.prostoi_okon(ved2, now, sp)] == ['свободен без задачи (меньше 5 мин)']       # окно свободно сейчас — один раз, не дважды


# ── 5. сквозь базу: режим, шапка, общий % ────────────────────────────────────────────────────────────────────────────────────────
def baza6(tmp_path, monkeypatch, rezhim='vkl', shapka=SHAPKA, napr=None, dop_rezhimy=None):
    d = sostav9()
    monkeypatch.setenv('AD2_SOSTAV', str(tmp_path / 'sostav.json'))
    (tmp_path / 'sostav.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'rezhimy.json'))
    if rezhim != "net":                                                                  # "net" — файла режимов нет вовсе: умолчания кода
        (tmp_path / 'rezhimy.json').write_text(json.dumps(dict(({'napravleniya6': rezhim} if rezhim else {}), **(dop_rezhimy or {}))), encoding='utf-8')
    vhod = srez(tmp_path / 'vhod')
    (vhod / 'zadachi-pokazano.txt').write_text('', encoding='utf-8')
    (vhod / 'glavnye-zadachi.txt').write_text((shapka + '\n' if shapka else '') + '# Формат: x\n1 · ПРАВКА ПЛАНА /try\n', encoding='utf-8')
    napr = napr if napr is not None else {'Z76': '1', 'Z96': '1', 'Z54': '2', 'Z60': '2', 'Z119': '4', 'Z120': '5', 'Z114': '5', 'Z113': '6'}
    ids = [e['z'] for n in d['napravleniya'] for e in n['etapy']]
    (vhod / 'zadachi.tsv').write_text(''.join(
        f'{z}\tПотом\tсуть {z}\t{20 + (i * 7) % 70}\tр{i % 6}\t100\t-\tчто делаем по {z} простыми словами' + (f'\t{napr[z]}' if z in napr else '') + '\n' for i, z in enumerate(ids)), encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    nab.sobrat(db, NOW, koren=str(tmp_path / 'dom'), okna={'algor': [], 'pakardev': []})
    return db


def tekst(db, shablon=True, md=False):
    with s.tx(db, True) as c:
        return sv.kratkaya_iz_bazy(c, NOW, md=md, shablon=shablon)


@pytest.fixture(autouse=True)
def bez_seti(monkeypatch):
    monkeypatch.setenv('AD2_BEZ_SETI', '1')


def test_vkl_выпуск_по_шести_вместо_d1_d6(tmp_path, monkeypatch):
    t = tekst(baza6(tmp_path, monkeypatch))
    i = t.index('Детально:')
    zagl = [x for x in t[i:] if x[:1].isdigit() and '. ' in x[:3]]
    assert [x.split('. ')[1].split(' — ')[0] for x in zagl] == [nz for _, nz in ШЕСТЬ]                  # ровно эти шесть, по номерам
    assert not any('/try надёжность' in x or 'Правка плана' in x or (x[:1].isdigit() and ' | ' in x) for x in t)      # старые направления состава («N. Название | P%») не показываются
    assert any(x.startswith('❗ Без направления') for x in t) and any('Готовность направлений' in x for x in t)   # общая готовность — как была
    assert '1. ИИ директор' in t and '3. ЛК — задач пока нет' in t and '5. новый try' in t and not any('%' in x and x[:1].isdigit() for x in t)    # раскладка по 9-му полю реестра дошла до выпуска, процентов по направлениям нет
    assert t[i + 1:].count('Потери: нет свежих данных') == 1


def test_ten_явно_выпуск_прежний(tmp_path, monkeypatch):
    """Откат: vklyuchit napravleniya6 ten — текст владельцу как до 26.12."""
    t = tekst(baza6(tmp_path, monkeypatch, rezhim='ten'))
    assert not any(x.startswith('Без направления') or 'Простои' in x for x in t) and any(x.startswith('1. /try надёжность | ') for x in t)


def test_шапка_не_прочиталась_выпуск_прежний_и_честная_строка(tmp_path, monkeypatch):
    t = tekst(baza6(tmp_path, monkeypatch, shapka=''))
    assert any(x.startswith('❗ список направлений не прочитан: в шапке нет строки') for x in t)
    assert any(x.startswith('1. /try надёжность | ') for x in t) and not any(x.startswith('Без направления') for x in t)


def test_plan_все_открытые_и_как_считается(tmp_path, monkeypatch):
    p = tekst(baza6(tmp_path, monkeypatch), shablon='plan')
    assert any(x.startswith('Как считается готовность') for x in p) and any(x.startswith('1. ИИ директор — ') for x in p)
    assert not any(x.startswith('Без направления: ') and '…' in x for x in p)                            # /plan — полный список, без «… ещё»


def test_пределы_короткого_текста(tmp_path, monkeypatch):
    p = tekst(baza6(tmp_path, monkeypatch), md=True)
    assert len(p) <= sv.MAKS_STROK_SHABLON and sum(len(x) + 1 for x in p) <= sv.MAKS_ZNAKOV_SHABLON


def test_prostoi_s_prichinoj_v_vypuske_iz_okon_rabochih(tmp_path, monkeypatch):
    """Сквозь обход рабочих: c6 свободен 14 минут, r4 на лимите — в выпуске «Простои с причиной» с минутами (workers_v2=vkl); без окон — «нет свежих данных».
    Порча: простои не передаются из dlya_svodki или из svodka_iz_bazy — красный."""
    from test_ad2_svobodnye import idle, prohod
    db = baza6(tmp_path, monkeypatch, dop_rezhimy={'workers_v2': 'vkl'})
    f = str(tmp_path / 'rabochie.sqlite')
    monkeypatch.setenv('AD2_RABOCHIE', f)
    monkeypatch.setattr(R, 'chitat_reestr', lambda ad2: [dict(id='Z5', gde='', pr=40)])
    okna = [idle('%1', 'c6', 's1'), idle('%2', 'r4', 's2', ekran=dict(dialog=False, limit=True, pusto=False, esc=False))]
    prohod(tmp_path, NOW - timedelta(minutes=14), okna, f=f)
    prohod(tmp_path, NOW - timedelta(minutes=1), okna, f=f)
    t = tekst(db)
    i = t.index('⏸ Потери:')
    assert '• c6 (router) — свободен без задачи 14 мин' in t[i:] and '• r4 (router) — лимит' in t[i:]
    assert not any(x.startswith('Потери: нет свежих данных') for x in t)


def test_prostoi_tolko_po_svezhemu_snimku_10_min(tmp_path, monkeypatch):
    """Снимок рабочих 15 минут назад: работники (до 60 мин) в выпуске есть, простоев по нему не придумываем — «нет свежих данных». Порча: SVEZHO_PROSTOI_MIN = 60 — красный."""
    from test_ad2_svobodnye import idle, prohod
    db = baza6(tmp_path, monkeypatch, dop_rezhimy={'workers_v2': 'vkl'})
    f = str(tmp_path / 'rabochie.sqlite')
    monkeypatch.setenv('AD2_RABOCHIE', f)
    monkeypatch.setattr(R, 'chitat_reestr', lambda ad2: [dict(id='Z5', gde='', pr=40)])
    prohod(tmp_path, NOW - timedelta(minutes=15), [idle('%1', 'c6', 's1')], f=f)
    t = tekst(db)
    assert any(x.startswith('Потери: нет свежих данных') for x in t) and not any('⏸ Потери' in x for x in t)


@pytest.mark.parametrize('okna_idle', [False, True])
def test_по_умолчанию_без_файла_режимов_потери_не_пустые_при_свежих_окнах(tmp_path, monkeypatch, okna_idle):
    """Директор Z118: workers_v2 и napravleniya6 — vkl с коммитом, без записи в rezhimy.json. Свежий снимок окон (10 мин) → строка «Потери» есть, не «нет свежих данных»:
    все в ходе — «Заметных простоев не было», свободное окно 14 мин — «⏸ Потери:» с ним. Порча: PO_UMOLCHANIYU пуст — красный (выпуск прежний, строки нет)."""
    from test_ad2_svobodnye import busy, idle, prohod
    db = baza6(tmp_path, monkeypatch, rezhim='net')
    assert not os.path.exists(tmp_path / 'rezhimy.json')
    f = str(tmp_path / 'rabochie.sqlite')
    monkeypatch.setenv('AD2_RABOCHIE', f)
    monkeypatch.setattr(R, 'chitat_reestr', lambda ad2: [dict(id='Z5', gde='', pr=40)])
    okna = [busy('%1', 'c6', 's1'), idle('%2', 'r4', 's2') if okna_idle else busy('%2', 'r4', 's2')]
    prohod(tmp_path, NOW - timedelta(minutes=14), okna, f=f)
    prohod(tmp_path, NOW - timedelta(minutes=1), okna, f=f)
    t = tekst(db)
    assert not any('Потери: нет свежих данных' in x for x in t)
    if okna_idle:
        assert '• r4 (router) — свободен без задачи 14 мин' in t[t.index('⏸ Потери:'):]
    else:
        assert 'Заметных простоев не было' in t
