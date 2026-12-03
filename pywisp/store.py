# -*- coding: utf-8 -*-
"""
Persistent storage of :class:`pywisp.measurement.Measurement` objects.
"""
import json
import sqlite3
from pathlib import Path
from abc import ABC, abstractmethod

import numpy as np

from .buffer import DataPointBuffer, ElementBuffer
from .measurement import Measurement

__all__ = ["MeasurementStore", "SqliteStore"]


class MeasurementStore(ABC):
    """
    Interface of the storage of measurements. A measurement is written incrementally while it runs
    (:meth:`create`, :meth:`append` repeatedly, :meth:`finish`), :meth:`list` returns stubs without data
    (see :attr:`pywisp.measurement.Measurement.loaded`) that are filled by :meth:`load`.
    """

    @abstractmethod
    def open(self, path, readOnly=False):
        """
        opens (and creates if needed) the storage at `path`
        :param readOnly: only :meth:`list` and :meth:`load` are used, nothing is created or written
        """

    @abstractmethod
    def close(self):
        """ closes the storage """

    @abstractmethod
    def list(self):
        """ :return: stubs (metadata only) of all stored measurements ordered by start time """

    @abstractmethod
    def create(self, measurement):
        """ stores a new measurement and sets its `storeId` """

    @abstractmethod
    def append(self, measurement):
        """ writes the samples and parameters added since the last write """

    @abstractmethod
    def finish(self, measurement):
        """ writes what is left and marks the measurement as finished """

    @abstractmethod
    def load(self, measurement):
        """ fills the buffers and parameters of a stub and sets `loaded` """

    @abstractmethod
    def delete(self, measurement):
        """ removes the measurement from the storage """


def _jsonDefault(obj):
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, (set, tuple)):
        return list(obj)
    return str(obj)


def _dumps(obj):
    return json.dumps(obj, default=_jsonDefault)


_SCHEMA = """
CREATE TABLE measurement(
    id INTEGER PRIMARY KEY, hash TEXT UNIQUE NOT NULL, number INTEGER, name TEXT,
    startTime REAL NOT NULL, stopTime REAL, lastTime REAL NOT NULL, experiment TEXT NOT NULL);
CREATE TABLE parameter(
    measId INTEGER NOT NULL REFERENCES measurement(id) ON DELETE CASCADE, key TEXT NOT NULL, t REAL, value TEXT);
CREATE INDEX parameterMeas ON parameter(measId);
CREATE TABLE chunk(
    measId INTEGER NOT NULL REFERENCES measurement(id) ON DELETE CASCADE, dataPoint TEXT NOT NULL,
    seq INTEGER NOT NULL, time BLOB NOT NULL, values_ BLOB NOT NULL, columns TEXT NOT NULL,
    PRIMARY KEY(measId, dataPoint, seq));
PRAGMA user_version = 1;
"""


