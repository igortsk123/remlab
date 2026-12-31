"""Z2807: правило «стекло/зеркало» `cutout_glaz.trebuet_glaza` для поставщика cpu1 (план v2 § 2; признак Z2691). Чистая функция: синтетические карточки, без сети и базы."""
import pytest

from tools.scout.konveyer import cutout_glaz as G


def K(role, name='', material=''):
    return {'role': role, 'name': name, 'material': material}


@pytest.mark.parametrize('karta, ozhid', [
    # уровень А — на cpu1 не режем
    (K('витрина', 'Витрина «Лорд» стеклянная'), 'net'),
    (K('ваза', 'Ваза напольная', 'стекло'), 'net'),
    (K('ваза'), 'net'),                                                             # без названия — всё равно net: роль целиком про стекло
    (K('зеркало', 'Зеркало настенное круглое'), 'net'),
    (K('зеркало в ванную', 'Зеркало с подсветкой'), 'net'),
    (K('люстра', 'Люстра подвесная', 'хрусталь, металл'), 'net'),
    (K('бра', 'Бра с прозрачным плафоном'), 'net'),
    (K('лампа', 'Лампа настольная', 'акрил'), 'net'),
    (K('посуда', 'Графин', 'стеклянный'), 'net'),
    # уровень Б — режем, человеку на лист
    (K('люстра', 'Люстра с опаловым плафоном', 'металл, опал'), 'glaz'),
    (K('бра', 'Бра с матовым плафоном из стекла'), 'glaz'),                          # стекло И «матов» — не net
    (K('вешалка', 'Вешалка напольная'), 'glaz'),
    (K('гардеробная система', 'Система хранения'), 'glaz'),
    (K('торшер', 'Торшер тканевый абажур'), 'glaz'),
    (K('торшер'), 'glaz'),
    (K('люстра'), 'glaz'),                                                          # свет без названия: из чего абажур — не знаем → человеку на лист
    (K('шкаф-купе', 'Шкаф-купе 3-дверный', 'ЛДСП, зеркало'), 'glaz'),
    (K('туалетный столик', 'Туалетный столик с зеркалом', 'ЛДСП'), 'glaz'),
    # обычное
    (K('диван', 'Диван угловой'), None),
    (K('шкаф-купе', 'Шкаф-купе 2-дверный', 'ЛДСП'), None),
    (K('люстра', 'Люстра подвесная тканевый абажур', 'ткань'), None),
    (K('стул', 'Стул с прозрачной спинкой'), None),                                 # «прозрачн» вне света/посуды роль не меняет
    (K('кровать', 'Кровать', 'зеркальный изголовье'), None),
])
def test_trebuet_glaza(karta, ozhid):
    assert G.trebuet_glaza(karta) == ozhid, karta


def test_zerkalnyj_shkaf_ne_net():
    assert G.trebuet_glaza(K('шкаф-купе', 'Шкаф-купе с зеркалами', 'ЛДСП')) != 'net'


def test_vaza_so_steklom_net_a_opal_glaz():
    assert G.trebuet_glaza(K('ваза', 'Ваза стеклянная')) == 'net'
    assert G.trebuet_glaza(K('люстра', 'Люстра, плафон опаловое стекло')) == 'glaz'


def test_regisr_i_probely_roli():
    assert G.trebuet_glaza({'role': '  Зеркало  в ванную ', 'name': None, 'material': None}) == 'net'
    assert G.trebuet_glaza({}) is None and G.trebuet_glaza({'role': None}) is None


def test_rezhimy_glass_like():
    vaza, opal, divan = K('ваза'), K('люстра', 'опал'), K('диван')
    assert [G.uroven(k, 'net') for k in (vaza, opal, divan)] == ['net', 'glaz', None]
    assert [G.uroven(k, 'glaz') for k in (vaza, opal, divan)] == ['glaz', 'glaz', None]          # «glaz»: стекло тоже режем, но у всех метка
    assert [G.uroven(k, 'выкл') for k in (vaza, opal, divan)] == [None, None, None]
