"""Команда оператора «пересобрать готовые туры как есть» (`tools/floorplan/reissue.py`, T-20261110-05) против поддельного прода:
список младше N дней → исходник → сборка (поддельный сборщик) → публикация от той же версии; пропуски и отказы — строкой, тур не тронут."""
import hashlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
import reissue as RS  # noqa: E402
import worker as wk  # noqa: E402

TOKEN = 'T' * 32
A, B, C = 'A' * 22, 'B' * 22, 'C' * 22

FAKE_BUILD = r'''
import json, sys
jid, res, old, _, out = sys.argv[1:6]
b = json.load(open(old))
if b.get('refuse'):
    print(json.dumps({'refusal': 'no_core', 'detail': 'ядро'})); sys.exit(2)
if b.get('crash'):
    print('падаю'); sys.exit(1)
b['rev'] = 'new'
if b.get('drop_cams'):                       # шаг ракурсов сборки не уложился (WARN:trial_cams) — пары нет ни у кого
    for v in b.get('variants') or []:
        v['cams'] = []
if b.get('drop_tint'):                       # сборка стёрла подкраску у перенесённой мебели (21.12, bad335b9b)
    for v in b.get('variants') or []:
        for it in v.get('items') or []:
            it['sku'].pop('tint', None)
if b.get('podmena'):                         # сборка подменила товар перенесённой мебели (Z95 хвост)
    for v in b.get('variants') or []:
        for it in v.get('items') or []:
            it['sku']['msid'] = 'podmena'
if b.get('sdvig'):                           # ...или сдвинула место
    for v in b.get('variants') or []:
        for it in v.get('items') or []:
            it['x'] = 9.0
open(out, 'w').write(json.dumps(b))
print(json.dumps({'ok': True, 'kept_furniture': ['living'], 'kept_outcome': [], 'no_source': [], 'renamed_rooms': {}}))
'''


class Prod:
    def __init__(self):
        self.tours = {A: {'version': 3, 'bundle': json.dumps({'trial': {'job_id': A}})},
                      B: {'version': 1, 'bundle': json.dumps({'trial': {'job_id': B}, 'refuse': True})},
                      C: {'version': 2, 'bundle': json.dumps({'trial': {'job_id': C}, 'crash': True})}}
        self.busy, self.posts, self.stale = set(), [], set()
        self.results = {}                                    # сохранённый результат разбора тура (по умолчанию — пустой {'version': 1})


def handler(p: Prod):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get('Authorization') != f'Bearer {TOKEN}':
                return self.send(401, {'ok': False})
            if self.path == '/api/trial/worker/reissue?days=7':
                return self.send(200, {'ok': True, 'jobs': [{'id': j, 'version': t['version'], 'createdAt': 'x'} for j, t in p.tours.items()]})
            jid = self.path.rsplit('/', 1)[-1]
            if jid in p.busy:
                return self.send(409, {'ok': False, 'error': 'busy'})
            t = p.tours.get(jid)
            if not t:
                return self.send(404, {'ok': False, 'error': 'not_found'})
            return self.send(200, {'ok': True, 'jobId': jid, 'version': t['version'], 'result': p.results.get(jid, {'version': 1}), 'bundle': t['bundle']})

        def do_POST(self):
            b = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
            jid = self.path.rsplit('/', 1)[-1]
            p.posts.append((jid, b))
            if hashlib.sha256(b['bundle'].encode()).hexdigest() != b['sha256']:
                return self.send(422, {'ok': False, 'error': 'hash_mismatch'})
            if jid in p.stale or b['baseVersion'] != p.tours[jid]['version']:
                return self.send(409, {'ok': False, 'error': 'stale'})
            p.tours[jid] = {'version': p.tours[jid]['version'] + 1, 'bundle': b['bundle']}
            return self.send(200, {'ok': True, 'version': p.tours[jid]['version'], 'repeated': False, 'release': 'f' * 32, 'previous': 'e' * 32})
    return H


@pytest.fixture
def env(tmp_path):
    p = Prod()
    srv = ThreadingHTTPServer(('127.0.0.1', 0), handler(p))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    fake = tmp_path / 'fake_build.py'
    fake.write_text(FAKE_BUILD)
    cfg = wk.Cfg(url=f'http://127.0.0.1:{srv.server_address[1]}', token=TOKEN, base=tmp_path / 'trial', retry_s=0.01)
    yield p, cfg, [sys.executable, str(fake)]
    srv.shutdown()


def test_batch_publishes_built_and_reports_refusal_and_crash(env, capsys):
    p, cfg, cmd = env
    rc = RS.main(['--days', '7'], cfg=cfg, cmd=cmd)
    out = capsys.readouterr().out
    assert rc == 1                                                    # отказ и сбой — не тихо
    assert [j for j, _ in p.posts] == [A] and p.tours[A]['version'] == 4 and json.loads(p.tours[A]['bundle'])['rev'] == 'new'
    assert p.posts[0][1]['baseVersion'] == 3
    assert f'{A}: опубликован v3 → v4, витрина ffffffffffff; мебель прежняя в комнатах: living' in out
    assert f'{B}: отказ сборщика no_core — тур остался прежним' in out
    assert f'{C}: сбой — trial_reissue rc=1 · падаю (тур остался прежним)' in out
    rep = json.loads(next((cfg.base / 'reissue').iterdir()).joinpath('report.json').read_text())
    assert [r['status'] for r in rep] == ['published', 'refused', 'failed']


