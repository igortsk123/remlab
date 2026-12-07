"""Агент разбора комментариев владельца /try (T-try-komment, план try-skvoznoy-02): отбор строк журнала, фактура, запрос, проверка ответа кодом, файлы разбора.
АГЕНТ ПОДМЕНЁН заглушкой (в тестах и CI настоящего `claude -p` нет — план «чего не делать»); журнал, фактура и выход — во временной папке."""
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import opus_agent as oa  # noqa: E402
import try_komment as tk  # noqa: E402

JOB = 'AbCdEfGhIjKlMnOpQrStUv'
NUMS_OK = (5, 2_000_000_000, 40, 2_000_000_000)             # 5 ч — 5 %, неделя — 40 %; сброс далеко (в будущем)
NUMS_WEEK = (5, 2_000_000_000, 98, 2_000_000_000)           # неделя 98 % ≥ порога 97 % (rules/uchetki.json)


def row(i=7, job=JOB, comment='В прихожей нет входной двери', knopka=tk.KNOPKA_LEARN, sha='0123456789abcdef', tip='otmetka-try'):
    return {'t': 'msg', 'bot': 'tg-remlab', 'id': tk.om.NUMBER_BASE + i, 'ts': '2026-11-29T12:00:00Z', 'chat': '1', 'user': 'igor', 'tip': tip, 'nachalo': 'x', 'zadanie': job,
            'list_sha': sha, 'chitatel': 'etazhi', 'snimok': '20261128-0400', 'snimok_sha': 'c' * 64, 'ishod': 'fix', 'pravila': ['П3'], 'knopka': knopka,
            'kommentarij': comment, 'vremya': '2026-11-29T12:00:00Z', 'zapis': '2381', 'faktura': '~/remlab-logs/try-faktura/%s/' % job}


def write_journal(p, rows, junk=True):
    lines = [json.dumps(r, ensure_ascii=False) for r in rows]
    if junk:
        lines = ['не json otmetka-try', '{"t": "msg", "tip": "otmetka-try", "knopka": "%s"' % tk.KNOPKA_LEARN] + lines    # битые строки не роняют отбор
    p.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def make_faktura(root, job=JOB, with_trace=True, big_sheet=False):
    d = root / job
    d.mkdir(parents=True)
    (d / 'sheet.png').write_bytes(b'\x89PNG' + b'0' * (tk.IMG_MAX + 10 if big_sheet else 100))
    (d / 'plan-clean.json').write_text(json.dumps({'rooms': [{'name': 'прихожая', 'area': 6.0}], 'doors': []}, ensure_ascii=False), encoding='utf-8')
    (d / 'guard.json').write_text('{"verdict": "ok", "token": "sk-abcdefghijklmnopqrstuvwxyz012345", "Authorization": "Bearer abcdefghijkl"}', encoding='utf-8')
    (d / 'answer.txt').write_text('ЛИСТ 1: прихожая 6.0 м2; дверей: 0 ' + 'я' * (tk.TEXT_CAP + 50), encoding='utf-8')
    if with_trace:
        steps = [{'stepName': 'try_labels6', 'kind': 'vision', 'model': 'gemini', 'promptId': 'labels6-try', 'promptVersion': 'T-1', 'inputText': 'лист', 'outputText': '{"rooms": []}',
                  'status': 'ok', 'latencyMs': 1200, 'costUsd': 0.003},
                 {'stepName': 'agent_opus', 'kind': 'agent', 'model': 'claude-opus-5-5', 'promptId': 'agent', 'promptVersion': 'A', 'inputText': 'prompt', 'outputText': 'двери: нет у прихожей',
                  'status': 'ok', 'latencyMs': 90000, 'costUsd': 0.0}]
        (d / 'trace-try.jsonl').write_text('\n'.join(json.dumps(s, ensure_ascii=False) for s in steps) + '\n', encoding='utf-8')
    return d


