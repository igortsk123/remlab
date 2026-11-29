#!/usr/bin/env python3
"""Снимок читателя П для /try С3 (план `try-uluchshatel-01`, совет 93 п.1): живой снимок ZHIVOY побайтно + ОДНА правка `opus_agent.build_message`
по образцу пробы 21 (`proba-perer/agent-P/diff.txt`): задание читателя → строка Б (`STROKA-B3.txt` a02a7830, файлом В снимке рядом с opus_agent.py —
зафиксирован его SHA256SUMS) → PNG схемы улучшателя → исходная JPEG листа. Схема — файл `TRY_ULUCHSH_SHEMA` (путь PNG от воркера); нет переменной или
файла — исключение (отказ листа с причиной), а не тихое чтение без схемы под именем П.

  python tools/floorplan/try_uluchsh_snimok.py [--base <снимок|указатель>] [--dest <папка>]

По умолчанию база — указатель ZHIVOY (строка 1 — папка, строка 2 — sha256 её SHA256SUMS; сверяется), назначение —
`voronka/versii/<ГГГГММДД-ЧЧММ>-uluchsh-P`. ZHIVOY не меняется (сверка до и после). База сперва сверяется со своим SHA256SUMS (лишний/нет/не тот
хеш — отказ). В .py/.sh/.mjs и KAK-ZAPUSKAT.md абсолютный путь папки базы заменён на путь новой (как у прочих сборщиков voronka). Изменены по
содержанию ТОЛЬКО opus_agent.py (+ путь) и добавлен STROKA-B3.txt; MANIFEST.md, SHA256SUMS, SNIMOK.md пишутся заново. Только чтение источников; $0.
Код возврата: 0 собрано · 1 отказ с причиной."""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
W = Path(os.path.expanduser('~/remlab-logs/etazhi-walls'))
ZHIVOY = W / 'voronka' / 'ZHIVOY'
VERSII = W / 'voronka' / 'versii'
STROKA_SRC = HERE / 'uluchsh' / 'STROKA-B3.txt'
STROKA_MD5 = 'a02a78301192e2c0a85c82de943ecaf4'
OA = 'tools/floorplan/opus_agent.py'
STROKA_REL = 'tools/floorplan/STROKA-B3.txt'
TEXT_EXT = ('.py', '.sh', '.mjs')
REGEN = {'MANIFEST.md', 'SHA256SUMS', 'SNIMOK.md'}

OLD_BM = '''def build_message(prompt, img):
    return {'type': 'user', 'message': {'role': 'user', 'content': [
        {'type': 'text', 'text': prompt},
        {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': base64.b64encode(img).decode()}}]}}
'''
NEW_BM = '''def build_message(prompt, img, cid=None):
    """/try С3, читатель П (проба 21, агент Б): задание читателя → STROKA-B3.txt снимка отдельным текстом → схема улучшателя (PNG) → исходная JPEG.
    Схема — файл TRY_ULUCHSH_SHEMA (от воркера /try). Нет переменной или файла — исключение (отказ листа с причиной), не чтение без схемы."""
    stroka = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'STROKA-B3.txt'), encoding='utf-8').read().strip()
    shema = open(os.environ['TRY_ULUCHSH_SHEMA'], 'rb').read()
    return {'type': 'user', 'message': {'role': 'user', 'content': [
        {'type': 'text', 'text': prompt},
        {'type': 'text', 'text': stroka},
        {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': base64.b64encode(shema).decode()}},
        {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': base64.b64encode(img).decode()}}]}}
'''
OLD_CALL = '        msg = build_message(prompt, img)\n'
NEW_CALL = '        msg = build_message(prompt, img, cid)\n'


class Otkaz(Exception):
    pass


