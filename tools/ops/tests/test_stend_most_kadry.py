"""Z183: мост «готово N из M» для тест-сайта (`tools/scout/stend_most_kadry.py`), этап 1 — только статус. Папки — временные (`tmp_path`), служба кадров и Caddy — подставные: ничего платного, сети нет."""
import importlib.util
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('stend_most_kadry', ROOT / 'tools' / 'scout' / 'stend_most_kadry.py')
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

JID = 'AbCdEfGhIjKlMnOpQrStUv'
JID2 = 'ZyXwVuTsRqPoNmLkJiHgFe'
STATUS = {'jid': JID, 'ts': 1, 'evil': 'x', 'rooms': {
    'living': {'variants': ['set1', 'set2'], 'secret_field': 1},
    'bedroom-1': {'variants': [], 'refused': {'variants': ['b-a'], 'code': 'camera_view', 'ru': 'Камера за стеной', 'en': 'Camera behind a wall', 'extra': 'x'}}}}


class FakeTw:
    """Подмена `TourWarmer`: что взять из кэша — задано; счётчик разборов данных версии."""

    def __init__(self, ready=()):
        self.ready, self.peeks = set(ready), []

    def peek(self, jid, path, limit):
        self.peeks.append((jid, os.path.basename(path), limit))
        return {'jid': jid, 'state': 'ok', 'variants': 5, 'have': len(self.ready)}

    def status_of(self, jid, st=None):
        return M.RT.status_public(st, {v: True for v in self.ready})


@pytest.fixture()
def box(tmp_path):
    w, s, lg = tmp_path / 'worker', tmp_path / 'status', tmp_path / 'log'
    w.mkdir()
    s.mkdir()
    return SimpleBox(w, s, lg)


class SimpleBox:
    def __init__(self, w, s, lg):
        self.w, self.s, self.lg = w, s, lg
        self.spool = w.parent / "spool"                            # настоящий спул службы кадров (подставной)
        self.switch = lg / "vklyuchen"

    def bridge(self, tw=None, **kw):
        return M.Bridge(str(self.w), str(self.s), str(self.lg), tw, spool_dir=str(self.spool), **kw)

    def turn_on(self):
        self.lg.mkdir(exist_ok=True)
        self.switch.write_text('')

    def order(self, jid=JID, ms=1700000000001, n=3, tag='v3', **extra):
        """Заказ воркера: данные версии с n вариантами гостиной (фото можно) + запрос."""
        data = {'apartment_rooms': [{'id': 'living', 'photo_ok': True}, {'id': 'hall', 'photo_ok': False}],
                'variants': [{'id': f'v{i}', 'room_id': 'living', 'note': 'SEKRET-VERSION'} for i in range(n)] + [{'id': 'h', 'room_id': 'hall'}]}
        name = f'{jid}.{ms}.bundle.json'
        self.put(name, data)
        req = {'jid': jid, 'tag': tag, 'bundle': name, 'ts': 1700000000, **extra}
        self.put(f'{jid}.req.json', req)
        return name

    def zakazy(self):
        p = self.lg / 'zakazy.log'
        return p.read_text(encoding='utf-8') if p.exists() else ''

    def counter(self):
        return json.loads((self.lg / 'schetchik.json').read_text(encoding='utf-8'))

    def spooled(self):
        return sorted(p.name for p in self.spool.iterdir()) if self.spool.exists() else []

    def put(self, name, data, mode=None):
        p = self.w / name
        p.write_bytes(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode('utf-8'))
        if mode is not None:
            p.chmod(mode)
        return p

    def out(self, jid=JID):
        return json.loads((self.s / f'{jid}.json').read_text(encoding='utf-8'))

    def log(self):
        p = self.lg / 'most.log'
        return p.read_text(encoding='utf-8') if p.exists() else ''


def test_status_pishetsya_tem_zhe_kodom_i_lishnie_polya_otbrasyvayutsya(box):
    box.put(f'{JID}.foto-status.json', STATUS)
    assert box.bridge().step() == 1
    got = box.out()
    want = M.RT.status_public({'rooms': {'living': {'variants': ['set1', 'set2']}, 'bedroom-1': {'variants': [], 'refused': {'code': 'camera_view', 'ru': 'Камера за стеной', 'en': 'Camera behind a wall'}}}})
    assert isinstance(got.pop('bridge_ts'), int), 'время прохода моста — в каждом файле'
    assert got == want and got['total'] == 2 and got['ready'] == 0
    assert set(got) == {'total', 'ready', 'rooms'} and all(set(r) == {'room', 'state', 'code', 'ru', 'en', 'no_model'} for r in got['rooms'])
    assert 'evil' not in json.dumps(got) and 'secret_field' not in json.dumps(got)
    assert oct((box.s / f'{JID}.json').stat().st_mode & 0o777) == '0o644'
    assert [p.name for p in box.s.iterdir()] == [f'{JID}.json'], 'временных файлов не осталось'


