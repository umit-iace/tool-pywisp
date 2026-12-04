import re
import sqlite3

import numpy as np
import pytest

from pywisp.measurement import Measurement, addDataPointValue
from pywisp.registry import getMeasurementStoreClass
from pywisp.store import SqliteStore


@pytest.fixture
def store(tmp_path):
    s = SqliteStore()
    s.open(tmp_path / "m.db")
    yield s
    s.close()


def _fill(meas, start, stop):
    for i in range(start, stop):
        addDataPointValue(meas.dataPointBuffers, 'x', i * 0.1, i)
        addDataPointValue(meas.dataPointBuffers, 'arr', i * 0.1, [i, 2 * i], ['a', 'b'])
        meas.lastTime = i * 0.1


def _meas():
    return Measurement(1, {'Name': 'E', 'Mod': {'p': np.float64(1.5), 'v': np.array([1, 2])}}, ['x', 'arr'])


def test_default_class():
    assert getMeasurementStoreClass() is SqliteStore


def test_hash():
    assert re.fullmatch(r"[0-9a-f]{8}", _meas().hash)


def test_roundtrip(store, tmp_path):
    m = _meas()
    store.create(m)
    _fill(m, 0, 5)
    m.logParameters(0.2, [('Mod', 'p', 2.0)])
    store.append(m)
    _fill(m, 5, 8)
    m.logParameters(0.6, [('Mod', 'p', 3.0), ('Mod', 'q', [1, 2])])
    store.append(m)
    _fill(m, 8, 10)
    m.finish()
    store.finish(m)
    store.close()

    store.open(tmp_path / "m.db")
    stubs = store.list()
    assert len(stubs) == 1
    s = stubs[0]
    assert (s.loaded, s.dataPointBuffers, s.stopTime, s.number) == (False, {}, m.stopTime, 1)
    assert s.lastTime == pytest.approx(0.9) and s.hash == m.hash and s.experiment['Mod']['v'] == [1, 2]
    store.load(s)
    assert s.loaded
    assert set(s.dataPointBuffers) == set(m.dataPointBuffers) == {'x', 'arr', 'arr.a', 'arr.b'}
    for key, buf in m.dataPointBuffers.items():
        np.testing.assert_array_equal(s.dataPointBuffers[key].time, buf.time)
        np.testing.assert_array_equal(s.dataPointBuffers[key].values, buf.values)
    assert s.dataPointBuffers['arr.b'].values[3] == 6
    assert s.parameters == {'Mod.p': [(0.2, 2.0), (0.6, 3.0)], 'Mod.q': [(0.6, [1, 2])]}


def test_unfinished_and_delete(store):
    m = _meas()
    store.create(m)
    _fill(m, 0, 3)
    store.append(m)
    m.logParameters(0.1, [('Mod', 'p', 2.0)])
    store.append(m)
    assert store.list()[0].stopTime is None
    store.delete(m)
    assert store.list() == []
    for table in ('chunk', 'parameter'):
        assert store._db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_append_incremental(store):
    m = _meas()
    store.create(m)
    _fill(m, 0, 3)
    store.append(m)
    n = store._db.total_changes
    store.append(m)
    # only the lastTime update, no new chunk or parameter rows
    assert store._db.execute("SELECT COUNT(*) FROM chunk").fetchone()[0] == 4
    assert store._db.total_changes - n <= 1


def test_newer_version_refused(tmp_path):
    db = sqlite3.connect(tmp_path / "x.db")
    db.execute("PRAGMA user_version = 99")
    db.close()
    with pytest.raises(RuntimeError):
        SqliteStore().open(tmp_path / "x.db")
