"""Z203 ч.10 (Z212 п.2): принятая ревизия к1 гасит спрос на Hunyuan — только за рубильником `MESH_K1_BLOCKS_HUNYUAN=1`; по умолчанию как раньше.
Без базы и сети: `db` подменён. Платных вызовов нет."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import mesh_queue as MQ  # noqa: E402

A, B = 'ormatek:1', 'divan:2'


class FakeDb:
    """Подмена db: запрос оценки фото → строки без задержки; запрос к1 → заданный список."""

    def __init__(self, k1=(), boom=False):
        self.k1, self.boom, self.sqls = list(k1), boom, []

    def __call__(self, sql):
        self.sqls.append(sql)
        if 'asset_revisions' in sql:
            if self.boom:
                raise RuntimeError('db упала')
            return [[s] for s in self.k1]
        # photo_hold: sku, хеш фото, оценено, вердикт, кадр w, кадр h, хеш спроса — годное фото
        import re
        return [[s, 'f' * 64, '1', 'ok', '800', '800', 'f' * 64] for s in re.findall(r"'([^']+)'", sql.split(' in (')[1].split(')')[0])]


def run(monkeypatch, flag, fake, items=None):
    if flag is None:
        monkeypatch.delenv('MESH_K1_BLOCKS_HUNYUAN', raising=False)
    else:
        monkeypatch.setenv('MESH_K1_BLOCKS_HUNYUAN', flag)
    monkeypatch.setattr(MQ, 'db', fake)
    monkeypatch.setattr(MQ.MP, 'load_rules', lambda: {'min_cut_side_px': 512})
    return MQ.photo_hold(items if items is not None else {A: None, B: None})


def test_по_умолчанию_к1_ничего_не_гасит(monkeypatch):
    f = FakeDb(k1=[A])
    assert run(monkeypatch, None, f) == {}
    assert not any('asset_revisions' in s for s in f.sqls)      # запрос к ревизиям даже не уходит


def test_рубильник_не_единица_не_включает(monkeypatch):
    for v in ('0', 'true', 'yes', ''):
        f = FakeDb(k1=[A])
        assert run(monkeypatch, v, f) == {}


def test_включён_гасит_только_принятого_к1(monkeypatch):
    f = FakeDb(k1=[A])
    assert run(monkeypatch, '1', f) == {A: MQ.K1_HOLD}


def test_запрос_только_принятых_к1_текущего_фото():
    sql = MQ.k1_accepted_sql("'x'")
    assert "r.status = 'accepted'" in sql and "r.origin like 'konveyer-%'" in sql
    assert "c.source_sha like split_part(r.revision_key,'|',2) || '%'" in sql      # хеш ТЕКУЩЕГО фото, не любого
    assert 'generated' not in sql                                                  # «generated» к1 не принят человеком — Hunyuan главнее


def test_плохое_фото_сохраняет_свою_причину(monkeypatch):
    class Bad(FakeDb):
        def __call__(self, sql):
            if 'asset_revisions' in sql:
                return [[A]]
            self.sqls.append(sql)
            return [[A, 'f' * 64, '1', 'collage', '800', '800', 'f' * 64]]
    got = run(monkeypatch, '1', Bad(), {A: None})
    assert got == {A: 'collage'}                  # причина фото первая, к1 её не затирает


def test_сбой_запроса_к1_не_молчит(monkeypatch):
    f = FakeDb(boom=True)
    try:
        run(monkeypatch, '1', f)
    except RuntimeError:
        return
    raise AssertionError('сбой запроса к1 проглочен — задания пошли бы без ворот')


def test_чужой_sku_из_ответа_не_попадает(monkeypatch):
    f = FakeDb(k1=['strange:9'])
    assert run(monkeypatch, '1', f) == {}


def test_пустой_вход(monkeypatch):
    assert run(monkeypatch, '1', FakeDb(k1=[A]), {}) == {}