def test_gotovo_n_iz_kesha_kogda_est_dannye_versii(box):
    box.put(f'{JID}.foto-status.json', STATUS)
    box.put(f'{JID}.1700000000001.bundle.json', {'x': 1})
    box.put(f'{JID}.1700000000009.bundle.json', {'x': 2})
    box.put(f'{JID2}.1700000000099.bundle.json', {'x': 3})     # данные другого тура не берём
    tw = FakeTw(ready=['set1'])
    b = box.bridge(tw)
    assert b.step() == 1
    assert tw.peeks == [(JID, f'{JID}.1700000000009.bundle.json', 80)], 'берётся самая новая версия данных этого тура'
    assert box.out()['ready'] == 1
    b.step()
    assert len(tw.peeks) == 1, 'ключи считаются один раз на версию данных'


def test_bolshie_dannye_versii_propusk_status_vsyo_ravno_pishetsya(box):
    box.put(f'{JID}.foto-status.json', STATUS)
    box.put(f'{JID}.1700000000001.bundle.json', b'x' * (M.MAX_BUNDLE_BYTES + 1))
    tw = FakeTw(ready=['set1'])
    assert box.bridge(tw).step() == 1
    assert tw.peeks == [] and 'данные версии пропущены: файл больше 3072 КБ' in box.log()


def test_chuzhie_nomera_i_ne_obychnye_fajly_ne_otkryvayutsya(box):
    for bad in ('short.foto-status.json', f'{JID}x.foto-status.json', f'..{JID[:20]}.foto-status.json', f'{JID[:21]}!.foto-status.json'):
        box.put(bad, STATUS)
    (box.w / f'{JID2}.foto-status.json').mkdir()                 # папка с «правильным» именем
    real = box.put('real.json', STATUS)
    os.symlink(real, box.w / f'{JID[::-1]}.foto-status.json')    # ссылка с правильным именем: O_NOFOLLOW
    b = box.bridge()
    assert b.step() == 0
    assert list(box.s.iterdir()) == []
    log = box.log()
    assert 'не номер тура' in log and 'не обычный файл' in log and 'не открывается' in log
    assert JID not in log and JID2 not in log, 'в журнале только первые 6 знаков номера'


def test_bolshoj_bitij_i_ne_po_forme_fajl_propusk_so_strokoj(box):
    box.put(f'{JID}.foto-status.json', b'{' + b' ' * (M.MAX_STATUS_BYTES + 5) + b'}')
    box.put(f'{JID2}.foto-status.json', b'{"rooms": [')
    third = 'QqQqQqQqQqQqQqQqQqQqQq'
    box.put(f'{third}.foto-status.json', {'rooms': ['living']})
    assert box.bridge().step() == 0 and list(box.s.iterdir()) == []
    log = box.log()
    assert 'файл больше 64 КБ' in log and 'битый JSON' in log and 'нет объекта rooms' in log


def test_clean_status_potolki_i_otbros_lishnego():
    rooms = {f'r{i:02d}': {'variants': [f'v{j}' * 50 for j in range(30)]} for i in range(60)}
    rooms['r00']['refused'] = {'code': 'c' * 99, 'ru': 'я' * 999, 'en': 5, 'zzz': 1}
    d = M.clean_status(json.dumps({'rooms': rooms, 'other': 1}).encode())
    assert list(d) == ['rooms'] and len(d['rooms']) == M.MAX_ROOMS
    assert len(d['rooms']['r00']['variants']) == M.MAX_VARIANTS and all(len(v) <= 80 for v in d['rooms']['r00']['variants'])
    assert d['rooms']['r00']['refused'] == {'code': 'c' * 40, 'ru': 'я' * 240, 'en': ''}