def test_every_tour_of_a_pass_lands_in_permanent_journal(env):
    """T-20261218-reissue-mebel (3): строка на каждый тур прохода — исход и причина — в постоянном журнале (раньше перевыпуск следа не оставлял)."""
    p, cfg, cmd = env
    RS.main(['--days', '7'], cfg=cfg, cmd=cmd)
    rows = [json.loads(x) for x in (cfg.base / RS.ZHURNAL).read_text(encoding='utf-8').splitlines()]
    assert [(r['id'], r['status']) for r in rows] == [(A, 'published'), (B, 'refused'), (C, 'failed')]
    assert rows[0]['from'] == 3 and rows[0]['version'] == 4 and rows[1]['why'] == 'no_core' and all(r['dry'] is False and r['t'] for r in rows)
    RS.main(['--job', A, '--dry-run'], cfg=cfg, cmd=cmd)
    last = json.loads((cfg.base / RS.ZHURNAL).read_text(encoding='utf-8').splitlines()[-1])
    assert last['id'] == A and last['dry'] is True


def _fon(cfg, jid, rooms):
    d = cfg.base / jid / 'a1-1'
    d.mkdir(parents=True)
    vs = [{'id': f'{r}-x', 'room_id': r, 'items': [{'role': 'диван'}]} for r in rooms]
    (d / 'bundle-2-v2-fon.json').write_text(json.dumps({'trial': {'job_id': jid}, 'variants': vs, 'rev': 'fon'}))


def test_old_bundle_takes_fon_only_when_it_has_more_furnished_rooms(env, capsys, tmp_path):
    """T-20261218-reissue-mebel: --old-bundle — прежняя версия из фон-бандла, если в нём комнат с мебелью больше, чем в живой; --jobs-file задаёт туры."""
    p, cfg, cmd = env
    p.tours[A] = {'version': 3, 'bundle': json.dumps({'trial': {'job_id': A}, 'variants': [{'id': 'l-x', 'room_id': 'living', 'items': [{'role': 'диван'}]}]})}
    _fon(cfg, A, ['living', 'kitchen-1', 'hall-1'])
    ids = tmp_path / 'ids.txt'
    ids.write_text(f'# сотня\n{A}\n')
    assert RS.main(['--jobs-file', str(ids), '--old-bundle', '--pause', '0.01'], cfg=cfg, cmd=cmd) == 0
    pub = json.loads(p.tours[A]['bundle'])
    assert {v['room_id'] for v in pub['variants']} == {'living', 'kitchen-1', 'hall-1'}
    assert 'прежняя — фон-бандл' in capsys.readouterr().out
    row = json.loads((cfg.base / RS.ZHURNAL).read_text(encoding='utf-8').splitlines()[-1])
    assert row['old_from'] == 'fon'
    # фон не богаче живой — берётся живая, как всегда
    p.tours[A] = {'version': 9, 'bundle': json.dumps({'trial': {'job_id': A}, 'variants': [{'id': f'{r}-x', 'room_id': r, 'items': [{'role': 'диван'}]} for r in ('living', 'kitchen-1', 'hall-1', 'b')]})}
    assert RS.main(['--job', A, '--old-bundle'], cfg=cfg, cmd=cmd) == 0
    assert len(json.loads(p.tours[A]['bundle'])['variants']) == 4
    assert json.loads((cfg.base / RS.ZHURNAL).read_text(encoding='utf-8').splitlines()[-1])['old_from'] == 'live'


def _tumba(tint=True, **extra):
    sku = {'msid': '15540_x', 'yaw': 0.0, 'fam': '1_rep', **({'tint': [1.079, 1.64, 1.32]} if tint else {})}
    return {'variants': [{'id': 'l-x', 'room_id': 'living', 'items': [{'role': 'тумба ТВ', 'x': 1, 'y': 2, 'rot': 0, 'sku': sku}]}], **extra}


def test_old_from_takes_named_version_and_keeps_tint(env, capsys, tmp_path):
    """Починка 21.12: --old-from — прежняя версия тура из названного файла (версия до порчи), а не живая без подкраски."""
    p, cfg, cmd = env
    p.tours[A] = {'version': 21, 'bundle': json.dumps({'trial': {'job_id': A}, **_tumba(tint=False)})}
    good = tmp_path / 'v20.json'
    good.write_text(json.dumps({'trial': {'job_id': A}, **_tumba()}))
    lst = tmp_path / 'spisok.tsv'
    lst.write_text(f'# порча с 02:59\njob\tfajl\n{A}\t{good}\n')
    assert RS.main(['--job', A, '--old-from', str(lst)], cfg=cfg, cmd=cmd) == 0
    pub = json.loads(p.tours[A]['bundle'])
    assert pub['variants'][0]['items'][0]['sku']['tint'] == [1.079, 1.64, 1.32] and p.posts[0][1]['baseVersion'] == 21
    assert json.loads((cfg.base / RS.ZHURNAL).read_text(encoding='utf-8').splitlines()[-1])['old_from'] == 'fajl'


def _dva_komnaty(sku_msid='15540_x'):
    """Живая версия: мебель в гостиной и в спальне. Прежняя из файла — только гостиная (в спальне мебели не было: сборщик её соберёт заново — пустой)."""
    def v(room, msid):
        return {'id': f'{room}-x', 'room_id': room, 'items': [{'role': 'тумба', 'x': 1, 'y': 2, 'rot': 0, 'sku': {'msid': msid, 'pid': 'p-' + msid}}]}
    return v('living', sku_msid), v('bedroom-1', 'krovat')


