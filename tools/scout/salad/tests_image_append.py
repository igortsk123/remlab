#!/usr/bin/env python3
"""Тонкий слой поверх образа в реестре (image_append.py) и образ под Clore (Dockerfile.clore, clore_entrypoint.sh) — без сети, реестр подменён."""
import io
import json
import os
import re
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import image_append as IA  # noqa: E402
sys.path.insert(0, os.path.dirname(HERE))
import remlab_tmp  # noqa: E402  временное теста — на диске, папка убирается при выходе (T-20261107-13)
remlab_tmp.use('tests_image_append')

FAILS = []


def ok(cond, name):
    print(('  ок  ' if cond else '  НЕТ ') + name)
    if not cond:
        FAILS.append(name)


BASE_CFG = {'created': '2026-12-12T08:08:00Z', 'config': {'Cmd': ['python3', '/app/worker_trellis.py'], 'Env': ['PATH=/x']}, 'rootfs': {'diff_ids': ['sha256:a']}, 'history': []}
BASE_MAN = {'schemaVersion': 2, 'mediaType': 'application/vnd.docker.distribution.manifest.v2+json',
            'config': {'mediaType': 'c', 'digest': 'sha256:cfg', 'size': 1}, 'layers': [{'mediaType': IA.DOCKER_LAYER, 'digest': 'sha256:l0', 'size': 1}]}


class Fake:
    zapisi: list = []
    anon = None

    def __init__(self, host, repo, anon=False):
        self.repo = repo
        Fake.anon = anon

    def call(self, method, url, body=None, headers=None, ok=()):
        if method == 'GET':
            return 200, json.dumps(BASE_MAN if '/manifests/' in url else BASE_CFG).encode(), {}
        Fake.zapisi.append((method, url, body))
        return 201, b'', {}

    def put_blob(self, data):
        Fake.zapisi.append(('BLOB', IA.sha(data), data))
        return IA.sha(data)

    def stream(self, digest):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as t:
            data = b'ID=ubuntu\nVERSION_ID="24.04"\n'
            ti = tarfile.TarInfo('usr/lib/os-release')
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
        buf.seek(0)
        return buf


def tar_sloya(path, mtime, lishnee=True, distro=None):
    with tarfile.open(path, 'w') as t:
        def add(name, data=None, mode=0o755):
            ti = tarfile.TarInfo(name)
            ti.mode, ti.uid, ti.mtime = mode, 1000, mtime
            if data is None:
                ti.type = tarfile.DIRTYPE
                t.addfile(ti)
            else:
                ti.size = len(data)
                t.addfile(ti, io.BytesIO(data))
        if lishnee:
            add('opt', mode=0o700)
            add('etc/passwd', b'chuzhoe', 0o644)
        add('opt/clore')
        if distro:
            add('opt/clore/distro', distro.encode() + b'\n', 0o644)
        add('opt/clore/entrypoint.sh', b'#!/bin/bash\n', 0o755)
        add('opt/clore/authorized_keys', b'ssh-ed25519 AAAA x\n', 0o644)


def zapusk(argv):
    Fake.zapisi = []
    buf, out = io.StringIO(), sys.stdout
    sys.argv, sys.stdout = ['image_append.py', *argv], buf
    try:
        kod = IA.main()
    except SystemExit as e:
        kod = e.code
    finally:
        sys.stdout = out
    return kod, buf.getvalue()


IA.Reg = Fake
CMD = '["bash","/opt/clore/entrypoint.sh"]'
with tempfile.TemporaryDirectory() as d:
    a, b = os.path.join(d, 'a.tar'), os.path.join(d, 'b.tar')
    tar_sloya(a, 111)
    tar_sloya(b, 222)
    obshchee = ['--base', 'ghcr.io/o/r@sha256:' + 'a' * 64, '--tag', 't', '--only', 'opt/clore', '--cmd', CMD]
    k1, v1 = zapusk([*obshchee, '--tar', a, '--dry-run'])
    ok(k1 == 0 and not Fake.zapisi and Fake.anon is True, 'сухой прогон: в реестр ничего, ключ не берётся')
    k2, v2 = zapusk([*obshchee, '--tar', b, '--dry-run'])
    budushchij = re.findall(r'@(sha256:[0-9a-f]{64})', v1)
    ok(bool(budushchij) and budushchij == re.findall(r'@(sha256:[0-9a-f]{64})', v2), 'digest повторяется при другом времени файлов')
    k3, _v3 = zapusk([*obshchee, '--tar', a])
    bloby = [z for z in Fake.zapisi if z[0] == 'BLOB']
    man = json.loads([z for z in Fake.zapisi if z[0] == 'PUT'][-1][2])
    cfg = json.loads(bloby[1][2])
    ok(k3 == 0 and len(man['layers']) == 2 and man['layers'][0]['digest'] == 'sha256:l0', 'настоящий прогон: слои основы как были + один наш')
    ok(IA.sha(json.dumps(man, separators=(',', ':')).encode()) in budushchij, 'запушенный digest тот, что показал сухой прогон')
    ok(cfg['config']['Cmd'] == json.loads(CMD) and cfg['config']['Env'] == ['PATH=/x'], 'команда запуска заменена, окружение основы цело')
    with tarfile.open(fileobj=io.BytesIO(bloby[0][2]), mode='r:gz') as t:
        m = {x.name: (x.mode, x.uid) for x in t.getmembers()}
    ok(sorted(m) == ['opt/clore', 'opt/clore/authorized_keys', 'opt/clore/entrypoint.sh'], 'в слое только /opt/clore: ни /etc, ни прав на /opt из tar')
    ok(m['opt/clore/entrypoint.sh'] == (0o755, 0) and m['opt/clore/authorized_keys'] == (0o644, 0), 'права из tar, владелец root')
    ok(zapusk([*obshchee, '--tar', a, '--only', 'var'])[0] not in (0, None) and not Fake.zapisi, '−контроль: под --only пусто → отказ без записи')
    ok(zapusk(['--base', 'ghcr.io/o/r@sha256:' + 'a' * 64, '--tag', 't', '--tar', a])[0] not in (0, None), '−контроль: --tar без --only → отказ')
    s24, s22 = os.path.join(d, 's24.tar'), os.path.join(d, 's22.tar')
    tar_sloya(s24, 1, distro='ubuntu 24.04')
    tar_sloya(s22, 1, distro='ubuntu 22.04')
    k4, v4 = zapusk([*obshchee, '--tar', s24, '--dry-run'])
    ok(k4 == 0 and 'ubuntu 24.04' in v4 and "Cmd=['bash', '/opt/clore/entrypoint.sh']" in v4, 'слой под дистрибутив основы принят; сухой прогон показывает Cmd нового конфига')
    k5, _v5 = zapusk([*obshchee, '--tar', s22])
    ok(k5 not in (0, None) and not Fake.zapisi, '−контроль: слой 22.04 на основу 24.04 → отказ без записи')