def test_fajl_bez_prav_ponyatnaya_stroka_i_most_ne_padaet(box, monkeypatch):
    box.put(f'{JID2}.foto-status.json', STATUS)                  # этот читается
    box.put(f'{JID}.foto-status.json', STATUS)
    real_open = os.open

    def deny(path, flags, *a, **k):
        if str(path).endswith(f'{JID}.foto-status.json'):
            raise PermissionError(13, 'denied')
        return real_open(path, flags, *a, **k)
    monkeypatch.setattr(M.os, 'open', deny)
    b = box.bridge()
    assert b.step() == 1 and (box.s / f'{JID2}.json').exists() and not (box.s / f'{JID}.json').exists()
    assert 'нет прав на чтение' in box.log()
    b.step()
    assert box.log().count('нет прав на чтение') == 1, 'одну причину по одному файлу — один раз'


@pytest.mark.skipif(os.geteuid() == 0, reason='root читает файл с правами 000')
def test_fajl_prava_000_nastoyashchij_otkaz_ne_pad(box):
    box.put(f'{JID}.foto-status.json', STATUS, mode=0)
    assert box.bridge().step() == 0
    assert 'нет прав на чтение' in box.log() and 'права 600' in box.log()


def test_papka_vorkera_ne_chitaetsya_stroka_a_ne_padenie(tmp_path):
    b = M.Bridge(str(tmp_path / 'net'), str(tmp_path / 's'), str(tmp_path / 'log'))
    assert b.step() == 0 and b.step() == 0
    log = (tmp_path / 'log' / 'most.log').read_text(encoding='utf-8')
    assert log.count('папка воркера') == 1 and 'ACL шага 3' in log


def test_zapis_atomarnaya_sboj_ne_portit_staryj_fajl(box, monkeypatch):
    box.put(f'{JID}.foto-status.json', STATUS)
    b = box.bridge()
    assert b.step() == 1
    old = (box.s / f'{JID}.json').read_bytes()
    box.put(f'{JID}.foto-status.json', {'rooms': {'living': {'variants': ['set1']}}})

    def boom(a, b_):
        raise OSError(28, 'full')
    monkeypatch.setattr(M.os, 'replace', boom)
    assert b.step() == 0
    assert (box.s / f'{JID}.json').read_bytes() == old, 'старый файл цел'
    assert [p.name for p in box.s.iterdir()] == [f'{JID}.json'], 'временный файл убран'
    assert 'не записан' in box.log()


def test_bez_izmenenij_ne_perepisyvaet(box):
    box.put(f'{JID}.foto-status.json', STATUS)
    b = box.bridge()
    assert b.step() == 1
    t0 = (box.s / f'{JID}.json').stat().st_mtime_ns
    assert b.step() == 0 and (box.s / f'{JID}.json').stat().st_mtime_ns == t0


def test_taimer_most_vyhodit_sam(box):
    clock = [1000.0]
    slept = []

    def sleep(s):
        slept.append(s)
        clock[0] += s
    b = M.Bridge(str(box.w), str(box.s), str(box.lg), None, now=lambda: clock[0])
    b.run(0.5, 10, sleep=sleep)
    assert slept == [10, 10, 10] and 'время вышло' in box.log()


def test_net_ni_kljucha_salad_ni_tokena_v_kode_mosta():
    src = (ROOT / 'tools' / 'scout' / 'stend_most_kadry.py').read_text(encoding='utf-8')
    for bad in ('SALAD', 'salad', 'INTERNAL_API_TOKEN', 'x-internal-token', 'urllib', 'requests', 'subprocess', 'submit('):
        assert bad not in src, bad


# ——— этап 2: заказ через мост (только с файлом-выключателем)
class Clock:
    def __init__(self, t=1800000000.0):          # 2027-01-15 08:00 по Лондону
        self.t = t

    def __call__(self):
        return self.t


def test_bez_vyklyuchatelya_zakaz_ne_perenositsya(box):
    box.order()
    b = box.bridge()
    assert b.step() == 0 and box.spooled() == [] and box.zakazy() == '' and not (box.lg / 'schetchik.json').exists()
    assert not box.switch.exists(), 'выключателя по умолчанию нет'


