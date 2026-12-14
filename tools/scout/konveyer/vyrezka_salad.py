"""Вырезка мебели на Salad (владелец TG 3173/3181): тот же `vhod_mcp.vhod_iz_mcp`, что у шага put, но сеть и цепочка считаются на узле, а не на ядрах pakardev.

Задание считает `tools/ops/salad_recount.py` (образ mesh-konv-trial: torch и весов BiRefNet в нём нет — узел докачивает их сам, ревизия закреплена в коде вырезки).

  zadanie  --papka П --kandidaty kandidaty.json --kadry ПАПКА --vyr ПАПКА [--po 5] [--gpu] [номера…]
                   → П/spec.json и П/kontrol (эталон контрольного задания); без номеров — все скачанные товары;
  uzel     <data.json>          (на узле) поставить недостающее, вырезать товары задания, рядом с каждым — itog.json;
  sverka   --otvet П/otvet --vyr ПАПКА      пиксельная сверка вырезок узла с местными и секунды на товар;
  svesti   --otvet П/otvet --vyr ПАПКА --v vyrezki.json [--kuda ПАПКА]   разложить вырезки и дописать общий список (не во время местной нарезки того же списка).
"""
import argparse
import contextlib
import fcntl
import glob
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
REPO = os.path.abspath(os.path.join(SCOUT, '..', '..'))
for _p in (REPO, SCOUT, os.path.join(SCOUT, 'salad'), os.path.join(SCOUT, 'salad', 'trellis')):
    if _p not in sys.path:
        sys.path.append(_p)

KOD_NA_UZLE = '/opt/vyrezka-kod'
# git archive по SHA: тяжёлое, что вырезке не нужно, не везём
KOD_PUTI = ('tools/scout', ':(exclude)tools/scout/tests', ':(exclude)tools/scout/runpod', ':(exclude)tools/scout/flat215-demo')
PAKETY = ('transformers==5.16.1', 'timm==1.0.29', 'kornia==0.8.3', 'einops==0.8.2', 'safetensors==0.8.0', 'huggingface_hub==1.26.0')
TORCH = ('torch==2.13.0', 'torchvision==0.28.0')
TORCH_CPU = 'https://download.pytorch.org/whl/cpu'


def klyuch(sid):
    return sid.replace(':', '_', 1)