def good_item(i=7, **kw):
    it = {'id': tk.om.NUMBER_BASE + i, 'klass': 'дверь_пропущена', 'klass_dop': [], 'podtverzhdeno': 'da', 'chto_ne_tak': 'У прихожей в ответе нет двери, на листе она есть.', 'shag': 'agent_opus',
          'tsitata': 'двери: нет у прихожей', 'tsitata_gde': 'agent_opus',
          'obshchee_pravilo': {'est': True, 'formulirovka': 'Входная дверь должна быть у комнаты, куда ведёт вход квартиры; нет двери — сторож проверяет вход.', 'na_kakie_listy': 'любой лист, где есть вход',
                               'pochemu_ne_podgonka': 'условие про вход квартиры, не про лист'},
          'izvestnoe': '', 'chem_proverit': {'nabor': 'листы с дверью в прихожую из эталона глаза, не из «видены»', 'mera': 'доля листов с дверью у входной комнаты', 'avtoproverka': 'тест сторожа'},
          'voprosy': ['Считать ли отсутствие входной двери браком? — советую да'], 'uverennost': 'vysokaya'}
    it.update(kw)
    return it


class Stub:
    """Подмена агента: фиксирует запросы, отвечает заданным текстом."""

    def __init__(self, reply, api='none', **extra):
        self.reply, self.api, self.extra, self.calls = reply, api, extra, []

    def __call__(self, content, effort):
        self.calls.append((content, effort))
        txt = self.reply(content) if callable(self.reply) else self.reply
        return {'text': txt, 'api': self.api, 'sec': 1.0, 'usage': {'input_tokens': 10, 'output_tokens': 5}, 'usd_list': 0.01, **self.extra}


def reply_of(items):
    return json.dumps({'razbory': items}, ensure_ascii=False)


@pytest.fixture
def env(tmp_path):
    j, fr, out, repo = tmp_path / 'journal.jsonl', tmp_path / 'faktura', tmp_path / 'out', tmp_path / 'repo'
    fr.mkdir()
    (repo / '.memory_bank' / 'lessons').mkdir(parents=True)
    (repo / '.memory_bank' / 'plans').mkdir(parents=True)
    (repo / '.memory_bank/lessons/floorplan-trial.md').write_text('# Уроки\n\n- **594 (10.11)** — лист C упал без вывода: segfault OpenCV на пустом окне.\n  продолжение урока\n', encoding='utf-8')
    (repo / '.memory_bank/plans/try-skvoznoy-02.md').write_text('# план\n\n## Чего не делать\n- «модель поправит после проверки» (1033)\n\n## Решения\n- другое\n', encoding='utf-8')
    return {'journal': j, 'faktura': fr, 'out': out, 'repo': repo, 'args': ['--journal', str(j), '--faktura', str(fr), '--out', str(out), '--repo', str(repo)]}


def go(env, agent, *more, nums=NUMS_OK, log=None):
    lines = []
    rc = tk.run(env['args'] + list(more), agent=agent, nums_fn=lambda: nums, log=log or lines.append)
    return rc, lines


# ───────── отбор строк ─────────

def test_learn_rows_only_learn_sorted_dedup_and_junk_ignored(tmp_path):
    j = tmp_path / 'j.jsonl'
    other = {'t': 'msg', 'id': 5, 'tip': 'prochee', 'knopka': tk.KNOPKA_LEARN}
    write_journal(j, [row(9), row(7), row(8, knopka='нужна правка'), row(7), other])
    assert [r['id'] - tk.om.NUMBER_BASE for r in tk.learn_rows(j)] == [7, 9]
    assert tk.learn_rows(tmp_path / 'нет-такого') == []


def test_todo_skips_done_parks_after_two_fails_and_nomer_snova(tmp_path):
    out = tmp_path / 'out'
    out.mkdir()
    rows = [row(i) for i in (1, 2, 3, 4)]
    n = lambda i: tk.om.NUMBER_BASE + i  # noqa: E731
    (out / f'{n(1)}.md').write_text('готово', encoding='utf-8')
    tk.log_call(out, {'ne_razobrano': {str(n(2)): 'x'}})
    tk.log_call(out, {'ne_razobrano': {str(n(2)): 'y', str(n(3)): 'z'}})
    todo, parked = tk.todo_rows(rows, out)
    assert [r['id'] for r in todo] == [n(3), n(4)] and parked == [n(2)]
    todo, parked = tk.todo_rows(rows, out, only={n(1)})
    assert todo == [] and parked == []                                                     # разбор есть — без --snova не трогаем
    todo, _ = tk.todo_rows(rows, out, only={n(1), n(2)}, again=True)
    assert [r['id'] for r in todo] == [n(1), n(2)]                                         # вручную — можно, даже отложенную


