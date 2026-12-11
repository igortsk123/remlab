#!/usr/bin/env python3
"""Лёгкая копия GLB ≤5 МБ для «покрутить» — со сторожем мелких деталей (T-20261211-szhatie, П1.261; замена skript/glb_slim.py конвейера 75).

Было: текстуры → jpg (`runtime_mesh.optimise`), затем если файл больше 5 МБ — сразу `gltfpack -si 0.5`, потом 0.25… Размер проверялся у
НЕСЖАТОГО файла (700 тыс. граней = 40 МБ), поэтому упрощение включалось всегда, хотя одна упаковка meshopt без упрощения давала 3–5 МБ;
упрощение резало по ошибке 1 % габарита и уносило мелкое (ручка Торвалля 1,5 см, канавки Морриса).
Стало: `detail_guard.shrink_keep_details` — от густой копии к редкой (1.0 → 0.7 → 0.5 …), на каждой доле ошибка строже (0.01 → 0.004 → 0.0015);
копия берётся, если ≤ 5 МБ И сторож не нашёл пропавшей детали. Не нашлось такой — отказ с названием детали (код 3, `<выход>.lost.json`).

После успеха — шаг телефона (`phone_copy.py`, правило `rules/rt-phone.json`): рядом с `<выход>.glb` кладётся `<выход>-tel.glb` (≤150 тыс. граней, KTX2 2048), если основная
тяжелее и копия прошла проверку; основная не меняется. Сбой или отказ шага код возврата не меняют (строка «телефон…» в выводе). Кто переносит `<выход>.glb` в папку
готовых, переносит и `-tel` рядом (конвейер: `phone_copy.phone_path(основная)`).

  glb_slim.py <вход.glb> <выход.glb> [сторона=2048] [качество=82] [наклон_rx=0]   → код 0 — готово; 1 — не влезло; 3 — детали пропали
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import detail_guard as DG  # noqa: E402
import runtime_mesh as RM  # noqa: E402

LIM = 5 * 1024 * 1024


def phone_step(dst: str) -> None:
    """Шаг после сжатия: версия для телефона рядом с основной (`phone_copy.py`, числа — `rt-phone.json`). Основной файл не трогает; сбой шага
    сборку не роняет — телефон тогда берёт основную, причина строкой ниже (в журнал конвейера)."""
    try:
        import phone_copy as PC
        res = PC.make(dst)
        if res['used'] == 'phone':
            print('телефон:', res['path'], res['phone_bytes'], 'байт', res['phone_tris'], 'граней (основная', res['main_tris'], ')')
        else:
            print('телефон = основная:', res['reason'])
    except Exception as e:  # noqa: BLE001
        print('телефон = основная: шаг не отработал —', type(e).__name__, str(e)[:120])


def main(argv: list[str]) -> int:
    src, dst = argv[1], argv[2]
    side = int(argv[3]) if len(argv) > 3 else 2048
    q = int(argv[4]) if len(argv) > 4 else 82
    rx = float(argv[5]) if len(argv) > 5 else 0.0
    out, info = RM.optimise(open(src, 'rb').read(), side, q)
    if rx:                                                   # выход MV стоит наклонённым: узел-обёртка с поворотом вокруг X
        js, bn = RM.parse_glb(out)
        sc = js['scenes'][js.get('scene', 0)]
        js['nodes'].append({'name': 'rx_fix', 'children': list(sc['nodes']), 'rotation': [math.sin(math.radians(rx) / 2), 0.0, 0.0, math.cos(math.radians(rx) / 2)]})
        sc['nodes'] = [len(js['nodes']) - 1]
        out = RM.write_glb(js, bn)
    tb = os.environ.get('SLIM_TMP', dst)                     # временные — по одному слоту на рабочего (на hdd)
    tmp = tb + '.tmp.glb'
    open(tmp, 'wb').write(out)
    print('после optimise', len(out), 'байт')
    res = DG.shrink_keep_details(tmp, dst, LIM)
    for t in res['tried']:
        print('попытка', t)
    if res['ok']:
        print('итог', dst, res['bytes'], 'байт', f"доля граней {res['ratio']}, ошибка {res['error']}", 'OK')
        phone_step(dst)
        return 0
    json.dump(res, open(dst + '.lost.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    if res['lost']:
        print('ОТКАЗ: пропали детали — ' + DG.names({'потеряно': res['lost']}))
        return 3
    print('БОЛЬШЕ 5 МБ даже при самом редком упрощении')
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
