"""Z182-n9 п.3 (celi-napr6 п.3): «Остановить» реально останавливает ТОЛЬКО после «Подтвердить», а прод-сайт и всё с меткой защиты не гасится никогда.
Поддельные Telegram и Azure из test_azure_bot_klyuch; живых вызовов нет, ничего не нажимается на живом боте."""
import json

import pytest
import test_azure_bot_klyuch as T

B = T.B
G = T.G
S = T.S


def _arg(tegi_vm1=None, tegi_job1=None, dop=()):
    rs = T.arg_resursy()
    if tegi_vm1 is not None:
        rs[0]['tegi'] = tegi_vm1
    if tegi_job1 is not None:
        rs[2]['tegi'] = tegi_job1
    return rs + list(dop)


def _stop(tmp_path, arg):
    mir = T.Mir(arg=arg)
    mir.dobavit('uz-rol', T.SP_UZ, T.ROL_UZ, G)
    b, kf = T.bot(tmp_path, mir)
    T.kluch_u_storozha(kf)
    b.obrabotat(T.cb('stop'))
    vopros = T.otvety(mir)[-1]
    assert mir.deistviya == [] and mir.snyatij == 0                                          # вопрос показан — ничего не сделано
    b.obrabotat(T.da(mir))
    return mir, b, vopros, T.otvety(mir)[-1]


@pytest.mark.parametrize('tegi, zashchita', [
    (None, False), ('', False), ('{}', False), ('{"job":"x"}', False),
    ('{"remlab-zashchita":"1"}', True), ('{"remlab-zashchita":""}', True), ('{"job":"x","remlab-zashchita":"prod-sajt"}', True),
    ('{"remlab-servis":"prod-sajt"}', True), ('{"remlab-servis":"site:remlab"}', True), ('{"remlab-servis":"12:gpu"}', False),
    ('не json {', True), ('[1,2]', True), ('"строка"', True),
])
def test_zashchishchen_tablica(tegi, zashchita):
    assert B.zashchishchen({'tegi': tegi}) is zashchita


def test_zashchishchen_bez_polya_tegi_prezhnee_povedenie():
    assert B.zashchishchen({'name': 'vm1'}) is False                                          # старый ответ без меток — как раньше (кроме нового запроса поле всегда есть)


def test_zapros_resursov_prosit_tegi():
    assert 'tegi = tolower(tostring(tags))' in B.CZ.ZAPROS and B.CZ.ZAPROS.rstrip().endswith('zadanie, tegi')


def test_stop_vsyo_ne_gasit_mashinu_s_metkoj_zashchity(tmp_path):
    mir, b, vopros, o = _stop(tmp_path, _arg(tegi_vm1='{"remlab-zashchita":"prod-sajt"}'))
    assert 'не гасится никогда' in vopros                                                     # владелец видит это ДО подтверждения
    assert mir.deistviya == [f'{G}/providers/Microsoft.App/jobs/job1/stop']                    # vm1 с меткой цела; спящая vm2 и чужая группа — тоже
    assert '🛡 Не гашу, защищено меткой' in o and 'vm1' in o and 'машин принято: 0' in o and 'задач принято: 1' in o


def test_stop_vsyo_ne_gasit_servis_prod_i_zashchishchennuyu_zadachu(tmp_path):
    mir, b, vopros, o = _stop(tmp_path, _arg(tegi_vm1='{"remlab-servis":"prod-sajt"}', tegi_job1='{"remlab-zashchita":"1"}'))
    assert mir.deistviya == []                                                                # всё в группе защищено или спит
    assert '🛡 Не гашу' in o and 'vm1' in o and 'job1' in o and 'машин принято: 0' in o and 'задач принято: 0' in o


def test_stop_vsyo_metka_ne_razbiraetsya_ne_gasim(tmp_path):
    mir, b, vopros, o = _stop(tmp_path, _arg(tegi_vm1='не json {'))
    assert f'{G}/providers/Microsoft.Compute/virtualMachines/vm1/deallocate' not in mir.deistviya and '🛡 Не гашу' in o


def test_stop_vsyo_bez_metok_gasit_kak_prezhde(tmp_path):
    mir, b, vopros, o = _stop(tmp_path, _arg(tegi_vm1='{"job":"x"}'))
    assert sorted(mir.deistviya) == sorted([f'{G}/providers/Microsoft.Compute/virtualMachines/vm1/deallocate', f'{G}/providers/Microsoft.App/jobs/job1/stop'])
    assert '🛡' not in o and o.startswith('✅ Запросы на остановку приняты')


def test_stop_vsyo_zashchita_snyatie_contributor_vsyo_ravno_est(tmp_path):
    """Защита ресурса не отменяет первый шаг: право контроллера создавать новое снимается (сайт при этом не гасится)."""
    mir, b, vopros, o = _stop(tmp_path, _arg(tegi_vm1='{"remlab-zashchita":"1"}'))
    assert mir.snyatij == 1 and 'снято 1' in o


def test_net_podtverzhdeniya_net_ostanovki_nikakih_vyzovov_azure(tmp_path):
    """Любой путь БЕЗ «Да»: вопрос, «Отмена», старая и чужая кнопка, просроченное подтверждение — ни одного вызова остановки."""
    mir = T.Mir(arg=_arg())
    mir.dobavit('uz-rol', T.SP_UZ, T.ROL_UZ, G)
    b, kf = T.bot(tmp_path, mir)
    T.kluch_u_storozha(kf)
    b.obrabotat(T.cb('stop'))
    for dannye in ('stop_da:', 'stop_da:neverno', 'stop_da:0000', 'stop_da'):
        b.obrabotat(T.cb(dannye, n=5))
    assert mir.deistviya == [] and mir.snyatij == 0
    b.obrabotat(T.net(mir))
    b.obrabotat(T.da(mir, n=6))                                                               # «Да» после отмены
    assert mir.deistviya == [] and mir.snyatij == 0 and 'уже не действует' in T.otvety(mir)[-1]


def test_ostanovit_servis_zapisyvaet_tolko_posle_podtverzhdeniya_i_azure_ne_trogaet(tmp_path):
    """Кнопка «⛔ сервис»: до «Подтвердить» файл порогов не меняется; после — меняется флаг, живых остановок бот не делает (их делает сторож по флагу)."""
    mir = T.Mir()
    b, pf, _zh = T.bot_porogi(tmp_path, mir)
    do = pf.read_text()
    b.obrabotat(T.cb('ostanovit'))
    b.obrabotat(T.cb('sv:cpu', n=2))
    assert pf.read_text() == do                                                               # вопрос показан, ничего не записано
    tok = T.zapros_id(mir)
    b.obrabotat(T.cb('pg_net:' + tok, n=3))                                                   # отмена
    b.obrabotat(T.cb('pg_da:' + tok, n=4))                                                    # «Да» после отмены
    assert pf.read_text() == do
    b.obrabotat(T.cb('sv:cpu', n=5))
    b.obrabotat(T.cb('pg_da:' + T.zapros_id(mir), n=6))
    assert json.loads(pf.read_text()).get('servisy_vkl') == {'cpu': False}
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []                  # ни одного вызова Azure из бота