class SqliteStore(MeasurementStore):
    """
    Stores measurements in a SQLite database (stdlib only), the samples as numpy blocks (float64) in `chunk`.
    The `columns` of a chunk is JSON: `{"n": number of array elements or null, "el": {element buffer name: index}}`.
    """
    VERSION = 1

    def __init__(self):
        self._db = None
        # storeId -> {'buf': {dataPoint: [written length, next seq]}, 'par': {key: written count}}
        self._state = {}

    def open(self, path, readOnly=False):
        self.close()
        db = sqlite3.connect(Path(path).absolute().as_uri() + "?mode=ro", uri=True) if readOnly else \
            sqlite3.connect(str(path))
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > self.VERSION:
                raise RuntimeError(f"{path} has measurement database version {version}, "
                                   f"this PyWisp supports up to {self.VERSION}")
            db.execute("PRAGMA foreign_keys = ON")
            if not readOnly:
                db.execute("PRAGMA journal_mode = WAL")
                if version == 0:
                    with db:
                        for stmt in _SCHEMA.split(";"):
                            db.execute(stmt)
        except Exception:
            db.close()
            raise
        self._db = db
        self._state = {}

    def close(self):
        if self._db is not None:
            self._db.close()
        self._db = None
        self._state = {}

    def list(self):
        stubs = []
        rows = self._db.execute("SELECT id, number, startTime, stopTime, lastTime, experiment FROM measurement "
                                "ORDER BY startTime, id")
        for storeId, number, start, stop, last, experiment in rows:
            meas = Measurement.stub(number, json.loads(experiment), start, stop, last)
            meas.storeId = storeId
            stubs.append(meas)
        return stubs

    def create(self, measurement):
        with self._db:
            cur = self._db.execute(
                "INSERT INTO measurement(hash, number, name, startTime, stopTime, lastTime, experiment) "
                "VALUES(?,?,?,?,?,?,?)",
                (measurement.hash, measurement.number, measurement.name, measurement.startTime,
                 measurement.stopTime, measurement.lastTime, _dumps(measurement.experiment)))
            measurement.storeId = cur.lastrowid
            self._state[cur.lastrowid] = {'buf': {}, 'par': {}}
            self._write(measurement, writeEmpty=True)

    def append(self, measurement):
        with self._db:
            self._write(measurement)

    def finish(self, measurement):
        with self._db:
            self._write(measurement)
            self._db.execute("UPDATE measurement SET stopTime=? WHERE id=?",
                             (measurement.stopTime, measurement.storeId))

    def _write(self, measurement, writeEmpty=False):
        mid = measurement.storeId
        state = self._state.setdefault(mid, {'buf': {}, 'par': {}})
        for name, buf in measurement.dataPointBuffers.items():
            if isinstance(buf, ElementBuffer):
                continue
            done, seq = state['buf'].get(name, (0, 0))
            if len(buf) == done and not (writeEmpty and seq == 0):
                continue
            elements = {key: b.index for key, b in measurement.dataPointBuffers.items()
                        if isinstance(b, ElementBuffer) and b.parent is buf}
            values = np.ascontiguousarray(buf.values[done:], dtype=np.float64)
            time = np.ascontiguousarray(buf.time[done:], dtype=np.float64)
            self._db.execute("INSERT INTO chunk VALUES(?,?,?,?,?,?)",
                             (mid, name, seq, time.tobytes(), values.tobytes(),
                              _dumps({'n': buf.columns, 'el': elements})))
            state['buf'][name] = (len(buf), seq + 1)
        for key, log in measurement.parameters.items():
            done = state['par'].get(key, 0)
            if len(log) > done:
                self._db.executemany("INSERT INTO parameter VALUES(?,?,?,?)",
                                     [(mid, key, t, _dumps(v)) for t, v in log[done:]])
                state['par'][key] = len(log)
        self._db.execute("UPDATE measurement SET lastTime=? WHERE id=?", (measurement.lastTime, mid))

    def load(self, measurement):
        mid = measurement.storeId
        parts = {}  # dataPoint -> [(time, values, ncols)], in the order of seq
        elements = {}
        seqs = {}
        for name, seq, time, values, columns in self._db.execute(
                "SELECT dataPoint, seq, time, values_, columns FROM chunk WHERE measId=? "
                "ORDER BY dataPoint, seq", (mid,)):
            meta = json.loads(columns)
            parts.setdefault(name, []).append((np.frombuffer(time, dtype=np.float64),
                                               np.frombuffer(values, dtype=np.float64), meta['n']))
            elements.setdefault(name, {}).update(meta['el'])
            seqs[name] = seq + 1
        buffers, written = {}, {}
        for name, chunks in parts.items():
            chunks = [c for c in chunks if len(c[0])]
            time = np.concatenate([c[0] for c in chunks]) if chunks else np.empty(0)
            ncols = max((c[2] or 0 for c in chunks), default=0) or None
            if ncols is None:
                values = np.concatenate([c[1] for c in chunks]) if chunks else np.empty(0)
            else:  # later chunks can have more columns, missing elements are NaN
                rows = []
                for t, v, _n in chunks:
                    v = v.reshape(len(t), -1)
                    pad = np.full((len(t), ncols), np.nan)
                    pad[:, :v.shape[1]] = v
                    rows.append(pad)
                values = np.concatenate(rows)
            buf = buffers[name] = DataPointBuffer(time, values)
            written[name] = (len(buf), seqs[name])
        for name, els in elements.items():
            for key, idx in els.items():
                buffers[key] = buffers[name].column(idx)
        parameters = {}
        for key, t, value in self._db.execute("SELECT key, t, value FROM parameter WHERE measId=? ORDER BY rowid",
                                              (mid,)):
            parameters.setdefault(key, []).append((t, json.loads(value)))
        measurement.dataPointBuffers = buffers
        measurement.parameters = parameters
        measurement.loaded = True
        self._state[mid] = {'buf': written, 'par': {k: len(v) for k, v in parameters.items()}}

    def delete(self, measurement):
        with self._db:
            self._db.execute("DELETE FROM measurement WHERE id=?", (measurement.storeId,))
        self._state.pop(measurement.storeId, None)
        measurement.storeId = None