def test_old_from_zhivaya_mebel_drugoj_komnaty_ne_teryaetsya_molcha(env, capsys, tmp_path):
    """Z95 п.4: `--old-from` — прежняя версия из файла; мебель ЖИВОЙ версии в комнате, которой в файле нет, сборка не вернёт — тур не публикуется, причина названа."""
    p, cfg, cmd = env
    liv, bed = _dva_komnaty()
    p.tours[A] = {'version': 21, 'bundle': json.dumps({'trial': {'job_id': A}, 'variants': [liv, bed]})}
    old = tmp_path / 'v20.json'
    old.write_text(json.dumps({'trial': {'job_id': A}, 'variants': [liv]}))              # в файле — только гостиная (она и «перенесена»)
    lst = tmp_path / 'spisok.tsv'
    lst.write_text(f'job\tfajl\n{A}\t{old}\n')
    assert RS.main(['--job', A, '--old-from', str(lst)], cfg=cfg, cmd=cmd) == 1
    out = capsys.readouterr().out
    assert p.posts == [] and p.tours[A]['version'] == 21
    assert 'живая версия, bedroom-1/тумба: предмета нет' in out.replace('\n', ' ') or 'bedroom-1/тумба: предмета нет' in out
    row = json.loads((cfg.base / RS.ZHURNAL).read_text(encoding='utf-8').splitlines()[-1])
    assert row['status'] == 'refused' and row['why'] == 'mebel_izmenena' and row['old_from'] == 'fajl'


def test_old_from_vosstanovlenie_kak_est_prohodit_i_ulica_ne_schitaetsya(env, capsys, tmp_path):
    """Восстановление гостиной из файла (расхождение с живой — само восстановление) и уличная комната без мебели по правилу — не отказ."""
    p, cfg, cmd = env
    liv, bed = _dva_komnaty()
    liv_old = json.loads(json.dumps(liv))
    liv_old['items'][0]['sku'].update(tint=[1.0, 1.0, 1.0], fam='1_rep')                  # в файле у гостиной подкраска, в живой её нет
    p.tours[A] = {'version': 21, 'bundle': json.dumps({'trial': {'job_id': A}, 'variants': [liv, bed]})}
    old = tmp_path / 'v20.json'
    old.write_text(json.dumps({'trial': {'job_id': A}, 'variants': [liv_old], 'apartment_rooms': [{'id': 'bedroom-1', 'outdoor': True}]}))   # спальня помечена уличной
    lst = tmp_path / 'spisok.tsv'
    lst.write_text(f'job\tfajl\n{A}\t{old}\n')
    assert RS.main(['--job', A, '--old-from', str(lst)], cfg=cfg, cmd=cmd) == 0
    assert p.tours[A]['version'] == 22 and json.loads(p.tours[A]['bundle'])['variants'][0]['items'][0]['sku']['tint'] == [1.0, 1.0, 1.0]


def test_poteri_zhivoj_menyaet_tovar_v_komnate_vne_pereneseniya():
    liv, bed = _dva_komnaty()
    bed_new = json.loads(json.dumps(bed))
    bed_new['items'][0]['sku']['msid'] = 'drugaya'
    bad, n = RS.poteri_zhivoj({'variants': [liv, bed_new]}, {'variants': [liv, bed]}, {'kept_furniture': ['living']})
    assert n == 1 and bad == ['bedroom-1/тумба: msid krovat → drugaya']
    assert RS.poteri_zhivoj({'variants': [liv, bed_new]}, {'variants': [liv, bed]}, {'kept_furniture': ['living'], 'disowned': ['bedroom-1']}) == ([], 0)


def test_guard_stops_pass_when_carried_furniture_loses_tint(env, capsys):
    """Сторож прохода (директор 21.12 04:23): у перенесённого предмета пропала подкраска — тур не публикуется, проход стоп, WARN."""
    p, cfg, cmd = env
    p.tours = {A: {'version': 3, 'bundle': json.dumps({'trial': {'job_id': A}, **_tumba(drop_tint=True)})}, **{k: p.tours[k] for k in (B, C)}}
    rc = RS.main(['--days', '7'], cfg=cfg, cmd=cmd)
    out = capsys.readouterr().out
    assert rc == 1 and p.posts == [] and p.tours[A]['version'] == 3
    assert 'WARN:reissue: проход остановлен на туре ' + A in out and 'l-x/15540_x: tint' in out and 'не перевыпущено туров 2' in out
    rep = json.loads(next((cfg.base / 'reissue').iterdir()).joinpath('report.json').read_text())
    assert [(r['id'], r['why']) for r in rep] == [(A, 'sku_fields_lost')]
    # без потери (подкраски не было и в прежней) — сторож молчит
    assert RS.poteri_sku(_tumba(tint=False), _tumba(tint=False), ['living']) == []
    assert RS.poteri_sku(_tumba(tint=False), _tumba(), ['kitchen-1']) == []          # комната собрана заново — не перенос


def test_busy_stale_and_dry_run_leave_tour_alone(env, capsys):
    p, cfg, cmd = env
    p.busy.add(A)
    assert RS.main(['--job', A], cfg=cfg, cmd=cmd) == 0
    assert f'{A}: пропущен — busy: идёт пересборка агента (тур не тронут)' in capsys.readouterr().out and p.posts == []
    p.busy.clear()
    p.stale.add(A)
    assert RS.main(['--job', A], cfg=cfg, cmd=cmd) == 0 and p.tours[A]['version'] == 3
    assert 'пропущен — stale' in capsys.readouterr().out
    p.stale.clear()
    p.posts.clear()
    assert RS.main(['--job', A, '--dry-run'], cfg=cfg, cmd=cmd) == 0
    assert p.posts == [] and f'{A}: собран (без публикации)' in capsys.readouterr().out


