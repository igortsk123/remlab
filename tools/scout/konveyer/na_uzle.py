"""Шаг конвейера на другой машине (T-20261213-salad-prov; владелец TG 2510/2512: ядра pakardev заняты — бесплатные шаги на Salad).

Три действия, все проверяются без Salad (сама пересылка — `tools/ops/salad_recount.py`, задание ему — `shag_salad.py`):
  • `upakovat(modul, tovar, kontekst, vhod)` → zip задания: папка товара и `zadanie.json` (код едет отдельно, по SHA);
  • `python na_uzle.py <задание.zip> <папка ответа>` (на узле) — тот же `modul.run(tovar, kontekst)`, ответ и новые/изменённые файлы → `otvet.zip`;
    вместо задания «-» — контрольное задание машины (`kontrol`);
  • `primenit(otvet, tovar)` → файлы в папку товара и `Rezultat` для паспорта (паспорт пишет только run.py).
Пути в задании — метки `@T/` (папка товара) и `@P/` (папка прогона): на узле и дома они разворачиваются в свои каталоги."""
import dataclasses
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
if __package__ in (None, ''):                                       # запуск файлом на узле: пакет берём из присланного кода
    sys.path.insert(0, REPO)

from tools.scout.konveyer import kontrakt as K  # noqa: E402

KOD_PUTI = ('tools/scout', 'tools/assets', 'tools/ops', 'data/flat3d')
# тяжёлое, что шаги конвейера не читают (тесты, веса, сканы, списки) — в задание не кладём
KOD_BEZ = ('tools/scout/tests/', 'tools/scout/runpod/', 'tools/scout/flat215-demo/', 'tools/scout/rules/agreed-list',
           'data/flat3d/scans/', 'data/flat3d/top-library/', 'tools/assets/tests/', 'tools/ops/tests/', 'tools/ops/demo-walk/')
PAPKI_BEZ = ('gen', 'list-byl', '__pycache__')                      # черновики в папке товара
MAKS_FAJL = 40 * 2 ** 20
MAKS_OTVET = 200 * 2 ** 20
NE_PISAT = ('pasport.json', 'pasport.json.lock')                    # паспорт пишет только run.py у нас
TEKST = ('.json', '.jsonl', '.txt', '.md', '.html', '.csv')


class NeOtpravit(Exception):
    """Задание нельзя собрать так, чтобы на узле вышло то же самое, — шаг остаётся дома."""


# ---------- пути ----------

def _vnutri(put: str, koren: str) -> str | None:
    put, koren = os.path.abspath(put), os.path.abspath(koren)
    if put == koren:
        return ''
    return os.path.relpath(put, koren) if put.startswith(koren + os.sep) else None


class _Puti:
    """Переписывает пути в значениях на метки; файлы вне папки товара кладёт в задание (`@T/_vne/…`)."""

    def __init__(self, papka: str, progon: str, nomera: set):
        self.papka, self.progon, self.nomera = papka, progon, nomera
        self.vne: dict = {}                                         # абсолютный путь дома → имя в задании (от папки товара)

    def _vzyat(self, put: str) -> str:
        if put not in self.vne:
            self.vne[put] = f'_vne/{len(self.vne)}/{os.path.basename(put)}'
        return '@T/' + self.vne[put]

    def __call__(self, v, nomer: str):
        if isinstance(v, dict):
            chuzhie = self.nomera - {nomer}                         # словари «номер → значение»: чужие товары не везём
            return {k: self(x, nomer) for k, x in v.items() if k not in chuzhie}
        if isinstance(v, (list, tuple)):
            return [self(x, nomer) for x in v]
        if callable(v) or isinstance(v, (set, frozenset, bytes)):
            raise NeOtpravit(f'в настройках шага то, что не передать: {type(v).__name__}')
        if not isinstance(v, str) or not os.path.isabs(v):
            return v
        rel = _vnutri(v, self.papka)
        if rel is not None:
            return '@T/' + rel
        if os.path.isfile(v):
            return self._vzyat(os.path.abspath(v))
        if os.path.abspath(v) == os.path.abspath(self.progon):
            return '@P'
        if os.path.isdir(v):
            spisok = os.path.join(v, 'inputs.json')                 # папка вырезок: шаги читают из неё роль товара
            if os.path.isfile(spisok):
                self._vzyat(os.path.abspath(spisok))
                return os.path.dirname('@T/' + self.vne[os.path.abspath(spisok)])
            raise NeOtpravit(f'настройка ведёт в папку вне товара: {v}')
        return v