def test_s_vyklyuchatelem_zakaz_prinyat_limit_i_tolko_nuzhnye_polya(box):
    box.turn_on()
    name = box.order(n=3)
    b = box.bridge(now=Clock())
    b.step()
    assert box.spooled() == sorted([name, f'{JID}.req.json'])
    req = json.loads((box.spool / f'{JID}.req.json').read_text(encoding='utf-8'))
    assert set(req) == {'jid', 'tag', 'bundle', 'ts', 'limit'} and req['limit'] == 3 and req['bundle'] == name and req['jid'] == JID
    assert (box.spool / name).read_bytes() == (box.w / name).read_bytes()
    c = box.counter()
    assert c['frames'] == 3 and c['last_order_ts'] == 1800000000.0 and c['done'] == {f'{JID}:{name}': 'принят 3'}
    log = box.zakazy()
    assert 'заказ принят — кадров 3 из 3, за сутки 3/20' in log and JID not in log and 'SEKRET-VERSION' not in log and 'SEKRET-VERSION' not in box.log()
    assert not [p for p in box.spool.iterdir() if p.name.startswith('.')], 'временных файлов нет'


def test_povtor_prohoda_ne_perenosit_i_ne_spisyvaet_vtoroj_raz(box):
    box.turn_on()
    box.order(n=3)
    b = box.bridge(now=Clock())
    b.step()
    b.step()
    b.step()
    assert box.counter()['frames'] == 3 and box.zakazy().count('заказ принят') == 1


def test_ne_chashche_odnogo_zakaza_v_10_minut(box):
    box.turn_on()
    clock = Clock()
    b = box.bridge(now=clock)
    box.order(ms=1700000000001, n=2)
    b.step()
    clock.t += 599
    n2 = box.order(ms=1700000000002, n=2)
    b.step()
    assert n2 not in box.spooled() and box.counter()['frames'] == 2 and 'заказ ждёт: не чаще 1 в 10 мин' in box.zakazy()
    clock.t += 2                                   # 601 с от первого
    b.step()
    assert n2 in box.spooled() and box.counter()['frames'] == 4


def test_potolok_20_kadrov_v_sutki_tochno_limit_i_novyj_den(box):
    box.turn_on()
    clock = Clock()
    b = box.bridge(now=clock)
    box.order(ms=1700000000001, n=12)
    b.step()
    clock.t += 700
    box.order(ms=1700000000002, n=50)             # в данных 50, можно ещё 8
    b.step()
    req = json.loads((box.spool / f'{JID}.req.json').read_text(encoding='utf-8'))
    assert req['limit'] == 8 and box.counter()['frames'] == 20
    clock.t += 700
    n3 = box.order(ms=1700000000003, n=1)
    b.step()
    assert n3 not in box.spooled() and 'потолок 20 кадров в сутки (уже 20)' in box.zakazy() and box.counter()['frames'] == 20
    assert json.loads((box.spool / f'{JID}.req.json').read_text(encoding='utf-8'))['limit'] == 8, 'отклонённый заказ спул не меняет'
    b.step()
    assert box.zakazy().count('потолок 20 кадров') == 1, 'отказ записан один раз и запомнен'
    clock.t += 86400                               # новые сутки по Лондону
    n4 = box.order(ms=1700000000004, n=5)
    b.step()
    assert n4 in box.spooled() and box.counter()['frames'] == 5


@pytest.mark.parametrize('mut,why', [
    ({'extra': 'x'}, 'не те поля'),
    ({'bundle': 'другое.json'}, 'не по формату'),
    ({'jid': JID2}, 'не по формату'),
    ({'ts': True}, 'не по формату'),
    ({'ts': 'сегодня'}, 'не по формату'),
    ({'tag': 5}, 'не по формату'),
])
def test_zakaz_strogij_format_zapros(box, mut, why):
    box.turn_on()
    box.order()
    p = box.w / f'{JID}.req.json'
    d = json.loads(p.read_text(encoding='utf-8'))
    d.update(mut)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    b = box.bridge(now=Clock())
    assert b.step() == 0 and box.spooled() == [] and why in box.zakazy() and not (box.lg / 'schetchik.json').exists(), box.zakazy()


def test_zakaz_bez_polej_jid_i_bundle_i_bitye_dannye(box):
    box.turn_on()
    (box.w / f'{JID}.req.json').write_text('{"tag": "x"}')
    (box.w / f'{JID2}.req.json').write_text('{"jid": ')
    big = 'QqQqQqQqQqQqQqQqQqQqQq'
    box.order(jid=big, n=1)
    (box.w / f'{big}.{1700000000001}.bundle.json').write_text('{"variants": ')
    nov = 'WwWwWwWwWwWwWwWwWwWwWw'
    box.order(jid=nov, n=0)                         # вариантов с фото нет
    shape = 'EeEeEeEeEeEeEeEeEeEeEe'
    nm = box.order(jid=shape)
    (box.w / nm).write_text('[1, 2]')
    huge = 'RrRrRrRrRrRrRrRrRrRrRr'
    nm = box.order(jid=huge)
    (box.w / nm).write_bytes(b'x' * (M.MAX_BUNDLE_BYTES + 1))
    b = box.bridge(now=Clock())
    assert b.step() == 0 and box.spooled() == []
    log = box.zakazy()
    for want in ('в запросе не те поля', 'запрос — битый JSON', 'данные версии — битый JSON', 'в данных нет вариантов комнат с фото', 'данные версии не по форме', 'файл больше 3072 КБ'):
        assert want in log, (want, log)


