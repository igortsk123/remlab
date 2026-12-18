#!/usr/bin/env python3
"""Оригинал каждой выкладываемой на /rt/ модели — в галерею рендера (`~/scout-scenes/mesh-pilot-gallery/<sid>/model.glb`), ТОЛЬКО ДОБАВЛЕНИЕ.
Зачем (T-20261218-mesh-bez-fajla): тур берёт модель по индексу сайта, а «Сделать фото» читает файл с диска (`scene_inputs.mesh_path`: кэш, галерея);
залитая на сайт модель без файла на диске давала 409 inputs_missing. Источник — тот же исходник, из которого собрана копия (`runtime_mesh.fetch_source`:
кэш `flat3d-src`, иначе сайт `mesh-pilot10`). Файл в галерее есть — не трогаем; новый кладём через жёсткую ссылку (не затирает), сверяем sha256 с диска.
Журнал — строка JSON на модель (куда, откуда, байты, sha256, статус). Сбой — код 1: `publish_rt.sh` останавливается до rsync.
Запуск: python galereya_dobavit.py <папка с копиями /rt/>"""
import datetime
import hashlib
import json
import os
import re
import sys
import urllib.request

SRC_BASE = os.environ.get('MESH_HTTP', 'https://remont-lab.online/test/mesh-pilot10').rstrip('/') + '/'
GALLERY = os.path.expanduser(os.environ.get('RT_GALLERY', '~/scout-scenes/mesh-pilot-gallery'))
CACHE = os.path.expanduser(os.environ.get('RT_SRC_CACHE', '~/scout-scenes/flat3d-src'))
LOG = os.path.expanduser(os.environ.get('RT_GALLERY_LOG', '~/scout-scenes/flat3d-rt/galereya-dobavleno.jsonl'))
SID = re.compile(r'^\d+_\d+$')


def site_fetch(sid: str) -> bytes:
    req = urllib.request.Request(f'{SRC_BASE}{sid}/model.glb', headers={'User-Agent': 'remlab-build'})
    with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310 — свой же прод
        return r.read()


def sids_of(src_dir: str) -> list:
    """Полные копии `<sid>.glb` (без -lite, без рабочих .new/.cand/.src)."""
    return sorted(f[:-4] for f in os.listdir(src_dir) if f.endswith('.glb') and SID.match(f[:-4]))


def dobavit(src_dir: str, gallery: str = None, cache: str = None, log_path: str = None, fetch=site_fetch) -> dict:
    gallery, cache, log_path = gallery or GALLERY, cache or CACHE, log_path or LOG
    res = {'added': 0, 'had': 0, 'bad': 0, 'rows': []}
    for sid in sids_of(src_dir):
        dst = os.path.join(gallery, sid, 'model.glb')
        row = {'t': datetime.datetime.now().isoformat(timespec='seconds'), 'sid': sid, 'to': dst}
        if os.path.isfile(dst) and os.path.getsize(dst) > 1000:
            row['status'] = 'есть, не трогаю'
            res['had'] += 1
        else:
            try:
                cached = os.path.join(cache, sid + '.glb')
                if os.path.isfile(cached) and os.path.getsize(cached) > 1000:
                    row['from'], data = cached, open(cached, 'rb').read()
                else:
                    row['from'], data = f'{SRC_BASE}{sid}/model.glb', fetch(sid)
                row['bytes'], row['sha256'] = len(data), hashlib.sha256(data).hexdigest()
                if len(data) <= 1000 or data[:4] != b'glTF':
                    raise ValueError('не GLB или пустой')
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                tmp = dst + '.add'
                with open(tmp, 'wb') as f:
                    f.write(data)
                try:
                    os.link(tmp, dst)       # есть dst (гонка) — FileExistsError, чужой файл не затираем
                except FileExistsError:
                    row['status'] = 'есть, не трогаю'
                    res['had'] += 1
                else:
                    if hashlib.sha256(open(dst, 'rb').read()).hexdigest() != row['sha256']:
                        os.remove(dst)      # наш же только что созданный, не совпал с исходником
                        raise ValueError('sha256 с диска не совпал')
                    row['status'] = 'добавлен'
                    res['added'] += 1
                finally:
                    os.remove(tmp)
            except Exception as e:  # noqa: BLE001
                row['status'] = 'ОТКАЗ: ' + repr(e)[:150]
                res['bad'] += 1
        res['rows'].append(row)
    if res['rows']:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, 'a', encoding='utf-8') as f:
            for r in res['rows']:
                if r['status'] != 'есть, не трогаю':
                    f.write(json.dumps(r, ensure_ascii=False) + '\n')
    return res


def main(argv) -> int:
    if len(argv) != 2 or not os.path.isdir(argv[1]):
        print(__doc__)
        return 2
    r = dobavit(argv[1])
    print(f"галерея рендера: добавлено {r['added']}, уже было {r['had']}, отказов {r['bad']} (журнал {LOG})")
    for x in r['rows']:
        if x['status'].startswith('ОТКАЗ'):
            print('WARN:galereya:', x['sid'], x['status'])
    return 1 if r['bad'] else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
