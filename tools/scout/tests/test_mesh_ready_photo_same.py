#!/usr/bin/env python3
"""Z4615 (Z4604, Z4602 В-1): фото магазина сменилось, а товар тот же вид → ревизия модели годна для НОВОГО фото — под рубильником (ВЫКЛ). Без базы и сети.

Проверяется ПОВЕДЕНИЕ, не строки: настоящий SQL `mesh_ready.ready_sql(... same=True)` выполняется на маленьком наборе строк (sqlite в памяти, `split_part`/`left` подставлены, `->>` → json_extract):
тот же вид → готов; другой цвет / другой товар → нет; сменилось ещё раз → нет; вердикт чужого товара / чужой пары → нет; ориентация не решена / ревизия в карантине / нет фото → нет;
рубильник выкл → как было (и SQL побайтно равен прежнему — golden-файл, снятый с origin/main до правки). Признаки `photo_same_judge.priznaki` — на синтетических кадрах.
Смысл условия на настоящих таблицах Postgres — `mesh_ready_photo_dbtest.py` (pakardev).

  python3 tools/scout/tests/test_mesh_ready_photo_same.py
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import tempfile

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))  # tools/scout — помощник временного
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_mesh_ready_photo_same')

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, SCOUT)

import mesh_bind as MB  # noqa: E402
import mesh_ready as MR  # noqa: E402
import photo_same_judge as J  # noqa: E402

bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  OK  ' if cond else '  FAIL ') + name + (f' — {extra}' if extra and not cond else ''), flush=True)
    bad += 0 if cond else 1


GOLD = json.load(open(os.path.join(HERE, 'golden-mesh-ready-sql.json'), encoding='utf-8'))

print('[1] рубильник ВЫКЛ — SQL побайтно прежний (golden снят с origin/main до правки)')
raw = json.load(open(os.path.join(SCOUT, 'rules', 'mesh-ready.json'), encoding='utf-8'))
ok('в репозитории рубильник выключен (включает директор)', raw['photo_same_verdict']['on'] is False and MR.photo_same_on() is False)
ok('ready_sql (спрос) = прежнему, явный same=False и по умолчанию', MR.ready_sql(False) == GOLD['ready_sql_demand'] and MR.ready_sql(False, same=False) == GOLD['ready_sql_demand'])
ok('ready_sql (product_photo_current) = прежнему', MR.ready_sql(True) == GOLD['ready_sql_photo'] and MR.ready_sql(True, same=False) == GOLD['ready_sql_photo'])
ok('ready_sql с двумя колонками = прежнему', MR.ready_sql(True, ('r.sku', 'c.source_sha')) == GOLD['ready_sql_cols'])
ok('revision_current_sql (планировщик) = прежнему, с версией и без', MR.revision_current_sql('d.sku', 'd.source_sha', 'v1') == GOLD['revision_current']
   and MR.revision_current_sql('p.sku', 'c.source_sha') == GOLD['revision_current_bez_pipeline'])
ok('инвариант stale (mesh_bind) = прежнему', MB.ready_invariant_sql() == GOLD['invariant'] and MB.ready_invariant_sql(False) == GOLD['invariant'])
ok('photo_match_sql при выкл возвращает условие без изменения', MR.photo_match_sql('X like Y', 'c.source_sha', False) == 'X like Y')
ok('ни одного упоминания таблицы вердиктов в SQL при выкл', MR.SAME_TABLE not in MR.ready_sql(True) and MR.SAME_TABLE not in MB.ready_invariant_sql())

print('[2] рубильник читается строго')
d = tempfile.mkdtemp(prefix='mrps-')


def rules_with(obj):
    p = os.path.join(d, 'mesh-ready.json')
    open(p, 'w', encoding='utf-8').write(obj if isinstance(obj, str) else json.dumps(obj))
    MR.RULES, MR._RULES = p, None
    return p


rules_with({'photo_same_verdict': {'on': True}})
ok('on=true → включено', MR.photo_same_on() is True and MR.SAME_TABLE in MR.ready_sql(True))
for чем, содержимое in (('строка "true"', {'photo_same_verdict': {'on': 'true'}}), ('число 1', {'photo_same_verdict': {'on': 1}}), ('нет поля', {}), ('блока нет', {'photo_current': {}}),
                        ('on=false', {'photo_same_verdict': {'on': False}}), ('битый файл', '{не json')):
    rules_with(содержимое)
    ok(f'{чем} → выключено', MR.photo_same_on() is False and MR.SAME_TABLE not in MR.ready_sql(True))
MR.RULES, MR._RULES = os.path.join(SCOUT, 'rules', 'mesh-ready.json'), None
ok('файла правил нет → выключено', (setattr(MR, 'RULES', os.path.join(d, 'net.json')), setattr(MR, '_RULES', None), MR.photo_same_on())[2] is False)
MR.RULES, MR._RULES = os.path.join(SCOUT, 'rules', 'mesh-ready.json'), None

print('[3] ВКЛ — условие в трёх местах одно и то же')
on_ready, on_inv = MR.ready_sql(True, same=True), MB.ready_invariant_sql(True)
cond = MR.photo_match_sql('BASE', 'c.source_sha', True)
ok('условие: прежнее ИЛИ вердикт same на пару хешей', cond == ("(BASE or exists (select 1 from photo_same_verdict v where v.sku = r.sku and v.verdict = 'same' "
                                                              "and v.old_sha16 = split_part(r.revision_key,'|',2) and v.new_sha = c.source_sha))"), cond)
ok('ready_sql несёт то же условие', cond.replace('BASE', "c.source_sha like split_part(r.revision_key, '|', 2) || '%'") in on_ready)
ok('инвариант stale несёт то же условие (без пробелов в split_part — его прежний текст)', cond.replace('BASE', "c.source_sha like split_part(r.revision_key,'|',2)||'%'") in on_inv)
rules_with({'photo_same_verdict': {'on': True}})
ok('планировщик (revision_current_sql) несёт его при рубильнике ВКЛ', "v.verdict = 'same'" in MR.revision_current_sql('d.sku', 'd.source_sha', 'v1')
   and "split_part(r.revision_key,'|',3) = 'v1'" in MR.revision_current_sql('d.sku', 'd.source_sha', 'v1'))
MR.RULES, MR._RULES = os.path.join(SCOUT, 'rules', 'mesh-ready.json'), None

print('[4] поведение настоящего SQL на маленьком наборе (sqlite в памяти)')
OLD = 'a' * 16            # хеш фото, по которому сделана модель (16 знаков в ключе ревизии)
NEW = 'b' * 64            # полный хеш нового фото
NEW2 = 'c' * 64           # фото сменилось ещё раз
CUR_OLD = OLD + 'f' * 48  # текущее фото = фото ревизии (обычный случай: префикс совпал)


def pg_to_sqlite(sql: str) -> str:
    return re.sub(r"(\w+\.\w+)->>'(\w+)'", r"json_extract(\1,'$.\2')", sql)


def stend(товары):
    """товары: [(sku, текущий_хеш, статус_ревизии, ориентация, вердикты[(old, new, verdict)], origin)] → (connection, ...)."""
    con = sqlite3.connect(':memory:')
    con.create_function('split_part', 3, lambda s, sep, n: (s or '').split(sep)[n - 1] if len((s or '').split(sep)) >= n else '')
    con.create_function('left', 2, lambda s, n: (s or '')[:n])
    con.executescript("""create table asset_revisions (sku text, revision_key text, status text, origin text, glb_sha text);
      create table product_photo_current (sku text, source_sha text);
      create table mesh_demand (sku text, source_sha text);
      create table orientation_state (revision_key text, status text, resolution text);
      create table photo_same_verdict (sku text, old_sha16 text, new_sha text, verdict text);""")
    for sku, cur, rst, ori, vers, origin in товары:
        con.execute('insert into asset_revisions values (?,?,?,?,?)', (sku, f'{sku}|{OLD}|v1', rst, origin, 'g' * 16))
        if cur is not None:
            con.execute('insert into product_photo_current values (?,?)', (sku, cur))
            con.execute('insert into mesh_demand values (?,?)', (sku, cur))
        if ori:
            con.execute('insert into orientation_state values (?,?,?)', (f'{sku}|x|v1', ori, json.dumps({'glb_sha': 'g' * 64})))
        for o, n, v in vers:
            con.execute('insert into photo_same_verdict values (?,?,?,?)', (sku, o, n, v))
    return con


def gotovy(con, same, photo_current=True):
    return {r[0] for r in con.execute(pg_to_sqlite(MR.ready_sql(photo_current, same=same)))}


SAME = [(OLD, NEW, 'same')]
TOV = [
    ('t:obychnyj', CUR_OLD, 'accepted', 'auto_resolved', [], 'salad-pilot'),            # фото не менялось — как всегда
    ('t:tot_zhe', NEW, 'accepted', 'auto_resolved', SAME, 'salad-pilot'),              # фото сменилось, вердикт same
    ('t:generated', NEW, 'generated', 'human_resolved', SAME, 'salad-pilot'),          # generated тоже годна
    ('t:cvet', NEW, 'accepted', 'auto_resolved', [(OLD, NEW, 'colour')], 'salad-pilot'),
    ('t:drugoj', NEW, 'accepted', 'auto_resolved', [(OLD, NEW, 'other')], 'salad-pilot'),
    ('t:snova', NEW2, 'accepted', 'auto_resolved', SAME, 'salad-pilot'),                # фото сменилось ещё раз: вердикт на NEW, а не на NEW2
    ('t:chuzhaya_para', NEW, 'accepted', 'auto_resolved', [('d' * 16, NEW, 'same')], 'salad-pilot'),   # вердикт на другое старое фото
    ('t:bez_verdikta', NEW, 'accepted', 'auto_resolved', [], 'salad-pilot'),
    ('t:orientaciya', NEW, 'accepted', 'review_pending', SAME, 'salad-pilot'),          # ориентация не решена — вердикт её не обходит
    ('t:orient_netu', NEW, 'accepted', None, SAME, 'salad-pilot'),
    ('t:karantin', NEW, 'quarantine', 'auto_resolved', SAME, 'salad-pilot'),
    ('t:otkaz', NEW, 'owner_reject', 'auto_resolved', SAME, 'salad-pilot'),
    ('t:legacy', NEW, 'accepted', 'auto_resolved', SAME, 'legacy-local'),
    ('t:net_foto', None, 'accepted', 'auto_resolved', SAME, 'salad-pilot'),             # нет строки текущего фото (404/не захешировано) — как было
    ('t:pustoe_foto', '', 'accepted', 'auto_resolved', SAME, 'salad-pilot'),
]
con = stend(TOV)
vkl, vykl = gotovy(con, True), gotovy(con, False)
ok('ВКЛ: готовы обычный и «тот же вид» (accepted и generated), больше никто', vkl == {'t:obychnyj', 't:tot_zhe', 't:generated'}, str(sorted(vkl)))
ok('ВЫКЛ на тех же строках: только обычный (вердикты не читаются)', vykl == {'t:obychnyj'}, str(sorted(vykl)))
ok('ВКЛ никого не потерял против ВЫКЛ (только добавляет)', vykl <= vkl)
ok('«другой цвет» и «другой товар» — не готовы даже при ВКЛ (нужна перекраска / новая модель)', not ({'t:cvet', 't:drugoj'} & vkl))
ok('сменилось ещё раз — вердикт на прошлую пару не действует', 't:snova' not in vkl)
ok('вердикт на другое старое фото не действует', 't:chuzhaya_para' not in vkl)
ok('ориентацию, карантин, отказ владельца, legacy и отсутствие фото вердикт не обходит', not ({'t:orientaciya', 't:orient_netu', 't:karantin', 't:otkaz', 't:legacy', 't:net_foto', 't:pustoe_foto'} & vkl))
ok('прежний путь (mesh_demand) ведёт себя так же', gotovy(con, True, photo_current=False) == vkl and gotovy(con, False, photo_current=False) == vykl)
ok('вердикт другого товара не действует', gotovy(stend([('t:a', NEW, 'accepted', 'auto_resolved', [], 'salad-pilot')] + [('t:b', NEW, 'accepted', 'auto_resolved', SAME, 'salad-pilot')]), True) == {'t:b'})
ok('сухой счёт: таблица подменяется на VALUES (без записи в базу)',
   MR.SAME_TABLE not in MR.ready_sql(True, same=True, same_table="(select 'x' sku, 'y' old_sha16, 'z' new_sha, 'same' verdict)") and "select 'x' sku" in MR.ready_sql(True, same=True, same_table="(select 'x' sku, 'y' old_sha16, 'z' new_sha, 'same' verdict)"))

print('[5] вердикт по признакам: границы и пороги из файла правил')
P = J.porogi()
ok('пороги читаются из правил репозитория', (P['de_same_max'], P['ncc_min'], P['iou_same_min'], P['rezhim']) == (5.0, 0.9, 0.8, 'ostorozhno'), str(P))
ok('пороги: мусор в правилах → умолчания, а не «всё можно»', J.porogi({'photo_same_verdict': {'de_same_max': 'много', 'ncc_min': True, 'rezhim': 'x'}}) == J.DEFAULT)
ok('пороги: свои числа из правил подхватываются', J.porogi({'photo_same_verdict': {'de_same_max': 3, 'rezhim': 'obychno'}})['de_same_max'] == 3.0 and J.porogi({'photo_same_verdict': {'rezhim': 'obychno'}})['rezhim'] == 'obychno')
v = lambda de, ncc, iou, p=P, asp=0.99: J.verdikt({'de': de, 'ncc': ncc, 'iou': iou, 'aspekt': asp}, p)[0]  # noqa: E731
ok('та же картинка → same', v(0.5, 0.99, 0.98) == 'same')
ok('ΔE ровно на пороге 5 → не same (строго меньше)', v(5.0, 0.99, 0.98) is None and v(4.99, 0.99, 0.98) == 'same')
ok('корреляция ровно 0,9 → same; 0,899 → нет', v(1, 0.9, 0.98) == 'same' and v(1, 0.899, 0.98) is None)
ok('цвет тот же, а силуэт 0,79 (< iou_same_min) → не same', v(1, 0.99, 0.79) is None and v(1, 0.99, 0.80) == 'same')
ok('форма та же, цвет другой → colour (пометка «нужна перекраска»)', v(40, 0.8, 0.95) == 'colour' and 'перекраска' in J.verdikt({'de': 40, 'ncc': 0.8, 'iou': 0.95}, P)[1])
ok('силуэт другой → other; граница 0,7 — не other', v(30, 0.3, 0.5) == 'other' and v(30, 0.3, 0.7) is None)
ok('пограничное (ΔE 8) — вердикта нет, ждёт глаза', v(8, 0.95, 0.95) is None and 'глаза' in J.verdikt({'de': 8, 'ncc': 0.95, 'iou': 0.95}, P)[1])
ok('нет предмета на фото → вердикта нет', J.verdikt({'de': None, 'ncc': 0.5, 'iou': 0.0}, P)[0] is None)
PO = dict(P, rezhim='obychno')
ok('режим «обычно»: ΔE 8 → same, ΔE 12 → уже не same; ncc не нужна', v(8, 0.2, 0.98, PO) == 'same' and v(12, 0.99, 0.98, PO) != 'same')
ok('отношение сторон 0,84 → не same, 0,85 → same (вытянутое против квадратного)', v(1, 0.99, 0.98, P, 0.84) is None and v(1, 0.99, 0.98, P, 0.85) == 'same')
ok('отношения сторон нет в признаках → не same (закрыто)', J.verdikt({'de': 1, 'ncc': 0.99, 'iou': 0.98}, P)[0] is None)

print('[6] признаки по настоящим картинкам (синтетика)')
from PIL import Image, ImageDraw  # noqa: E402


def divan(w=90, h=50, cvet=(150, 60, 50), fon=(255, 255, 255), ten=False, vyrez=False):
    im = Image.new('RGB', (400, 300), fon)
    dr = ImageDraw.Draw(im)
    x0, y0 = (400 - w * 3) // 2, (300 - h * 3) // 2
    dr.rectangle((x0, y0, x0 + w * 3, y0 + h * 3), fill=cvet)
    dr.rectangle((x0 + 20, y0 + 20, x0 + w * 3 - 20, y0 + 60), fill=tuple(max(0, c - 25) for c in cvet))   # спинка — рисунок для корреляции
    if vyrez:   # «стул»: та же рамка, но снизу посередине вырез на две трети высоты — силуэт другой
        dr.rectangle((x0 + 50, y0 + 45, x0 + w * 3 - 50, y0 + h * 3), fill=fon)
    if ten:
        dr.rectangle((x0, y0 + h * 3, x0 + w * 3, y0 + h * 3 + 6), fill=(225, 225, 225))
    return im


base = divan()
pr = J.priznaki(base, divan())
ok('тот же кадр: ΔE 0, корреляция 1, силуэт 1 → same', pr['de'] == 0.0 and pr['ncc'] > 0.999 and pr['iou'] > 0.999 and J.verdikt(pr, P)[0] == 'same', str(pr))
pr = J.priznaki(base, divan(ten=True))
ok('та же картинка с тенью под диваном → same (магазин добавил тень)', J.verdikt(pr, P)[0] == 'same', str(pr))
pr = J.priznaki(base, divan(cvet=(147, 62, 52)))
ok('чуть другой оттенок (пережатие) → same', J.verdikt(pr, P)[0] == 'same', str(pr))
pr = J.priznaki(base, divan(cvet=(40, 70, 160)))
ok('тот же диван другого цвета → colour, не same', J.verdikt(pr, P)[0] == 'colour' and pr['de'] > 30, str(pr))
pr = J.priznaki(base, divan(w=30, h=90))
ok('вытянутое вместо широкого (то же по цвету) → не same: силуэт по рамке одинаков, отношение сторон нет', J.verdikt(pr, P)[0] is None and pr['iou'] > 0.95 and pr['aspekt'] < 0.85, str(pr))
pr = J.priznaki(base, divan(vyrez=True))
ok('другой силуэт (вырез) → other, не same', J.verdikt(pr, P)[0] == 'other' and pr['iou'] < 0.7, str(pr))
pr = J.priznaki(base, Image.new('RGB', (400, 300), (255, 255, 255)))
ok('на новом фото нет предмета (белый лист) → ΔE нет, вердикта нет', pr['de'] is None and J.verdikt(pr, P)[0] is None, str(pr))
pr = J.priznaki(base.convert('RGBA'), divan())
ok('картинка с прозрачностью читается (белый фон подложен)', J.verdikt(pr, P)[0] == 'same', str(pr))

print('[7] текст записи (скрипт в базу не пишет)')
txt = J.sql_vstavka([{'sku': "t:o'brien", 'old_sha16': OLD, 'new_sha': NEW, 'verdict': 'same', 'de': 1.0, 'ncc': 0.99, 'iou': 0.98, 'why': "цвет 'тот же'"}])
ok('begin/commit и вставка в photo_same_verdict', txt.startswith('begin;') and txt.rstrip().endswith('commit;') and 'insert into photo_same_verdict' in txt)
ok('кавычки экранированы', "'t:o''brien'" in txt and "'цвет ''тот же'''" in txt)
ok('вердикт человека не перезаписывается, код — обновляет', "where photo_same_verdict.judged_by = 'code'" in txt and "'code'" in txt)
ok('пустой набор — пустая транзакция', J.sql_vstavka([]) == 'begin;\ncommit;\n')
src = open(os.path.join(SCOUT, 'photo_same_judge.py'), encoding='utf-8').read()
ok('модуль в базу и в сеть не ходит (ни subprocess, ни docker, ни requests/urllib)', 'subprocess' not in src and 'docker' not in src and 'import requests' not in src and 'urllib' not in src)

print('[8] таблица в каноне db/init')
init = open(os.path.join(SCOUT, '..', '..', 'db', 'init', '107-photo-same-verdict.sql'), encoding='utf-8').read()
ok('таблица с тем же именем, что читает mesh_ready, и ключом пары хешей', f'create table if not exists {MR.SAME_TABLE}' in init and 'primary key (sku, old_sha16, new_sha)' in init)
ok('три вердикта и автор в ограничениях', "verdict in ('same', 'colour', 'other')" in init and "judged_by in ('code', 'human')" in init)
ok('идемпотентно (if not exists); drop только в комментарии об откате', 'if not exists' in init and all(ln.startswith('--') for ln in init.splitlines() if 'drop ' in ln))

print('test_mesh_ready_photo_same: ' + ('FAIL' if bad else 'OK'))
sys.exit(1 if bad else 0)