def chitat_json(put, inache):
    try:
        with open(put, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return inache


def pisat_json(put, dannye):
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(dannye, f, ensure_ascii=False, indent=1)
    os.replace(put + '.tmp', put)


def bez_3d():
    with open(os.path.join(SCOUT, 'rules', 'asset-strategies.json'), encoding='utf-8') as f:
        return set(json.load(f)['no_3d_roles'])


# ---------- вырезка одного товара (правила — vhod_mcp и views_gate, своих нет) ----------

def original_ryadom(kadry_dir, sid, view):
    """Прозрачный кадр берётся «как есть», только если `vhod_mcp` видит тот же снимок ДО обрезки (`raw/` рядом с папкой кадров, проверка касания рамки).
    Наши кадры — сами оригиналы магазина: кладём жёсткую ссылку, иначе всё прозрачное уходит в сеть (правка c3, 14.12)."""
    src = os.path.join(kadry_dir, klyuch(sid), view)
    dst = os.path.join(os.path.dirname(os.path.abspath(kadry_dir)), 'raw', klyuch(sid), view)
    if os.path.isfile(src) and not os.path.isfile(dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        try:
            os.link(src, dst)
        except OSError:                                    # другой диск или без жёстких ссылок
            shutil.copyfile(src, dst)


def rezat_tovar(x, kadry_dir, vyr_dir, glavnyj=False, do_kadra=None):
    """`x` = {nomer, rol, name} → {nomer, rol, itog: est|net|ploskost, kadry: [{view, chto, …}]}; вырезки — `vyr_dir/<shop_id>/vN.rgba.png`.
    `glavnyj` — только главный ракурс: первый по порядку кадр, который взят (остальные — по требованию). `do_kadra(k)` зовётся перед кадром (узел качает его тогда)."""
    from konveyer import vhod_mcp as VM
    from views_gate import _iou, _silhouette, rules
    sid, rol = x['nomer'], x['rol']
    papka = os.path.join(vyr_dir, klyuch(sid))
    os.makedirs(papka, exist_ok=True)
    spisok = chitat_json(os.path.join(kadry_dir, klyuch(sid), 'kadry.json'), [])
    if rol in bez_3d():
        return {'nomer': sid, 'rol': rol, 'itog': 'ploskost', 'kadry': [{'view': k['view'], 'chto': 'не режем: плоскость с фото'} for k in spisok[:1]]}
    porog, vzyatye, out = rules()['same_angle_iou'], [], []
    for k in spisok:
        if glavnyj and vzyat_est(out):
            break
        if do_kadra:
            do_kadra(k)
        dst = os.path.join(papka, k['view'].replace('.png', '.rgba.png'))
        original_ryadom(kadry_dir, sid, k['view'])
        try:
            row, pochemu = VM.vhod_iz_mcp(sid, rol, {'name': x['name']}, kadry_dir, dst, kadr=k['view'])
        except Exception as e:  # noqa: BLE001 — один кадр не роняет остальные
            row, pochemu = None, f'сбой {type(e).__name__}: {str(e)[:120]}'
        if not row:
            out.append({'view': k['view'], 'chto': 'не берём', 'pochemu': pochemu})
            continue
        sil = _silhouette(dst)
        if sil is not None and any(_iou(sil, s) >= porog for s in vzyatye):
            os.replace(dst, dst + '.povtor')
            out.append({'view': k['view'], 'chto': 'не берём', 'pochemu': 'повтор того же угла'})
            continue
        vzyatye += [sil] if sil is not None else []
        out.append({'view': k['view'], 'chto': 'как есть (прозрачный)' if row['metod'] == 'mcp_alpha' else 'вырезали сетью', 'klass': row['klass'],
                    'pometka': row.get('pometka', ''), 'fajl': dst})
    return {'nomer': sid, 'rol': rol, 'itog': 'est' if vzyat_est(out) else 'net', 'kadry': out}


def vzyat_est(kadry) -> bool:
    return any('fajl' in k for k in kadry)


# ---------- на узле ----------

@contextlib.contextmanager
def _po_odnomu(put):
    with open(put, 'w', encoding='utf-8') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def postavit(gpu: bool) -> float:
    """Нет torch — ставим (ЦП-сборка или с CUDA). → секунды установки."""
    t0 = time.time()
    with _po_odnomu('/tmp/vyrezka-pip.lock'):
        if importlib.util.find_spec('torch') is None or importlib.util.find_spec('transformers') is None:
            pip = [sys.executable, '-m', 'pip', 'install', '--no-cache-dir', '--quiet']
            subprocess.run([*pip, *TORCH, *([] if gpu else ['--index-url', TORCH_CPU])], check=True)
            subprocess.run([*pip, *PAKETY, *TORCH], check=True)
            importlib.invalidate_caches()
    return round(time.time() - t0, 1)


def na_karte():
    """Маски считает видеокарта: fp32 без TF32 (как принятый путь `preprocess.mask_fp32`); веса сверяются с отпечатком правил, метка вырезки — «с видеокарты»."""
    import torch
    import cutout_one as CO1
    import cutout_origin as CO
    import mask_cache as MC
    from huggingface_hub import snapshot_download
    from PIL import Image
    from torchvision import transforms
    from transformers import AutoModelForImageSegmentation
    import numpy as np
    if not torch.cuda.is_available():
        raise RuntimeError('нет видеокарты: torch.cuda.is_available() == False')
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    import mask_import as MI
    snimok = snapshot_download(CO.BIREFNET_REPO, revision=CO.BIREFNET_REVISION)
    otpechatok = CO.weights_fingerprint({n: MI.sha_file(os.path.join(snimok, n)) for n in MI.WEIGHTS_FILES})
    zhdali = MC.gpu_rules()['weights']
    if otpechatok != zhdali:
        raise RuntimeError(f'веса на узле {otpechatok[:16]} ≠ закреплённых {zhdali[:16]}')
    m = AutoModelForImageSegmentation.from_pretrained(CO.BIREFNET_REPO, trust_remote_code=True, revision=CO.BIREFNET_REVISION).to('cuda').float().eval()
    tf = transforms.Compose([transforms.Resize((1024, 1024)), transforms.ToTensor(), transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])])

    def maska(img):
        src = img.convert('RGB')
        with torch.no_grad():
            pred = m(tf(src).unsqueeze(0).to('cuda').float())[-1].sigmoid().cpu()[0].squeeze()
        out = src.convert('RGBA')
        out.putalpha(Image.fromarray((pred.numpy() * 255).astype(np.uint8)).resize(src.size))
        return out, CO.MASK_SOURCE_GPU, otpechatok

    CO1.mask_net = maska