# ───────── фактура и запрос ─────────

def test_faktura_dir_rejects_traversal_and_missing(tmp_path):
    root = tmp_path / 'f'
    make_faktura(root)
    assert tk.faktura_dir(JOB, root) == root / JOB
    for bad in ('../etc', 'a/b', '', None, 5, 'x' * 80, JOB + '/..'):
        assert tk.faktura_dir(bad, root) is None
    assert tk.faktura_dir('NoSuchJob12345678901234', root) is None


def test_load_faktura_scrubs_keys_truncates_and_keeps_full_for_quotes(tmp_path):
    d = make_faktura(tmp_path)
    f = tk.load_faktura(d)
    assert 'sk-abcdefghijkl' not in f['texts']['guard.json'] and 'Bearer abcdefghijkl' not in f['texts']['guard.json'] and '[убрано]' in f['texts']['guard.json']
    assert len(f['texts']['answer.txt']) < len(f['full']['answer.txt']) and 'обрезано' in f['texts']['answer.txt']
    assert f['step_names'] == ['try_labels6', 'agent_opus'] and f['steps'][1]['inputSha256'] == hashlib.sha256(b'prompt').hexdigest()[:12]
    assert [lbl for lbl, _ in f['images']] == ['лист владельца'] and not f['missing']
    assert tk.load_faktura(None)['missing'] is True


def test_content_has_instructions_known_comment_images_and_flags(env):
    make_faktura(env['faktura'])
    r = row()
    f = {r['id']: tk.load_faktura(tk.faktura_dir(JOB, env['faktura']))}
    known = tk.known_text(env['repo'])
    assert 'урок 594 (10.11): лист C упал без вывода' in known and 'продолжение урока' not in known and 'модель поправит после проверки' in known
    content = tk.build_content([r], f, known, 3)
    text = '\n'.join(b['text'] for b in content if b['type'] == 'text')
    assert 'Чего не делать' in text and 'дверь_пропущена' in text and 'В прихожей нет входной двери' in text and 'agent_opus' in text and 'видены»: 3' in text
    assert sum(1 for b in content if b['type'] == 'image') == 1
    assert 'sk-abcdefghijkl' not in text and 'Bearer abcdefghijkl' not in text
    # лист крупнее предела — картинки нет, и в запросе сказано почему; записи шагов нет — шаг из запасного списка
    shutil_root = env['faktura'] / 'other'
    d2 = make_faktura(shutil_root, with_trace=False, big_sheet=True)
    f2 = {r['id']: tk.load_faktura(d2)}
    t2 = '\n'.join(b['text'] for b in tk.build_content([r], f2, known, 0) if b['type'] == 'text')
    assert 'слишком большая' in t2 and 'записи шагов нет' in t2 and sum(1 for b in tk.build_content([r], f2, known, 0) if b['type'] == 'image') == 0
    t3 = '\n'.join(b['text'] for b in tk.build_content([r], {r['id']: tk.load_faktura(None)}, known, 0) if b['type'] == 'text')
    assert 'ФАКТУРЫ НЕТ' in t3


# ───────── проверка ответа кодом ─────────

