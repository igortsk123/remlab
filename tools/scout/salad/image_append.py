#!/usr/bin/env python3
"""ТОНКИЙ СЛОЙ КОДА БЕЗ ЛОКАЛЬНОЙ БАЗЫ (T-20261119-104): аналог `crane append` на чистом Python.

ЗАЧЕМ. `docker buildx build -f Dockerfile.code` на DEV тянет в кэш ВСЮ основу (~28 ГБ), а на pakardev свободно ~11 ГБ (проба 19.11:
за 40 с набралось 3,4 ГБ, сборку пришлось снять). Здесь основа не скачивается вообще: берём её манифест и конфиг из реестра, кладём ОДИН новый
слой (файлы кода в /app) и пишем новый манифест под новым тегом. Слои основы остаются те же — реестр их уже держит (тот же репозиторий).

Доступ — готовый `migrate_groups.ghcr_auth()` (тот же, что получает Salad); ключ не печатается и не пишется.

  ~/venvs/scout/bin/python image_append.py --base ghcr.io/igortsk123/mesh-hunyuan@sha256:<digest> --tag mask-<хеш> worker.py preprocess.py …
  ~/venvs/scout/bin/python image_append.py … --dry-run     # слой и конфиг собрать, в реестр не писать (печатает размеры и digest)

Готовый слой (T-20261213-clore): `--tar sloj.tar --only opt/clore` вместо списка файлов — берутся только записи под `--only`, права из tar сохраняются, владелец
root, время 0; `--cmd '["bash","/opt/clore/entrypoint.sh"]'` меняет команду запуска образа. С `--tar` digest образа повторяется от прогона к прогону.
Есть в слое файл `<only>/distro` («ubuntu 24.04») → сверяется с `/etc/os-release` нижнего слоя основы (качается только он), не совпало — отказ: deb-пакеты
чужого выпуска на машине молча не встанут. `--dry-run` ничего не пишет; открытый образ читает БЕЗ ключа, закрытый — со входом.

Выброс слоёв: `--bez-sloev 24,25,26` — слои основы с этими номерами (с 0, по манифесту) в новый образ не входят (веса, которыми задача не пользуется);
вместе со слоем уходят его diff_id и строка истории. Данные не качаются: это только новый манифест из блобов, что реестр уже держит.

Печатает ссылку на новый образ `repo@sha256:<digest манифеста>` — её и передавать группе (`queue_setup.py --image`). Образ другой основы (docker-манифест
вместо OCI) поддержан: тип слоя берётся от основы. Многоплатформенный индекс не поддержан (наши образы — один amd64-манифест) — отказ с причиной.
"""
import argparse
import base64
import gzip
import hashlib
import io
import json
import os
import sys
import tarfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

ACCEPT = ('application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json, '
          'application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json')
OCI_LAYER = 'application/vnd.oci.image.layer.v1.tar+gzip'
DOCKER_LAYER = 'application/vnd.docker.image.rootfs.diff.tar.gzip'


def sha(b: bytes) -> str:
    return 'sha256:' + hashlib.sha256(b).hexdigest()


def split_ref(ref: str) -> tuple[str, str, str]:
    """`ghcr.io/o/r@sha256:…` → (host, repo, reference)."""
    host, _, rest = ref.partition('/')
    if '@' in rest:
        repo, _, tail = rest.partition('@')
    else:
        repo, _, tail = rest.partition(':')
    return host, repo, tail


class Reg:
    def __init__(self, host: str, repo: str, anon: bool = False):
        self.host, self.repo, self.tok, self.anon = host, repo, None, anon

    def _token(self) -> str:
        if self.anon:                                                       # открытый пакет читается без ключа
            return json.loads(urllib.request.urlopen(f'https://{self.host}/token?service={self.host}&scope=repository:{self.repo}:pull', timeout=60).read())['token']
        import migrate_groups as MG
        b = MG.ghcr_auth()['basic']
        basic = base64.b64encode(f"{b['username']}:{b['password']}".encode()).decode()
        url = f'https://{self.host}/token?service={self.host}&scope=repository:{self.repo}:pull,push'
        r = urllib.request.urlopen(urllib.request.Request(url, headers={'Authorization': f'Basic {basic}'}), timeout=60)
        return json.loads(r.read())['token']

    def call(self, method: str, url: str, body: bytes | None = None, headers: dict | None = None, ok=(200, 201, 202, 204)):
        if not url.startswith('http'):
            url = f'https://{self.host}{url}'
        if self.tok is None:
            self.tok = self._token()
        h = {'Authorization': f'Bearer {self.tok}', **(headers or {})}
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, data=body, method=method, headers=h), timeout=600)
            return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            if e.code in ok:
                return e.code, e.read(), e.headers
            raise RuntimeError(f'{method} {url.split("?")[0]} → HTTP {e.code}: {e.read()[:200]!r}') from e

    def stream(self, digest: str):
        """Тело блоба потоком (слой читаем не целиком)."""
        if self.tok is None:
            self.tok = self._token()
        return urllib.request.urlopen(urllib.request.Request(f'https://{self.host}/v2/{self.repo}/blobs/{digest}', headers={'Authorization': f'Bearer {self.tok}'}), timeout=600)

    def blob_exists(self, digest: str) -> bool:
        try:
            self.call('HEAD', f'/v2/{self.repo}/blobs/{digest}')
            return True
        except RuntimeError:
            return False

    def put_blob(self, data: bytes) -> str:
        d = sha(data)
        if self.blob_exists(d):
            return d
        _, _, h = self.call('POST', f'/v2/{self.repo}/blobs/uploads/', b'', {'Content-Length': '0'})
        loc = h['Location']
        sep = '&' if '?' in loc else '?'
        self.call('PUT', f'{loc}{sep}digest={d}', data, {'Content-Type': 'application/octet-stream', 'Content-Length': str(len(data))})
        return d


