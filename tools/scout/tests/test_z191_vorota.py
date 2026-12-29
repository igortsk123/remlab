"""Z191 п.2 (направление №7): плохое и устаревшее фото не уходит в НОВУЮ генерацию — задание не ставится (`mesh_scheduler`) и не выдаётся на Salad
(`mesh_queue.export`). ОДНО правило `pool_gate.photo_hold_reason`. Без базы и сети, платных вызовов нет."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import mesh_queue as MQ  # noqa: E402
import mesh_scheduler as MS  # noqa: E402
import pool_gate as PG  # noqa: E402

H1, H2 = 'a' * 64, 'b' * 64


def why(key=H1, cur=H1, assessed=True, verdict='ok', frame=(800, 800), min_frame=512):
    return PG.photo_hold_reason(key, cur, assessed, verdict, frame, min_frame)


# ---------- правило ----------
def test_годное_фото_пускаем():
    assert why() is None


def test_каждая_причина_названа():
    assert why(cur='') == 'net_hesha'                         # нет хеша текущего фото
    assert why(key=H1, cur=H2) == 'hesh_ne_tot'               # хеш в ключе ≠ хеш в карточке
    assert why(assessed=False, verdict='') == 'net_maski'     # нет оценки маски — «ждёт маску»
    for v in ('collage', 'bad_cutout', 'tiny_object', 'photo_too_small'):
        assert why(verdict=v) == v
    assert why(frame=(800, 511)) == 'kadr_mal'                # короткая сторона кадра < 512
    assert why(frame=(511, 2000)) == 'kadr_mal'
    assert why(frame=(512, 512)) is None                      # ровно порог — пускаем (< 512 — нет)
    assert why(verdict='unknown') == 'verdikt_unknown'        # любой иной не «ok» — не пускаем
    assert why(verdict='') == 'verdikt_pust'


def test_порядок_устаревшее_раньше_вердикта_и_кадра():
    assert why(key=H1, cur=H2, verdict='collage', frame=(100, 100)) == 'hesh_ne_tot'     # оценка относится к другому фото — вердикт не судим
    assert why(verdict='collage', frame=(100, 100)) == 'collage'


def test_ждёт_маску_это_нет_хеша_и_нет_маски_ничего_больше():
    assert set(PG.PHOTO_WAIT_MASK) == {'net_hesha', 'net_maski'}
    assert set(PG.PHOTO_BAD_VERDICTS) == {'collage', 'bad_cutout', 'tiny_object', 'photo_too_small'}


def test_порог_кадра_берётся_из_правил_а_не_из_кода():
    import mesh_photo as MP
    assert MP.load_rules().get('min_cut_side_px') == 512      # тот же порог владельца 19.11 (rules/mesh-photo.json)
    assert why(frame=(300, 300), min_frame=None) is None      # порог выключен (null) — кадр не проверяем
    assert why(frame=('', ''), min_frame=512) is None         # размер кадра не записан — придумывать нечего


# ---------- запрос к базе (подмена db) ----------
def fake_db(rows):
    seen = []

    def db(sql, quiet=True):
        seen.append(sql)
        return rows
    return db, seen


def row(sku, cur=H1, assessed='1', verdict='ok', fw='800', fh='800', dem=H1):
    return [sku, cur, assessed, verdict, fw, fh, dem]


def test_photo_hold_читает_только_и_решает_по_правилу(monkeypatch):
    rows = [row('1:a'), row('1:b', verdict='collage'), row('1:c', assessed='0', verdict=''), row('1:d', cur=H2), row('1:e', fw='400', fh='900'), row('1:f', cur='')]
    db, seen = fake_db(rows)
    monkeypatch.setattr(MQ, 'db', db)
    held = MQ.photo_hold({s: H1 for s in ('1:a', '1:b', '1:c', '1:d', '1:e', '1:f', '1:нет-в-базе')})
    assert held == {'1:b': 'collage', '1:c': 'net_maski', '1:d': 'hesh_ne_tot', '1:e': 'kadr_mal', '1:f': 'net_hesha', '1:нет-в-базе': 'net_hesha'}
    for s in seen:
        low = s.lower()
        assert low.lstrip().startswith('select'), s
        assert not any(w in low for w in ('insert ', 'update ', 'delete ', 'alter ', 'drop ')), s


def test_хеш_из_спроса_когда_ключ_не_передан(monkeypatch):
    db, _ = fake_db([row('1:a', cur=H1, dem=H2)])
    monkeypatch.setattr(MQ, 'db', db)
    assert MQ.photo_hold({'1:a': None}) == {'1:a': 'hesh_ne_tot'}     # спрос смотрит на другое фото, чем карточка
    db2, _ = fake_db([row('1:a', cur=H1, dem=H1)])
    monkeypatch.setattr(MQ, 'db', db2)
    assert MQ.photo_hold({'1:a': None}) == {}


def test_сбой_запроса_не_пускает_задания(monkeypatch):
    def boom(sql, quiet=True):
        raise RuntimeError('база недоступна')
    monkeypatch.setattr(MQ, 'db', boom)
    try:
        MQ.photo_hold({'1:a': H1})
    except RuntimeError:
        return
    raise AssertionError('сбой проверки должен остановить постановку, а не пропустить всех')


def test_большой_список_идёт_пачками(monkeypatch):
    db, seen = fake_db([])
    monkeypatch.setattr(MQ, 'db', db)
    MQ.photo_hold({f'1:{i}': H1 for i in range(1000)}, chunk=400)
    assert len(seen) == 3


def test_лог_причины_и_строка_ждёт_маску(monkeypatch, capsys):
    MQ.photo_hold_say({'1:a': 'collage', '1:b': 'net_maski', '1:c': 'net_maski'}, 10, 'scheduler')
    out = capsys.readouterr().out
    assert '1:a не идёт в генерацию — collage' in out and 'net_maski 2' in out and 'ждёт маску 2' in out and 'задержано 3 из 10' in out
    MQ.photo_hold_say({}, 10, 'scheduler')
    assert capsys.readouterr().out == ''


# ---------- постановка заданий ----------
def test_планировщик_не_ставит_задержанных_и_добирает_партию_годными(monkeypatch, capsys):
    cand = [(1, f'1:{i}', 'почему') for i in range(6)]
    monkeypatch.setattr(MS, 'tiers', lambda: cand)
    monkeypatch.setattr(MS, 'photo_hold', lambda items: {'1:0': 'collage', '1:1': 'net_maski'})
    monkeypatch.setattr(MS, 'DAILY', 3)
    ins = []

    def db(sql, quiet=True):
        ins.append(sql)
        return [['k']]
    monkeypatch.setattr(MS, 'db', db)
    monkeypatch.setattr(MS, 'passport_report', lambda: None)
    monkeypatch.setattr(MS, '_stamp_digest', lambda *a: None)
    monkeypatch.setattr(sys, 'argv', ['mesh_scheduler.py'])
    assert MS.main() == 0
    put = [s for s in ins if 'insert into mesh_jobs' in s]
    assert len(put) == 3                                          # партия из 3 добрана годными: 1:2, 1:3, 1:4
    joined = '\n'.join(put)
    for bad in ('1:0', '1:1'):
        assert f"d.sku='{bad}'" not in joined
    for good in ('1:2', '1:3', '1:4'):
        assert f"d.sku='{good}'" in joined
    assert "d.sku='1:5'" not in joined


def test_планировщик_все_задержаны_ничего_не_ставит(monkeypatch, capsys):
    monkeypatch.setattr(MS, 'tiers', lambda: [(1, '1:0', 'x')])
    monkeypatch.setattr(MS, 'photo_hold', lambda items: {'1:0': 'hesh_ne_tot'})
    called = []
    monkeypatch.setattr(MS, 'db', lambda *a, **k: called.append(a) or [])
    monkeypatch.setattr(sys, 'argv', ['mesh_scheduler.py'])
    assert MS.main() == 0
    assert not called
    assert 'партия пуста' in capsys.readouterr().out


# ---------- выдача на Salad ----------
def test_выдача_не_берёт_задержанных_а_задание_остаётся_в_очереди(monkeypatch, tmp_path, capsys):
    jobs = [[f'{s}|{H1}|v1', s, 'диван', 'u', '{"w": 200, "d": 90, "h": 80}', 'имя', 'ok', 'a1'] for s in ('7:a', '7:b', '7:c')]      # Z188: без трёх мер задание не уходит — размеры заданы, проверяются ворота фото
    writes = []

    def db(sql, quiet=True):
        if 'from mesh_jobs j' in sql:
            return jobs
        if sql.lstrip().lower().startswith('select'):      # Z188: чтение карточки — не запись
            return []
        writes.append(sql)
        return []
    monkeypatch.setattr(MQ, 'db', db)
    monkeypatch.setattr(MQ, 'size_guard', lambda: 0)
    monkeypatch.setattr(MQ, 'photo_hold', lambda items: {'7:b': 'hesh_ne_tot'} if set(items) == {'7:a', '7:b', '7:c'} and items['7:b'] == H1 else {})
    monkeypatch.setattr(MQ, 'passport_observe', lambda *a: None)
    monkeypatch.setattr(MQ, 'passport_report', lambda: None)
    out = tmp_path / 'batch.json'
    MQ.export(str(out))
    got = [j['sku'] for j in json.load(open(out, encoding='utf-8'))['jobs']]
    assert got == ['7:a', '7:c']
    assert not writes                                              # статус заданий не менялся, ничего не удалено


# ---------- одно правило ----------
def test_оба_места_зовут_одну_функцию_и_второго_правила_нет():
    src_q = open(os.path.join(HERE, '..', 'mesh_queue.py'), encoding='utf-8').read()
    src_s = open(os.path.join(HERE, '..', 'mesh_scheduler.py'), encoding='utf-8').read()
    assert 'photo_hold(' in src_q and 'photo_hold(' in src_s
    assert src_q.count('PG.photo_hold_reason(') == 1 and 'photo_hold_reason(' not in src_s       # решение — только в pool_gate
    for forbidden in ("'collage'", "'bad_cutout'", "'tiny_object'"):
        assert forbidden not in src_s, forbidden                                                 # списка вердиктов в планировщике нет