def _razvernut(v, papka: str, progon: str):
    if isinstance(v, dict):
        return {k: _razvernut(x, papka, progon) for k, x in v.items()}
    if isinstance(v, list):
        return [_razvernut(x, papka, progon) for x in v]
    if isinstance(v, str):
        if v == '@P':
            return progon
        if v.startswith('@T/'):
            return os.path.join(papka, v[3:]) if v[3:] else papka
    return v


# ---------- код и файлы товара ----------

def fajly_koda_sha(sha: str, repo: str = REPO) -> list:
    """Что из кода коммита `sha` везти на машину (для `git archive`)."""
    r = subprocess.run(['git', '-C', repo, 'ls-tree', '-r', '-z', '--name-only', sha, '--', *KOD_PUTI], capture_output=True, timeout=300)
    if r.returncode != 0:
        raise NeOtpravit('git ls-tree не отвечает: список кода не собрать')
    return [p for p in r.stdout.decode('utf-8').split('\0') if p and not p.startswith(KOD_BEZ)]


def fajly_tovara(tovar, vhod) -> list:
    """Что из папки товара везти: объявленные входы шага и всё мелкое рядом (паспорт, отчёты, метки частей). Чужие модели не везём."""
    nuzhnye = {_vnutri(tovar.fayly[f], tovar.papka) for f in vhod if f in tovar.fayly} - {None}
    out = []
    for koren, papki, fajly in os.walk(tovar.papka):
        papki[:] = sorted(p for p in papki if p not in PAPKI_BEZ)
        for f in sorted(fajly):
            put = os.path.join(koren, f)
            rel = os.path.relpath(put, tovar.papka)
            if rel not in nuzhnye:
                if f.endswith('.glb') and not rel.startswith('chasti' + os.sep):
                    continue
                if os.path.getsize(put) > MAKS_FAJL:
                    continue
            out.append(rel)
    return out


def upakovat(modul: str, tovar, kontekst, vhod, nomera=()) -> bytes:
    """Задание одного товара. `vhod` — объявленные входы шага (shagi.json), `nomera` — все товары прогона."""
    pr = kontekst.papka_progona
    puti = _Puti(tovar.papka, pr, set(nomera) | {tovar.nomer})
    n = tovar.nomer
    ubrano = {puti(k, n): v for k, v in (tovar.ubrano or {}).items() if _vnutri(k, tovar.papka) is not None}
    zadanie = {'modul': modul,
               'tovar': {'nomer': n, 'papka': os.path.basename(os.path.normpath(tovar.papka)), 'fayly': {k: puti(v, n) for k, v in tovar.fayly.items() if k in vhod or _vnutri(v, tovar.papka) is not None},
                         'popytka': puti(tovar.popytka, n), 'razresheno': None if tovar.razresheno is None else sorted(tovar.razresheno),
                         'postavlen_pri_neproverennom': tovar.postavlen_pri_neproverennom, 'ubrano': ubrano},
               'kontekst': {'potolok': kontekst.potolok, 'potracheno': kontekst.potracheno, 'versiya_koda': kontekst.versiya_koda, 'dop': puti(dict(kontekst.dop or {}), n)}}
    from tools.scout.konveyer import reshenie_cheloveka as RC  # noqa: PLC0415 — решения человека лежат только дома: снимаем здесь, на узле их применяют шаги
    klyuch = RC.klyuch_po_shagam((kontekst.dop or {}).get('put_shagov', ''))
    try:
        zadanie['resheniya'] = {'klyuch': klyuch, 'stroki': RC.snyat(klyuch, n)}
    except Exception as e:  # noqa: BLE001 — без решений не отправляем: товар посчитают дома
        raise NeOtpravit(f'решения человека не прочитаны: {type(e).__name__}: {str(e)[:120]}') from e
    try:
        tekst = json.dumps(zadanie, ensure_ascii=False)
    except TypeError as e:
        raise NeOtpravit(f'настройки шага не сохраняются в JSON: {e}') from e
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('zadanie.json', tekst)
        for rel in fajly_tovara(tovar, vhod):
            z.write(os.path.join(tovar.papka, rel), 'tovar/' + rel)
        for doma, imya in puti.vne.items():
            z.write(doma, 'tovar/' + imya)
    return out.getvalue()