def test_chuzhoe_imya_zaprosa_i_fajl_bez_prav_zakaz_ne_padaet(box, monkeypatch):
    box.turn_on()
    (box.w / 'short.req.json').write_text('{}')
    box.order()
    real_open = os.open

    def deny(path, flags, *a, **k):
        if str(path).endswith(f'{JID}.req.json'):
            raise PermissionError(13, 'denied')
        return real_open(path, flags, *a, **k)
    monkeypatch.setattr(M.os, 'open', deny)
    b = box.bridge(now=Clock())
    assert b.step() == 0 and box.spooled() == []
    log = box.zakazy()
    assert 'не номер тура' in log and 'нет прав на чтение' in log


def test_vyklyuchatel_snyat_na_hodu_zakazy_prekrashchayutsya(box):
    box.turn_on()
    clock = Clock()
    b = box.bridge(now=clock)
    box.order(ms=1700000000001, n=1)
    b.step()
    box.switch.rename(box.lg / 'vklyuchen.off')
    clock.t += 700
    n2 = box.order(ms=1700000000002, n=1)
    b.step()
    assert n2 not in box.spooled() and box.counter()['frames'] == 1


def test_schetchik_ne_zapisalsya_zakaz_ne_perenositsya(box, monkeypatch):
    box.turn_on()
    box.order()
    b = box.bridge(now=Clock())
    monkeypatch.setattr(b, 'save_counter', lambda c: False)
    assert b.step() == 0 and box.spooled() == [] and 'счётчик не записан' in box.zakazy()


def test_sboj_kopirovaniya_potolok_uzhe_spisan_chestno(box):
    box.turn_on()
    box.order(n=4)
    box.w.parent.joinpath('spool').write_text('это файл, а не папка')   # спул «сломан»
    b = box.bridge(now=Clock())
    assert b.step() == 0
    assert box.counter()['frames'] == 4 and 'копирование в спул не вышло' in box.zakazy()


def test_zakaz_posle_perezapuska_ne_spisyvaetsya_vtoroj_raz(box):
    box.turn_on()
    clock = Clock()
    box.order(n=3)
    box.bridge(now=clock).step()
    clock.t += 3000
    box.bridge(now=clock).step()                    # новый процесс моста, тот же журнал
    assert box.counter()['frames'] == 3 and box.zakazy().count('заказ принят') == 1


def test_service_beret_limit_iz_zaprosa_mosta():
    """Ровно то поле, которое кладёт мост, читает `TourWarmer.take` (render_tour): negodnoe — игнор."""
    src = (ROOT / 'tools' / 'scout' / 'render_tour.py').read_text(encoding='utf-8')
    assert "req.get('limit')" in src and 'self.limits.pop(jid' in src


# ——— ЗАДАНИЕ 20: bridge_ts, «мост кадров не отвечает», жизнь вместе со стендом
def _clock(box_t=None):
    import time
    c = [time.time() if box_t is None else box_t]
    return c, (lambda: c[0])


def _old_status(box, minutes, jid=JID, status=None):
    """Статус воркера, файл которого «лежит» minutes минут."""
    import time
    p = box.put(f'{jid}.foto-status.json', status or {'rooms': {'living': {'variants': ['set1']}}})
    t = time.time() - minutes * 60
    os.utime(p, (t, t))


def _disk_out(box, jid=JID, bridge_ts=None, stale=False, rooms=None):
    """Файл статуса, что уже лежит у Caddy (его писал прежний проход/прежний мост)."""
    d = {'total': 1, 'ready': 0, 'rooms': rooms or [{'room': 'living', 'state': 'waiting', 'code': '', 'ru': '', 'en': '', 'no_model': []}]}
    if stale:
        d['rooms'][0].update(bridge_stale=True, code='bridge_stale', ru=M.STALE_RU, en=M.STALE_EN)
    if bridge_ts is not None:
        d['bridge_ts'] = bridge_ts
    (box.s / f'{jid}.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')


