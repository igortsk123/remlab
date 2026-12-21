#!/usr/bin/env python3
"""Конвейер 6 (Z99, T-20261221-k6-3dprint; владелец TG 3792/3798): граф владельца ComfyUI-3DPrintNodes `pixal3d-direct3d-ultratex.json` → API-форма для воркера.

Граф владельца выложен в виде для экрана ComfyUI (узлы и связи). Воркер ComfyUI принимает только API-форму (`{id: {class_type, inputs}}`), поэтому здесь —
перевод, тот же, что делает экран ComfyUI при «Queue»:
  • заметки (Note, MarkdownNote) и выключенные узлы (mode 2) — не идут;
  • обойдённые узлы (mode 4, ступень Direct3D 1536) — убираются, связь идёт сквозь узел по типу (как у экрана: вход того же типа);
  • подграф «Control Settings» раскрывается: его узлы получают id «<узел подграфа>:<узел внутри>», значения — из полей узла подграфа;
  • значения полей — по порядку полей узла, «fixed/randomize…» после зерна (control_after_generate) пропускаются.
Значения графа НЕ меняются (правило владельца: настройки из графа, TG 5116). Вход и выход задания ставит воркер (`worker_trellis.k6_graph`), здесь их нет.

Файл владельца лежит рядом (`k6/pixal3d-direct3d-ultratex.json`, коммит автора K6_UI_REF) и сверяется по sha256 — подмена файла видна тестом.
Запуск: `python3 graf_k6.py` печатает API-форму; `--check` сверяет её с K6_PROMPT воркера (код 0 — совпало)."""
from __future__ import annotations

import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
K6_UI = os.path.join(HERE, 'k6', 'pixal3d-direct3d-ultratex.json')
K6_UI_REF = '133214adb4d831199d57a5f34c044e463459173a'                 # bentay85/ComfyUI-3DPrintNodes, main 21.12.2026
K6_UI_SHA = '95a14ec560c46a546af7d110093855486581f88f71c8a0d558b5676f807e7678'
NE_IDUT = {'Note', 'MarkdownNote'}
CONTROL = {'fixed', 'increment', 'decrement', 'randomize'}
HVOST_EKRANA = {'LoadImage': 1}                                        # значения кнопок экрана в конце списка (у LoadImage — «upload»), во вход не идут
VVOD, VYVOD = -10, -20                                                 # узлы входа и выхода внутри подграфа


def _links(links) -> dict:
    """Связи экрана → {id: (откуда_узел, откуда_слот, куда_узел, куда_слот, тип)}; в подграфе связи — словари."""
    out = {}
    for x in links or []:
        if isinstance(x, dict):
            out[x['id']] = (x['origin_id'], x['origin_slot'], x['target_id'], x['target_slot'], x.get('type'))
        else:
            out[x[0]] = (x[1], x[2], x[3], x[4], x[5])
    return out


def _polya(node: dict) -> dict:
    """Значения полей узла по именам. Лишние значения сверх числа полей — «control_after_generate» после INT-поля (зерно, PrimitiveInt): пропускаются."""
    widgets = [i for i in node.get('inputs') or [] if i.get('widget')]
    vals = node.get('widgets_values')
    if vals is None:
        return {}
    if isinstance(vals, dict):
        return {w['name']: vals[w['name']] for w in widgets if w['name'] in vals}
    vals = list(vals)[:len(vals) - HVOST_EKRANA.get(node['type'], 0)]
    lishnie = len(vals) - len(widgets)
    out, j = {}, 0
    for w in widgets:
        if j >= len(vals):
            raise ValueError(f'узел {node["id"]} {node["type"]}: значений меньше, чем полей')
        out[w['name']] = vals[j]
        j += 1
        if lishnie > 0 and w.get('type') == 'INT' and j < len(vals) and vals[j] in CONTROL:
            j += 1
            lishnie -= 1
    if j != len(vals):
        raise ValueError(f'узел {node["id"]} {node["type"]}: значений {len(vals)}, разобрано {j} — порядок полей не сошёлся')
    return out