# ---------- на узле ----------

def _bezopasno(rel: str) -> bool:
    return bool(rel) and not os.path.isabs(rel) and '..' not in rel.replace('\\', '/').split('/')


def raspakovat(zadanie_zip: bytes, papka: str) -> str:
    """Задание → `papka/{zadanie.json, progon/<товар>/}`. Возвращает папку товара."""
    with zipfile.ZipFile(io.BytesIO(zadanie_zip)) as z:
        z_text = z.read('zadanie.json')
        tov = json.loads(z_text)['tovar']['papka']
        if not _bezopasno(tov) or os.sep in tov:
            raise ValueError(f'плохое имя папки товара: {tov!r}')
        doma = os.path.join(papka, 'progon', tov)
        os.makedirs(doma, exist_ok=True)
        with open(os.path.join(papka, 'zadanie.json'), 'wb') as f:
            f.write(z_text)
        for i in z.infolist():
            if i.filename.startswith('tovar/') and not i.is_dir():
                rel = i.filename[6:]
                if not _bezopasno(rel):
                    raise ValueError(f'плохой путь в задании: {i.filename!r}')
                put = os.path.join(doma, rel)
                os.makedirs(os.path.dirname(put), exist_ok=True)
                with open(put, 'wb') as f:
                    f.write(z.read(i))
    return doma


def _otpechatki(papka: str) -> dict:
    out = {}
    for koren, papki, fajly in os.walk(papka):
        papki[:] = [p for p in papki if p != '__pycache__']
        for f in fajly:
            put = os.path.join(koren, f)
            out[os.path.relpath(put, papka)] = K.sha_fayla(put)
    return out


def vypolnit_zadanie(papka: str) -> str:
    """Уже распакованное задание → `papka/otvet.zip`. Считает тот же `run._vyzvat`, что и дома."""
    from tools.scout.konveyer import run as R  # noqa: PLC0415
    with open(os.path.join(papka, 'zadanie.json'), encoding='utf-8') as f:
        z = json.load(f)
    t = z['tovar']
    doma, progon = os.path.join(papka, 'progon', t['papka']), os.path.join(papka, 'progon')
    r = lambda v: _razvernut(v, doma, progon)  # noqa: E731
    tovar = K.Tovar(nomer=t['nomer'], papka=doma, fayly=r(t['fayly']), popytka=r(t['popytka']),
                    razresheno=None if t['razresheno'] is None else frozenset(t['razresheno']),
                    postavlen_pri_neproverennom=t['postavlen_pri_neproverennom'], ubrano={r(k): v for k, v in t['ubrano'].items()})
    kk = z['kontekst']
    kontekst = K.Kontekst(papka_progona=progon, suho=False, potolok=kk['potolok'], potracheno=kk['potracheno'], versiya_koda=kk['versiya_koda'], dop=r(kk['dop']))
    if z.get('resheniya') is not None:
        from tools.scout.konveyer import reshenie_cheloveka as RC  # noqa: PLC0415
        RC.prinyat(z['resheniya']['klyuch'], t['nomer'], z['resheniya']['stroki'])
    bylo = _otpechatki(doma)
    f, _versiya, net = R.najti_shag('shag', {'modul': z['modul']})
    rez = K.ne_provereno(net) if f is None else R._vyzvat(f, tovar, kontekst)
    novye = [rel for rel, sha in _otpechatki(doma).items() if bylo.get(rel) != sha and not rel.startswith('_vne' + os.sep)]
    d = dataclasses.asdict(rez)
    d['vyhod'] = {k: '@T/' + os.path.relpath(v, doma) for k, v in rez.vyhod.items()}
    otvet = os.path.join(papka, 'otvet.zip')
    with zipfile.ZipFile(otvet, 'w', zipfile.ZIP_DEFLATED) as zz:
        zz.writestr('rezultat.json', json.dumps({'rezultat': d, 'papka': doma, 'progon': progon, 'python': sys.version.split()[0]}, ensure_ascii=False, default=str))
        for rel in novye:
            zz.write(os.path.join(doma, rel), 'fajly/' + rel)
    return otvet


# ---------- дома ----------

