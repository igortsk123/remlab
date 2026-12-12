"""«Глаз» нейросетью (T-20261212-06, план views-glaz-avto-01): вердикт в формате ручной записи, кэш по sha кадров, сбои = «не проверено», лимит, ручная запись главнее,
контроль «минус» (глаз выключен — шаг put как раньше) и сквозной шаг put. Без реального claude и без сети: подставной запуск программы.
    python3 tools/scout/konveyer/tests/test_glaz.py          (или pytest)"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_shag_put_gen as T  # noqa: E402  — фикстуры шага put (foto75, вырезки, вход mv), как у соседних тестов

import views_glaz as VGL  # noqa: E402
import views_gate as VG  # noqa: E402
from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import shag_put as S  # noqa: E402

FUTURE = int(time.time()) + 86400
OK_LIMITS = lambda: (10, FUTURE, 10, FUTURE)  # noqa: E731


def cfg(**kw):
    c = VGL.config()
    c.update(kesh_dir=tempfile.mkdtemp(prefix='glaz-kesh-', dir=T.TMP), on=True, **kw)
    return c


def stream(text, src='none', rc=0, **res):
    init = json.dumps({'type': 'system', 'subtype': 'init', 'apiKeySource': src})
    result = json.dumps({'type': 'result', 'is_error': False, 'result': text, 'usage': {'output_tokens': 50}, 'total_cost_usd': 0.0, **res})
    uch = json.dumps({'type': 'uchetka', 'uchetka': 'acc-test'})
    return rc, '\n'.join((init, uch, result)), ''


class Fake:
    """Подставной запуск claude: ответы по очереди (последний повторяется); считает вызовы."""
    def __init__(self, *answers):
        self.answers, self.n, self.msgs = list(answers), 0, []

    def __call__(self, cmd, msg, env, cwd, timeout):
        self.msgs.append((cmd, msg))
        a = self.answers[min(self.n, len(self.answers) - 1)]
        self.n += 1
        if isinstance(a, Exception):
            raise a
        return a


def answer(godyen: dict, u='vysokaya', **kw):
    return json.dumps({'kadry': {v: {'godyen': g, **({} if g else {'prichina': 'открыта дверца'})} for v, g in godyen.items()}, 'uverennost': u, 'zametki': '', **kw}, ensure_ascii=False)


ROWS = json.load(open(os.path.join(T.VYR, 'inputs.json'), encoding='utf-8'))


def prod_F():
    r = VG.rules(T.RULES)
    pv = VG.product_views(T.SK[T.F], ROWS[T.SK[T.F]], r)
    assert pv['known'] and len(pv['usable']) == 2 and not pv['eye'], pv
    return pv, r


# ---------------------------------------------------------------- вердикт и формат ручной записи
def test_verdikt_formata_ruchnoj_zapisi_i_kto_smotrel():
    pv, r = prod_F()
    f = Fake(stream(answer({'v0.png': True, 'v1.png': False})))
    v, info = VGL.proveri(T.SK[T.F], pv['usable'], cfg(), runner=f, limits=OK_LIMITS)
    assert v and f.n == 1 and info['vyzvan'] and not info['kesh'], (v, info)
    assert set(v) >= {'seen', 'reject', 'nejroset'} and 'v1.png' in v['reject'] and 'нейросеть' in v['reject']['v1.png'], v
    assert v['nejroset']['kadry'] == {'v0.png': True, 'v1.png': False} and v['nejroset']['uchetka'] == 'acc-test', v
    r2 = dict(r, verdicts=dict(r['verdicts'], **{VG.norm(T.SK[T.F]): v}))
    pv2 = VG.product_views(T.SK[T.F], ROWS[T.SK[T.F]], r2)
    assert pv2['eye'] and pv2['kto'] == 'нейросеть' and [u['view'] for u in pv2['usable']] == ['v0.png'], pv2     # как ручная запись: негодный кадр в rejected, годный в usable
    assert any(x['view'] == 'v1.png' and 'нейросеть' in x['reason'] for x in pv2['rejected']), pv2['rejected']


def test_vse_kadry_negodny_ne_goden():
    pv, _ = prod_F()
    v, _ = VGL.proveri(T.SK[T.F], pv['usable'], cfg(), runner=Fake(stream(answer({'v0.png': False, 'v1.png': False}))), limits=OK_LIMITS)
    assert v and 'ne_goden' in v and 'seen' not in v and set(v['reject']) == {'v0.png', 'v1.png'}, v


def test_kartinki_i_zaprosa_uhodyat_v_odnom_soobshchenii():
    pv, _ = prod_F()
    f = Fake(stream(answer({'v0.png': True, 'v1.png': True})))
    VGL.proveri(T.SK[T.F], pv['usable'], cfg(), runner=f, limits=OK_LIMITS)
    cmd, msg = f.msgs[0]
    imgs = [c for c in msg['message']['content'] if c['type'] == 'image']
    assert len(imgs) == 2 and all(i['source']['media_type'] == 'image/jpeg' for i in imgs), msg
    assert cmd[cmd.index('--model') + 1] == 'claude-opus-5-5' and '--tools' in cmd and cmd[cmd.index('--tools') + 1] == '' and '--bare' not in cmd, cmd


# ---------------------------------------------------------------- кэш
def test_kesh_vtoroj_raz_bez_vyzova_i_promah_pri_smene():
    pv, _ = prod_F()
    c = cfg()
    f = Fake(stream(answer({'v0.png': True, 'v1.png': True})))
    v1, _ = VGL.proveri(T.SK[T.F], pv['usable'], c, runner=f, limits=OK_LIMITS)
    v2, info = VGL.proveri(T.SK[T.F], pv['usable'], c, runner=f, limits=OK_LIMITS)
    assert f.n == 1 and v2 == v1 and info['kesh'] and not info['vyzvan'], (f.n, info)
    for ch in ({'prompt_version': 'v2'}, {'model': 'claude-sonnet-5-5'}, {'effort': 'high'}):
        c2 = dict(c, **ch)
        VGL.proveri(T.SK[T.F], pv['usable'], c2, runner=f, limits=OK_LIMITS)
    assert f.n == 4, f.n                       # три смены — три промаха
    pv2 = dict(pv['usable'][0])
    other = os.path.join(T.TMP, 'other.png')
    T.png(other, 'wide', colour=(1, 2, 3, 255))
    VGL.proveri(T.SK[T.F], [dict(pv2, path=other), pv['usable'][1]], c, runner=f, limits=OK_LIMITS)
    assert f.n == 5, 'другой кадр — промах кэша'


# ---------------------------------------------------------------- сбои = «не проверено»
def test_musor_i_oshibki_otveta_ne_proveryaetsya_s_prichinoj():
    pv, _ = prod_F()
    bad = {
        'не JSON': 'вот мой ответ без json',
        'нет кадра': json.dumps({'kadry': {'v0.png': {'godyen': True}}, 'uverennost': 'vysokaya'}),
        'чужое имя': json.dumps({'kadry': {'v0.png': {'godyen': True}, 'v9.png': {'godyen': True}}, 'uverennost': 'vysokaya'}),
        'godyen не булев': json.dumps({'kadry': {'v0.png': {'godyen': 'да'}, 'v1.png': {'godyen': True}}, 'uverennost': 'vysokaya'}),
        'негодный без причины': json.dumps({'kadry': {'v0.png': {'godyen': False}, 'v1.png': {'godyen': True}}, 'uverennost': 'vysokaya'}),
        'уверенность мимо': answer({'v0.png': True, 'v1.png': True}, u='ne_znayu'),
    }
    for name, text in bad.items():
        f = Fake(stream(text))
        v, info = VGL.proveri(T.SK[T.F], pv['usable'], cfg(), runner=f, limits=OK_LIMITS)
        assert v is None and info['prichina'] and f.n == 2, (name, v, info, f.n)        # одна повторная попытка, потом отказ с причиной


def test_nizkaya_uverennost_ne_proveryaetsya_bez_povtora():
    pv, _ = prod_F()
    f = Fake(stream(answer({'v0.png': True, 'v1.png': True}, u='nizkaya', zametki='не видно, закрыта ли дверца')))
    v, info = VGL.proveri(T.SK[T.F], pv['usable'], cfg(), runner=f, limits=OK_LIMITS)
    assert v is None and 'уверенность' in info['prichina'] and f.n == 1, (info, f.n)


def test_sboj_programmy_taimaut_i_vhod_ne_po_podpiske():
    pv, _ = prod_F()
    f = Fake(subprocess.TimeoutExpired('claude', 1))
    v, info = VGL.proveri(T.SK[T.F], pv['usable'], cfg(), runner=f, limits=OK_LIMITS)
    assert v is None and 'таймаут' in info['prichina'] and f.n == 2, info
    f = Fake(stream(answer({'v0.png': True, 'v1.png': True}), src='ANTHROPIC_API_KEY'))
    v, info = VGL.proveri(T.SK[T.F], pv['usable'], cfg(), runner=f, limits=OK_LIMITS)
    assert v is None and 'НЕ по подписке' in info['prichina'] and f.n == 1, info                 # платный ключ не используем, повторов нет
    f = Fake((1, '', 'упал'))
    v, info = VGL.proveri(T.SK[T.F], pv['usable'], cfg(), runner=f, limits=OK_LIMITS)
    assert v is None and 'сбой программы' in info['prichina'] and f.n == 2, info


def test_limit_nedeli_i_okno_5_chasov_bez_vyzova_i_bez_sna():
    pv, _ = prod_F()
    f = Fake(stream(answer({'v0.png': True, 'v1.png': True})))
    t0 = time.time()
    v, info = VGL.proveri(T.SK[T.F], pv['usable'], cfg(), runner=f, limits=lambda: (10, FUTURE, 61, FUTURE))
    assert v is None and 'лимит недели' in info['prichina'] and f.n == 0, info
    v, info = VGL.proveri(T.SK[T.F], pv['usable'], cfg(), runner=f, limits=lambda: (71, FUTURE, 10, FUTURE))
    assert v is None and 'окно 5 ч' in info['prichina'] and f.n == 0 and time.time() - t0 < 30, info


def test_limit_podpiski_v_otvete_stop_bez_povtora():
    pv, _ = prod_F()
    rl = json.dumps({'type': 'rate_limit_event', 'rate_limit_info': {'status': 'rejected', 'rateLimitType': 'five_hour', 'resetsAt': FUTURE}})
    f = Fake((0, rl + '\n' + stream(answer({'v0.png': True, 'v1.png': True}))[1], ''))
    v, info = VGL.proveri(T.SK[T.F], pv['usable'], cfg(), runner=f, limits=OK_LIMITS)
    assert v is None and 'лимит подписки' in info['prichina'] and f.n == 1, info


def test_slishkom_mnogo_kadrov_ne_smotrit():
    pv, _ = prod_F()
    f = Fake(stream(answer({'v0.png': True, 'v1.png': True})))
    v, info = VGL.proveri(T.SK[T.F], pv['usable'], cfg(max_kadrov=1), runner=f, limits=OK_LIMITS)
    assert v is None and f.n == 0 and 'нужен человек' in info['prichina'], info


# ---------------------------------------------------------------- точка входа primenit и шаг put
def kt(glaz=None, **dop):
    d = {'glaz_kesh': tempfile.mkdtemp(prefix='gk-', dir=T.TMP)}
    if glaz is not None:
        d['glaz'] = glaz
    return T.kont(**d, **dop)


def test_ruchnaya_zapis_glavnee_nejroseti():
    r = VG.rules(T.RULES)
    pv = VG.product_views(T.SK[T.A], ROWS[T.SK[T.A]], r)
    assert pv['eye'] and pv['kto'] == 'человек'
    f = Fake(stream(answer({'v0.png': False, 'v1.png': False})))
    r2, pv2, glaz = VGL.primenit(T.SK[T.A], ROWS[T.SK[T.A]], r, pv, kt(True), runner=f, limits=OK_LIMITS)
    assert f.n == 0 and glaz == {} and pv2 is pv and r2 is r


def test_glaz_vyklyuchen_poka_net_klyucha_dop_kontrol_minus():
    pv, r = prod_F()
    f = Fake(stream(answer({'v0.png': True, 'v1.png': True})))
    for k in (kt(), kt(False)):
        r2, pv2, glaz = VGL.primenit(T.SK[T.F], ROWS[T.SK[T.F]], r, pv, k, runner=f, limits=OK_LIMITS)
        assert f.n == 0 and glaz == {} and pv2 is pv, glaz
    res = S.run(T.tovar(T.F, kt()), kt()).proverit()                            # как раньше: нет вердикта → ne_provereno «глазом», без вызова нейросети
    assert res.status == 'ne_provereno' and 'глазом' in res.prichina, res


def _rules_bez_vkerdikta_A(ctx):
    d = json.load(open(T.RULES, encoding='utf-8'))
    d['verdicts'].pop(T.A)
    p = os.path.join(T.TMP, f'rules-bez-A-{ctx}.json')
    json.dump(d, open(p, 'w'))
    return p


def test_put_mv_s_glazom_neirosety():
    rules_p = _rules_bez_vkerdikta_A('mv')
    f = Fake(stream(answer({'v0.png': True, 'v1.png': True})))
    orig = VGL.primenit
    VGL.primenit = lambda *a, **k: orig(*a, runner=f, limits=OK_LIMITS, **k)
    try:
        k = kt(True, views_rules=rules_p)
        res = S.run(T.tovar(T.A, k), k).proverit()
    finally:
        VGL.primenit = orig
    assert res.status == 'proshla' and res.pasport['put']['put'] == 'mv' and f.n == 1, res
    rak = res.pasport['put']['rakursy']
    assert rak['glazom'] and rak['kto_smotrel'] == 'нейросеть' and rak['glaz']['vyzvan'] and res.chisla['glaz_vyzovov'] == 1, rak
    assert 'вердикт глазом есть' in res.pasport['put']['prichina']


def test_put_odin_godnyj_kadr_odno_foto_i_nol_kadrov_net_foto():
    rules_p = _rules_bez_vkerdikta_A('odno')
    orig = VGL.primenit
    try:
        f = Fake(stream(answer({'v0.png': True, 'v1.png': False})))
        VGL.primenit = lambda *a, **k: orig(*a, runner=f, limits=OK_LIMITS, **k)
        k = kt(True, views_rules=rules_p)
        res = S.run(T.tovar(T.A, k), k).proverit()
        assert res.status == 'proshla' and res.pasport['put']['put'] == 'odno' and res.pasport['put']['rakursy']['otvergnuty'], res
        f = Fake(stream(answer({'v0.png': False, 'v1.png': False})))
        VGL.primenit = lambda *a, **k: orig(*a, runner=f, limits=OK_LIMITS, **k)
        k = kt(True, views_rules=rules_p)
        res = S.run(T.tovar(T.A, k), k).proverit()
        assert res.status == 'ne_proshla' and 'нет пригодного фото' in res.prichina, res
    finally:
        VGL.primenit = orig


def test_put_sboj_glaza_kak_ranshe_ne_provereno_s_prichinoj():
    rules_p = _rules_bez_vkerdikta_A('sboj')
    orig = VGL.primenit
    f = Fake((1, '', 'упал'))
    VGL.primenit = lambda *a, **k: orig(*a, runner=f, limits=OK_LIMITS, **k)
    try:
        k = kt(True, views_rules=rules_p)
        res = S.run(T.tovar(T.A, k), k).proverit()
    finally:
        VGL.primenit = orig
    assert res.status == 'ne_provereno' and 'глазом' in res.prichina and not res.vyhod, res


def test_hesh_shaga_menyaetsya_tolko_s_vklyuchennym_glazom():
    a = S.vneshnij_vhod(T.tovar(T.B, kt()), kt())
    b = S.vneshnij_vhod(T.tovar(T.B, kt(False)), kt(False))
    c = S.vneshnij_vhod(T.tovar(T.B, kt(True)), kt(True))
    assert 'glaz' not in a and 'glaz' not in b and 'glaz' in c, (a, b, c)


def test_run_vklyuchaet_glaz_po_nastrojke_suho_i_dop_glavnee():
    from tools.scout.konveyer import run as R
    assert R.glaz_v_dop({}, False)['glaz'] is True                    # настройка on
    assert 'glaz' not in R.glaz_v_dop({}, True)                       # --suho: нейросеть не зовём
    assert R.glaz_v_dop({'glaz': False}, False)['glaz'] is False      # dop-файл главнее
    off = os.path.join(T.TMP, 'glaz-off.json')
    json.dump({'on': False}, open(off, 'w'))
    assert R.glaz_v_dop({'glaz_pravila': off}, False)['glaz'] is False


if __name__ == '__main__':
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn) and fn.__module__ == __name__:
            fn()
            n += 1
            print('ok', name)
    print(n, 'passed')