def test_check_item_class_step_quote_rule(tmp_path):
    f = tk.load_faktura(make_faktura(tmp_path))
    r = row()
    it, w = tk.check_item(good_item(), r, f)
    assert w == [] and it['klass'] == 'дверь_пропущена' and it['shag_v_zapisi'] is True and it['tsitata_naydena'] is True
    it, w = tk.check_item(good_item(klass='стена_красная', shag='storozh', tsitata='этого нет нигде в фактуре'), r, f)
    assert it['klass'] == 'иное' and it['shag_v_zapisi'] is False and it['tsitata_naydena'] is False
    assert any('вне списка' in x for x in w) and any('не из записи шагов' in x for x in w) and any('цитата не найдена' in x for x in w)
    it, w = tk.check_item(good_item(tsitata='ЛИСТ 1:  прихожая 6.0 м2'), r, f)                 # пробелы нормализуются, цитата из файла
    assert it['tsitata_naydena'] is True
    it, w = tk.check_item(good_item(tsitata='В прихожей нет входной двери'), r, f)              # цитата из комментария владельца
    assert it['tsitata_naydena'] is True
    it, w = tk.check_item(good_item(obshchee_pravilo={'est': True, 'formulirovka': 'Пусть модель сама поправит план после проверки', 'pochemu_ne_podgonka': 'ок'}), r, f)
    assert any('запрещено планом' in x for x in w)
    it, w = tk.check_item(good_item(obshchee_pravilo={'est': True, 'formulirovka': 'правило', 'pochemu_ne_podgonka': ''}), r, f)
    assert it['obshchee_pravilo']['est'] == 'neyasno' and any('считать «неясно»' in x for x in w)
    it, w = tk.check_item(good_item(podtverzhdeno='возможно'), r, f)
    assert it['podtverzhdeno'] == 'ne_vidno' and any('подтверждает' in x for x in w)
    it, w = tk.check_item(good_item(), r, tk.load_faktura(None))
    assert it['uverennost'] == 'nizkaya' and any('фактуры нет' in x for x in w)


def test_check_item_without_trace_takes_fallback_step_list(tmp_path):
    f = tk.load_faktura(make_faktura(tmp_path, with_trace=False))
    it, w = tk.check_item(good_item(shag='agent_opus'), row(), f)
    assert it['shag_v_zapisi'] is None and not any('шаг' in x for x in w)
    _, w = tk.check_item(good_item(shag='что-то'), row(), f)
    assert any('запасного списка' in x for x in w)


def test_parse_json_variants():
    d = {'razbory': [{'id': 1}]}
    assert tk.parse_json(json.dumps(d)) == d
    assert tk.parse_json('```json\n%s\n```' % json.dumps(d)) == d
    assert tk.parse_json('вот ответ: %s конец' % json.dumps(d)) == d
    assert tk.parse_json('') is None and tk.parse_json('{"x": 1}') is None and tk.parse_json('не json') is None


# ───────── полный проход на заглушке ─────────

def test_run_writes_md_for_each_comment_and_does_not_touch_inputs(env):
    make_faktura(env['faktura'])
    write_journal(env['journal'], [row(7), row(8, sha='fedcba9876543210', comment='Окно кухни не на месте')])
    before = (env['journal'].read_bytes(), sorted((str(p), hashlib.sha256(p.read_bytes()).hexdigest()) for p in env['faktura'].rglob('*') if p.is_file()))
    stub = Stub(lambda c: reply_of([good_item(7), good_item(8, klass='окно_неверно', shag='agent_opus', tsitata='двери: нет у прихожей')]))
    rc, lines = go(env, stub)
    assert rc == 0 and len(stub.calls) == 1 and stub.calls[0][1] == 'medium'                  # ОДНА сессия на пачку из двух строк
    n7, n8 = tk.om.NUMBER_BASE + 7, tk.om.NUMBER_BASE + 8
    md = (env['out'] / f'{n7}.md').read_text(encoding='utf-8')
    for need in ('# Разбор комментария %d' % n7, 'В прихожей нет входной двери', '`дверь_пропущена`', '`agent_opus` (есть в записи шагов)', '✅ найдена дословно', 'вывод: **да**', 'фактура подтверждает слова владельца: **да**',
                 'набор:', 'мерка до счёта:', '❓ 1. Считать ли', 'ничего не перезапускал и не правил'):
        assert need in md, need
    assert '`окно_неверно`' in (env['out'] / f'{n8}.md').read_text(encoding='utf-8')
    assert 'Предупреждения' not in md
    call = json.loads((env['out'] / '_vyzovy.jsonl').read_text(encoding='utf-8').splitlines()[0])
    assert call['ok'] is True and call['razobrano'] == [n7, n8] and call['limit_do'] == list(NUMS_OK) and call['usd_list'] == 0.01 and call['razmer']['images'] == 2
    assert (env['out'] / '_raw').is_dir() and 'разобрано 2' in lines[-1]
    after = (env['journal'].read_bytes(), sorted((str(p), hashlib.sha256(p.read_bytes()).hexdigest()) for p in env['faktura'].rglob('*') if p.is_file()))
    assert before == after                                                                    # журнал и фактура не тронуты
    # второй запуск: всё разобрано — агент не зовётся
    stub2 = Stub('x')
    rc, lines = go(env, stub2)
    assert rc == 0 and stub2.calls == [] and 'необработанных комментариев нет' in lines[0]