def test_cards_batch_only_where_changed_and_unchanged_counted(env, capsys, monkeypatch):
    """`--cards batch` (автоперевыпуск, T-20261112-92): одна пачка карточек после прохода, только туры с новыми данными или
    витриной; «те же байты и та же витрина» — «без изменений», ни версии, ни карточек; `stale` — один повтор сразу."""
    p, cfg, cmd = env
    import cards as CD
    calls = []
    monkeypatch.setattr(CD, 'spawn', lambda jid, *a, **k: calls.append(jid) or True)
    cfg.cards = True
    del p.tours[B], p.tours[C]
    assert RS.main(['--days', '7', '--cards', 'batch'], cfg=cfg, cmd=cmd) == 0
    assert calls == [[A]]                                                    # пачкой, а не по туру
    out = capsys.readouterr().out
    assert 'итого туров 1: published 1' in out
    # тот же проход ещё раз: сборка даёт те же байты, сервер — repeated и та же витрина → «без изменений», без карточек
    calls.clear()
    monkeypatch.setattr(RS, 'one', lambda api, cfg, jid, run_dir, dry, cmd=None, cards='each': {
        'id': jid, 'status': 'published', 'from': 4, 'version': 4, 'repeated': True, 'release': 'f' * 32, 'previous': 'f' * 32,
        'unchanged': True, 'cards_need': False})
    assert RS.main(['--days', '7', '--cards', 'batch'], cfg=cfg, cmd=cmd) == 0 and calls == []
    out = capsys.readouterr().out
    assert f'{A}: без изменений (v4' in out and 'итого туров 1: unchanged 1' in out


def test_stale_retried_once(env, capsys, monkeypatch):
    p, cfg, cmd = env
    seq = [{'id': A, 'status': 'skipped', 'why': 'stale'}, {'id': A, 'status': 'published', 'from': 4, 'version': 5}]
    monkeypatch.setattr(RS, 'one', lambda *a, **k: seq.pop(0))
    assert RS.main(['--job', A], cfg=cfg, cmd=cmd) == 0 and seq == []
    out = capsys.readouterr().out
    assert 'версия сменилась, пока собирали — повтор' in out and f'{A}: опубликован v4 → v5' in out
    seq[:] = [{'id': A, 'status': 'skipped', 'why': 'stale'}, {'id': A, 'status': 'skipped', 'why': 'stale'}]
    assert RS.main(['--job', A], cfg=cfg, cmd=cmd) == 0 and seq == []           # второй stale — пропуск, не бесконечный круг


def test_hold_list_skips_tours_without_touching_them(env, capsys, tmp_path):
    """«держать» (T-20261112-92/5): id из файла — skipped/hold, тур не читается и не публикуется; «*» — все; нет файла — как обычно."""
    p, cfg, cmd = env
    hold = tmp_path / 'hold.txt'
    hold.write_text(f'# спальни в отказе\n{B}\n\n{C}  # сбоит\n')
    assert RS.main(['--days', '7', '--hold', str(hold)], cfg=cfg, cmd=cmd) == 0      # держим отказ и сбой — код 0
    out = capsys.readouterr().out
    assert [j for j, _ in p.posts] == [A]
    assert f'{B}: пропущен — hold: в списке «держать»' in out and f'{C}: пропущен — hold' in out
    hold.write_text('*\n')
    assert RS.main(['--days', '7', '--hold', str(hold)], cfg=cfg, cmd=cmd) == 0 and [j for j, _ in p.posts] == [A]
    rep = json.loads(sorted((cfg.base / 'reissue').iterdir())[-1].joinpath('report.json').read_text())
    assert {(r['status'], r['why']) for r in rep} == {('skipped', 'hold')}
    assert RS.hold_list(str(tmp_path / 'нет.txt')) == set() and RS.hold_list(None) == set()


def test_lost_cams_refused_tour_kept(env, capsys):
    """БЕЗ РАКУРСОВ НЕ ПЕРЕВЫПУСКАЕМ (T-20261113-17/2): новая сборка потеряла пару ракурсов у комнаты с мебелью — отказ `no_cams`,
    публикации нет, тур на прежней версии, проход — код 1 и строка оператору. Комната в отказе (мебели нет, пары нет и раньше) —
    не держит. Та же сборка с парами — публикуется."""
    p, cfg, cmd = env
    pair = [{'x': 1, 'y': 2}, {'x': 3, 'y': 4}]
    vs = [{'id': 'living-scandi', 'cams': pair, 'furniture_state': 'ready'},
          {'id': 'bedroom-1-scandi', 'cams': [], 'furniture_state': 'refused'}]
    del p.tours[B], p.tours[C]
    p.tours[A]['bundle'] = json.dumps({'trial': {'job_id': A}, 'variants': vs, 'drop_cams': True})
    assert RS.main(['--job', A], cfg=cfg, cmd=cmd) == 1
    out = capsys.readouterr().out
    assert p.posts == [] and p.tours[A]['version'] == 3
    assert f'{A}: отказ сборщика no_cams — тур остался прежним (нет ракурсов у 1: living-scandi' in out
    p.tours[A]['bundle'] = json.dumps({'trial': {'job_id': A}, 'variants': vs})
    assert RS.main(['--job', A], cfg=cfg, cmd=cmd) == 0 and [j for j, _ in p.posts] == [A] and p.tours[A]['version'] == 4