def primenit(otvet_zip: bytes, tovar, kontekst):
    """Ответ узла → файлы в папку товара + `Rezultat` (пути домашние). Паспорт из ответа не берём никогда."""
    try:
        with zipfile.ZipFile(io.BytesIO(otvet_zip)) as z:
            if sum(i.file_size for i in z.infolist()) > MAKS_OTVET:
                return K.ne_provereno('ответ узла слишком большой — не принят')
            o = json.loads(z.read('rezultat.json'))
            zameny = [(o['papka'], os.path.abspath(tovar.papka)), (o['progon'], os.path.abspath(kontekst.papka_progona))]
            novye = []
            for i in z.infolist():
                if not i.filename.startswith('fajly/') or i.is_dir():
                    continue
                rel = i.filename[6:]
                if not _bezopasno(rel) or os.path.basename(rel) in NE_PISAT:
                    continue
                data = z.read(i)
                if rel.endswith(TEKST):
                    for chuzhoj, svoj in zameny:
                        data = data.replace(chuzhoj.encode(), svoj.encode())
                novye.append((rel, data))
        for rel, data in novye:
            put = os.path.join(tovar.papka, rel)
            os.makedirs(os.path.dirname(put), exist_ok=True)
            with open(put + '.uzel', 'wb') as f:
                f.write(data)
            os.replace(put + '.uzel', put)
        d = o['rezultat']
        prishli = {rel for rel, _ in novye}
        vyhod = {}
        for imya, v in d['vyhod'].items():
            rel = v[3:] if v.startswith('@T/') else ''
            if not _bezopasno(rel) or not (rel in prishli or os.path.isfile(os.path.join(tovar.papka, rel))):
                return K.ne_provereno(f'узел назвал файл «{imya}», которого не прислал')
            vyhod[imya] = os.path.join(tovar.papka, rel)
        s = json.dumps([d['chisla'], d['pasport'], d['popytki'], d['prichina']], ensure_ascii=False)
        for chuzhoj, svoj in zameny:
            s = s.replace(chuzhoj, svoj)
        chisla, pasport, popytki, prichina = json.loads(s)
        return K.Rezultat(status=d['status'], prichina=prichina, chisla=chisla, vyhod=vyhod, vremya_s=d['vremya_s'], dollary=d['dollary'],
                          pasport=pasport, popytki=popytki).proverit()
    except (OSError, KeyError, ValueError, TypeError, zipfile.BadZipFile) as e:
        return K.ne_provereno(f'ответ узла не разобран: {type(e).__name__}: {str(e)[:160]}')


def kontrol(kuda: str) -> str:
    """Контрольное задание машины: одни и те же расчёты здесь и там → `kuda/kontrol.json`. Не совпал байт в байт — машина пачку не получает."""
    import numpy as np  # noqa: PLC0415
    import trimesh  # noqa: PLC0415
    from scipy import ndimage  # noqa: PLC0415
    a = np.random.default_rng(1213).random((200, 200))
    pic = (a * 255).astype(np.uint8)
    m = trimesh.creation.icosphere(subdivisions=3, radius=1.5)
    d = {'linalg': round(float(np.linalg.norm(a @ a.T)), 4), 'oblasti': int(ndimage.label(pic > 200)[1]), 'filtr': round(float(ndimage.uniform_filter(a, 5).std()), 6),
         'kartinka': hashlib.sha256(ndimage.binary_dilation(pic > 128).tobytes()).hexdigest(), 'mesh': [len(m.faces), round(float(m.volume), 4)]}
    os.makedirs(kuda, exist_ok=True)
    put = os.path.join(kuda, 'kontrol.json')
    with open(put, 'w', encoding='utf-8') as f:
        json.dump(d, f, sort_keys=True)
    return put


def _vremennaya():
    scout = os.path.join(REPO, 'tools', 'scout')
    if scout not in sys.path:
        sys.path.append(scout)
    import remlab_tmp  # noqa: PLC0415
    return remlab_tmp.tmpdir('uzel-')


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) != 2:
        print('na_uzle.py <задание.zip | -> <папка ответа>')
        return 2
    zadanie, kuda = a
    os.makedirs(kuda, exist_ok=True)
    if os.path.basename(zadanie) == '-':                             # «/-»: у пересчётов пути идут с корнем машины
        kontrol(kuda)
        return 0
    with _vremennaya() as tmp:
        with open(zadanie, 'rb') as f:
            raspakovat(f.read(), tmp)
        shutil.copyfile(vypolnit_zadanie(tmp), os.path.join(kuda, 'otvet.zip'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