def _sha(put):
    h = hashlib.sha256()
    with open(put, 'rb') as f:
        for kusok in iter(lambda: f.read(1 << 22), b''):
            h.update(kusok)
    return h.hexdigest()


def kartinka(data: bytes) -> bool:
    return data[:8] == b'\x89PNG\r\n\x1a\n' or data[:3] == b'\xff\xd8\xff' or (data[:4] == b'RIFF' and data[8:12] == b'WEBP')


def skachat_kadry(tovary, kadry_dir, skachat=None, pauza=3.0) -> int:
    """Кадры, которых нет на месте, узел качает сам по адресам задания. Есть sha256 (кадр видели у нас) — сверяет, не тот байт — отказ;
    нет (кадр у нас не скачивали) — по адресу должна быть картинка."""
    if skachat is None:
        from konveyer import foto_mcp as FM
        skachat = FM.skachat
    n = 0
    for x in tovary:
        for k in x.get('kadry') or []:
            put = os.path.join(kadry_dir, klyuch(x['nomer']), k['view'])
            if os.path.isfile(put) and (not k.get('sha256') or _sha(put) == k['sha256']):
                continue
            for popytka in (1, 2, 3):
                try:
                    data = skachat(k['url'])
                    break
                except OSError:
                    if popytka == 3:
                        raise
                    time.sleep(pauza * popytka)
            if k.get('sha256') and hashlib.sha256(data).hexdigest() != k['sha256']:
                raise RuntimeError(f"{x['nomer']} {k['view']}: по адресу другой файл, чем у нас — нужен запуск с --fajlami")
            if not k.get('sha256') and not kartinka(data):
                raise RuntimeError(f"{x['nomer']} {k['view']}: по адресу не картинка")
            if not k.get('sha256'):
                k['sha256_skachan'] = hashlib.sha256(data).hexdigest()   # площадка может сменить фото по тому же адресу — знать, с какого резали
            os.makedirs(os.path.dirname(put), exist_ok=True)
            with open(put, 'wb') as f:
                f.write(data)
            n += 1
    return n


def spisok_na_meste(x, kadry_dir):
    """`kadry.json` товара, чьи кадры у нас не скачивали, — из адресов задания (по нему идёт `rezat_tovar`)."""
    put = os.path.join(kadry_dir, klyuch(x['nomer']), 'kadry.json')
    if not os.path.isfile(put) and x.get('kadry'):
        pisat_json(put, [{'view': k['view'], 'url': k['url']} for k in x['kadry']])