def sha_b(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def read_sums(d: Path) -> dict:
    sums = {}
    for ln in (d / 'SHA256SUMS').read_text(encoding='utf-8').splitlines():
        if ln.strip():
            h, rel = ln.split('  ', 1)
            sums[rel] = h
    return sums


def baza(spec: Path) -> tuple[Path, str | None]:
    """Папка базы и (у указателя) sha256 её SHA256SUMS из указателя."""
    if spec.is_file():
        lines = [x.strip() for x in spec.read_text(encoding='utf-8').splitlines() if x.strip()]
        if not lines:
            raise Otkaz('указатель %s пуст' % spec)
        return (spec.parent / lines[0]).resolve(), (lines[1] if len(lines) > 1 else None)
    if spec.is_dir():
        return spec.resolve(), None
    raise Otkaz('база %s не найдена' % spec)


def sverit(base: Path, ptr_sha: str | None) -> dict:
    sums = read_sums(base)
    if ptr_sha and sha_b((base / 'SHA256SUMS').read_bytes()) != ptr_sha:
        raise Otkaz('SHA256SUMS базы ≠ указателю')
    on_disk = set()
    for dp, dn, fn in os.walk(base):
        dn[:] = [x for x in dn if x != '__pycache__']
        for f in fn:
            rel = os.path.relpath(os.path.join(dp, f), base)
            if rel not in ('SHA256SUMS', 'SNIMOK.md') and not f.endswith('.pyc'):
                on_disk.add(rel)
    extra, miss = sorted(on_disk - set(sums)), sorted(set(sums) - on_disk)
    if extra or miss:
        raise Otkaz('база не равна своему SHA256SUMS: лишние %s, нет %s' % (extra[:5], miss[:5]))
    bad = [r for r, h in sums.items() if sha_b((base / r).read_bytes()) != h]
    if bad:
        raise Otkaz('sha256 файлов базы не сошлись с SHA256SUMS: %s' % bad[:5])
    return sums


def pravka_oa(txt: str) -> str:
    """Правка opus_agent ровно один раз в каждом месте; иначе — отказ (база не та, что у пробы)."""
    for old, what in ((OLD_BM, 'build_message'), (OLD_CALL, 'msg = build_message(prompt, img)')):
        if txt.count(old) != 1:
            raise Otkaz('в opus_agent.py базы «%s» встречается %d раз(а), нужно ровно 1' % (what, txt.count(old)))
    return txt.replace(OLD_BM, NEW_BM).replace(OLD_CALL, NEW_CALL)


def sobrat(base_spec: Path, dest: Path, zhivoy: Path = ZHIVOY, versii: Path = VERSII) -> dict:
    stroka = STROKA_SRC.read_bytes()
    if hashlib.md5(stroka).hexdigest() != STROKA_MD5:
        raise Otkaz('md5 строки Б в репо не %s' % STROKA_MD5)
    zh_before = zhivoy.read_bytes() if zhivoy.is_file() else None
    base, ptr_sha = baza(base_spec)
    dest = dest.resolve() if dest.exists() else Path(os.path.abspath(dest))
    if (str(dest) + '/').startswith(str(base) + '/'):
        raise Otkaz('папка назначения внутри базы')
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise Otkaz('папка назначения уже есть и не пуста: %s' % dest)
    sums = sverit(base, ptr_sha)
    if OA not in sums:
        raise Otkaz('в базе нет %s' % OA)
    if STROKA_REL in sums:
        raise Otkaz('в базе уже есть %s' % STROKA_REL)
    plan, nrep = {}, {}
    sb, sd = str(base), str(dest)
    for rel in sorted(sums):
        if rel in REGEN:
            continue
        p = base / rel
        data, mode, src = p.read_bytes(), p.stat().st_mode & 0o777, 'база побайтно'
        if rel.endswith(TEXT_EXT) or rel == 'KAK-ZAPUSKAT.md':
            t = data.decode('utf-8')
            n = t.count(sb)
            if n:
                data, nrep[rel], src = t.replace(sb, sd).encode('utf-8'), n, 'база + путь папки ×%d' % n
        plan[rel] = [data, mode, src]
    plan[OA][0] = pravka_oa(plan[OA][0].decode('utf-8')).encode('utf-8')
    plan[OA][2] += ' + build_message читателя П (строка Б → схема PNG → лист)'
    plan[STROKA_REL] = [stroka, 0o644, 'репо tools/floorplan/uluchsh/STROKA-B3.txt md5 %s' % STROKA_MD5]
    def ozhid(rel: str) -> bytes:
        b = (base / rel).read_bytes()
        return b.decode('utf-8').replace(sb, sd).encode('utf-8') if rel in nrep else b
    changed = sorted(r for r in plan if r in sums and r != 'KAK-ZAPUSKAT.md' and plan[r][0] != ozhid(r))
    if changed != [OA]:
        raise Otkaz('по содержанию (кроме пути папки) изменилось не ровно opus_agent.py: %s' % changed)
    name = dest.name
    kak = plan['KAK-ZAPUSKAT.md'][0].decode('utf-8')
    plan['KAK-ZAPUSKAT.md'][0] = ('# СНИМОК %s = %s + читатель П /try С3 (строка Б, схема улучшателя; TRY_ULUCHSH_SHEMA). Инструкция базы ниже, пути — этой папки.\n\n'
                                  % (name, base.name) + kak).encode('utf-8')
    mf = (base / 'MANIFEST.md').read_text(encoding='utf-8').replace(sb, sd)
    mf = ('# MANIFEST %s (/try С3, читатель П; план try-uluchshatel-01, совет 93 п.1; сборщик tools/floorplan/try_uluchsh_snimok.py)\n'
          '- база: %s ПОБАЙТНО (SHA256SUMS базы сошлись, %d файлов), путь папки заменён в %d файлах\n'
          '- изменён ТОЛЬКО %s: build_message — задание → STROKA-B3.txt → PNG схемы (TRY_ULUCHSH_SHEMA) → JPEG листа (как agent-P пробы 21); вызов — с cid\n'
          '- добавлен %s (md5 %s)\n- не менялись: ZHIVOY, прочие снимки voronka\n\n## MANIFEST базы (пути — этой папки)\n\n'
          % (name, base.name, len(sums), len(nrep), OA, STROKA_REL, STROKA_MD5)) + mf
    plan['MANIFEST.md'] = [mf.encode('utf-8'), 0o664, 'сгенерирован сборкой']
    dest.mkdir(parents=True, exist_ok=True)
    for rel, (data, mode, _) in sorted(plan.items()):
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        os.chmod(p, mode or 0o644)
    allsums = sorted((sha_b((dest / r).read_bytes()), r) for r in plan)
    bad = [r for h, r in allsums if h != sha_b(plan[r][0])]
    if bad:
        raise Otkaz('записанное не совпало с планом: %s' % bad[:5])
    if sorted(r for _, r in allsums) != sorted(set(sums) | {STROKA_REL}):
        raise Otkaz('состав ≠ база + STROKA-B3.txt')
    (dest / 'SHA256SUMS').write_text(''.join('%s  %s\n' % (h, r) for h, r in sorted(allsums, key=lambda x: x[1])), encoding='utf-8')
    with open(dest / 'SNIMOK.md', 'w', encoding='utf-8') as f:
        f.write('# Снимок читателя П %s\n\n' % name)
        f.write('- база %s (SHA256SUMS сошлись до сборки%s); изменён по содержанию только %s, добавлен %s; путь папки → этой в %d файлах\n'
                % (base, ', указатель ZHIVOY сошёлся' if ptr_sha else '', OA, STROKA_REL, len(nrep)))
        f.write('- sha256 opus_agent.py: база %s → П %s\n' % (sums[OA], sha_b(plan[OA][0])))
        f.write('- собран: %s UTC; база только читалась\n- формат строки: sha256  путь  |  источник\n\n' % time.strftime('%Y-%m-%d %H:%M', time.gmtime()))
        for h, r in sorted(allsums, key=lambda x: x[1]):
            f.write('%s  %s  |  %s\n' % (h, r, plan[r][2]))
    zh_after = zhivoy.read_bytes() if zhivoy.is_file() else None
    if zh_before != zh_after:
        raise Otkaz('ZHIVOY изменился во время сборки — проверить вручную')
    return {'dest': str(dest), 'files': len(allsums), 'base': str(base), 'sums_sha': sha_b((dest / 'SHA256SUMS').read_bytes()), 'nrep': len(nrep),
            'oa_sha': sha_b(plan[OA][0])}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--base', default=str(ZHIVOY))
    ap.add_argument('--dest', default=None)
    a = ap.parse_args(argv)
    dest = Path(os.path.expanduser(a.dest)) if a.dest else VERSII / (time.strftime('%Y%m%d-%H%M', time.gmtime()) + '-uluchsh-P')
    try:
        r = sobrat(Path(os.path.expanduser(a.base)), dest)
    except (Otkaz, OSError, ValueError) as e:
        print('ОТКАЗ · %s' % e)
        return 1
    print('СОБРАНО · %(dest)s · %(files)d файлов · база %(base)s · путь заменён в %(nrep)d · SHA256SUMS %(sums_sha)s · opus_agent %(oa_sha)s' % r)
    return 0


if __name__ == '__main__':
    sys.exit(main())