def test_priced_not_3d_refused_tour_kept(env, capsys, monkeypatch):
    """В ЦЕНЕ — ЗНАЧИТ В 3D (T-20261113-23): сторож витрины (`priced_vs_3d.guard`) против прежней версии нашёл НОВУЮ строку — отказ
    `priced_not_3d`, публикации нет, тур на прежней версии, код 1. Чисто — публикуется; сам сторож не сработал — публикуется с причиной."""
    p, cfg, cmd = env
    del p.tours[B], p.tours[C]
    seen = []
    row = {'variant': 'living-scandi', 'role': 'столик', 'name': 'ядро', 'reason': 'ядро: нет в 3D', 'rub': 0.0}
    monkeypatch.setattr(RS.priced_vs_3d, 'guard', lambda new, old: (seen.append(Path(old).name),
                                                                   {'ok': False, 'block': [row], 'report': [], 'error': ''})[1])
    assert RS.main(['--job', A], cfg=cfg, cmd=cmd) == 1
    out = capsys.readouterr().out
    assert p.posts == [] and p.tours[A]['version'] == 3 and seen == ['bundle-old.json']
    assert f'{A}: отказ сборщика priced_not_3d — тур остался прежним (в цене без 3D или без ядра 1: living-scandi столик' in out
    monkeypatch.setattr(RS.priced_vs_3d, 'guard', lambda new, old: {'ok': True, 'block': [], 'report': [], 'error': 'OSError: нет node'})
    assert RS.main(['--job', A], cfg=cfg, cmd=cmd) == 0 and [j for j, _ in p.posts] == [A] and p.tours[A]['version'] == 4


# ───────────────────────── доклейка осей стен старым турам (ответ 137, R-TRY-DOKLEIT-OSI) ─────────────────────────

LIV = [[0, 0], [5, 0], [5, 4], [1, 4], [0, 3]]            # м, косой угол
BED = [[5, 0], [9, 0], [9, 4], [5, 4]]


def plan_clean(shift=0.0):
    """plan-clean задания (метры): две комнаты, стены по рёбрам; `shift` — сдвиг стены и угла спальни (как после подтяжки Б)."""
    bed = [[x + (shift if x == 9 else 0), y] for x, y in BED]
    walls = [{'id': f'w{n}{i}', 'from': c[i], 'to': c[(i + 1) % len(c)], 'kind': 'exterior', 'thickness': 0.3}
             for n, c in enumerate((LIV, bed)) for i in range(len(c))]
    return {'units': 'm', 'levels': [{'id': 'L', 'walls': walls, 'openings': [],
                                      'rooms': [{'id': 'a', 'name': 'Гостиная', 'polygon': LIV}, {'id': 'b', 'name': 'Спальня', 'polygon': bed}]}]}


def result_of(plan, reader='etazhi'):
    """Сохранённый результат тура (как писал `plan_to_result` до А3: без `wallAxes`)."""
    src = RS.osi_iz_plana_dict(plan)
    panels = [{'id': pid, 'title': '', 'rooms': [{'id': rid, 'contour': c} for rid, c in s['rooms'].items()], 'walls': [], 'openings': []}
              for pid, s in src['panels'].items()]
    return {'version': 1, 'panels': panels, 'etazhi': {'reader': reader}}


def job_dir(base, jid, files):
    opus = base / jid / 'a1-000000' / 'etazhi' / 'run' / f'try-{jid[:16]}' / 'opus'
    opus.mkdir(parents=True)
    for name, plan in files.items():
        (opus / name).write_text(json.dumps(plan))
    return opus


def test_osi_from_plan_clean_before_podtyazhka_saved_and_reused(tmp_path):
    """Оси — из plan-clean ДО подтяжки (тур строился по нему): с ним комнаты сходятся все; найденное — на склад; папка задания убрана (уборка через сутки) —
    оси со склада, те же. Сверка ±1 см по id и контуру."""
    base = tmp_path / 'trial'
    res = result_of(plan_clean())
    opus = job_dir(base, A, {'plan-clean.do-podtyazhki.json': plan_clean(), 'plan-clean.json': plan_clean(shift=0.2)})
    osi, line = RS.osi_dlya_tura(base, A, res)
    assert osi['panels']['p0']['net'] == {} and len(osi['panels']['p0']['wallAxes']) == 9
    assert 'plan-clean.do-podtyazhki.json' in line and 'комнат сошлось 2, без осей 0' in line
    assert (base / RS.OSI_DIR / f'{A}.json').is_file()
    for f in opus.iterdir():
        f.unlink()
    osi2, line2 = RS.osi_dlya_tura(base, A, res)
    assert osi2 == osi and line2 == line


def test_osi_mismatched_room_no_plan_and_not_etazhi(tmp_path):
    """Контур не сошёлся — комната в `net` с причиной (ей тела стен не будет), прочие с осями; нет plan-clean — строка «нет plan-clean — оси не доклеены»
    (не ошибка); тур VLM или уже с осями — ничего."""
    base = tmp_path / 'trial'
    res = result_of(plan_clean())
    job_dir(base, A, {'plan-clean.json': plan_clean(shift=0.2)})                # только после подтяжки: спальня на 20 см шире
    osi, line = RS.osi_dlya_tura(base, A, res)
    assert list(osi['panels']['p0']['net']) == ['p0-r1'] and 'контур' in osi['panels']['p0']['net']['p0-r1'] and 'сошлось 1, без осей 1' in line
    assert RS.osi_dlya_tura(base, B, res) == (None, RS.OSI_NO_PLAN)
    assert RS.osi_dlya_tura(base, A, result_of(plan_clean(), reader='vlm')) == (None, None)
    res['panels'][0]['wallAxes'] = [{'a': [0, 0], 'b': [1, 0], 'ext': True}]
    assert RS.osi_dlya_tura(base, A, res) == (None, None)


def test_reissue_passes_osi_and_store_dropped_when_tour_gone(env, capsys):
    """Проход: туру Этажей без осей сборщик получает `--osi <файл>`, строка оператору — откуда оси; тура больше нет на сервере — его оси со склада убираются."""
    p, cfg, cmd = env
    del p.tours[B], p.tours[C]
    p.results[A] = result_of(plan_clean())
    job_dir(cfg.base, A, {'plan-clean.json': plan_clean()})
    assert RS.main(['--job', A, '--dry-run'], cfg=cfg, cmd=cmd) == 0
    out = capsys.readouterr().out
    runs = sorted((cfg.base / 'reissue').iterdir())
    assert (runs[-1] / A / 'osi.json').is_file() and 'оси стен из' in out and 'изменилось туров 1 из 1' in out
    assert (cfg.base / RS.OSI_DIR / f'{A}.json').is_file()
    del p.tours[A]
    RS.main(['--job', A, '--dry-run'], cfg=cfg, cmd=cmd)
    assert not (cfg.base / RS.OSI_DIR / f'{A}.json').exists()