def uzel(data_put: str) -> int:
    d = chitat_json(data_put, None)
    ust = postavit(d['gpu'])
    import cutout_origin as CO
    CO.code_version = lambda root=None: d['sha'][:9]            # на узле нет git: версия кода — SHA, по которому приехал код
    import cutout_one as CO1
    from PIL import Image
    t0 = time.time()
    if d['gpu']:
        na_karte()
        CO1.mask_net(Image.new('RGB', (64, 64), 'white'))
    else:
        CO1.mask_cpu(Image.new('RGB', (64, 64), 'white'))       # модель грузится здесь: не встала — падает задание, а не каждый кадр тихо
    zagruzka = round(time.time() - t0, 1)
    for x in d['tovary']:
        t1 = time.time()
        adresa = {k['view']: k for k in x.get('kadry') or []}

        def do_kadra(k, x=x, adresa=adresa):
            if k['view'] in adresa:
                skachat_kadry([{'nomer': x['nomer'], 'kadry': [adresa[k['view']]]}], d['kadry'])
        try:
            spisok_na_meste(x, d['kadry'])
            r = rezat_tovar(x, d['kadry'], d['vyr'], glavnyj=d.get('glavnyj', False), do_kadra=do_kadra)
        except Exception as e:  # noqa: BLE001 — сбой одного товара (адрес, диск) не роняет остальные товары задания
            os.makedirs(os.path.join(d['vyr'], klyuch(x['nomer'])), exist_ok=True)
            r = {'nomer': x['nomer'], 'rol': x['rol'], 'itog': 'sboj', 'pochemu': f'{type(e).__name__}: {str(e)[:200]}', 'kadry': []}
        skachany = {v: k['sha256_skachan'] for v, k in adresa.items() if k.get('sha256_skachan')}
        if skachany:
            r['kadry_sha'] = skachany
        r['uzel'] = {'sek': round(time.time() - t1, 1),'ustanovka_s': ust, 'zagruzka_s': zagruzka, 'karta': bool(d['gpu']), 'potokov': os.cpu_count()}
        pisat_json(os.path.join(d['vyr'], klyuch(x['nomer']), 'itog.json'), r)
        print(x['nomer'], r['rol'], r['itog'], r['uzel']['sek'], 'с', flush=True)
    return 0


# ---------- дома ----------

def tovary_iz(kandidaty: str) -> dict:
    out = {}
    for spisok in chitat_json(kandidaty, {}).values():
        for x in spisok:
            out[f"{x['mid']}:{x['eid']}"] = x
    return out


# Паспорта всех прогонов конвейеров. Где gen уже записан, другие байты вырезки = другой вход gen = платный пересчёт (otvet-42) — такие на Salad не режем.
PASPORTA = ('~/remlab-logs/konveyer-75', '/mnt/hdd/remlab-logs/konveyer-75')


def gen_zapisan(pasport: dict) -> bool:
    if pasport.get('gen') or any(h.get('model_byla') for h in pasport.get('istoriya') or []):
        return True
    return any(z.get('imya') == 'gen' and (z.get('status') not in ('ne_provereno', 'ne_primenyaetsya') or z.get('vyhod')) for z in pasport.get('shagi') or [])


def s_gen(korni) -> set:
    """Номера товаров с записанным gen в любом прогоне. Паспортов не видно вовсе или один не читается — отказ: пустой список пропустил бы всех."""
    puti = []
    for k in korni:
        k = os.path.expanduser(k)
        puti += glob.glob(os.path.join(k, '*', 'pasport.json')) + glob.glob(os.path.join(k, '*', '*', 'pasport.json'))
    if not puti:
        raise SystemExit(f'❗ паспортов конвейера не найдено в {", ".join(korni)} — не могу проверить, у кого gen уже посчитан')
    out = set()
    for put in puti:
        p = chitat_json(put, None)
        if p is None:
            raise SystemExit(f'❗ паспорт не читается: {put}')
        if gen_zapisan(p):
            out.add(str(p.get('nomer') or os.path.basename(os.path.dirname(put)).replace('_', ':', 1)))
    return out