def test_viden_gets_all_marked_sheets_once(env):
    make_faktura(env['faktura'])
    write_journal(env['journal'], [row(7, sha='aaaa'), row(8, sha='bbbb', knopka='нужна правка', tip='otmetka-try'), row(9, sha='aaaa')])
    go(env, Stub(lambda c: reply_of([good_item(7), good_item(9)])))
    v = [x for x in (env['out'] / 'viden.txt').read_text(encoding='utf-8').splitlines() if not x.startswith('#')]
    assert [x.split('\t')[0] for x in v] == ['aaaa', 'bbbb']
    go(env, Stub('x'))
    assert len((env['out'] / 'viden.txt').read_text(encoding='utf-8').splitlines()) == 3        # повтор дубль не пишет


def test_missing_item_stays_unprocessed_and_counts_a_failure(env):
    make_faktura(env['faktura'])
    write_journal(env['journal'], [row(7), row(8)])
    rc, lines = go(env, Stub(lambda c: reply_of([good_item(7)])))
    n7, n8 = tk.om.NUMBER_BASE + 7, tk.om.NUMBER_BASE + 8
    assert rc == 1 and (env['out'] / f'{n7}.md').exists() and not (env['out'] / f'{n8}.md').exists() and 'не разобрано 1' in lines[-1]
    assert tk.fails_of(env['out']) == {n8: 1}


def test_unparsable_answer_and_agent_error_write_nothing(env):
    make_faktura(env['faktura'])
    write_journal(env['journal'], [row(7)])
    rc, _ = go(env, Stub('просто слова'))
    assert rc == 1 and not list(env['out'].glob('9*.md')) and list((env['out'] / '_raw').glob('*.txt'))
    rc, lines = go(env, Stub('', error='rc=1 сбой'))
    assert rc == 1 and 'сбой' in lines[-1] and not list(env['out'].glob('9*.md'))
    rc, lines = go(env, Stub('x'))                                                           # две неудачи — строка отложена, обход её не берёт
    assert 'отложены' in lines[0]


def test_stops_before_call_on_week_limit_and_on_not_subscription(env):
    make_faktura(env['faktura'])
    write_journal(env['journal'], [row(7)])
    stub = Stub(lambda c: reply_of([good_item(7)]))
    rc, lines = go(env, stub, nums=NUMS_WEEK)
    assert rc == 3 and stub.calls == [] and 'СТОП' in lines[-1] and 'неделя 98' in lines[-1]
    rc, _ = go(env, stub, nums=(5, 2_000_000_000, 76, 2_000_000_000))                        # ниже порога — идёт
    assert rc == 0 and len(stub.calls) == 1
    write_journal(env['journal'], [row(7), row(8)])
    rc, lines = go(env, Stub(lambda c: reply_of([good_item(8)]), api='ANTHROPIC_API_KEY'))
    assert rc == 3 and 'НЕ по подписке' in lines[-1] and not (env['out'] / f'{tk.om.NUMBER_BASE + 8}.md').exists()
    rc, lines = go(env, Stub('x', limit='статус лимита rejected'))
    assert rc == 3 and 'лимит подписки' in lines[-1]