def test_bridge_ts_v_kazhdom_fajle_i_perepis_tolko_po_delu(box):
    c, now = _clock()
    c[0] = float(int(c[0]))
    t0 = int(c[0])
    box.put(f'{JID}.foto-status.json', STATUS)
    b = box.bridge(now=now)
    assert b.step() == 1
    assert box.out()['bridge_ts'] == t0 and isinstance(box.out()['bridge_ts'], int)
    c[0] += 200                                    # < 5 мин, ответ тот же — файл не трогаем
    assert b.step() == 0 and box.out()['bridge_ts'] == t0
    c[0] += 200                                    # с прошлой записи 400 с > 5 мин — перепись с новым временем, содержимое то же
    assert b.step() == 1 and box.out()['bridge_ts'] == t0 + 400
    box.put(f'{JID}.foto-status.json', {'rooms': {'living': {'variants': ['set1']}}})
    c[0] += 5                                      # содержимое изменилось — перепись сразу
    assert b.step() == 1 and box.out()['bridge_ts'] == t0 + 405
    assert box.log().count('комнат') == 2, 'в журнал — только при смене ответа, не на каждую перепись'


def test_waiting_starshe_30_min_i_staryj_prohod_stanovitsya_bridge_stale(box):
    c, now = _clock()
    _old_status(box, 40)
    _disk_out(box, bridge_ts=int(c[0]) - 40 * 60)        # мост стоял 40 мин
    assert box.bridge(now=now).step() == 1
    r = box.out()['rooms'][0]
    assert r['state'] == 'waiting', 'state не меняем: схема страницы знает только ready|waiting|refused'
    assert r['bridge_stale'] is True and r['code'] == 'bridge_stale'
    assert r['ru'] == 'Мост кадров не отвечает' and r['en'] == 'Frame bridge is not responding'
    assert box.out()['bridge_ts'] == int(c[0])


def test_waiting_i_svezhij_prohod_ostayotsya_waiting(box):
    c, now = _clock()
    _old_status(box, 40)
    _disk_out(box, bridge_ts=int(c[0]) - 120)            # прошлый проход 2 мин назад — мост жив, просто кадров ещё нет
    box.bridge(now=now).step()
    r = box.out()['rooms'][0]
    assert r['state'] == 'waiting' and 'bridge_stale' not in r and r['code'] == '' and r['ru'] == ''


def test_waiting_molodoj_zakaz_ne_stale_dazhe_posle_prostoya_mosta(box):
    c, now = _clock()
    _old_status(box, 5)
    _disk_out(box, bridge_ts=int(c[0]) - 3 * 3600)
    box.bridge(now=now).step()
    assert 'bridge_stale' not in box.out()['rooms'][0]


def test_net_bridge_ts_stale_tolko_esli_fajl_vorkera_starshe_30_min(box):
    c, now = _clock()
    _old_status(box, 40)
    _disk_out(box, bridge_ts=None)                       # файл от прежнего моста — без bridge_ts
    box.bridge(now=now).step()
    assert box.out()['rooms'][0]['bridge_stale'] is True
    # то же, но заказ свежий (10 мин) — не stale; и когда файла на диске нет совсем
    for mins in (10, 40):
        jid = JID2 if mins == 10 else 'Qq1Ww2Ee3Rr4Tt5Yy6Uu7I'
        _old_status(box, mins, jid=jid)
    box.bridge(now=now).step()
    assert 'bridge_stale' not in box.out(JID2)['rooms'][0], 'свежий заказ, файла нет — не stale'
    assert box.out('Qq1Ww2Ee3Rr4Tt5Yy6Uu7I')['rooms'][0]['bridge_stale'] is True, 'старый заказ, файла нет (мост стоял) — stale'


