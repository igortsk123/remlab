"""СТОРОЖ КАМЕР: «камера не подменена рендером» (Z87, 23.12, директор ❓4).

Зачем. Рендер кадра (`cycles_probe/render_cycles.py: shell_cam` → `shell_geom.fit_cams`) молча меняет камеру C1/C2, если она не проходит `shell_geom.cam_ok`: глаз вне контура,
ближе `CLEAR_CM` (60 см) к следу предмета выше `OBS_MIN_CM` (40 см), стена или высокий предмет в кадре ближе 80 см, под ближним — больше 20 % кадра, фон мира за проёмом.
Тогда кадр снят не оттуда и не туда, что окно 3D страницы и план: «кровати нет в кадре», «в кадре ТВ, а в 3D диван» (живой тур 23.12). Сторожу кадра это не видно — предметы
в кадре есть. Здесь та же проверка (те же функции `shell_geom`, а не копия чисел) делается ДО заказа кадра: по данным варианта — комната, предметы, пара камер.

Ничего не рендерит и не меняет: только список подмен. Зовёт `etazhi/render_foto.zakaz_kadrov` (строка в журнал воркера, заказ не блокирует) и тест `tests/test_cam_guard.py`.
Модуль нарочно ВНЕ программы рендера (`render_cycles.py` его не импортирует): ключ кадров от него не зависит.

    python tools/scout/cam_guard.py <data.json>      — строка на каждую подменяемую камеру; код 0 — подмен нет, 1 — есть
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'cycles_probe'))
import shell_geom as SG  # noqa: E402

ASPECT = 1536 / 1116       # кадр рендера C1/C2 (1536×1116, как у живых кадров 23.12)
POSE_V3 = (150.0, 8.0)     # глаз, см; взгляд вниз, ° (`draft_render.PHOTO_POSE_V3`, тест сверяет)
POSE_V2 = (135.0, 0.0)
POSE_V1 = (165.0, math.degrees(math.atan(60.0 / 400.0)))
FLAT_ROLES = ('ковёр',)    # плоскость с фото: в рендере не помеха (след ниже `OBS_MIN_CM` — `clear_of` их и так не берёт)


def pose_of(ver) -> tuple:
    """(глаз см, наклон вниз °) по версии позы ракурса (как `draft_render.photo_pose_heights`)."""
    try:
        v = int(ver or 1)
    except (TypeError, ValueError):
        v = 1
    return POSE_V3 if v >= 3 else POSE_V2 if v >= 2 else POSE_V1


def obs_of(items) -> list:
    """След мебели для `shell_geom`: [(x0, y0, x1, y1, высота)] — прямоугольник по осям вокруг повёрнутого предмета, как у рендера (`furniture_obs`: ящик меша по осям).
    Нет высоты — предмет пропускаем (рендер берёт её из меша; своей таблицы здесь нет, чтобы не разойтись)."""
    out = []
    for it in items or []:
        if it.get('decor') or str(it.get('role') or '').split(' ')[0] in FLAT_ROLES:
            continue
        try:
            h, w, d = float(it.get('h') or 0), float(it['w']), float(it['d'])
            x, y, rot = float(it['x']), float(it['y']), float(it.get('rot') or 0)
        except (KeyError, TypeError, ValueError):
            continue
        if h <= 0:
            continue
        a = math.radians(rot)
        hw = (w * abs(math.cos(a)) + d * abs(math.sin(a))) / 2
        hd = (w * abs(math.sin(a)) + d * abs(math.cos(a))) / 2
        out.append((x - hw, y - hd, x + hw, y + hd, h))
    return out


def replaced(room: dict, items: list, cams: list) -> list:
    """Какие камеры пары рендер подменил бы: [{'name', 'why'}]. `room` — {'w', 'd'} в см (прямоугольник; контур Г-образной комнаты рендер берёт сам — здесь только
    прямоугольные), `cams` — [{'name', 'x', 'y', 'rot', 'fov', 'pose'?}]."""
    w, d = float(room['w']), float(room['d'])
    poly = [(0.0, 0.0), (w, 0.0), (w, d), (0.0, d)]
    obs = obs_of(items)
    out = []
    for c in cams or []:
        eye, pitch = pose_of(c.get('pose', 3))
        ang = math.atan2(-math.cos(math.radians(float(c['rot']))), math.sin(math.radians(float(c['rot']))))   # план → взгляд рендера (`draft_render.cams_from_request`)
        kw = dict(eye_h=eye, pitch=-math.radians(pitch))
        x, y, fov = float(c['x']), float(c['y']), float(c['fov'])
        if SG.cam_ok(poly, x, y, ang, fov, ASPECT, obs, **kw):
            continue
        if not SG.inside(poly, x, y):
            why, kind = 'камера вне контура комнаты', 'outside'
        elif not SG.clear_of(obs, x, y):
            why, kind = f'ближе {SG.CLEAR_CM:.0f} см к мебели выше {SG.OBS_MIN_CM:.0f} см', 'near_furniture'
        else:
            s = SG.view_stats(poly, x, y, ang, fov, ASPECT, obs=obs, **kw)
            why, kind = f'в кадре стена или предмет в {s["min_d"]:.0f} см, под ближним {100 * s["near_share"]:.0f} % кадра', 'view'
        out.append({'name': c.get('name') or '?', 'why': why, 'kind': kind})
    return out


def room_of(data: dict, variant: dict) -> dict:
    """Комната варианта: как `render_snapshot.room_of` — по `room_id` из `rooms_geo`, иначе `room` данных."""
    rid = variant.get('room_id') or 'living'
    return (data.get('rooms_geo') or {}).get(rid) or data.get('room') or {}


def check_data(data: dict) -> list:
    """Все варианты данных с предметами и парой камер → [{'variant', 'name', 'why'}] (пусто — камеры рендер не тронет). Нет комнаты/размеров — вариант пропущен (не наш отказ)."""
    out = []
    for v in data.get('variants') or []:
        room = room_of(data, v)
        if not v.get('items') or not v.get('cams') or not room.get('w') or not room.get('d'):
            continue
        for r in replaced(room, v['items'], v['cams']):
            out.append({'variant': v.get('id'), **r})
    return out


def log_data(data: dict, log=print) -> list:
    """`check_data` + строки в журнал: «сторож камер: …». Сбой проверки — строка, не исключение (заказ кадров не блокируем)."""
    try:
        found = check_data(data)
    except Exception as e:  # noqa: BLE001 — сторож не роняет заказ
        log(f'  сторож камер: не проверено ({e!r})')
        return []
    for f in found:
        log(f'  ❗ сторож камер: {f["variant"]} {f["name"]} — рендер подменит камеру ({f["why"]}): кадр снят не оттуда, где окно 3D')
    return found


if __name__ == '__main__':
    got = log_data(json.load(open(sys.argv[1], encoding='utf-8')))
    print(f'камер подменено: {len(got)}')
    sys.exit(1 if got else 0)
