"""Позы ракурсов по самим фото: VGGT на процессоре (T-20261212-pozy). Запуск ТОЛЬКО через heavy-slot (`--min-gb 4`), из `pozy.py`.

  python pozy_vggt.py <вход.json> <выход.npz>

вход.json: {"paths": [PNG RGBA кадров, первый — главный], "vggt_dir": "<папка с code/ и hf/>", "cores": N}
выход.npz: R (S,3,3 — поворот world→cam, OpenCV, кадр 0 = единичный), fov (S, градусы), pts (S,518,518,3 — точки в системе кадра 0),
           conf (S,518,518), kv (S,518,518 bool — пиксели предмета в квадратном кадре).
Кадр кладётся на белый квадрат 518×518 (как `angles.py` T-20261211-vhod, `white_square`). Веса и код VGGT — вне репозитория, путь — из правил.
Импорты torch/vggt — внутри `main()`: модуль безопасно импортировать без них (тесты, CI).
"""
import glob
import json
import math
import os
import sys

import numpy as np
from PIL import Image

SZ = 518


def kvadrat(path: str, size: int = SZ):
    """RGBA → (RGB float32 (size,size,3) на белом квадрате, маска предмета (size,size) bool) — одним и тем же размещением."""
    im = Image.open(path).convert('RGBA')
    side = max(im.size)
    c = Image.new('RGBA', (side, side), (255, 255, 255, 255))
    c.alpha_composite(im, ((side - im.width) // 2, (side - im.height) // 2))
    rgb = np.asarray(c.convert('RGB').resize((size, size), Image.BICUBIC), dtype=np.float32) / 255.0
    m = Image.new('L', (side, side), 0)
    m.paste(im.getchannel('A'), ((side - im.width) // 2, (side - im.height) // 2))
    return rgb, np.asarray(m.resize((size, size), Image.BILINEAR)) > 127


def weights(vggt_dir: str) -> tuple:
    got = sorted(glob.glob(os.path.join(vggt_dir, 'hf/hub/models--facebook--VGGT-1B/snapshots/*/model.safetensors')))
    if not got or not os.path.isdir(os.path.join(vggt_dir, 'code', 'vggt')):
        raise SystemExit(f'нет весов или кода VGGT в {vggt_dir} (ждём hf/hub/models--facebook--VGGT-1B/… и code/vggt)')
    return got[0], os.path.join(vggt_dir, 'code')


def zagruzit(spec: dict):
    """Модель VGGT (агрегатор, камеры, глубина) на процессоре. → (model, torch, unproject, pose_encoding_to_extri_intri)."""
    import torch
    from safetensors.torch import load_file
    wfile, code = weights(os.path.expanduser(spec['vggt_dir']))
    sys.path.insert(0, code)
    from vggt.models.vggt import VGGT
    from vggt.utils.geometry import unproject_depth_map_to_point_map
    from vggt.utils.pose_enc import pose_encoding_to_extri_intri
    torch.set_num_threads(int(os.environ.get('HEAVY_SLOT_CORES') or spec.get('cores') or 4))
    model = VGGT(enable_point=False, enable_track=False, enable_depth=True)
    sd = {k: v for k, v in load_file(wfile).items() if k.startswith(('aggregator.', 'camera_head.', 'depth_head.'))}
    model.load_state_dict(sd, strict=True, assign=True)
    model.eval()
    if torch.cuda.is_available():                                # на машине с видеокартой (Salad) — на ней, иначе процессор
        model = model.cuda()
    return model, torch, unproject_depth_map_to_point_map, pose_encoding_to_extri_intri


def raschet(M, paths: list, out: str) -> None:
    model, torch, unproject, to_extri = M
    pairs = [kvadrat(p) for p in paths]
    batch = torch.stack([torch.from_numpy(rgb).permute(2, 0, 1) for rgb, _ in pairs])
    if next(model.parameters()).is_cuda:
        batch = batch.cuda()
    with torch.inference_mode():
        pred = model(batch)
    ex, intr = to_extri(pred['pose_enc'], (SZ, SZ))
    ex, intr = ex[0].float().cpu().numpy(), intr[0].float().cpu().numpy()
    depth = pred['depth'][0].float().cpu().numpy()
    conf = pred['depth_conf'][0].float().cpu().numpy()
    pts = unproject(depth, ex, intr)
    fov = [2 * math.degrees(math.atan(SZ / 2 / float(intr[i, 0, 0]))) for i in range(len(pairs))]
    if not np.allclose(ex[0], np.eye(4)[:3], atol=1e-3):        # у VGGT кадр 0 — начало координат; иначе точки не в системе кадра 0
        raise SystemExit('vggt: extrinsic кадра 0 не единичный — точки не в системе кадра 0, позы не считаем')
    np.savez_compressed(out, R=ex[:, :3, :3], fov=np.array(fov), pts=pts.astype(np.float32), conf=conf.astype(np.float32), kv=np.stack([m for _, m in pairs]))
    print('vggt: кадров', len(pairs), 'fov', [round(f, 1) for f in fov], flush=True)


def main(argv: list) -> int:
    """Вход: либо {"paths", "vggt_dir"} + выход argv[1], либо пакет {"zadaniya": [{"paths", "out"}…], "vggt_dir"} — модель грузится один раз."""
    spec = json.load(open(argv[0], encoding='utf-8'))
    M = zagruzit(spec)
    if spec.get('zadaniya'):
        for z in spec['zadaniya']:
            if not os.path.isfile(z['out']):
                raschet(M, z['paths'], z['out'])
        return 0
    raschet(M, spec['paths'], argv[1])
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