def test_gotovye_i_otkazannye_komnaty_ne_menyayutsya(box):
    c, now = _clock()
    _old_status(box, 90, status=STATUS)                  # living — заказана, bedroom-1 — отказ
    _disk_out(box, bridge_ts=None)
    b1 = box.bridge(FakeTw(ready={'set1'}), now=now)
    b1.step()
    got = {r['room']: r for r in box.out()['rooms']}
    assert got['living']['state'] == 'ready' and 'bridge_stale' not in got['living'] and got['living']['code'] == ''
    assert got['bedroom-1']['state'] == 'refused' and 'bridge_stale' not in got['bedroom-1'] and got['bedroom-1']['code'] == 'camera_view'
    assert got['bedroom-1']['ru'] == 'Камера за стеной'
    # и рядом комната, которая ждёт: помечается только она, причина отказа соседа цела
    box.put(f'{JID}.foto-status.json', {'rooms': {'living': {'variants': ['set1']}, 'kitchen': {'variants': ['k1']}}})
    t = c[0] - 90 * 60
    os.utime(box.w / f'{JID}.foto-status.json', (t, t))
    _disk_out(box, bridge_ts=int(c[0]) - 3600)
    M_ = box.bridge(FakeTw(ready={'set1'}), now=now)
    M_.step()
    got = {r['room']: r for r in box.out()['rooms']}
    assert got['living']['state'] == 'ready' and 'bridge_stale' not in got['living']
    assert got['kitchen']['state'] == 'waiting' and got['kitchen']['bridge_stale'] is True


def test_metka_derzhitsya_poka_zhdyot_i_snimaetsya_s_gotovym(box):
    c, now = _clock()
    _old_status(box, 40)
    _disk_out(box, bridge_ts=int(c[0]) - 3600)
    b = box.bridge(now=now)
    b.step()
    assert box.out()['rooms'][0]['bridge_stale'] is True
    c[0] += 10
    b.step()                                             # прошлая запись теперь свежая, но метка уже стояла и комната ждёт — держится
    assert box.out()['rooms'][0]['bridge_stale'] is True
    b2 = box.bridge(FakeTw(ready={'set1'}), now=now)     # после перезапуска моста метка берётся из файла на диске
    b2.step()
    assert box.out()['rooms'][0]['state'] == 'ready' and 'bridge_stale' not in box.out()['rooms'][0] and box.out()['ready'] == 1


def test_zakaz_zhdyot_bolshe_30_min_stroka_v_zhurnal_ne_chashche_raza_v_30_min(box):
    c, now = _clock()
    _old_status(box, 40)
    b = box.bridge(now=now)
    for _ in range(4):
        c[0] += 300
        b.step()
    assert box.log().count('заказ ждёт > 30 мин') == 1
    c[0] += 1900
    b.step()
    assert box.log().count('заказ ждёт > 30 мин') == 2
    jid2 = 'Qq1Ww2Ee3Rr4Tt5Yy6Uu7I'
    _old_status(box, 5, jid=jid2)
    t = c[0] - 300
    os.utime(box.w / f'{jid2}.foto-status.json', (t, t))
    b.step()
    assert 'тур Qq1Ww2: заказ ждёт' not in box.log(), 'у молодого заказа строки нет'


def test_mark_stale_chistaya_funkciya_ne_menyaet_vhod():
    pub = {'total': 1, 'ready': 0, 'rooms': [{'room': 'a', 'state': 'waiting', 'code': '', 'ru': '', 'en': '', 'no_model': []}]}
    snap = json.dumps(pub)
    out = M.mark_stale(pub, 3600, None, False, 1000.0)
    assert json.dumps(pub) == snap and out['rooms'][0]['bridge_stale'] is True
    assert M.mark_stale(pub, 1800, None, False, 1000.0) == pub, 'ровно 30 мин — ещё не старше'
    assert M.mark_stale(pub, 3600, 900.0, False, 1000.0) == pub


def test_skhema_stranicy_ne_znaet_chuzhogo_state_poetomu_state_ne_trogaem():
    ts = (ROOT / 'lib' / 'trial' / 'foto-status.ts').read_text(encoding='utf-8')
    assert 'state: z.enum(["ready", "waiting", "refused"])' in ts, 'страница принимает только эти state — мост их и оставляет'
    assert '.strict()' not in ts, 'лишние поля (bridge_ts, bridge_stale) страница тихо отбрасывает, а не роняет'


# ——— жизнь вместе со стендом
def _runner(box, alive_seq, minutes=None, every=10, start=1000.0):
    clock = [start]
    slept = []
    seq = list(alive_seq)

    def sleep(s):
        slept.append(s)
        clock[0] += s

    def alive():
        return seq.pop(0) if len(seq) > 1 else seq[0]
    b = M.Bridge(str(box.w), str(box.s), str(box.lg), None, now=lambda: clock[0])
    return b, sleep, alive, slept, clock