def make_layer(files: list[str], dest: str) -> tuple[bytes, str]:
    """(gzip-слой, diff_id): файлы кладутся в `dest` (без ведущего «/»), владелец root, права 0644, время — сейчас."""
    raw = io.BytesIO()
    now = int(time.time())
    with tarfile.open(fileobj=raw, mode='w', format=tarfile.GNU_FORMAT) as t:
        for f in files:
            data = open(f, 'rb').read()
            ti = tarfile.TarInfo(name=f'{dest.strip("/")}/{os.path.basename(f)}')
            ti.size, ti.mode, ti.uid, ti.gid, ti.uname, ti.gname, ti.mtime = len(data), 0o644, 0, 0, 'root', 'root', now
            t.addfile(ti, io.BytesIO(data))
    tar = raw.getvalue()
    gz = io.BytesIO()
    with gzip.GzipFile(fileobj=gz, mode='wb', mtime=0, compresslevel=9) as g:
        g.write(tar)
    return gz.getvalue(), sha(tar)


def layer_from_tar(path: str, only: str) -> tuple[bytes, str]:
    """(gzip-слой, diff_id) из готового tar (`docker build -o type=tar`): только записи под `only`, по имени, владелец root, время 0, права как в tar."""
    only = only.strip('/')
    raw = io.BytesIO()
    with tarfile.open(path) as src, tarfile.open(fileobj=raw, mode='w', format=tarfile.GNU_FORMAT) as t:
        vzyato = 0
        for m in sorted(src.getmembers(), key=lambda x: x.name):
            name = m.name.removeprefix('./').strip('/')
            if name != only and not name.startswith(only + '/'):
                continue
            if not (m.isfile() or m.isdir()):
                sys.exit(f'{name}: в слое только файлы и папки')
            m.name, m.uid, m.gid, m.uname, m.gname, m.mtime, m.pax_headers = name, 0, 0, 'root', 'root', 0, {}
            t.addfile(m, src.extractfile(m) if m.isfile() else None)
            vzyato += m.isfile()
    if not vzyato:
        sys.exit(f'{path}: под «{only}» нет ни одного файла')
    tar = raw.getvalue()
    gz = io.BytesIO()
    with gzip.GzipFile(fileobj=gz, mode='wb', mtime=0, compresslevel=9) as g:
        g.write(tar)
    return gz.getvalue(), sha(tar)


def distro_sloya(path: str, only: str) -> str | None:
    """Под какой выпуск собраны пакеты слоя: содержимое `<only>/distro`."""
    with tarfile.open(path) as t:
        for m in t.getmembers():
            if m.isfile() and m.name.removeprefix('./') == only.strip('/') + '/distro':
                return t.extractfile(m).read().decode().strip()
    return None


def distro_osnovy(reg, man: dict) -> str | None:
    """«ubuntu 24.04» из os-release нижнего слоя основы."""
    with reg.stream(man['layers'][0]['digest']) as r, tarfile.open(fileobj=r, mode='r|*') as t:
        for m in t:
            if m.isfile() and m.name.removeprefix('./') in ('etc/os-release', 'usr/lib/os-release'):
                kv = dict(x.split('=', 1) for x in t.extractfile(m).read().decode().splitlines() if '=' in x)
                return f'{kv.get("ID", "").strip(chr(34))} {kv.get("VERSION_ID", "").strip(chr(34))}'.strip()
    return None