def zadanie(a) -> int:
    from konveyer import na_uzle as NU
    sha = subprocess.run(['git', '-C', REPO, 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
    pravki = subprocess.run(['git', '-C', REPO, 'status', '--porcelain', '--', 'tools/scout'], capture_output=True, text=True, check=True).stdout.strip()
    if pravki:
        print('❗ в tools/scout есть незакоммиченное — на узел уехал бы другой код:\n' + pravki[:400])
        return 2
    vse = tovary_iz(a.kandidaty)
    nomera = a.nomera or sorted(s.replace('_', ':', 1) for s in os.listdir(a.kadry) if os.path.isfile(os.path.join(a.kadry, s, 'kadry.json')))
    zanyatye = s_gen(a.pasporta or PASPORTA)
    propushcheny = [n for n in nomera if n in zanyatye]
    nomera = [n for n in nomera if n not in zanyatye]
    if propushcheny:
        print(f'с записанным gen не режем ({len(propushcheny)}): {", ".join(propushcheny[:10])}{" …" if len(propushcheny) > 10 else ""}')
    gotovye = {n for n, r in (chitat_json(a.v, {}) if a.v else {}).items() if r.get('itog') != 'net'}
    if gotovye & set(nomera):
        print(f'уже в списке вырезок, не повторяем: {len(gotovye & set(nomera))}')
        nomera = [n for n in nomera if n not in gotovye]
    adresa = chitat_json(a.adresa, {}) if a.adresa else {}
    bez = [n for n in nomera if not os.path.isfile(os.path.join(os.path.abspath(a.kadry), klyuch(n), 'kadry.json')) and not adresa.get(n)]
    if bez:
        print(f'без кадров и без адресов, пропущены ({len(bez)}): {", ".join(bez[:10])}{" …" if len(bez) > 10 else ""}')
        nomera = [n for n in nomera if n not in set(bez)]
    if not nomera:
        print('❗ резать нечего')
        return 2
    papka = os.path.abspath(a.papka)
    kontrol = os.path.join(papka, 'kontrol')
    NU.kontrol(kontrol)
    jobs = [{'id': 'kontrol', 'data': None, 'outputs': [kontrol], 'args': {'chto': 'kontrol', 'kuda': kontrol}}]
    kadry, vyr = os.path.abspath(a.kadry), os.path.abspath(a.vyr)
    ryadom = os.path.join(os.path.dirname(kadry), 'raw')          # тот же снимок до обрезки: по нему vhod_mcp видит касание рамки
    for i in range(0, len(nomera), a.po):
        chast = nomera[i:i + a.po]
        files, po_adresu = [], {}
        for n in chast:
            spisok = chitat_json(os.path.join(kadry, klyuch(n), 'kadry.json'), None)
            if spisok is None:                                    # кадры у нас не скачивали: узлу — одни адреса
                po_adresu[n] = [{'view': k['view'], 'url': k['url'], 'sha256': None} for k in adresa[n]]
                continue
            po_adresu[n] = [] if a.fajlami else [{'view': k['view'], 'url': k['url'], 'sha256': _sha(os.path.join(kadry, klyuch(n), k['view']))} for k in spisok if k.get('url')]
            iz_seti = {os.path.join(kadry, klyuch(n), k['view']) for k in po_adresu[n]}
            snimki = [f for f in glob.glob(os.path.join(ryadom, klyuch(n), '*'))                  # ссылку на сам кадр узел сделает сам
                      if not (os.path.isfile(os.path.join(kadry, klyuch(n), os.path.basename(f))) and os.path.samefile(f, os.path.join(kadry, klyuch(n), os.path.basename(f))))]
            files += sorted(f for f in glob.glob(os.path.join(kadry, klyuch(n), '*')) + snimki if os.path.isfile(f) and f not in iz_seti)
        jobs.append({'id': f't{i // a.po:04d}', 'files': files, 'outputs': [os.path.join(vyr, klyuch(n)) for n in chast], 'args': {'chto': 'rezat', 'kuda': '-'},
                     'data': {'sha': sha, 'gpu': a.gpu, 'glavnyj': a.glavnyj, 'kadry': kadry,'vyr': vyr,
                              'tovary': [{'nomer': n, 'rol': vse[n]['rol'], 'name': vse[n]['name'], 'kadry': po_adresu[n]} for n in chast]},
                     'weight': 60 * len(chast)})
    env = {'HF_HUB_OFFLINE': '0', 'THREADS': '8', 'OMP_NUM_THREADS': '8'}
    spec = {'sha': sha, 'code_paths': list(KOD_PUTI), 'code_dir': KOD_NA_UZLE, 'control': 'kontrol', 'procs': 1, 'timeout_s': a.timeout, 'env': env,
            'cmd': ['python', '-B', f'{KOD_NA_UZLE}/tools/scout/konveyer/vyrezka_salad.py', '{chto}', '{data}', '{kuda}'], 'jobs': jobs}
    pisat_json(os.path.join(papka, 'spec.json'), spec)
    print(f'товаров {len(nomera)}, заданий {len(jobs) - 1} + контроль, код {sha[:9]}, {"видеокарта" if a.gpu else "ЦП"} → {papka}/spec.json')
    return 0


def _itogi(otvet: str, vyr: str):
    """Ответы узлов: `otvet/<абсолютный путь vyr без «/»>/<shop_id>/itog.json`."""
    koren = os.path.join(otvet, os.path.abspath(vyr).lstrip('/'))
    for put in sorted(glob.glob(os.path.join(koren, '*', 'itog.json'))):
        yield os.path.dirname(put), chitat_json(put, None)


def sverka(a) -> int:
    import numpy as np
    from PIL import Image
    mestnye = chitat_json(a.v, {}) if a.v else {}
    sek, hudshij, fajlov, bajt = [], 0, 0, 0
    for papka, r in _itogi(a.otvet, a.vyr):
        sid = r['nomer']
        sek.append(r['uzel']['sek'])
        print(f"{sid} {r['rol']} {r['itog']} на узле {r['uzel']['sek']} с (установка {r['uzel']['ustanovka_s']}, модель {r['uzel']['zagruzka_s']})")
        u = [f"{k['view'][:-4]}:{k['chto'][:8]}" for k in r['kadry']]
        if sid in mestnye:
            m = [f"{k['view'][:-4]}:{k['chto'][:8]}" for k in mestnye[sid]['kadry']][:len(u)]      # «только главный»: узел смотрит не все кадры
            print('   решения по кадрам', 'те же' if u == m else f'РАЗНЫЕ: узел {u} / местные {m}')
        nashi = sorted(os.path.basename(f) for f in glob.glob(os.path.join(a.vyr, klyuch(sid), '*.rgba.png')))
        ihnie = sorted(os.path.basename(f) for f in glob.glob(os.path.join(papka, '*.rgba.png')))
        if not set(ihnie) <= set(nashi) or (len(r['kadry']) == len(mestnye.get(sid, {}).get('kadry', r['kadry'])) and nashi != ihnie):
            print(f'   файлы РАЗНЫЕ: местные {nashi} / узел {ihnie}')
        for f in sorted(set(nashi) & set(ihnie)):
            p, q = os.path.join(a.vyr, klyuch(sid), f), os.path.join(papka, f)
            x, y = np.asarray(Image.open(p).convert('RGBA'), np.int16), np.asarray(Image.open(q).convert('RGBA'), np.int16)
            fajlov += 1
            if x.shape != y.shape:
                print(f'   {f}: РАЗМЕР {x.shape[1]}×{x.shape[0]} / {y.shape[1]}×{y.shape[0]}')
                hudshij = 255
                continue
            d = np.abs(x[..., 3] - y[..., 3])
            maxd, raznyh = int(d.max()), int((d > 0).sum())
            A, B = x[..., 3] > 128, y[..., 3] > 128
            iou = float((A & B).sum()) / max(1, int((A | B).sum()))
            rgb = int(np.abs(x[..., :3] - y[..., :3]).max())
            hudshij = max(hudshij, maxd)
            bajt += int(np.array_equal(x, y))
            print(f'   {f}: альфа макс {maxd}, точек с разницей {raznyh} из {d.size} ({100 * raznyh / d.size:.3f} %), IoU {iou:.5f}, цвет макс {rgb}')
    print(f'ИТОГ: вырезок сравнено {fajlov}, пиксель в пиксель {bajt}, худшая разница альфы {hudshij}; товаров {len(sek)}, секунд на товар {sum(sek) / max(1, len(sek)):.1f}')
    return 0


def _polozhit(otkuda, kuda):
    """Жёсткая ссылка (на том же диске пачка не занимает место дважды), иначе копия; замена целиком. Файл по такой ссылке общий с папкой пачки:
    писать вырезку можно только заменой (tmp + os.replace), не открытием на месте — иначе изменятся обе копии."""
    tmp = kuda + '.tmp'
    if os.path.lexists(tmp):
        os.remove(tmp)
    try:
        os.link(otkuda, tmp)
    except OSError:
        shutil.copy2(otkuda, tmp)
    os.replace(tmp, kuda)


def svesti(a) -> int:
    kuda = os.path.abspath(a.kuda or a.vyr)
    itog = chitat_json(a.v, {})
    n = sboev = 0
    zanyatye = s_gen(a.pasporta or PASPORTA)                  # пока считал узел, товар мог получить gen
    for papka, r in _itogi(a.otvet, a.vyr):
        sid = r.pop('nomer')
        r.pop('uzel', None)
        if sid in zanyatye:
            print(f'{sid}: уже есть gen — местную вырезку не трогаем')
            continue
        if r.get('itog') == 'sboj':
            print(f"{sid}: сбой на узле, не сводим — {r.get('pochemu', '')[:150]}")
            sboev += 1
            continue
        cel = os.path.join(kuda, klyuch(sid))
        os.makedirs(cel, exist_ok=True)
        for f in glob.glob(os.path.join(papka, '*.rgba.png*')):
            _polozhit(f, os.path.join(cel, os.path.basename(f)))
        for k in r['kadry']:
            if 'fajl' in k:
                k['fajl'] = os.path.join(cel, os.path.basename(k['fajl']))
            sboev += str(k.get('pochemu', '')).startswith('сбой ')
        itog[sid] = {'nomer': sid, **r}
        n += 1
    pisat_json(a.v, itog)
    print(f'сведено товаров {n}, кадров со сбоем {sboev}, всего в списке {len(itog)} → {a.v}')
    return 0


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if a and a[0] == 'rezat':                                       # на узле: rezat <data.json> -
        return uzel(a[1])
    if a and a[0] == 'kontrol':                                     # на узле: kontrol <data.json> <куда>
        from konveyer import na_uzle as NU
        NU.kontrol(a[2])
        return 0
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    s = p.add_subparsers(dest='rezhim', required=True)
    z = s.add_parser('zadanie')
    z.add_argument('--papka', required=True)
    z.add_argument('--kandidaty', required=True)
    z.add_argument('--kadry', required=True)
    z.add_argument('--vyr', required=True)
    z.add_argument('--po', type=int, default=5)
    z.add_argument('--gpu', action='store_true')
    z.add_argument('--glavnyj', action='store_true', help='только главный ракурс на товар (пачка); остальные — по требованию без этого ключа')
    z.add_argument('--fajlami', action='store_true', help='слать кадры файлами (если узлу адрес не отдаётся); без ключа узел качает их сам')
    z.add_argument('--timeout', type=int, default=3000)
    z.add_argument('--pasporta', action='append', help='папки прогонов конвейера с паспортами (по умолчанию konveyer-75); товары с записанным gen не режем')
    z.add_argument('--adresa', help='{номер: [{view, url}]} — для товаров, чьи кадры не скачивали')
    z.add_argument('--v', help='общий список вырезок: что в нём уже есть, не повторяем')
    z.add_argument('nomera', nargs='*')
    for imya in ('sverka', 'svesti'):
        x = s.add_parser(imya)
        x.add_argument('--otvet', required=True)
        x.add_argument('--vyr', required=True)
        x.add_argument('--v', required=imya == 'svesti')
        if imya == 'svesti':
            x.add_argument('--kuda')
            x.add_argument('--pasporta', action='append')
    args = p.parse_args(a)
    return {'zadanie': zadanie, 'sverka': sverka, 'svesti': svesti}[args.rezhim](args)


if __name__ == '__main__':
    sys.exit(main())
