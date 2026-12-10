# -*- coding: utf-8 -*-
"""
Runs an experiment with the simulation of the generic example, built with the tool-libs
version of :data:`pywisp.TOOL_LIBS_VERSION`, over both connections of the example.

Set ``TOOL_LIBS_SOURCE_DIR`` to a local tool-libs checkout to build against it instead of
fetching it, e.g. ``TOOL_LIBS_SOURCE_DIR=../tool-libs uv run pytest tests/test_example_generic.py``.
"""
import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PyQt6.QtCore import Qt

import pywisp as pw
from pywisp.min import CONTROL_FRAME_ID, LOG_FRAME_ID, Control, controlFrame

START = controlFrame(Control.START)

EXAMPLE = Path(__file__).parents[1] / "examples" / "generic"

pytestmark = pytest.mark.skipif(shutil.which("cmake") is None or shutil.which("uv") is None,
                                reason="building the example needs cmake and uv")


def run(*cmd):
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if res.returncode:
        pytest.fail(f"{' '.join(map(str, cmd))} failed:\n{res.stdout[-5000:]}")


@pytest.fixture(scope="session")
def simBinary(tmp_path_factory):
    """ the simulation, tool-libs is fetched in the version pywisp requires or taken from TOOL_LIBS_SOURCE_DIR """
    build = tmp_path_factory.mktemp("generic")
    local = os.environ.get("TOOL_LIBS_SOURCE_DIR")
    override = ["-D", f"FETCHCONTENT_SOURCE_DIR_TOOL-LIBS={Path(local).resolve()}"] if local else []
    run("cmake", "-S", EXAMPLE, "-B", build, "-D", "SIM=1", *override)
    run("cmake", "--build", build, "--target", "sim", "-j4")
    return build / "sim" / "sim"