def ui2api(ui: dict) -> dict:
    """Граф экрана → API-форма. Поддержано то, что есть в графе владельца: обход (mode 4), заметки, один уровень подграфов из простых узлов."""
    subgraphs = {s['id']: s for s in (ui.get('definitions') or {}).get('subgraphs') or []}
    nodes = {str(n['id']): n for n in ui['nodes']}
    links = _links(ui['links'])
    api: dict = {}
    vyhody_podgrafov: dict = {}                                         # (id узла подграфа, слот) → [id внутреннего узла, слот]

    def istochnik(link_id):
        """Связь → [узел, слот] с учётом обойдённых узлов и выходов подграфа; None — связи нет."""
        if link_id is None:
            return None
        o_id, o_slot, _, _, typ = links[link_id]
        n = nodes[str(o_id)]
        if n.get('mode') == 4:                                          # обход: вход того же типа (сперва тот же номер слота, потом первый подходящий)
            ins = n.get('inputs') or []
            cand = ([ins[o_slot]] if o_slot < len(ins) and ins[o_slot].get('type') == typ else []) + [i for i in ins if i.get('type') == typ]
            for i in cand:
                if i.get('link') is not None:
                    return istochnik(i['link'])
            raise ValueError(f'обойдённый узел {o_id}: нет входа типа {typ} для выхода {o_slot}')
        if n['type'] in subgraphs:
            return vyhody_podgrafov[(str(o_id), o_slot)]
        return [str(o_id), o_slot]

    for nid, n in nodes.items():                                        # подграфы — раскрыть
        sg = subgraphs.get(n['type'])
        if not sg:
            continue
        s_links = _links(sg.get('links'))
        vnesh = _polya(n)
        vhody = [vnesh.get(i['name']) if i.get('link') is None else istochnik(i['link']) for i in n.get('inputs') or []]
        for vn in sg['nodes']:
            if vn['type'] in NE_IDUT or vn.get('mode') in (2, 4):
                raise ValueError(f'подграф {sg.get("name")}: узел {vn["id"]} {vn["type"]} (mode {vn.get("mode")}) — не поддержано')
            polya = _polya(vn)
            inputs = {}
            for i in vn.get('inputs') or []:
                l = i.get('link')
                if l is None:
                    if i['name'] in polya:
                        inputs[i['name']] = polya[i['name']]
                    continue
                o_id, o_slot = s_links[l][:2]
                inputs[i['name']] = vhody[o_slot] if o_id == VVOD else [f'{nid}:{o_id}', o_slot]
            api[f'{nid}:{vn["id"]}'] = {'class_type': vn['type'], 'inputs': inputs, '_meta': {'title': vn.get('title') or vn['type']}}
        for l in s_links.values():
            if l[2] == VYVOD:
                vyhody_podgrafov[(nid, l[3])] = [f'{nid}:{l[0]}', l[1]]

    for nid, n in nodes.items():
        if n['type'] in NE_IDUT or n['type'] in subgraphs or n.get('mode') in (2, 4):
            continue
        polya = _polya(n)
        inputs = {}
        for i in n.get('inputs') or []:
            src = istochnik(i.get('link'))
            if src is not None:
                inputs[i['name']] = src
            elif i['name'] in polya:
                inputs[i['name']] = polya[i['name']]
        api[nid] = {'class_type': n['type'], 'inputs': inputs, '_meta': {'title': n.get('title') or n['type']}}
    return dict(sorted(api.items(), key=lambda kv: (kv[0].split(':')[0].zfill(6), kv[0])))


def zagruzit(path: str = K6_UI) -> dict:
    raw = open(path, 'rb').read()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != K6_UI_SHA:
        raise ValueError(f'граф владельца подменён: sha256 {sha[:12]}…, ждали {K6_UI_SHA[:12]}…')
    return json.loads(raw)


def api_k6() -> dict:
    return ui2api(zagruzit())


def main(argv: list) -> int:
    api = api_k6()
    if '--check' in argv:
        sys.path.insert(0, HERE)
        import worker_trellis as W
        if W.K6_PROMPT != api:
            raise SystemExit('K6_PROMPT воркера не совпадает с переводом графа владельца — пересобрать: python3 graf_k6.py')
        print(f'K6_PROMPT = перевод графа владельца ({len(api)} узлов)')
        return 0
    print(json.dumps(api, ensure_ascii=False, separators=(',', ':')))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