def vybrosit_sloi(man: dict, cfg: dict, nomera: str) -> None:
    """Убрать из манифеста и конфига основы слои с номерами `nomera`. Нижний слой (os-release) не убирается; история без пары со слоями — отказ."""
    try:
        lishnie = {int(x) for x in nomera.split(',')}
    except ValueError:
        sys.exit(f'--bez-sloev: «{nomera}» — нужны номера через запятую')
    n = len(man['layers'])
    if not all(0 < i < n for i in lishnie):
        sys.exit(f'--bez-sloev: номера 1…{n - 1}, нижний слой остаётся')
    istoriya = cfg.get('history') or []
    so_sloem = [j for j, h in enumerate(istoriya) if not h.get('empty_layer')]
    if len(cfg['rootfs']['diff_ids']) != n or len(so_sloem) not in (0, n):
        sys.exit('--bez-sloev: слои манифеста, diff_ids и история не сходятся по числу')
    ushlo = sum(man['layers'][i].get('size', 0) for i in lishnie)
    man['layers'] = [x for i, x in enumerate(man['layers']) if i not in lishnie]
    cfg['rootfs']['diff_ids'] = [x for i, x in enumerate(cfg['rootfs']['diff_ids']) if i not in lishnie]
    if so_sloem:
        mimo = {so_sloem[i] for i in lishnie}
        cfg['history'] = [h for j, h in enumerate(istoriya) if j not in mimo]
    print(f'без слоёв {sorted(lishnie)}: минус {ushlo / 1e9:.2f} ГБ, осталось {len(man["layers"])} ({sum(x.get("size", 0) for x in man["layers"]) / 1e9:.2f} ГБ)')


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', required=True)
    ap.add_argument('--tag', required=True)
    ap.add_argument('--dest', default='/app')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('files', nargs='*')
    ap.add_argument('--tar', help='готовый слой (tar) вместо списка файлов')
    ap.add_argument('--only', help='с --tar: какой путь из tar брать (без ведущего «/»)')
    ap.add_argument('--cmd', help='новая команда запуска образа, JSON-список')
    ap.add_argument('--bez-sloev', help='номера слоёв основы (с 0) через запятую, которые не брать')
    a = ap.parse_args()
    if bool(a.tar) == bool(a.files):
        ap.error('нужно что-то одно: список файлов или --tar')
    if a.tar and not (a.only or '').strip('/'):
        ap.error('с --tar нужен --only: чужие папки из tar переписали бы права в основе')
    cmd = json.loads(a.cmd) if a.cmd else None
    if cmd is not None and not (isinstance(cmd, list) and cmd and all(isinstance(x, str) for x in cmd)):
        ap.error('--cmd — непустой JSON-список строк')
    host, repo, ref = split_ref(a.base)
    reg = Reg(host, repo, anon=a.dry_run)
    try:
        _, mbytes, _ = reg.call('GET', f'/v2/{repo}/manifests/{ref}', headers={'Accept': ACCEPT})
    except (RuntimeError, urllib.error.HTTPError):
        if not a.dry_run:
            raise
        reg = Reg(host, repo)                                               # закрытый пакет: читаем со входом
        _, mbytes, _ = reg.call('GET', f'/v2/{repo}/manifests/{ref}', headers={'Accept': ACCEPT})
    man = json.loads(mbytes)
    if 'layers' not in man:
        sys.exit(f'основа — не одиночный манифест ({man.get("mediaType")}): индекс платформ не поддержан')
    _, cbytes, _ = reg.call('GET', f'/v2/{repo}/blobs/{man["config"]["digest"]}')
    nado = distro_sloya(a.tar, a.only) if a.tar else None
    if nado:
        est = distro_osnovy(reg, man)
        if est != nado:
            sys.exit(f'слой собран под «{nado}», а основа — «{est}»: соберите слой с --build-arg DEBS_FROM под основу')
        print(f'дистрибутив слоя и основы: {est}')
    cfg = json.loads(cbytes)
    if a.bez_sloev:
        vybrosit_sloi(man, cfg, a.bez_sloev)
    layer, diff_id = layer_from_tar(a.tar, a.only) if a.tar else make_layer(a.files, a.dest)
    kogda = cfg.get('created') if a.tar else time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    if cmd:
        cfg.setdefault('config', {})['Cmd'] = cmd
    ltype = OCI_LAYER if 'oci' in (man.get('mediaType') or '') else DOCKER_LAYER
    cfg['rootfs']['diff_ids'].append(diff_id)
    cfg.setdefault('history', []).append({'created': kogda,
                                          'created_by': 'image_append.py (T-20261119-104): ' + (a.only if a.tar else ' '.join(os.path.basename(f) for f in a.files))[:200]})
    cfg['created'] = kogda
    cfg_bytes = json.dumps(cfg, separators=(',', ':')).encode()
    print(f'слой {len(layer)} байт, diff_id {diff_id[:19]}…, слоёв основы {len(man["layers"])}, конфиг {len(cfg_bytes)} байт', flush=True)
    ld, cd = sha(layer), sha(cfg_bytes)
    new = {'schemaVersion': 2, 'mediaType': man.get('mediaType'),
           'config': {'mediaType': man['config']['mediaType'], 'digest': cd, 'size': len(cfg_bytes)},
           'layers': man['layers'] + [{'mediaType': ltype, 'digest': ld, 'size': len(layer)}]}
    nb = json.dumps(new, separators=(',', ':')).encode()
    print(f'новый конфиг: Entrypoint={cfg.get("config", {}).get("Entrypoint")} Cmd={cfg.get("config", {}).get("Cmd")}')
    if a.dry_run:
        print(f'dry-run: в реестр не пишу; был бы {host}/{repo}@{sha(nb)}')
        return 0
    reg.put_blob(layer)
    reg.put_blob(cfg_bytes)
    reg.call('PUT', f'/v2/{repo}/manifests/{a.tag}', nb, {'Content-Type': new['mediaType']})
    print(f'{host}/{repo}@{sha(nb)}')
    print(f'тег {a.tag}', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