def test_alarm_when_axes_glued_but_no_frame_changed(capsys):
    """УРОК 01.12: оси доклеены, косые комнаты есть, а кадр не сменился ни у одного тура — ТРЕВОГА (rc 1), не «ok»; сменился — строка без тревоги."""
    rows = [{'id': A, 'status': 'built', 'same_bytes': True, 'osi': {'paneli': ['p0'], 'kosyh': 2, 'novyj_kadr': []}},
            {'id': B, 'status': 'built', 'same_bytes': True, 'osi_line': RS.OSI_NO_PLAN}]
    assert RS.izmenilos(rows) is True
    out = capsys.readouterr().out
    assert 'изменилось туров 0 из 2' in out and 'без plan-clean 1' in out and 'ТРЕВОГА' in out
    rows[0].update(same_bytes=False, osi={'paneli': ['p0'], 'kosyh': 2, 'novyj_kadr': ['living']})
    assert RS.izmenilos(rows) is False
    assert 'кадр сменился 1' in capsys.readouterr().out
    assert RS.izmenilos([{'id': A, 'status': 'built', 'same_bytes': False}]) is False                   # осей не клеили — тревоги нет
    quiet = {'id': A, 'status': 'built', 'same_bytes': False, 'osi': {'paneli': ['p0'], 'kosyh': 1, 'kosyh_v_ture': 0, 'novyj_kadr': []}}
    assert RS.izmenilos([quiet]) is False                    # косая — служебная комната без показа (тур bWQn: «Комната 1» 140×160) — кадру меняться нечему


def test_without_token_or_target(env):
    p, cfg, cmd = env
    cfg.token = ''
    assert RS.main(['--job', A], cfg=cfg, cmd=cmd) == 2
    cfg.token = TOKEN
    with pytest.raises(SystemExit):
        RS.main([], cfg=cfg, cmd=cmd)


FAKE_OTVET = r'''
import json, sys
jid, res, plan, _, out = sys.argv[1:6]
p = json.load(open(plan))
if p.get('refuse'):
    print(json.dumps({'refusal': 'no_rooms', 'detail': 'ни одной комнаты'})); sys.exit(2)
open(out, 'w').write(json.dumps({'trial': {'job_id': jid}, 'mebel': p['mebel'], 'argv': sys.argv[6:], **({'variants': p['variants']} if 'variants' in p else {})}))
if p.get('zamena'):
    open(out + '.zamena.json', 'w').write(json.dumps(p['zamena']))
'''


def test_po_otvetu_builds_furniture_from_plan_then_reissues_it(env, tmp_path):
    """Z94: тур, собранный из наборов, показывал на 2D мебель, которой нет в 3D — `--po-otvetu` собирает мебель по плану нейросети, и именно эта
    версия идёт «прежней» в обычный перевыпуск; нет плана или отказ сборщика — тур не тронут."""
    p, cfg, cmd = env
    otvet = tmp_path / 'fake_otvet.py'
    otvet.write_text(FAKE_OTVET)
    ocmd, plans = [sys.executable, str(otvet)], {A: {'mebel': 'po-otvetu'}, B: {'refuse': True}}

    class Api(wk.Api):
        def call(self, method, path, body=None, **kw):
            if path.endswith('/plan'):
                jid = path.split('/')[-2]
                return (200, {'ok': True, 'plan': plans[jid]}) if jid in plans else (404, {'ok': False})
            return super().call(method, path, body, **kw)

    api = Api(cfg)
    run = tmp_path / 'run'
    r = RS.one(api, cfg, A, run, False, cmd, 'off', otvet=True, otvet_cmd=ocmd)
    assert r['status'] == 'published' and r['old_from'] == 'otvet'
    out = json.loads(p.tours[A]['bundle'])
    assert out['mebel'] == 'po-otvetu' and out['rev'] == 'new'        # собрано по ответу И прошло обычный перевыпуск
    assert out['argv'] == ['--old', str(run / A / 'bundle-live.json'), '--tovary-iz-zhivogo']      # Z94-хвост: сборщик видит живую версию и оставляет её товары
    r = RS.one(api, cfg, B, run, False, cmd, 'off', otvet=True, otvet_cmd=ocmd)
    assert (r['status'], r['why']) == ('refused', 'no_rooms')
    r = RS.one(api, cfg, C, run, False, cmd, 'off', otvet=True, otvet_cmd=ocmd)
    assert r['status'] == 'failed' and r['why'].startswith('no_plan')
    assert [j for j, _ in p.posts] == [A]


def test_po_otvetu_needs_named_tours(env):
    """Мебель тура меняется целиком — только по названным id, не проходом по дням (его зовёт автоперевыпуск после витрины)."""
    _, cfg, cmd = env
    with pytest.raises(SystemExit):
        RS.main(['--days', '7', '--po-otvetu'], cfg=cfg, cmd=cmd)



