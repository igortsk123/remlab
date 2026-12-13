"""Тесты заливки зеркала (T-20261212-12): без сети и денег — ответ VLM подставной."""
import types

import numpy as np
import pytest
from PIL import Image

from tools.scout.konveyer import zerkalo_zalivka as ZZ


def _foto(tmp_path):
    a = np.zeros((100, 100, 4), np.uint8)
    a[10:90, 20:80] = (120, 80, 40, 255)          # товар 60×80
    p = tmp_path / 't.rgba.png'
    Image.fromarray(a).save(p)
    return str(p), a


def _ctx(**dop):
    return types.SimpleNamespace(dop=dop, suho=False)


def test_zaliv_po_pryamougolniku_i_maske(tmp_path):
    p, a = _foto(tmp_path)
    info = ZZ.primenit(p, 'прихожая', '', _ctx(zerkalo=True), sprosit=lambda *x: [[0, 0, 500, 1000]])
    b = np.asarray(Image.open(p))
    assert info['zalito'] and info['dolya'] == pytest.approx(0.5)
    assert tuple(b[50, 30]) == (188, 194, 198, 255)                    # левая половина товара залита
    assert tuple(b[50, 70]) == (120, 80, 40, 255)                      # правая не тронута
    assert (b[..., 3] == a[..., 3]).all()                              # силуэт тот же


def test_nozhku_pod_zerkalom_ne_krasim(tmp_path):
    p, a = _foto(tmp_path)
    a[90:99, 30:32] = (20, 20, 20, 255)           # ножка шириной 2 из 60
    Image.fromarray(a).save(p)
    ZZ.primenit(p, 'прихожая', '', _ctx(zerkalo=True), sprosit=lambda *x: [[0, 0, 500, 1000]])
    b = np.asarray(Image.open(p))
    assert tuple(b[95, 30]) == (20, 20, 20, 255) and tuple(b[50, 30]) == (188, 194, 198, 255)


@pytest.mark.parametrize('otvet, slovo', [([], 'не найдено'), (None, 'не проверено'), ([[0, 0, 1000, 1000]], 'вне допуска')])
def test_vhod_ne_menyaetsya(tmp_path, otvet, slovo):
    p, a = _foto(tmp_path)
    info = ZZ.primenit(p, 'шкаф', '', _ctx(zerkalo=True), sprosit=lambda *x: otvet)
    assert not info['zalito'] and slovo in info['prichina']
    assert (np.asarray(Image.open(p)) == a).all()


def test_sboj_voprosa_ne_ronyaet(tmp_path):
    p, a = _foto(tmp_path)

    def padaet(*x):
        raise OSError('нет сети')

    info = ZZ.primenit(p, 'шкаф', '', _ctx(zerkalo=True), sprosit=padaet)
    assert not info['zalito'] and 'OSError' in info['prichina'] and (np.asarray(Image.open(p)) == a).all()


@pytest.mark.parametrize('ctx, role, name', [
    (_ctx(), 'шкаф', ''),                                              # не включено в dop
    (types.SimpleNamespace(dop={'zerkalo': True}, suho=True), 'шкаф', ''),   # сухой прогон денег не тратит
    (_ctx(zerkalo=True), 'стул', 'Стул Ари'),                          # не та мебель
])
def test_ne_sprashivaem(tmp_path, ctx, role, name):
    p, _ = _foto(tmp_path)
    assert ZZ.primenit(p, role, name, ctx, sprosit=lambda *x: pytest.fail('спросили')) == {}


def test_slovo_v_nazvanii_i_razbor():
    assert ZZ.nuzhno('комод', 'Комод с зеркалом', ZZ.config()) and not ZZ.nuzhno('комод', 'Комод', ZZ.config())
    assert ZZ.razbor('```json\n{"zerkala": [[10, 20, 30, 40], [5, 5, 5, 9]]}\n```') == [[10, 20, 30, 40]]
    assert ZZ.razbor('зеркал нет') is None
