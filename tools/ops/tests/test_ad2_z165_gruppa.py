"""Z165-n4 (слово владельца TG 7512–7516, 28.12): общение через супергруппу с темами. Выпуск AD2 — в группу: короткая сводка + ❓ в общее сообщение (General),
«Детально» по направлению N — в тему N (только изменившееся); адрес и темы — из gruppa-temy.tsv (один файл); старый адрес — запасной; квитанция понимает chat_id группы
и message_thread_id; патч плагина (message_thread_id в reply и во входящих) — tg-patch-gruppa; переключение «кто слушает группу» — gruppa.py direktor."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya  # noqa: E402,F401
from test_ad2_z110_priemka import tekst, vyd  # noqa: E402
import dostavka as dv  # noqa: E402
import gruppa as gr  # noqa: E402
import transport as tr  # noqa: E402

CHAT = '-1005835219050'
TSV = ('# rezhim\tgruppa\n# chat_id\t' + CHAT + '\n# bot\ttg-remlab\n# zapasnoj\ttg-remlab/95903801\n'
       'napravlenie\tmessage_thread_id\timya\n1\t5\t1. ИИ директор\n2\t6\t2. Покраска моделей\n3\t7\t3. ЛК\n4\t8\t4. API\n5\t9\t5. Новый try\n6\t10\t6. Azure — расходы\n')

KRATKO = ['*📊 RemLab \\| Статус на 12:39, понедельник*', 'Работников: 9', '', '⛔️ Что мешает работе', 'Ничего не мешает\\.', '',
          '❓ 462 · вопрос — советую да', '', 'Детально:', '1\\. ИИ директор', 'Делаем: Z163 одна машина', '👷 algor — 1',
          '2\\. покраска моделей', 'Делаем: Z167 перезапекание', '👷 algor — 2', '', '⏸ Потери:', '• a6 — свободен 14 мин']
POLNOE = ['*📊 RemLab \\| Статус на 12:39, понедельник*', '', 'Детально:', '1\\. ИИ директор — 61% · принято 7 из 15', 'Делаем: Z163 Защита денег Salad: одна машина…', '👷 algor — 1', '',
          '2\\. покраска моделей — 54% · принято 4 из 8', 'Делаем: Z167 Рекомендации владельца', '👷 algor — 2 · router — 1', '', '⏸ Потери:', '• a6 — свободен 14 мин', '',
          'По задачам (состав готовности, как считается):', 'Как считается готовность:']


@pytest.fixture
def tsv(tmp_path, monkeypatch):
    p = tmp_path / 'gruppa-temy.tsv'
    p.write_text(TSV, encoding='utf-8')
    monkeypatch.setenv('AD2_GRUPPA_TEMY', str(p))
    return p


# ── настройки: один файл ────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_nastrojki_iz_faila_i_adres(tsv):
    n = gr.prochitat()
    assert n['rezhim'] == 'gruppa' and n['chat_id'] == CHAT and n['temy'][3] == dict(thread=7, imya='3. ЛК') and len(n['temy']) == 6
    assert gr.adresat(n) == f'tg-remlab/{CHAT}' and gr.eto_gruppa(f'tg-remlab/{CHAT}', n) and not gr.eto_gruppa('tg-remlab/95903801', n)
    assert gr.razreshit('auto', n) == f'tg-remlab/{CHAT}' and gr.razreshit('tg-test/1', n) == 'tg-test/1'


def test_net_faila_i_rezhim_lichka_prezhnij_adres(tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_GRUPPA_TEMY', str(tmp_path / 'net.tsv'))
    n = gr.prochitat()
    assert n['rezhim'] == 'lichka' and gr.adresat(n) == 'tg-remlab/95903801' and not gr.eto_gruppa('tg-remlab/95903801', n)
    p = tmp_path / 'g.tsv'
    p.write_text(TSV.replace('# rezhim\tgruppa', '# rezhim\tlichka'), encoding='utf-8')
    monkeypatch.setenv('AD2_GRUPPA_TEMY', str(p))
    assert gr.adresat() == 'tg-remlab/95903801'                                          # переключение одной строкой; темы при этом читаются, но получатель — не группа
    p.write_text(TSV.replace('# rezhim\tgruppa', '# rezhim\tчто-то'), encoding='utf-8')
    assert gr.prochitat()['rezhim'] == 'lichka'                                          # незнакомое слово — безопасный прежний адрес


def test_nastroit_menyaet_tolko_stroki_reshetki(tsv):
    n = gr.nastroit(rezhim='lichka')
    assert n['rezhim'] == 'lichka' and n['temy'][1]['thread'] == 5 and len(n['temy']) == 6 and os.path.exists(str(tsv) + '.bak-gruppa')
    n = gr.nastroit(rezhim='gruppa', chat='-1001234567890')
    assert n['chat_id'] == '-1001234567890' and gr.adresat(n) == 'tg-remlab/-1001234567890'
    with pytest.raises(SystemExit):
        gr.nastroit(rezhim='drugoe')
    with pytest.raises(SystemExit):
        gr.nastroit(chat='abc')


def test_nastroit_bez_faila_sozdaet(tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_GRUPPA_TEMY', str(tmp_path / 'novyj.tsv'))
    n = gr.nastroit(rezhim='gruppa', chat=CHAT)
    assert n['rezhim'] == 'gruppa' and gr.adresat(n) == f'tg-remlab/{CHAT}'


# ── разрезание выпуска ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_razrezat_korotkij_i_polnyj():
    obshchee, bloki = gr.razrezat(KRATKO)
    assert 'Детально:' not in obshchee and gr.VMESTO in obshchee and '1\\. ИИ директор' not in obshchee
    assert obshchee[obshchee.index(gr.VMESTO) + 1] == '' and '⏸ Потери:' in obshchee and '❓ 462 · вопрос — советую да' in obshchee          # ❓ и потери остались в общем
    assert sorted(bloki) == [1, 2] and bloki[1] == ['1\\. ИИ директор', 'Делаем: Z163 одна машина', '👷 algor — 1']
    o2, b2 = gr.razrezat(POLNOE)
    assert sorted(b2) == [1, 2] and b2[2][-1] == '👷 algor — 2 · router — 1' and '⏸ Потери:' in o2 and 'По задачам (состав готовности, как считается):' in o2
    assert gr.razrezat(['a', 'b']) == (['a', 'b'], {})                                      # нет «Детально» — как есть


def test_sobrat_temy_iz_polnogo_vida_i_izmenenie(tsv, tmp_path):
    n = gr.prochitat()
    r = gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), str(tmp_path / 'vyp'), n)
    assert [(t['n'], t['thread'], t['izmenilos']) for t in r['temy']] == [(1, 5, True), (2, 6, True)] and r['bez_temy'] == []
    assert r['temy'][0]['tekst'].startswith('*1\\. ИИ директор — 61% · принято 7 из 15*\n') and 'Z163 Защита денег' in r['temy'][0]['tekst']          # полный вид с %, не короткий
    assert gr.VMESTO in r['obshchee'] and 'Детально:' not in r['obshchee']
    gr.zapomnit(str(tmp_path / 'vyp'), 1, r['temy'][0]['sha'], 'rid-1')                       # тема 1 подтверждена, тема 2 — нет
    r2 = gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), str(tmp_path / 'vyp'), n)
    assert [(t['n'], t['izmenilos']) for t in r2['temy']] == [(1, False), (2, True)]          # неподтверждённая уходит снова
    izm = [x.replace('— 61%', '— 62%') for x in POLNOE]
    r3 = gr.sobrat('\n'.join(KRATKO), '\n'.join(izm), str(tmp_path / 'vyp'), n)
    assert [(t['n'], t['izmenilos']) for t in r3['temy']] == [(1, True), (2, True)]


def test_sobrat_napravlenie_bez_temy(tsv, tmp_path):
    p = str(tsv)
    open(p, 'w', encoding='utf-8').write(TSV.replace('2\t6\t2. Покраска моделей\n', ''))
    r = gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), str(tmp_path / 'v'), gr.prochitat())
    assert [t['n'] for t in r['temy']] == [1] and r['bez_temy'] == [2]


# ── транспорт: тема ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def zapis(tekst_, chat, tema, ishod='sent', nomera=('7701',), vremya='2026-12-28T12:40:00+00:00'):
    return dict(vid='otpravka', popytka='t1', vremya=vremya, chat=chat, tema=tema, ishod=ishod, nomera=list(nomera), sessiya='s', mashina='m', **tr.otpechatok(tekst_))


def test_tema_otpravki():
    assert tr.tema_otpravki({'message_thread_id': 7}) == '7' and tr.tema_otpravki({'message_thread_id': '7'}) == '7'
    assert tr.tema_otpravki({}) is None and tr.tema_otpravki({'message_thread_id': ''}) is None


def test_reshit_obshchee_ne_putaet_temu_i_naoborot():
    ot = tr.t('2026-12-28T12:39:00+00:00')
    obsh, tema_t = 'общее сообщение выпуска\nстрока 2', '*1\\. ИИ директор*\nДелаем'
    zap = [zapis(tema_t, CHAT, '5', nomera=('7702',)), zapis(obsh, CHAT, None, nomera=('7701',))]
    r = tr.reshit('rid', obsh, CHAT, zap, ot)
    assert r['ishod'] == 'confirmed' and r['zapis']['nomera'] == ['7701']
    assert tr.reshit('rid', obsh, CHAT, [zapis(obsh, CHAT, '5')], ot)['ishod'] == 'net_dannyh'                        # то же сообщение, но в теме — общее не подтверждает
    assert tr.reshit_temu(tema_t, CHAT, '5', zap, ot)['ishod'] == 'confirmed'
    assert tr.reshit_temu(tema_t, CHAT, '6', zap, ot)['ishod'] == 'ne_otpravlen'                                      # другая тема
    assert tr.reshit_temu(tema_t, '-100999', '5', zap, ot)['ishod'] == 'ne_otpravlen'                                  # другой чат
    assert tr.reshit_temu(tema_t, CHAT, '5', [zapis(tema_t, CHAT, '5', ishod='neizvestno', nomera=())], ot)['ishod'] == 'unknown'
    assert tr.reshit_temu(tema_t, CHAT, '5', [zapis(tema_t, CHAT, '5', ishod='otkaz', nomera=())], ot)['ishod'] == 'otkaz'
    assert tr.reshit_temu(tema_t + ' правка', CHAT, '5', zap, ot)['ishod'] == 'ne_otpravlen'                           # другой текст


def test_sobrat_zapisej_pishet_temu(tmp_path):
    z = tmp_path / 's.jsonl'
    vyzov = {'type': 'tool_use', 'id': 'toolu_9', 'name': 'mcp__plugin_telegram_telegram__reply', 'input': {'chat_id': CHAT, 'message_thread_id': '5', 'text': 'тема', 'format': 'markdownv2'}}
    otvet = {'type': 'tool_result', 'tool_use_id': 'toolu_9', 'content': 'sent (id: 77)'}
    z.write_text(''.join(json.dumps(dict(timestamp=t_, message=dict(content=[b]))) + '\n' for t_, b in (('2026-12-28T12:40:00Z', vyzov), ('2026-12-28T12:40:01Z', otvet))), encoding='utf-8')
    out = tr.sobrat(tr.t('2026-12-28T12:39:00Z'), shablon=str(z))
    assert len(out) == 1 and out[0]['tema'] == '5' and out[0]['chat'] == CHAT and out[0]['ishod'] == 'sent' and out[0]['nomera'] == ['77']


# ── выпуск в группу целиком ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_vypusk_v_gruppu_bez_blokov_napravlenij_tekst_ne_ruchitsya(tmp_path, monkeypatch, tsv):
    """Состав не читается: «Детально» — строки задач, блоков направлений нет — текст общего сообщения прежний, тем нет (ничего не теряется)."""
    akt, dom = aktivnaya(tmp_path)
    dv.poluchatel('auto')                                                                       # адрес — из gruppa-temy.tsv
    assert dv.d.TARGET == f'tg-remlab/{CHAT}'
    r = vyd(akt, dom, tmp_path, '09:02')
    g = r['gruppa']
    assert g['chat_id'] == CHAT and g['obshchee_thread_id'] is None and os.path.exists(g['manifest']) and g['temy'] == []
    assert 'Детально:' in tekst(r) and gr.VMESTO not in tekst(r)


def test_razrezat_nastoyashchij_tekst_po_shesti(tmp_path, monkeypatch):
    """Настоящий короткий вид «по 6 направлениям» (napravleniya6): шесть блоков находятся все, ❗/потери остаются в общем сообщении."""
    from test_ad2_napravleniya6 import baza6, tekst as n6tekst
    t = n6tekst(baza6(tmp_path, monkeypatch))
    obshchee, bloki = gr.razrezat(t)
    assert sorted(bloki) == [1, 2, 3, 4, 5, 6] and gr.VMESTO in obshchee and 'Детально:' not in obshchee
    assert not any(x in obshchee for b in bloki.values() for x in b[:1])                         # заголовки блоков в общем сообщении не остались
    assert any(x.startswith('❗ Без направления') for x in obshchee) and any('Потери' in x for x in obshchee)
    assert bloki[1][0].startswith('1. ИИ директор') and any(x.startswith('3. ЛК') for x in bloki[3][:1])


def test_vypusk_v_lichku_kak_ranshe(tmp_path, monkeypatch, tsv):
    akt, dom = aktivnaya(tmp_path)                                                              # получатель tg-test/1 — не группа
    r = vyd(akt, dom, tmp_path, '09:02')
    assert 'gruppa' not in r and 'Детально:' in tekst(r) and gr.VMESTO not in tekst(r)


def test_temy_kvitanciya_zapominaet_podtverzhdennoe(tmp_path, tsv):
    pap = tmp_path / 'vyp'
    r = gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), str(pap), gr.prochitat())
    z = gr.zapisat_temy(str(pap), '2026-12-28T12:39Z', 'rid-5', '2026-12-28T12:39:00+00:00', r)
    assert [t['n'] for t in z['temy']] == [1, 2] and z['bez_izmeneniya'] == []
    zap = [zapis(r['temy'][0]['tekst'], CHAT, '5', nomera=('801',))]                              # в тему 1 ушло, в тему 2 — нет
    itog = dv.temy_kvitanciya(z['manifest'], zap)
    assert [(x['n'], x['ishod']) for x in itog] == [(1, 'confirmed'), (2, 'ne_otpravlen')] and itog[0]['nomera'] == ['801']
    r2 = gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), str(pap), gr.prochitat())
    assert [(t['n'], t['izmenilos']) for t in r2['temy']] == [(1, False), (2, True)]              # подтверждённая тема не шлётся повторно


def test_temy_kvitanciya_cli_kod_4_ne_podtverzhdeno(tmp_path, tsv):
    pap = tmp_path / 'vyp'
    r = gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), str(pap), gr.prochitat())
    z = gr.zapisat_temy(str(pap), '2026-12-28T12:39Z', 'rid-5', '2026-12-28T12:39:00+00:00', r)
    pust = tmp_path / 't.jsonl'
    pust.write_text('', encoding='utf-8')
    assert dv.main(['temy-kvitanciya', z['manifest'], '--transport', str(pust)]) == 4


# ── переключение директора ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_direktor_plan_i_primenenie(tsv, tmp_path):
    plan = gr.plan_direktora('router')
    assert [(x['mashina'], x['requireMention']) for x in plan] == [('pakardev', True), ('algor', True), ('common', True), ('router', False)]
    with pytest.raises(SystemExit):
        gr.plan_direktora('mars')
    a = tmp_path / 'access.json'
    a.write_text(json.dumps(dict(dmPolicy='allowlist', allowFrom=['1'], groups={CHAT: dict(requireMention=True, allowFrom=['1'])}, pending={})), encoding='utf-8')
    lokalno = [dict(x, ssh=None, fayl=str(a), requireMention=False) for x in plan[:1]]
    itog = gr.primenit_plan(lokalno)
    j = json.loads(a.read_text(encoding='utf-8'))
    assert itog[0].startswith('pakardev: ok') and j['groups'][CHAT]['requireMention'] is False and j['allowFrom'] == ['1'] and j['groups'][CHAT]['allowFrom'] == ['1']
    assert os.path.exists(str(a) + '.bak-gruppa')
    a.write_text(json.dumps(dict(groups={})), encoding='utf-8')                                      # нет группы — отказ машины, файл не тронут
    assert gr.primenit_plan(lokalno)[0].startswith('pakardev: ОТКАЗ') and json.loads(a.read_text(encoding='utf-8')) == dict(groups={})


def test_direktor_cli_pokaz_po_umolchaniyu(tsv, capsys):
    assert gr.main(['direktor', 'router']) == 0
    out = capsys.readouterr().out
    assert 'ПОКАЗ' in out and 'router:' in out and 'requireMention = false' in out and out.count('requireMention = true') == 3


# ── патч плагина ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

PLAGIN = '''
const tools = [
    {
      name: 'reply',
      inputSchema: {
        type: 'object',
        properties: {
          chat_id: { type: 'string' },
          text: { type: 'string' },
          reply_to: {
            type: 'string',
          },
        },
      },
    },
    {
      name: 'edit_message',
      inputSchema: {
        type: 'object',
        properties: {
          chat_id: { type: 'string' },
          message_id: { type: 'string' },
          text: { type: 'string' },
          format: {
            type: 'string',
          },
        },
      },
    },
]
async function call(args: any) {
      case 'reply': {
        const chat_id = args.chat_id as string
        const reply_to = args.reply_to != null ? Number(args.reply_to) : undefined
        for (let i = 0; i < chunks.length; i++) {
            const sent = await bot.api.sendMessage(chat_id, chunks[i], {
              ...(shouldReplyTo ? { reply_parameters: { message_id: reply_to } } : {}),
              ...(parseMode ? { parse_mode: parseMode } : {}),
            })
        }
        for (const f of files) {
          const opts = reply_to != null && replyMode !== 'off'
            ? { reply_parameters: { message_id: reply_to } }
            : undefined
          await bot.api.sendPhoto(chat_id, input, opts)
        }
      }
}
mcp.notification({
    params: {
      content: text,
      meta: {
        chat_id,
        ...(msgId != null ? { message_id: String(msgId) } : {}),
        user: from.username ?? String(from.id),
      },
    },
})
'''


@pytest.fixture
def plagin(tmp_path):
    p = tmp_path / 'server.ts'
    p.write_text(PLAGIN, encoding='utf-8')
    return p


def patch():
    put = os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'bin', 'tg-patch-gruppa')
    spec = importlib.util.spec_from_loader('tg_patch_gruppa', importlib.machinery.SourceFileLoader('tg_patch_gruppa', put))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m, put


def test_patch_plagina_chasti_idempotentnost_i_proverki(plagin):
    m, _ = patch()
    bylo = plagin.read_text(encoding='utf-8')
    stalo, sdelano = m.primenit(bylo)
    assert len(sdelano) == 6 and stalo.count('gruppa-tema') >= 7
    for nuzhno in ("message_thread_id: String((ctx.message as any).message_thread_id)", "message_thread_id: { type: 'string', description: 'Forum topic id", "const thread_id = args.message_thread_id",
                   "...(thread_id != null ? { message_thread_id: thread_id } : {}), // gruppa-tema\n              ...(parseMode", "Accepted for symmetry with reply and ignored"):
        assert nuzhno in stalo
    assert stalo.count('message_thread_id: thread_id') == 2                                      # текст и файлы
    assert m.primenit(stalo) == (stalo, [])                                                       # второй раз — ничего
    m.proverit(bylo, stalo)


def test_patch_plagina_otkaz_pri_izmenenii_yakorya(plagin):
    m, _ = patch()
    bez = plagin.read_text(encoding='utf-8').replace("const reply_to = args.reply_to != null ? Number(args.reply_to) : undefined\n", "const reply_to = 1\n")
    with pytest.raises(m.Otkaz, match='reply: разбор message_thread_id'):
        m.primenit(bez)
    dva = PLAGIN + PLAGIN
    with pytest.raises(m.Otkaz, match='найден 2 раз'):
        m.primenit(dva)


def test_patch_plagina_cli_proba_primenit_otkat(plagin, tmp_path):
    _, put = patch()
    ish = plagin.read_text(encoding='utf-8')

    def zapusk(*a):
        return subprocess.run([sys.executable, put, *a, '--server', str(plagin)], capture_output=True, text=True)
    r = zapusk('--proba')
    assert r.returncode == 0 and 'ПРОБА ок' in r.stdout and plagin.read_text(encoding='utf-8') == ish        # проба файл не трогает
    r = zapusk('--primenit')
    assert r.returncode == 0 and 'добавлено 6' in r.stdout and 'gruppa-tema' in plagin.read_text(encoding='utf-8')
    assert len([f for f in os.listdir(tmp_path) if f.startswith('server.ts.bak-gruppa-')]) == 1
    r = zapusk('--primenit')
    assert r.returncode == 0 and 'уже есть' in r.stdout and len([f for f in os.listdir(tmp_path) if f.startswith('server.ts.bak-gruppa-')]) == 1   # второй раз копии не плодит
    r = zapusk('--otkat')
    assert r.returncode == 0 and plagin.read_text(encoding='utf-8') == ish
    assert subprocess.run([sys.executable, put, '--proba', '--server', str(tmp_path / 'net.ts')], capture_output=True, text=True).returncode == 2


def test_patch_na_nastoyashchem_plagine_esli_est():
    """Живой server.ts плагина (на pakardev): проба проходит или файл уже пропатчен; плагина нет (CI) — пропуск."""
    fl = __import__('glob').glob(os.path.expanduser('~/.claude/plugins/cache/claude-plugins-official/telegram/*/server.ts'))
    if not fl:
        pytest.skip('плагина нет на этой машине')
    m, _ = patch()
    for p in fl:
        s, _sd = m.primenit(open(p, encoding='utf-8').read())
        m.proverit(open(p, encoding='utf-8').read(), s)                                           # ни один файл не пишется


def test_adresat_cli_i_obhod_sh_razreshaet_auto(tsv):
    """ad2-obhod.sh разворачивает «auto» через gruppa.py adresat; скрипт цел (bash -n)."""
    ad2 = os.path.join(os.path.dirname(__file__), "..", "..", "direktor", "ad2")
    r = subprocess.run([sys.executable, os.path.join(ad2, "gruppa.py"), "adresat"], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == f"tg-remlab/{CHAT}"
    sh = os.path.join(ad2, "ad2-obhod.sh")
    assert subprocess.run(["bash", "-n", sh], capture_output=True, text=True).returncode == 0
    assert "auto|gruppa) POLUCHATEL=$(" in open(sh, encoding="utf-8").read()