def test_stop_when_no_counter(env):
    write_journal(env['journal'], [row(7)])

    def no_counter():
        raise oa.AgentStop('нет счётчика лимита')
    stub = Stub('x')
    rc = tk.run(env['args'], agent=stub, nums_fn=no_counter, log=lambda s: None)
    assert rc == 3 and stub.calls == []


def test_obhod_limits_batches_and_suho_does_not_call(env):
    make_faktura(env['faktura'])
    write_journal(env['journal'], [row(i) for i in range(1, 8)])
    stub = Stub(lambda c: reply_of([good_item(i) for i in range(1, 8)]))
    rc, lines = go(env, stub, '--suho')
    assert rc == 0 and stub.calls == [] and 'пачка' in lines[-1] and not list(env['out'].glob('9*.md'))
    rc, lines = go(env, stub, '--obhod', '--batch', '2')
    assert len(stub.calls) == tk.OBHOD_BATCHES == 2 and 'осталось в очереди 3' in lines[-1]      # 7 строк, 2 пачки по 2 → 3 ждут следующего обхода
    assert len(list(env['out'].glob('9*.md'))) == 4


def test_missing_faktura_is_flagged_not_invented(env):
    write_journal(env['journal'], [row(7, job='NoSuchJob12345678901234')])
    stub = Stub(lambda c: reply_of([good_item(7, tsitata='выдумка которой нет', uverennost='vysokaya')]))
    go(env, stub)
    md = (env['out'] / f'{tk.om.NUMBER_BASE + 7}.md').read_text(encoding='utf-8')
    assert '**папки нет**' in md and 'уверенность агента: nizkaya' in md and 'фактуры нет — класс предварительный' in md and '⚠ НЕ найдена' in md
    assert any('ФАКТУРЫ НЕТ' in b['text'] for b in stub.calls[0][0] if b['type'] == 'text')


def test_second_instance_is_blocked_by_lock(env):
    import fcntl
    env['out'].mkdir(parents=True)
    write_journal(env['journal'], [row(7)])
    with open(env['out'] / '.lock', 'a') as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stub = Stub('x')
        rc, lines = go(env, stub)
    assert rc == 0 and stub.calls == [] and 'уже идёт другой запуск' in lines[0]


def test_default_paths_follow_env(tmp_path):
    e = {'TRY_KOMMENT_FAKTURA': str(tmp_path / 'f'), 'TRY_KOMMENT_OUT': str(tmp_path / 'o')}
    assert tk.faktura_root(e) == tmp_path / 'f' and tk.out_root(e) == tmp_path / 'o'
    assert tk.faktura_root({}).name == 'try-faktura' and tk.out_root({}).name == 'try-komment'


def test_uluchsh_comment_sees_improved_photo_task_and_hint(tmp_path):
    """T-try-S3 ч.2: комментарий к улучшению (правило `uluchshatel`) — агент разбора видит улучшенное фото, итог и задание из фактуры `uluchsh/`."""
    d = make_faktura(tmp_path)
    (d / "uluchsh").mkdir()
    (d / "uluchsh" / "uluchsh.webp").write_bytes(b"RIFF" + b"0" * 100 + b"WEBP")
    (d / "uluchsh" / "uluchsh.json").write_text(json.dumps({"state": "ok", "zadanie_versiya": "A9c"}), encoding="utf-8")
    (d / "uluchsh" / "zadanie.txt").write_text("Нарисуй план квартиры. Общая площадь квартиры: 41,5 м²", encoding="utf-8")
    f = tk.load_faktura(d)
    assert [lab for lab, _p in f["images"]] == ["лист владельца", "улучшенное фото (улучшатель)"]
    assert "uluchsh/uluchsh.json" in f["texts"] and "Общая площадь квартиры: 41,5" in f["texts"]["uluchsh/zadanie.txt"]
    r = {**row(), "pravila": ["uluchshatel"]}
    head, _blocks = tk.comment_block(r, f)
    assert "УЛУЧШЕНИЮ" in head and "uluchsh/zadanie.txt" in head
    head2, _ = tk.comment_block(row(), f)
    assert "УЛУЧШЕНИЮ" not in head2                                                    # обычный комментарий без подсказки