def test_vyhod_kogda_stend_ostanovlen_3_proverki_podryad(box):
    b, sleep, alive, slept, clock = _runner(box, [True, False])      # на старте жив, потом воркер остановлен
    b.run(None, 10, sleep=sleep, alive=alive)
    assert 'стенд остановлен' in box.log() and 'вместе со стендом' in box.log()
    assert clock[0] - 1000 == 180, 'проверки раз в 60 с, три «нет» подряд'
    assert 'время вышло' not in box.log()


def test_odin_sboj_proverki_ne_gasit_most(box):
    b, sleep, alive, slept, clock = _runner(box, [True, False, True, False, True, False, True])
    b.run(6, 10, sleep=sleep, alive=alive)                                   # 6 мин по таймеру; «нет» через раз — не подряд
    assert 'стенд остановлен' not in box.log()


def test_stend_stoit_pri_zapuske_vyhod_srazu_i_molcha(box):
    b, sleep, alive, slept, clock = _runner(box, [False])
    b.run(None, 10, sleep=sleep, alive=alive)
    assert slept == [] and box.log() == '', 'ночью стенд стоит: ни прохода, ни строки в журнале'


def test_ne_udalos_sprosit_stend_most_zhivyot_do_taimera(box):
    b, sleep, alive, slept, clock = _runner(box, [None])
    b.run(5, 30, sleep=sleep, alive=alive)
    assert 'стенд остановлен' not in box.log() and 'время вышло' in box.log() and sum(slept) >= 300


def test_minutes_rabotaet_kak_ranshe(box):
    clock = [1000.0]
    slept = []

    def sleep(s):
        slept.append(s)
        clock[0] += s
    b = M.Bridge(str(box.w), str(box.s), str(box.lg), None, now=lambda: clock[0])
    b.run(0.5, 10, sleep=sleep)
    assert slept == [10, 10, 10] and 'время вышло' in box.log() and 'вместе со стендом' not in box.log()


def test_unit_active_chitaet_cgroup_bez_zapuska_protsessov(tmp_path):
    root = tmp_path / 'system.slice'
    (root / 'remlab-stend-worker.service').mkdir(parents=True)
    ev = root / 'remlab-stend-worker.service' / 'cgroup.events'
    ev.write_text('populated 1\nfrozen 0\n')
    assert M.unit_active('remlab-stend-worker', str(root)) is True
    ev.write_text('populated 0\nfrozen 0\n')
    assert M.unit_active('remlab-stend-worker', str(root)) is False, 'процессов нет'
    assert M.unit_active('remlab-stend-papi', str(root)) is False, 'папки юнита нет — не запущен'
    ev.write_text('')
    assert M.unit_active('remlab-stend-worker', str(root)) is False
    ev.chmod(0)
    if os.geteuid() != 0:
        assert M.unit_active('remlab-stend-worker', str(root)) is None, 'не прочиталось — «не знаю», мост не выходит'
    assert M.unit_active('../etc', str(root)) is None and M.unit_active('', str(root)) is None, 'чужие имена не открываются'


def test_main_so_stendom_stend_stoit_vyhodit_rc0_ne_trogaya_papki(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(M, 'unit_active', lambda u, *a: calls.append(u) or False)
    monkeypatch.setattr(M, 'make_peeker', lambda *a, **k: (_ for _ in ()).throw(AssertionError('стенд стоит — ничего не готовим')))
    lg = tmp_path / 'log'
    assert M.main(['--so-stendom', '--worker-dir', str(tmp_path / 'w'), '--status-dir', str(tmp_path / 's'), '--log-dir', str(lg)]) == 0
    assert calls == ['remlab-stend-worker'] and not lg.exists()


def test_main_so_stendom_zhivoj_stend_bez_predela_po_taymeru_i_s_minutes(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(M, 'unit_active', lambda u, *a: True)
    monkeypatch.setattr(M, 'make_peeker', lambda *a, **k: None)
    monkeypatch.setattr(M.Bridge, 'run', lambda self, minutes, every, sleep=None, alive=None: seen.append((minutes, alive is not None)))
    base = ['--worker-dir', str(tmp_path / 'w'), '--status-dir', str(tmp_path / 's'), '--log-dir', str(tmp_path / 'l')]
    assert M.main(['--so-stendom'] + base) == 0
    assert M.main(['--so-stendom', 'svoj-yunit', '--minutes', '30'] + base) == 0
    assert M.main(base) == 0
    assert seen == [(None, True), (30.0, True), (240, False)], 'со стендом — без предела; --minutes — как просили; без флага — по-старому 240 и без проверки стенда'