# --- Z95-хвост (21.12): общая сверка «перевыпуск не меняет в мебели ничего, кроме объявленного» -------------------------------------------------------
def _mebel(msid='15540_x', x=1.0, rot=0.0, tint=True, fam='1_rep', decor_x=10.0, pid='p1:aaa'):
    sku = {'msid': msid, 'pid': pid, 'yaw': 0.0, 'fam': fam, **({'tint': [1.0, 1.6, 1.3]} if tint else {})}
    return {'variants': [{'id': 'l-x', 'room_id': 'living', 'items': [{'role': 'тумба ТВ', 'x': x, 'y': 2, 'rot': rot, 'w': 100, 'd': 40, 'sku': sku}],
                          'decor': [{'role': 'люстра', 'place': {'x': decor_x, 'y': 5.0}, 'sku': {'name': 'Л'}}]}]}


def _sv(old, new, rooms=None, **kw):
    """Читается как «было, стало»: аргументы `izmeneniya_mebeli` — (новая, прежняя)."""
    return RS.izmeneniya_mebeli(new, old, rooms, **kw)


def test_sverka_mebeli_ne_menyaetsya_dopusk_i_krug():
    ok, n = _sv(_mebel(), _mebel(x=1.6, rot=0.4), ['living'])
    assert (ok, n) == ([], 2)                                                         # тумба и люстра сверены, 0,6 см — округление
    assert _sv(_mebel(rot=359.5), _mebel(rot=0.2), ['living'])[0] == []      # поворот — по кругу
    assert _sv(_mebel(), _mebel(), ['kitchen-1']) == ([], 0)         # комната собрана заново — не перенос


def test_sverka_mebeli_lovit_tovar_podkrasku_semyu_mesto_propazhu():
    bad = _sv(_mebel(), _mebel(msid='other', pid='p1:bbb'), ['living'])[0]
    assert any('msid 15540_x → other' in b for b in bad) and any('pid p1:aaa → p1:bbb' in b for b in bad) and bad[0].startswith('living/тумба ТВ')
    assert any('tint' in b for b in _sv(_mebel(), _mebel(tint=False), ['living'])[0])
    assert any('fam 1_rep → 1_other' in b for b in _sv(_mebel(), _mebel(fam='1_other'), ['living'])[0])
    assert any('место x 1.0 → 6.0' in b for b in _sv(_mebel(), _mebel(x=6.0), ['living'])[0])        # сдвиг ловится, а не «предмета не было»
    assert any('люстра: место x' in b for b in _sv(_mebel(), _mebel(decor_x=40.0), ['living'])[0])
    assert _sv(_mebel(), {'variants': [{'id': 'l-x', 'room_id': 'living', 'items': [], 'decor': []}]}, ['living'])[0] == \
        ['living/тумба ТВ: предмета нет', 'living/люстра: предмета нет']


def test_sverka_mebeli_po_otvetu_mesto_svobodno_tovar_net_objyavlennoe_mozhno():
    live, otv = _mebel(), _mebel(msid='other', pid='p1:bbb', x=50.0)
    assert not any('место' in b for b in _sv(live, otv, None, mesto=False, propazha=False)[0])        # место — по ответу нейросети
    assert _sv(live, otv, None, mesto=False, propazha=False)[0]                                      # а товар подменён — расхождение
    assert _sv(live, otv, None, mesto=False, propazha=False, objyavleno={('living', 'тумба ТВ')})[0] == []   # сборщик объявил замену


def _s_kartinami(*roli, pid='p1:k1'):
    return {'variants': [{'id': 'l-x', 'room_id': 'living', 'items': [],
                          'decor': [{'role': r, 'place': {'x': 1.0, 'y': 1.0}, 'sku': {'pid': pid if r == 'картина' else 'p1:k2'}} for r in roli] + [{'role': 'ваза', 'sku': {'pid': 'p1:v'}}]}]}


def test_sverka_zhivoj_kartina_ne_propadaet_molcha_ne_podmenyaetsya_vaza_mozhet():
    """Z94 (21.12): у fbpjveCa и e8a4ykoF «картина 2» живого тура пропала, «картина» сменилась — сверка живой версии (propazha=False) этого не видела."""
    live = _s_kartinami('картина', 'картина 2')
    kw = dict(mesto=False, propazha=False, kartiny=True)
    assert _sv(live, _s_kartinami('картина', 'картина 2'), None, **kw)[0] == []                                   # те же картины — чисто
    assert _sv(live, _s_kartinami('картина'), None, **kw)[0] == ['living/картина 2: предмета нет']              # картина 2 пропала
    assert any('картина: pid p1:k1 → p1:k9' in b for b in _sv(live, _s_kartinami('картина', 'картина 2', pid='p1:k9'), None, **kw)[0])   # картина сменилась
    assert _sv(live, _s_kartinami('картина'), None, objyavleno={('living', 'картина 2')}, **kw)[0] == []         # сборщик объявил «картина не встала»
    no_vaza = {'variants': [{'id': 'l-x', 'room_id': 'living', 'items': [], 'decor': [d for d in live['variants'][0]['decor'] if d['role'] != 'ваза']}]}
    assert _sv(live, no_vaza, None, **kw)[0] == []                                                                # прочий декор живой версии без картины пропасть может
    assert _sv(live, _s_kartinami('картина'), None, mesto=False, propazha=False)[0] == []                         # без kartiny — как было (проход по дням)


def test_sverka_mebeli_tur_s_podmenoj_ne_publikuetsya_ostalnye_idut(env, capsys):
    p, cfg, cmd = env
    p.tours[A] = {'version': 3, 'bundle': json.dumps({'trial': {'job_id': A}, **_mebel(), 'podmena': True})}
    rc = RS.main(['--days', '7'], cfg=cfg, cmd=cmd)
    out = capsys.readouterr().out
    assert rc == 1 and p.posts == [] and p.tours[A]['version'] == 3
    assert f'WARN:reissue: тур {A} не перевыпущен — перевыпуск изменил мебель' in out and 'living/тумба ТВ: msid 15540_x → podmena' in out
    assert f'{B}: отказ сборщика no_core' in out                                  # проход не остановлен: остальные туры разобраны
    p.tours[A] = {'version': 3, 'bundle': json.dumps({'trial': {'job_id': A}, **_mebel(), 'sdvig': True})}
    assert RS.main(['--job', A], cfg=cfg, cmd=cmd) == 1 and p.posts == [] and 'место x 1.0 → 9.0' in capsys.readouterr().out


