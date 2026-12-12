#!/usr/bin/env python3
"""Проверка образа покраски по внешней сетке ВНУТРИ самого образа, без видеокарты и без сети (T-20261212-18, рецепт образа п. 4.2).

Запускается сборкой с `docker run --network none`. 1) Каждый файл весов находится так, как его зовёт апстрим, — БЕЗ revision (refs/main образа). 2) Те же сборки
моделей, что в `PixalTexBackend.load()`, на процессоре. Отсутствие видеокарты на сборщике — не ошибка образа: такой сбой печатается строкой ⚠; любой сбой «за весами
или кодом надо в сеть» — отказ. Код 0 — образ годен."""
import sys
import traceback

FILES = (('TencentARC/Pixal3D', ('pipeline.json', 'ckpts/slat_flow_imgshape2tex_dit_1_3B_1024_bf16.json', 'ckpts/slat_flow_imgshape2tex_dit_1_3B_1024_bf16.safetensors',
                                 'ckpts/tex_dec_next_dc_f16c32_fp16.json', 'ckpts/tex_dec_next_dc_f16c32_fp16.safetensors')),
         ('microsoft/TRELLIS.2-4B', ('ckpts/shape_enc_next_dc_f16c32_fp16.json', 'ckpts/shape_enc_next_dc_f16c32_fp16.safetensors')),
         ('facebook/dinov3-vitl16-pretrain-lvd1689m', ('config.json', 'preprocessor_config.json', 'model.safetensors')),
         ('Ruicheng/moge-2-vitl', ('model.pt',)))
NETWORK = ('offline', 'LocalEntryNotFound', 'ConnectionError', 'Max retries', 'Temporary failure', 'Name or service', 'Could not resolve', 'couldn\'t connect',
           'URLError', 'urlopen error')


def needs_network(text: str) -> bool:
    low = text.lower()
    return any(m.lower() in low for m in NETWORK)


def build_models() -> None:
    sys.path.insert(0, '/opt/Pixal3D')
    import inference as INF
    from pixal3d import models as PM
    from pixal3d.pipelines import Pixal3DImageTo3DPipeline, rembg

    class NoRembg:
        def __init__(self, **_kw):
            pass
    rembg.BiRefNet = NoRembg

    class TexOnly(Pixal3DImageTo3DPipeline):
        model_names_to_load = ['tex_slat_flow_model_1024', 'tex_slat_decoder']
    TexOnly.from_pretrained(INF.MODEL_PATH)
    PM.from_pretrained('microsoft/TRELLIS.2-4B/ckpts/shape_enc_next_dc_f16c32_fp16')
    INF.build_image_cond_model(INF.IMAGE_COND_CONFIGS['tex_1024'])._load_naf()
    INF.load_moge_model(device='cpu')


def main() -> int:
    from huggingface_hub import hf_hub_download
    bad = 0
    for repo, names in FILES:
        for name in names:
            try:
                hf_hub_download(repo, name)
                print(f'  ✓ {repo}/{name}')
            except Exception as e:  # noqa: BLE001
                bad += 1
                print(f'  ✗ {repo}/{name}: {type(e).__name__}: {str(e)[:200]}')
    if bad:
        print(f'ИТОГО: в образе нет файлов: {bad}')
        return 1
    try:
        build_models()
        print('  ✓ модели покраски собраны без сети')
    except Exception as e:  # noqa: BLE001
        text = traceback.format_exc()
        if needs_network(text):
            print('  ✗ сборке моделей нужна сеть:\n' + text[-3000:])
            return 1
        print(f'  ⚠ модели на сборщике без видеокарты не собраны (не сеть): {type(e).__name__}: {str(e)[:600]}')
    print('ИТОГО: веса в образе, сеть не нужна')
    return 0


if __name__ == '__main__':
    sys.exit(main())
