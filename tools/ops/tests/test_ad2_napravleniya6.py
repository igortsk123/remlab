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
    zz = [zad(1, 40, '1', 'делаем раз'), zad(2, 100, '1'), zad(3, 10, '5', 'делаем три'), zad(4, 20, ''), zad(8, 70, '1', 'делаем восемь'), zad(9, 90, '1', 'делаем девять')]
    t = n6.stroki(zz, ШЕСТЬ, lambda ids: '👷 ' + ','.join(ids))
    zagl = [x for x in t if x[:1].isdigit()]
    assert [x.split('.')[0] for x in zagl] == ['1', '2', '3', '4', '5', '6']
    assert zagl[0] == '1. ИИ директор — 75% · принято 1 из 4'                                           # (40+100+70+90)/4 = 75
    assert zagl[1] == '2. покраска моделей — задач пока нет' and zagl[5] == '6. Azure контроль расходов — задач пока нет'
    assert 'Делаем: Z9 делаем девять; Z8 делаем восемь … ещё 1.' in t                                    # две открытые, ближайшая к концу первой
    assert '👷 Z1,Z2,Z8,Z9' in t and t[-1].startswith('Без направления: Z4 (1 шт.)')


def test_все_принято():
    t = n6.stroki([zad(1, 100, '3')], ШЕСТЬ, lambda ids: '👷')
    assert '3. ЛК — 100% · принято 1 из 1' in t and 'Всё принято.' in t


def test_простои_строки():
    assert n6.prostoi([]) == ['Простоев нет']
    assert n6.prostoi([('router', 'c6', 'свободен без задачи', 12), ('pakardev', 'r4', 'лимит', None)]) == [
        'Простои с причиной:', '• router · c6 — свободен без задачи 12 мин', '• pakardev · r4 — лимит']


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


# ── 5. сквозь базу: режим, шапка, общий % ────────────────────────────────────────────────────────────────────────────────────────
def baza6(tmp_path, monkeypatch, rezhim='vkl', shapka=SHAPKA, napr=None, dop_rezhimy=None):
    d = sostav9()
    monkeypatch.setenv('AD2_SOSTAV', str(tmp_path / 'sostav.json'))
    (tmp_path / 'sostav.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'rezhimy.json'))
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
    assert any(x.startswith('Без направления: ') for x in t) and any('Готовность направлений' in x for x in t)   # общая готовность — как была
    assert '1. ИИ директор — 24% · принято 0 из 2' in t and '3. ЛК — задач пока нет' in t and '5. новый try — 24% · принято 0 из 2' in t    # раскладка по 9-му полю реестра дошла до выпуска
    assert t[i + 1:].count('Простои: нет свежих данных') == 1


def test_ten_по_умолчанию_выпуск_прежний(tmp_path, monkeypatch):
    t = tekst(baza6(tmp_path, monkeypatch, rezhim=None))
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
    """Сквозь обход рабочих: c6 свободен 7 минут, r4 на лимите — в выпуске «Простои с причиной» с минутами (workers_v2=vkl); без окон — «нет свежих данных».
    Порча: простои не передаются из dlya_svodki или из svodka_iz_bazy — красный."""
    from test_ad2_svobodnye import idle, prohod
    db = baza6(tmp_path, monkeypatch, dop_rezhimy={'workers_v2': 'vkl'})
    f = str(tmp_path / 'rabochie.sqlite')
    monkeypatch.setenv('AD2_RABOCHIE', f)
    monkeypatch.setattr(R, 'chitat_reestr', lambda ad2: [dict(id='Z5', gde='', pr=40)])
    okna = [idle('%1', 'c6', 's1'), idle('%2', 'r4', 's2', ekran=dict(dialog=False, limit=True, pusto=False, esc=False))]
    prohod(tmp_path, NOW - timedelta(minutes=7), okna, f=f)
    prohod(tmp_path, NOW - timedelta(minutes=1), okna, f=f)
    t = tekst(db)
    i = t.index('Простои с причиной:')
    assert '• router · c6 — свободен без задачи 7 мин' in t[i:] and '• router · r4 — лимит' in t[i:]
    assert not any(x.startswith('Простои: нет свежих данных') for x in t)