def test_sverka_mebeli_chistyj_perevypusk_proxodit_i_schitaet(env, capsys):
    p, cfg, cmd = env
    p.tours[A] = {'version': 3, 'bundle': json.dumps({'trial': {'job_id': A}, **_mebel()})}
    assert RS.main(['--job', A], cfg=cfg, cmd=cmd) == 0 and len(p.posts) == 1
    assert json.loads((cfg.base / RS.ZHURNAL).read_text(encoding='utf-8').splitlines()[-1])['id'] == A


def test_sverka_mebeli_po_otvetu_zhivoj_tovar_i_obyavlennaya_zamena(env, tmp_path, capsys):
    """`--po-otvetu`: живая версия — эталон товара; собранное по ответу с другим товаром не уходит, а объявленная сборщиком замена проходит."""
    p, cfg, cmd = env
    otvet = tmp_path / 'fake_otvet.py'
    otvet.write_text(FAKE_OTVET)
    p.tours[A] = {'version': 3, 'bundle': json.dumps({'trial': {'job_id': A}, **_mebel()})}
    plans = {A: {'mebel': 'po-otvetu', 'variants': _mebel(msid='other', pid='p1:bbb', x=50.0)['variants']}}

    class Api(wk.Api):
        def call(self, method, path, body=None, **kw):
            if path.endswith('/plan'):
                return 200, {'ok': True, 'plan': plans[path.split('/')[-2]]}
            return super().call(method, path, body, **kw)

    r = RS.one(Api(cfg), cfg, A, tmp_path / 'run', False, cmd, 'off', otvet=True, otvet_cmd=[sys.executable, str(otvet)])
    assert (r['status'], r['why']) == ('refused', 'mebel_izmenena') and 'msid 15540_x → other' in r['detail'] and p.posts == []
    plans[A]['zamena'] = [{'room': 'living', 'role': 'тумба ТВ', 'pochemu': 'не подошёл'}]
    r = RS.one(Api(cfg), cfg, A, tmp_path / 'run', False, cmd, 'off', otvet=True, otvet_cmd=[sys.executable, str(otvet)])
    assert r['status'] == 'published' and json.loads(p.tours[A]['bundle'])['variants'][0]['items'][0]['x'] == 50.0         # место — по ответу, замена объявлена


def test_sverka_mebeli_poyavlenie_podkraski_ne_zamena():
    """Подкраска/семья, которых в живой не было и которые появились в новой, — не замена товара; потеря и смена — расхождение."""
    assert _sv(_mebel(tint=False, fam=None), _mebel(), ['living'])[0] == []
    assert _sv(_mebel(), _mebel(tint=False), ['living'])[0] and _sv(_mebel(fam='1_a'), _mebel(fam='1_b'), ['living'])[0]


def test_line_pokazyvaet_plitki_perenesyonnyh_predmetov():
    """Z1803: после перевыпуска в строке оператора видно, сколько плиток перенесено и что потеряно; нулевые счётчики не шумят, `set` — всегда."""
    c = {'set': 12, 'msid_set': 12, 'no_pid': 0, 'no_sid': 0, 'no_tile': 1, 'off_prod': 0, 'box': 5, 'art_set': 0, 'art_off_prod': 0}
    r = {'id': A, 'status': 'published', 'from': 2, 'version': 3, 'release': 'abcdef012345xyz', 'kept_furniture': ['living'], 'carried_tiles': c}
    assert RS.tiles_tail(r) == ' · плитки: set 12 · msid_set 12 · no_tile 1 · box 5'
    assert RS.line(r).endswith(' · плитки: set 12 · msid_set 12 · no_tile 1 · box 5')
    assert RS.tiles_tail({**r, 'carried_tiles': {'set': 0, 'no_pid': 0}}) == ' · плитки: set 0'


def test_line_bez_plitok_ostayotsya_prezhnej():
    """Нет счётчика, не словарь или тур пропущен/сбой — хвоста нет (прежние строки не меняются)."""
    base = {'id': A, 'status': 'published', 'from': 2, 'version': 3, 'release': 'abc'}
    assert RS.tiles_tail(base) == '' and RS.line(base) == RS._line(base) + RS._osi_tail(base)
    assert RS.tiles_tail({**base, 'carried_tiles': 'x'}) == ''
    assert RS.tiles_tail({'id': A, 'status': 'failed', 'why': 'x', 'carried_tiles': {'set': 1}}) == ''
    assert RS.tiles_tail({'id': A, 'status': 'skipped', 'why': 'hold', 'carried_tiles': {'set': 1}}) == ''


def test_zhurnal_i_row_nesut_carried_tiles(tmp_path):
    """Счётчик плиток пишется в постоянный журнал перевыпусков и переходит из отчёта сборки в строку тура (`ROOMS`)."""
    assert 'carried_tiles' in RS.ROOMS
    r = {'id': A, 'status': 'published', 'from': 2, 'version': 3, 'carried_tiles': {'set': 3, 'box': 1}, 'sec': 1.0}
    RS.zhurnal_add(tmp_path, r, False)
    row = json.loads((tmp_path / RS.ZHURNAL).read_text(encoding='utf-8').strip())
    assert row['carried_tiles'] == {'set': 3, 'box': 1} and row['id'] == A