@pytest.fixture
def sim(simBinary):
    # own session: without a controlling terminal the simulation does not log to it
    proc = subprocess.Popen([simBinary], cwd=simBinary.parent, start_new_session=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # wait until it listens on tcp, udp needs no connection
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", 45671), timeout=1).close()
            break
        except ConnectionRefusedError:
            time.sleep(0.05)
    yield proc
    proc.kill()
    proc.wait()


@pytest.fixture
def example(monkeypatch, cleanRegistry):
    """ the experiment modules of the example """
    monkeypatch.syspath_prepend(str(EXAMPLE / "visu"))
    import connection
    import testbench
    import trajectory
    pw.registerConnection(connection.Udp)
    pw.registerConnection(connection.Tcp)
    return testbench.DoublePendulum(), trajectory.Trajectory()


def test_tool_libs_version_is_used():
    deps = (EXAMPLE / "dependencies.cmake").read_text()
    assert "GIT_TAG ${TOOL_LIBS_VERSION}" in deps
    assert pw.TOOL_LIBS_VERSION


@pytest.mark.parametrize("connection", ["Udp", "Tcp"])
def test_generic_example(sim, example, qtbot, connection, caplog):
    from pywisp.connectionManager import ConnectionManager
    caplog.set_level(logging.INFO)

    def rigLog(text):
        return any(r.name == "Rig" and text in r.getMessage() for r in caplog.records)
    pendulum, traj = example
    manager = ConnectionManager()
    assert manager.setActiveConnection(connection)
    received = []
    manager.framesReceived.connect(received.extend)
    try:
        with qtbot.waitSignal(manager.stateChanged, timeout=5000,
                              check_params_cb=lambda state: state == manager.CONNECTED):
            manager.connect()
        # the rig sends status frames while idle
        qtbot.waitUntil(lambda: manager.isResponding() is True, timeout=5000)
        assert not manager.rigStatus[0].running

        # same settings as the default experiment of the example
        frames = pendulum.getParams([0]) + traj.getParams([1, [0, 1], [0, 0.15]])
        assert manager.expectStart(frames)
        # the rig stops the experiment after 1 s without heartbeat
        manager.startHeartbeat(250)
        with qtbot.waitSignal(manager.startConfirmed, timeout=5000):
            with qtbot.assertNotEmitted(manager.startFailed, wait=0):
                for f in frames:
                    manager.write(f)
                manager.write(controlFrame(Control.START))
        # log frames of the rig (Experiment::enableLog in inc/model.h) end up in the logger Rig
        qtbot.waitUntil(lambda: rigLog("trajectory type set to LIN") and rigLog("started"), timeout=5000)
        assert all(f.id != LOG_FRAME_ID for f in received)

        def trajData():
            return [traj.handleFrame(f) for f in received if f.id == 25]
        # the trajectory reaches its end value after 1 s
        qtbot.waitUntil(lambda: bool(trajData()) and trajData()[-1]["Time"] > 1200, timeout=10000)
        data = trajData()
        times = [d['Time'] for d in data]
        assert times == sorted(times)
        assert data[-1]['DataPoints']['T'][0] == pytest.approx(0.15)

        model = [pendulum.handleFrame(f) for f in received if f.id == 15]
        assert model and model[-1]['DataPoints']['state'][0] != 0

        manager.write(controlFrame(Control.STOP))
        qtbot.waitUntil(lambda: not manager.rigStatus[0].running, timeout=5000)

        # without heartbeat, e.g. if pywisp crashed, the rig stops on its own and reports the missed heartbeat
        manager.heartbeatTimer.stop()
        received.clear()
        manager.write(controlFrame(Control.START))
        qtbot.waitUntil(lambda: manager.rigStatus[0].running, timeout=5000)
        qtbot.waitUntil(lambda: not manager.rigStatus[0].running, timeout=5000)
        assert any(f.id == CONTROL_FRAME_ID for f in received)
    finally:
        manager.disconnect()


def test_frame_without_handler_aborts_start(sim, example, qtbot, caplog):
    # the rig drops and does not count a frame without handler, the parameters would else be taken as confirmed
    from pywisp.connectionManager import ConnectionManager
    caplog.set_level(logging.INFO)
    pendulum, _ = example
    manager = ConnectionManager()
    assert manager.setActiveConnection("Udp")
    try:
        with qtbot.waitSignal(manager.stateChanged, timeout=5000,
                              check_params_cb=lambda state: state == manager.CONNECTED):
            manager.connect()
        qtbot.waitUntil(lambda: manager.isResponding() is True, timeout=5000)
        frames = pendulum.getParams([0]) + [{'id': 60, 'msg': b'\x02'}]
        assert manager.expectStart(frames)
        manager.startHeartbeat(250)
        with qtbot.waitSignal(manager.startFailed, timeout=5000):
            for f in frames:
                manager.write(f)
            manager.write(controlFrame(Control.START))
        qtbot.waitUntil(lambda: any(r.name == "Rig" and "no handler for frame id 60" in r.getMessage()
                                    for r in caplog.records), timeout=5000)
    finally:
        manager.disconnect()


SREG = """
- Name: RunSystem
  DoublePendulum:
  Trajectory:
    Type: 1
    times: [0, 1]
    values: [0, 0.15]
  Config:
    HeartbeatTime: 250
"""


def rigCells(gui):
    """ {(module, setting): (rig value, background color)} of the 'Rig' column of the parameter view """
    model = gui.targetView.targetModel
    cells = {}
    for row in range(model.rowCount()):
        parent = model.index(row, 0)
        for child in range(model.rowCount(parent)):
            index = model.index(child, 2, parent)
            brush = model.data(index, Qt.ItemDataRole.BackgroundRole)
            cells[(model.data(parent), model.data(model.index(child, 0, parent)))] = \
                (model.data(index), brush.color() if brush is not None else None)
    return cells


@pytest.mark.parametrize("connection", ["Udp", "Tcp"])
def test_generic_example_gui(sim, example, qtbot, tmp_path, connection):
    """ start with confirmed parameters, change one during the run and export it with the data """
    from pywisp.export import Exporter
    green = pw.ExperimentView.RIG_COLORS[True]
    red = pw.ExperimentView.RIG_COLORS[False]
    pendulum, traj = example
    pw.registerExperimentModule(type(pendulum))
    pw.registerExperimentModule(type(traj))
    (tmp_path / "default.sreg").write_text(SREG)
    gui = pw.MainGui()
    qtbot.addWidget(gui)
    sent = []
    gui.exp.sendData.connect(sent.append)
    manager = gui.connectionManager
    assert manager.setActiveConnection(connection)
    try:
        gui.connectRig()
        qtbot.waitUntil(lambda: manager.isResponding() is True, timeout=5000)

        assert gui.actStartExperiment.isEnabled()
        gui.actStartExperiment.trigger()
        # the parameters are sent, START waits for the sync
        assert gui.session._startSyncId is not None and START not in sent and gui.measurements == []
        qtbot.waitUntil(lambda: gui.session._startConfirmed, timeout=5000)
        assert sent.count(START) == 1
        measurement = gui.measurements[-1]
        assert gui.session.runningMeasurement is measurement
        settings = {'DoublePendulum': {'Config': 0},
                    'Trajectory': {'Type': 1, 'times': [0, 1], 'values': [0, 0.15]}}
        assert gui.exp.rigSettings == settings
        cells = rigCells(gui)
        assert cells[('DoublePendulum', 'Config')] == ("0", green)
        assert all(color == green for _, color in cells.values())

        qtbot.waitUntil(lambda: measurement.lastTime > 0.5, timeout=5000)
        # a value the rig accepts, it rejects unknown ones with a log message (see test_rig_warning_fails_pending_syncs)
        gui.exp.setParameter('Trajectory', 'Type', 2)
        assert rigCells(gui)[('Trajectory', 'Type')] == ("1", red)
        assert gui.actSendChangedParameter.shortcut().toString() == "F8"
        gui.actSendChangedParameter.trigger()
        qtbot.waitUntil(lambda: rigCells(gui)[('Trajectory', 'Type')] == ("2", green), timeout=5000)
        log = measurement.parameters['Trajectory.Type']
        assert log[0] == (0.0, 1) and log[-1][1] == 2 and log[-1][0] > 0.5
        assert gui.exp.rigSettings['Trajectory']['Type'] == 2
        assert gui.exp.runningExperiment
        gui.stopExperiment()
    finally:
        gui.disconnectRig()

    fileName = tmp_path / "data.csv"
    # like the data dock: arrays are exported by their elements
    dataPoints = {name: buf for name, buf in measurement.dataPointBuffers.items() if np.ndim(buf.values) == 1}
    exporter = Exporter(dataPoints=dataPoints, parameters=measurement.parameters, fileName=str(fileName))
    with qtbot.waitSignal(exporter.done, timeout=60000) as blocker:
        exporter.runExport()
    exporter.wait()
    assert blocker.args[0]
    df = pd.read_csv(fileName, index_col='time')
    params = ['DoublePendulum.Config', 'Trajectory.Type', 'Trajectory.times', 'Trajectory.values']
    assert sorted(df.columns[:4]) == params
    assert set(df.columns[4:]) and not set(df.columns[4:]) & set(params)
    trajType = df['Trajectory.Type']
    assert trajType.iloc[0] == 1 and trajType.iloc[-1] == 2
    assert (df['DoublePendulum.Config'] == 0).all()


HEADLESS = """
import json, sys, time
import yaml
from PyQt6.QtCore import QCoreApplication
import pywisp.session as session
from pywisp.config import validateExperiments
from pywisp.registry import (registerConnection, registerExperimentModule, getRegisteredExperimentModules,
                             getRegisteredVisualizers)
import connection, testbench, trajectory

app = QCoreApplication([])


def waitUntil(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while not cond():
        if time.monotonic() > end:
            raise TimeoutError
        app.processEvents()
        time.sleep(0.005)


registerConnection(connection.Udp)
registerConnection(connection.Tcp)
registerExperimentModule(testbench.DoublePendulum)
registerExperimentModule(trajectory.Trajectory)
exp, = validateExperiments(yaml.safe_load(sys.argv[2]), getRegisteredExperimentModules(), getRegisteredVisualizers())
s = session.Session()
states = []
s.stateChanged.connect(states.append)
assert s.connectionManager.setActiveConnection(sys.argv[1])
s.connect()
waitUntil(lambda: s.connectionManager.isResponding() is True)
assert s.setExperiment(exp)
assert s.start(exp['Config']['HeartbeatTime'])
waitUntil(lambda: s.state == s.RUNNING and s._startConfirmed)
measurement = s.runningMeasurement
waitUntil(lambda: measurement.lastTime > 0.5)
s.stop()
s.disconnect()
print(json.dumps({'states': states, 'lastTime': measurement.lastTime, 'running': measurement.running,
                  'buffers': sorted(measurement.dataPointBuffers), 'buffersDetached': s.currentBuffers is None,
                  'widgets': sorted(m for m in sys.modules if m.startswith(('PyQt6.QtWidgets', 'PyQt6.QtGui')))}))
"""


@pytest.mark.parametrize("connection", ["Udp", "Tcp"])
def test_generic_example_headless(sim, connection, tmp_path):
    """ a session runs the experiment under a QCoreApplication without loading QtWidgets or QtGui """
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(tmp_path), XDG_CONFIG_HOME=str(tmp_path),
               PYTHONPATH=os.pathsep.join([str(EXAMPLE / "visu"), os.environ.get("PYTHONPATH", "")]))
    res = subprocess.run([sys.executable, "-c", HEADLESS, connection, SREG], env=env, cwd=tmp_path,
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout.strip().splitlines()[-1])
    assert out['states'] == ['syncing', 'starting', 'running', 'idle']
    assert out['lastTime'] > 0.5 and not out['running'] and out['buffersDetached']
    assert 'T' in out['buffers']
    assert out['widgets'] == []