man = {'layers': [{'digest': f'sha256:l{i}', 'size': 10 ** 9} for i in range(4)]}
cfg = {'rootfs': {'diff_ids': list('abcd')}, 'history': [{'n': 0}, {'n': 'e', 'empty_layer': True}, {'n': 1}, {'n': 2}, {'n': 3}]}
IA.sys.stdout, out = io.StringIO(), IA.sys.stdout
IA.vybrosit_sloi(man, cfg, '1,2')
IA.sys.stdout = out
ok([x['digest'] for x in man['layers']] == ['sha256:l0', 'sha256:l3'] and cfg['rootfs']['diff_ids'] == ['a', 'd'], 'выброшенные слои уходят из манифеста и diff_ids')
ok([h['n'] for h in cfg['history']] == [0, 'e', 3], 'история: уходят только строки этих слоёв, пустые остаются')
for plohoe in ('0', '9', 'x'):
    try:
        IA.vybrosit_sloi({'layers': [{}, {}]}, {'rootfs': {'diff_ids': ['a', 'b']}}, plohoe)
        otkaz = False
    except SystemExit:
        otkaz = True
    ok(otkaz, f'−контроль: --bez-sloev {plohoe} → отказ')

doc = open(os.path.join(HERE, 'trellis', 'Dockerfile.clore'), encoding='utf-8').read()
shag = open(os.path.join(HERE, '..', 'konveyer', 'shag_gen.py'), encoding='utf-8').read()
osnova = re.search(r"^IMAGE = '([^']+)'", shag, re.M).group(1)
ok(re.search(r'^ARG BASE=(\S+)', doc, re.M).group(1) == osnova, 'основа Dockerfile.clore = shag_gen.IMAGE (сменили образ конвейера — пересобрать и под Clore)')
vhod = open(os.path.join(HERE, 'trellis', 'clore_entrypoint.sh'), encoding='utf-8').read()
ok('PasswordAuthentication=no' in vhod and 'PermitRootLogin=prohibit-password' in vhod, 'вход только по ключу')
kod = [x.strip() for x in vhod.splitlines() if x.strip() and not x.lstrip().startswith('#')]
ok('/usr/sbin/sshd' in vhod and kod[-1] == 'exec sleep infinity' and not any('worker' in x or 'python' in x for x in kod), 'поднимает только sshd и ждёт; воркер из основы не запускает')
mal = open(os.path.join(HERE, 'trellis', 'Dockerfile.clore-k4'), encoding='utf-8').read()
kom = '\n'.join(x for x in mal.splitlines() if not x.lstrip().startswith('#'))
ok('FROM nvidia/cuda:12.8.1-runtime-ubuntu24.04@sha256:' in kom and 'python3-venv' in kom, 'малая основа к4: cuda 12.8 runtime по digest и venv')
ok('COPY' not in kom and 'openssh' not in kom and 'worker' not in kom, 'в малой основе нет кода и ключей; sshd — только слоем Dockerfile.clore (ключи хоста не в образе)')
import salad.trellis.boot_wangp as BW  # noqa: E402
ok(all(p in kom for p in BW.APT if p != 'libglib2.0-0') and 'libglib2.0-0t64' in kom, 'системные пакеты boot_wangp уже в основе')
ok('ARG DEBS_FROM=ubuntu:24.04' in doc and 'FROM ${DEBS_FROM} AS debs' in doc, 'выпуск пакетов задаётся DEBS_FROM')
ok('ssh-ed25519 ' not in doc + vhod and 'PRIVATE KEY' not in doc + vhod, 'ключей в репозитории нет')

print('всё в норме' if not FAILS else f'ПРОВАЛОВ: {len(FAILS)}')
sys.exit(1 if FAILS else 0)
