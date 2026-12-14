# -*- coding: utf-8 -*-
import struct
from collections import OrderedDict
from unittest import mock

import json
import logging
import os
import shutil
import stat
import subprocess
import sys
import textwrap
import sqlite3
import time
from types import SimpleNamespace

import numpy as np
import pytest
import yaml
from PyQt6.QtCore import QCoreApplication, QEvent, QLockFile, QPoint, QPointF, Qt
from PyQt6.QtGui import QGuiApplication, QMouseEvent
from PyQt6.QtWidgets import QApplication, QDockWidget, QFileDialog, QLabel, QMenu, QMessageBox, QPushButton, QTabBar, QWidget

import pywisp as pw
from pywisp.connectionManager import ConnectionManager
from pywisp.measurement import Measurement, elementName
from pywisp.widgets.remote import MovableMultiButton, MovablePushButton, MovableSlider, MovableSwitch, MovableWidget
from test_status import statusFrame

SREG = """
- Name: First
  Dummy:
    gain: 2.0
  Remote:
    Gain:
      widgetType: Slider
      Module: Dummy
      Parameter: gain
      minSlider: 0
      maxSlider: 10
      stepSlider: 0.5
      shortcutPlus: ''
      shortcutMinus: ''
    Go:
      widgetType: PushButton
      Module: Dummy
      Parameter: gain
      valueOn: '1'
      shortcut: ''
      shortcut-Gp: S
      position: [150, 60]
- Name: Second
  Dummy:
  Remote:
"""


class DummyConnection(pw.UdpConnection):
    settings = {"ip": "127.0.0.1", "port": 45999}

    def __init__(self):
        super().__init__(**self.settings)


class DummySerial(pw.SerialConnection):
    settings = {"port": "", "baud": 115200}

    def __init__(self):
        super().__init__(**self.settings)


class Dummy(pw.ExperimentModule):
    dataPoints = ["x"]
    publicSettings = OrderedDict([("gain", 1.0)])

    def getParams(self, data):
        return [{'id': 10, 'msg': struct.pack('<d', float(data[0]))}]

    def handleFrame(self, frame):
        t, x = struct.unpack('<Ld', frame.payload)
        return {'Time': t, 'DataPoints': {'x': x}}


class DummyVisualizer(pw.MplVisualizer):
    def update(self, dataPoints):
        pass


@pytest.fixture
def gui(qtbot, cleanRegistry, tmp_path, monkeypatch):
    # the dummy rigs never answer, do not wait long for them
    monkeypatch.setattr(ConnectionManager, "answerTimeout", 50)
    pw.registerConnection(DummyConnection)
    pw.registerConnection(DummySerial)
    pw.registerExperimentModule(Dummy)
    # the plot area has the animation
    pw.registerVisualizer(DummyVisualizer)
    (tmp_path / "default.sreg").write_text(SREG)
    form = pw.MainGui()
    qtbot.addWidget(form)
    return form


@pytest.fixture
def plainGui(qtbot, cleanRegistry, tmp_path):
    """ without a visualizer """
    pw.registerConnection(DummyConnection)
    pw.registerExperimentModule(Dummy)
    (tmp_path / "default.sreg").write_text(SREG)
    form = pw.MainGui()
    qtbot.addWidget(form)
    return form


def test_experiments_are_loaded(gui):
    assert [gui.experimentList.item(i).text() for i in range(gui.experimentList.count())] == ["First", "Second"]
    assert {type(w) for w in gui.remotePanel.widgets} == {MovableSlider, MovablePushButton}


def test_empty_remote_section(gui):
    gui.experimentDoubleClicked(gui.experimentList.item(1))
    assert gui.remotePanel.widgets == []


def ports(*devices):
    return [SimpleNamespace(device=d, description="USB Serial") for d in devices]


def test_menu_refresh_does_not_leak_actions(gui, monkeypatch):
    from PyQt6.QtGui import QAction
    monkeypatch.setattr(pw.gui, 'getAllGamepads', lambda: [])
    monkeypatch.setattr("serial.tools.list_ports.comports", lambda: ports("/dev/ttyUSB0", "/dev/ttyACM0"))
    deviceMenu = serialMenu(gui)

    def refresh():
        deviceMenu.aboutToShow.emit()
        gui.detectGamepads()
        return len(gui.findChildren(QAction))

    first = refresh()
    assert refresh() == refresh() == first
    assert len(deviceMenu.actions()) == 2


def test_missing_config(qtbot, cleanRegistry):
    form = pw.MainGui()
    qtbot.addWidget(form)
    assert form.experimentList.count() == 0
    # must not raise even though nothing was loaded
    form.stopExperiment()


def test_coordinates_in_status_bar(gui):
    assert gui.coordXLabel.text().strip() == gui.coordYLabel.text().strip() == "–"
    gui.plotManager.coords.emit((1.23456, -0.5))
    assert (gui.coordXLabel.text().strip(), gui.coordYLabel.text().strip()) == ("1.235", "-0.5")
    # fixed width, so the status bar does not jump
    assert len(gui.coordXLabel.text()) == len(gui.coordYLabel.text()) == 10
    gui.plotManager.allPlotsClosed.emit()
    assert gui.coordXLabel.text().strip() == "–"
    # left of the gui time
    labels = gui.statusBar.findChildren(QLabel)
    assert labels.index(gui.coordXLabel) < labels.index(gui.coordYLabel) < labels.index(gui.guiTimeLabel)


@pytest.fixture
def themeGui(gui):
    """ the theme is global for the application, the other tests expect the system theme """
    yield gui
    gui.setTheme('System')


def test_theme_toggle_is_right_of_visualizers(gui):
    actions = gui.toolbarExp.actions()
    assert actions[-1] is gui.actToggleTheme
    assert actions[-2].isSeparator()
    assert gui.toolbarExp.widgetForAction(actions[-3]) is gui.visComboBox


def test_theme_toggle(themeGui):
    from PyQt6.QtGui import QPalette
    gui = themeGui
    style = QApplication.style().name()

    def window():
        return QApplication.palette().color(QPalette.ColorRole.Window).lightness()

    assert gui._settings.value("theme/name") == 'System'
    gui.actToggleTheme.trigger()
    assert gui._settings.value("theme/name") == 'Dark'
    assert window() < 100
    assert gui.actToggleTheme.toolTip() == "Switch to light mode"
    # also the content of the docks, Qt passes the palette on with events
    QApplication.processEvents()
    assert gui.logBox.palette().color(QPalette.ColorRole.Base) == QApplication.palette().color(QPalette.ColorRole.Base)

    # the toggle returns to the last theme of the other kind
    gui.setTheme('Solarized Light')
    gui.actToggleTheme.trigger()
    assert gui._settings.value("theme/name") == 'Dark'
    gui.actToggleTheme.trigger()
    assert gui._settings.value("theme/name") == 'Solarized Light'
    assert [a.text() for a in gui._themeActions.actions() if a.isChecked()] == ['Solarized Light']

    gui.setTheme('System')
    assert QApplication.style().name() == style


def test_unknown_theme_falls_back_to_system(themeGui):
    themeGui.setTheme('removed theme')
    assert themeGui._settings.value("theme/name") == 'System'


def test_theme_switch_reaches_data_dock(themeGui):
    """ the plot area ends up under the style sheet style, its widgets followed only the first switch """
    from PyQt6.QtGui import QPalette
    gui = themeGui
    gui.plotManager.addPlot()
    gui.show()
    spinBox = gui.plotManager.movingWindowSize
    for name, base in [('Dark', '#191919'), ('Light', '#ffffff'), ('Dark', '#191919'), ('Solarized Light', '#fdf6e3')]:
        gui.setTheme(name)
        QApplication.processEvents()
        assert spinBox.palette().color(QPalette.ColorRole.Base).name() == base


def test_theme_is_restored_after_restart(themeGui, qtbot):
    from PyQt6.QtGui import QPalette
    themeGui.setTheme('Solarized Light')
    themeGui.actToggleTheme.trigger()
    themeGui.close()
    themeGui._settings.sync()

    gui = pw.MainGui()
    qtbot.addWidget(gui)
    assert gui._settings.value("theme/name") == 'Dark'
    assert [a.text() for a in gui._themeActions.actions() if a.isChecked()] == ['Dark']
    assert QApplication.palette().color(QPalette.ColorRole.Window).lightness() < 100
    assert gui.actToggleTheme.toolTip() == "Switch to light mode"
    # the toggle still knows the last light theme
    gui.actToggleTheme.trigger()
    assert gui._settings.value("theme/name") == 'Solarized Light'


def test_log_colors_of_older_settings_are_ignored(gui):
    gui._settings.setValue("log_colors/INFO", "#101010")
    assert not gui._settings.color('INFO', 'log').isValid()
    assert gui._settings.color('ERROR', 'log').isValid()


def test_log_color_with_selection(gui):
    """ a new message must not recolor the text the user has selected in the log """
    from PyQt6.QtGui import QTextCursor
    logging.getLogger("Test").error("error line")
    errorBlock = gui.logBox.document().lastBlock()
    cursor = gui.logBox.textCursor()
    cursor.setPosition(errorBlock.position())
    cursor.setPosition(errorBlock.position() + 5, QTextCursor.MoveMode.KeepAnchor)
    gui.logBox.setTextCursor(cursor)
    assert gui._settings.color('WARNING', 'log') != gui._settings.color('ERROR', 'log')
    logging.getLogger("Test").warning("warning line")

    it = errorBlock.begin()
    while not it.atEnd():
        assert it.fragment().charFormat().foreground().color() == gui._settings.color('ERROR', 'log')
        it += 1


def test_movable_widgets_use_mixin_handlers():
    for cls in (MovablePushButton, MovableSwitch, MovableSlider):
        assert cls.mousePressEvent is MovableWidget.mousePressEvent
        assert cls.mouseReleaseEvent is MovableWidget.mouseReleaseEvent


def connectRig(gui, qtbot):
    """ connect like the user does and wait for the result of the background connection """
    gui.connectRig()
    qtbot.waitUntil(lambda: gui.connectionManager.state != gui.connectionManager.CONNECTING, timeout=5000)


def test_frames_of_the_active_connection_reach_the_gui(gui, qtbot):
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        connectRig(gui, qtbot)
    try:
        assert gui.isConnected
        assert isinstance(gui.connectionManager.connection, DummyConnection)
        with mock.patch.object(gui, "updateData") as updateData:
            gui.connectionManager.connection.receivedFrames.emit([pw.Frame(15, b"")])
        updateData.assert_called_once()
        assert [f.id for f in updateData.call_args.args[0]] == [15]
    finally:
        gui.disconnectRig()
    assert not gui.isConnected
    assert gui.connectionManager.connection is None


def test_connect_resets_the_frame_count_of_the_rig(gui, qtbot):
    """ connect frames would be counted by the rig and break the first start check, sync 0 resets the count """
    session = {'id': 62, 'msg': bytes([1, 1])}
    with mock.patch.object(DummyConnection, "_connect", return_value=True), \
            mock.patch.object(DummyConnection, "connectFrames", [session]), \
            mock.patch.object(DummyConnection, "writeData") as writeData:
        connectRig(gui, qtbot)
        try:
            assert [c.args[0] for c in writeData.call_args_list] == [session, pw.syncFrame(0)]
        finally:
            gui.disconnectRig()


def connectionMenuActions(gui):
    return [a for a in gui.connMenu.actions() if a.isCheckable()]


def test_connection_selection(gui):
    manager = gui.connectionManager
    # the first registered connection is the default
    assert manager.activeConnection == "DummyConnection"
    actions = connectionMenuActions(gui)
    assert [a.text() for a in actions] == ["DummyConnection", "DummySerial"]
    assert [a.isChecked() for a in actions] == [True, False]
    assert gui.connectionMenu.connectionActions.isExclusive()
    combo = gui.connComboBox
    assert [combo.itemText(i) for i in range(combo.count())] == ["DummyConnection", "DummySerial"]
    assert combo.currentText() == "DummyConnection"
    # the combobox sits left of the connect button
    assert gui.toolbarExp.widgetForAction(gui.toolbarExp.actions()[0]) is combo

    # radio button selects, combobox follows
    actions[1].trigger()
    assert manager.activeConnection == "DummySerial"
    assert combo.currentText() == "DummySerial"
    assert [a.isChecked() for a in actions] == [False, True]
    assert gui.exp.connection == "DummySerial"

    # combobox selects, radio buttons follow
    combo.setCurrentText("DummyConnection")
    assert manager.activeConnection == "DummyConnection"
    assert [a.isChecked() for a in actions] == [True, False]
    assert gui.exp.connection == "DummyConnection"

    # unknown names are refused
    assert not manager.setActiveConnection("Unknown")
    assert manager.activeConnection == "DummyConnection"


def serialMenu(gui):
    return next(a.menu() for a in gui.connMenu.actions() if a.text() == "DummySerial")


def test_connection_menu_structure(gui):
    actions = gui.connMenu.actions()
    assert [a.text() for a in actions] == ["DummyConnection", "DummySerial", "", "Settings"]
    assert actions[0].menu() is None and actions[1].menu() is not None
    assert actions[2].isSeparator()
    assert actions[3] is gui.connectionMenu.actSettings and not actions[3].isCheckable()
    # the serial entry with its submenu is a radio button like the others
    assert actions[1] in gui.connectionMenu.connectionActions.actions()


def test_connection_group_is_delimited_in_the_toolbar(gui):
    """ combobox, connect/disconnect | start/stop | """
    actions = gui.toolbarExp.actions()
    assert [gui.toolbarExp.widgetForAction(a) for a in actions[:2]] == [gui.connComboBox, gui.connButton]
    assert actions[2].isSeparator()
    assert gui.toolbarExp.widgetForAction(actions[3]) is gui.expButton
    assert actions[4].isSeparator()


def test_toolbar_buttons_show_the_enabled_action(gui):
    gui.actConnect.setEnabled(True)
    gui.actDisconnect.setEnabled(False)
    assert gui.connButton.defaultAction() is gui.actConnect
    gui.actDisconnect.setEnabled(True)
    assert gui.connButton.defaultAction() is gui.actDisconnect
    gui.actDisconnect.setEnabled(False)
    assert gui.connButton.defaultAction() is gui.actConnect

    gui.actStopExperiment.setEnabled(False)
    assert gui.expButton.defaultAction() is gui.actStartExperiment
    gui.actStopExperiment.setEnabled(True)
    assert gui.expButton.defaultAction() is gui.actStopExperiment
    gui.actStopExperiment.setEnabled(False)
    assert gui.expButton.defaultAction() is gui.actStartExperiment


def test_toolbar_buttons_keep_their_width(gui):
    """ the toolbar must not shift when a button swaps its action """
    for btn, a, b in gui._toggleButtons:
        width = btn.width()
        a.setEnabled(True)
        b.setEnabled(not b.isEnabled())
        assert btn.width() == width == btn.minimumWidth() == btn.maximumWidth()
        # a second action would give the button a menu arrow
        assert btn.actions() == [btn.defaultAction()]


def test_serial_device_menu(gui, monkeypatch):
    manager = gui.connectionManager
    monkeypatch.setitem(DummySerial.settings, "port", "/dev/ttyACM0")
    monkeypatch.setattr("serial.tools.list_ports.comports", lambda: ports("/dev/ttyUSB0", "/dev/ttyACM0"))
    menu = serialMenu(gui)
    menu.aboutToShow.emit()
    devices = menu.actions()
    assert [a.text() for a in devices] == ["/dev/ttyUSB0", "/dev/ttyACM0"]
    assert [a.isChecked() for a in devices] == [False, True]

    # selecting a device sets the port and activates the connection
    devices[0].trigger()
    assert DummySerial.settings["port"] == "/dev/ttyUSB0"
    assert manager.activeConnection == "DummySerial"
    assert gui.connComboBox.currentText() == "DummySerial"
    assert [a.isChecked() for a in connectionMenuActions(gui)] == [False, True]
    menu.aboutToShow.emit()
    assert [a.isChecked() for a in menu.actions()] == [True, False]

    # refreshed when shown
    monkeypatch.setattr("serial.tools.list_ports.comports", lambda: [])
    menu.aboutToShow.emit()
    assert [(a.text(), a.isEnabled()) for a in menu.actions()] == [("No devices found", False)]


def test_settings_dialog_from_menu(gui, monkeypatch):
    from pywisp.widgets.dialogs import ConnectionSettingsDialog
    shown = []

    def exec(dialog):
        shown.append(dialog.connList.currentText())
        dialog.connList.setCurrentText("DummyConnection")
        dialog._fields["DummyConnection"][1].setText("46000")
        return ConnectionSettingsDialog.DialogCode.Accepted

    monkeypatch.setattr(ConnectionSettingsDialog, "exec", exec)
    monkeypatch.setitem(DummyConnection.settings, "port", 45999)
    gui.connComboBox.setCurrentText("DummySerial")
    gui.connectionMenu.actSettings.trigger()
    # the active connection is shown first and stays active
    assert shown == ["DummySerial"]
    assert DummyConnection.settings["port"] == 46000
    assert gui.connectionManager.activeConnection == "DummySerial"


def test_settings_dialog_cancel_discards(gui, monkeypatch):
    from pywisp.widgets.dialogs import ConnectionSettingsDialog

    def exec(dialog):
        dialog._fields["DummySerial"][1].setCurrentText("9600")
        return ConnectionSettingsDialog.DialogCode.Rejected

    monkeypatch.setattr(ConnectionSettingsDialog, "exec", exec)
    gui.connectionMenu.actSettings.trigger()
    assert DummySerial.settings["baud"] == 115200


def test_connection_selection_is_persistent(gui, qtbot):
    gui.connComboBox.setCurrentText("DummySerial")
    gui.connectionManager._settings.sync()
    form = pw.MainGui()
    qtbot.addWidget(form)
    assert form.connectionManager.activeConnection == "DummySerial"
    assert form.connComboBox.currentText() == "DummySerial"
    assert [a.isChecked() for a in connectionMenuActions(form)] == [False, True]


def test_unregistered_saved_connection_falls_back_to_the_first(qtbot, cleanRegistry):
    from pywisp.settings import Settings
    Settings().setValue("connection/active", "Gone")
    pw.registerConnection(DummyConnection)
    form = pw.MainGui()
    qtbot.addWidget(form)
    assert form.connectionManager.activeConnection == "DummyConnection"


def test_selection_is_disabled_while_connected(gui, qtbot):
    manager = gui.connectionManager
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        connectRig(gui, qtbot)
    try:
        assert gui.isConnected
        assert not gui.connComboBox.isEnabled()
        assert not gui.connectionMenu.connectionActions.isEnabled()
        assert not gui.connectionMenu.actSettings.isEnabled()
        # the serial entry with the device menu is locked too
        assert not serialMenu(gui).menuAction().isEnabled()
        assert not manager.setActiveConnection("DummySerial")
        # a refused selection is reverted in the menu and the combobox
        connectionMenuActions(gui)[1].trigger()
        gui.connComboBox.setCurrentText("DummySerial")
        assert manager.activeConnection == "DummyConnection"
        assert gui.connComboBox.currentText() == "DummyConnection"
        assert [a.isChecked() for a in connectionMenuActions(gui)] == [True, False]
    finally:
        gui.disconnectRig()
    assert gui.connComboBox.isEnabled() and gui.connectionMenu.connectionActions.isEnabled() and gui.connectionMenu.actSettings.isEnabled()


def test_only_the_active_connection_is_opened(gui, qtbot):
    gui.connComboBox.setCurrentText("DummySerial")
    with mock.patch.object(DummyConnection, "_connect", return_value=True) as udp, \
            mock.patch.object(DummySerial, "_connect", return_value=False) as serial:
        connectRig(gui, qtbot)
        qtbot.waitUntil(lambda: not pw.Connection._aborting, timeout=5000)
    serial.assert_called_once()
    udp.assert_not_called()


def test_modules_get_the_active_connection(gui):
    gui.experimentDoubleClicked(gui.experimentList.item(0))
    mod = gui.exp._getInstance('Dummy')
    assert mod.connection == "DummyConnection"
    gui.connComboBox.setCurrentText("DummySerial")
    assert mod.connection == "DummySerial"


def test_connection_traffic_light(gui, qtbot):
    """ green while connected, yellow if the rig does not respond or misses status bits """
    import struct
    assert gui.connectionLedState == 'red'
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        connectRig(gui, qtbot)
    try:
        # no frame from the rig yet
        assert gui.connectionLedState == 'yellow'
        assert "no answer from the rig yet" in gui.connectionLed.toolTip()
        # a rig without status frames is not checked further
        gui.connectionManager._onFrames([pw.Frame(15, b"")])
        assert gui.connectionLedState == 'green'

        def status(flags):
            payload = struct.pack('<BBBBHIIBHI', 1, 0, flags, 0, 0, 0, 1000, 0, 0, 0)
            gui.connectionManager._onFrames([pw.Frame(pw.STATUS_FRAME_ID, payload)])

        with mock.patch.object(DummyConnection, "statusFlags", ['ODrive', 'Motor'], create=True):
            status(0b11)
            assert gui.connectionLedState == 'green'
            assert gui.statusbarLabel.text() == "DummyConnection: IDLE"
            status(0b01)
            assert gui.connectionLedState == 'yellow'
            assert "missing Motor" in gui.connectionLed.toolTip()
            status(0b11)
            assert gui.connectionLedState == 'green'
            gui._setCommError("Start not confirmed")
            assert gui.connectionLedState == 'yellow'
            assert "Start not confirmed" in gui.connectionLed.toolTip()
    finally:
        gui.disconnectRig()
    assert gui.connectionLedState == 'red'


def test_connected_once_the_rig_answers(gui, qtbot):
    """ the state stays connecting until a frame of the rig arrives """
    manager = gui.connectionManager
    manager.answerTimeout = 5000
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        gui.connectRig()
        try:
            qtbot.waitUntil(lambda: manager._answerTimer.isActive(), timeout=5000)
            assert manager.state == manager.CONNECTING and gui.connectionLedState == 'yellow'
            manager.connection.receivedFrames.emit([pw.Frame(15, b"")])
            assert manager.state == manager.CONNECTED and manager.answered
            assert gui.connectionLedState == 'green'
        finally:
            gui.disconnectRig()


def test_closed_before_the_rig_answers(gui, qtbot):
    """ e.g. udp to a port without a rig, the error shows up when receiving """
    manager = gui.connectionManager
    manager.answerTimeout = 5000
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        gui.connectRig()
        qtbot.waitUntil(lambda: manager._answerTimer.isActive(), timeout=5000)
        lost = []
        manager.connectionLost.connect(lambda: lost.append(True))
        manager.connection.workerError("connection dropped: ConnectionRefusedError")
    assert manager.state == manager.DISCONNECTED and not lost
    assert gui.connectionLedState == 'red' and gui.actConnect.isEnabled()


def test_connected_without_answer_after_timeout(gui, qtbot):
    """ rigs without status frames send nothing while idle, they are connected after the timeout """
    manager = gui.connectionManager
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        connectRig(gui, qtbot)
    try:
        assert manager.state == manager.CONNECTED and not manager.answered
        assert gui.connectionLedState == 'yellow'
        # e.g. the first data frame of a run
        manager.connection.receivedFrames.emit([pw.Frame(15, b"")])
        assert manager.answered and gui.connectionLedState == 'green'
    finally:
        gui.disconnectRig()


def test_failed_connection(gui, qtbot):
    gui.connComboBox.setCurrentText("DummySerial")
    with mock.patch.object(DummySerial, "_connect", return_value=False):
        connectRig(gui, qtbot)
        qtbot.waitUntil(lambda: not pw.Connection._aborting, timeout=5000)
    assert not gui.isConnected
    assert gui.actConnect.isEnabled() and gui.connComboBox.isEnabled()
    assert gui.connectionManager.connection is None


def test_connecting_does_not_block_the_gui(gui, qtbot):
    """ the gui stays responsive while the rig does not answer, and connecting can be aborted """
    import threading
    release = threading.Event()

    def slowConnect(self):
        release.wait(5)
        return True

    with mock.patch.object(DummyConnection, "_connect", slowConnect):
        gui.connectRig()
        assert gui.connectionLedState == 'yellow'
        assert gui.connectionLed.toolTip() == "Connecting ..."
        assert not gui.isConnected and not gui.actConnect.isEnabled()
        # abort while the connection is still being established
        gui.disconnectRig()
        assert gui.actConnect.isEnabled()
        release.set()
        qtbot.waitUntil(lambda: not pw.Connection._aborting, timeout=5000)
    assert not gui.isConnected
    assert gui.connectionLedState == 'red'
    assert gui.connectionLed.toolTip() == "Not connected"


def test_close_waits_for_aborted_connections(gui, qtbot):
    """ closing the window while connecting must not destroy the running reader thread """
    import threading
    release = threading.Event()

    def slowConnect(self):
        release.wait(5)
        return True

    with mock.patch.object(DummyConnection, "_connect", slowConnect):
        gui.connectRig()
        threading.Timer(0.2, release.set).start()
        gui.close()
    assert not pw.Connection._aborting
    assert not gui.isConnected


def test_gamepad_slider_mapping(gui):
    slider = next(w for w in gui.remotePanel.widgets if isinstance(w, MovableSlider))
    slider._onGamepad(-0.5)
    assert slider.value == 0
    slider._onGamepad(0.0)
    assert slider.value == 5
    slider._onGamepad(0.5)
    assert slider.value == 10


def test_gamepad_menu_without_gamepads(gui, monkeypatch):
    monkeypatch.setattr(pw.gui, 'getAllGamepads', lambda: [])
    gui.detectGamepads()
    actions = gui.gamepadMenu.actions()
    assert [a.text() for a in actions] == ["No gamepad found"]
    assert not actions[0].isEnabled()


def test_gamepad_drives_remote_widgets(gui, qtbot, sdl, virtualPad):
    gui.detectGamepads()
    action = next(a for a in gui.gamepadMenu.actions() if a.text() == 'Virtual Controller')
    action.trigger()
    assert gui.gamepad is not None
    gui.detectGamepads()
    assert next(a for a in gui.gamepadMenu.actions() if a.text() == 'Virtual Controller').isChecked()

    button = next(w for w in gui.remotePanel.widgets if isinstance(w, MovablePushButton))
    with qtbot.waitSignal(button.clicked, timeout=2000):
        virtualPad.press(sdl.SDL_CONTROLLER_BUTTON_A)

    # unplugging releases the gamepad
    virtualPad.unplug()
    qtbot.waitUntil(lambda: gui.gamepad is None, timeout=2000)
    assert button._gamepadConnection is None


def test_gamepad_ignores_widgets_of_other_experiments(gui, qtbot, sdl, virtualPad):
    gui.detectGamepads()
    next(a for a in gui.gamepadMenu.actions() if a.text() == 'Virtual Controller').trigger()
    button = remoteWidget(gui, MovablePushButton)
    assert button._gamepadConnection is not None

    # the patched slot is used, otherwise the check below would prove nothing
    with mock.patch.object(gui.remotePanel, 'widgetActivated') as send:
        virtualPad.press(sdl.SDL_CONTROLLER_BUTTON_A)
        qtbot.waitUntil(lambda: send.called, timeout=2000)
    virtualPad.press(sdl.SDL_CONTROLLER_BUTTON_A, 0)
    qtbot.wait(50)

    # the second experiment has no remote widgets
    gui.experimentDoubleClicked(gui.experimentList.item(1))
    assert gui.remotePanel.widgets == []
    with mock.patch.object(gui.remotePanel, 'widgetActivated') as send:
        virtualPad.press(sdl.SDL_CONTROLLER_BUTTON_A)
        qtbot.wait(200)
    send.assert_not_called()


def frame(t, x):
    return pw.Frame(15, struct.pack('<Ld', t, x))


def startExperiment(gui):
    gui.actStopExperiment.setEnabled(True)
    gui.startExperiment()


def test_data_path_handles_batches(gui):
    startExperiment(gui)
    gui.updateData([frame(1000, 1.0), frame(2000, 2.0)])
    buf = gui.session.currentBuffers['x']
    assert list(buf.time) == [1.0, 2.0]
    assert list(buf.values) == [1.0, 2.0]
    gui.stopExperiment()
    # the finished run keeps its data and is no longer modified
    stored = gui.measurements[-1].dataPointBuffers['x']
    gui.updateData([frame(3000, 3.0)])
    assert len(stored) == 2


def test_failing_module_does_not_crash(gui, monkeypatch, caplog):
    def broken(self, frame):
        raise RuntimeError("boom")
    monkeypatch.setattr(Dummy, "handleFrame", broken)
    startExperiment(gui)
    gui.updateData([frame(1000, 1.0)] * 50)
    errors = [r for r in caplog.records if "failed to handle frame" in r.getMessage()]
    assert len(errors) == 1
    gui.stopExperiment()
    assert any("failed to handle 50 frame(s)" in r.getMessage() for r in caplog.records)


def test_failing_params_abort_start(gui, monkeypatch):
    def broken(self, data):
        raise RuntimeError("boom")
    monkeypatch.setattr(Dummy, "getParams", broken)
    startExperiment(gui)
    assert not gui.exp.runningExperiment


def test_failing_visualizer_is_disabled(gui, caplog):
    class BrokenVisualizer:
        def update(self, dataPoints):
            raise RuntimeError("boom")
    gui.visualizer = BrokenVisualizer()
    gui.show()  # a hidden visualizer is not updated
    gui.session.currentBuffers = {}  # nor one without data
    gui.updateDataPlots()
    assert gui.visualizer is None
    assert any("has been disabled" in r.getMessage() for r in caplog.records)


def test_moving_window_size_is_used(gui):
    from pywisp.widgets.plotchart import PlotChart
    assert PlotChart("t", {"MovingWindowSize": 7}).movingWindowWidth == 7
    assert PlotChart("t", {"MovingWindowWidth": 8}).movingWindowWidth == 8


def test_plot_color_order(gui):
    from pywisp.settings import Settings, _default
    st = Settings()
    expected = [v for _, v in _default["plot_colors"]]
    assert [st.color(i).name() for i in range(len(expected))] == expected


def remoteWidget(gui, cls):
    return next(w for w in gui.remotePanel.widgets if isinstance(w, cls))


def rightDrag(widget, delta):
    """ move a remote widget like the user does, by dragging it with the right mouse button """
    start = QPoint(5, 5)

    def send(kind, pos, buttons):
        event = QMouseEvent(kind, QPointF(pos), QPointF(widget.mapToGlobal(pos)), Qt.MouseButton.RightButton,
                            buttons, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(widget, event)

    send(QEvent.Type.MouseButtonPress, start, Qt.MouseButton.RightButton)
    send(QEvent.Type.MouseMove, start + delta, Qt.MouseButton.RightButton)
    send(QEvent.Type.MouseButtonRelease, start + delta, Qt.MouseButton.NoButton)


def savedExperiments(path):
    with open(path) as f:
        return yaml.safe_load(f)


def test_remote_positions_are_loaded(gui):
    assert remoteWidget(gui, MovablePushButton).position() == [150, 60]
    slider = remoteWidget(gui, MovableSlider)
    # without a position the widgets are placed in two columns
    assert slider.position() == [0, 0]
    assert slider.label.pos() == QPoint(80, 30)


def test_moving_a_widget_updates_the_experiment(gui):
    button = remoteWidget(gui, MovablePushButton)
    rightDrag(button, QPoint(30, 20))
    assert button.position() == [180, 80]
    assert gui._experiments[0]['Remote']['Go']['position'] == [180, 80]

    # editing the widget keeps its position
    config = dict(button.getData(), valueOn='2')
    with mock.patch.object(pw.widgets.remotepanel.RemoteWidgetEdit, 'getData', return_value=(config, True)):
        gui.remotePanel.configWidget(button)
    assert gui._experiments[0]['Remote']['Go']['position'] == [180, 80]


def test_new_widgets_get_unique_names_and_free_places(gui, monkeypatch):
    # the widget editor is accepted with its defaults
    monkeypatch.setattr(pw.widgets.dialogs.RemoteWidgetEdit, 'exec', lambda self: 1)
    panel = gui.remotePanel
    panel.addWidget()
    panel.addWidget()
    remote = gui._experiments[0]['Remote']
    assert {'New', 'New 2'} <= set(remote)
    panel.copySource()
    copied = QApplication.clipboard().text()
    assert all(f"{name}:" in copied for name in remote)

    def named(name):
        return next(w for w in panel.widgets if isinstance(w, MovableWidget) and w.widgetName == name)

    position = named('New').position()
    panel.removeWidget(named('New'))
    assert 'New' not in remote and 'New 2' in remote
    panel.addWidget()
    assert named('New').position() == position
    positions = [tuple(w.position()) for w in panel.widgets if isinstance(w, MovableWidget)]
    assert len(set(positions)) == len(positions)
    # the context menu shows Edit first
    assert [a.text() for a in named('New').contextMenu.actions()] == ["Edit", "Remove"]


def test_refresh_time_applies_at_once_and_is_saved(gui, tmp_path):
    startExperiment(gui)
    with mock.patch.object(pw.gui.DataIntDialog, 'getData', return_value=(100, True)):
        gui.setRefreshTime()
    assert gui.timer.interval() == 100
    gui.stopExperiment()
    assert gui.saveExperiments()
    saved = savedExperiments(tmp_path / "default.sreg")
    assert saved[0]['Config']['RefreshTime'] == 100


def test_heartbeat_time_below_the_experiment_list(gui, qtbot, monkeypatch, tmp_path):
    manager = gui.connectionManager
    timer = manager.heartbeatTimer
    monkeypatch.setattr(DummyConnection, "writeData", lambda self, data: None)
    # applying shows the value without writing it into the experiment
    assert gui.heartbeatTime.value() == gui.config['HeartbeatTime']
    assert 'HeartbeatTime' not in gui._experiments[0].get('Config', {})
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        connectRig(gui, qtbot)
    try:
        startExperiment(gui)
        gui.heartbeatTime.setValue(150)
        assert timer.isActive() and timer.interval() == 150
        gui.heartbeatTime.setValue(0)
        assert not timer.isActive()
        gui.heartbeatTime.setValue(200)
        gui.stopExperiment()
        assert timer.interval() == DummyConnection.heartbeatInterval
    finally:
        gui.disconnectRig()
    assert gui.config['HeartbeatTime'] == 200
    assert gui.saveExperiments()
    assert savedExperiments(tmp_path / "default.sreg")[0]['Config']['HeartbeatTime'] == 200


def test_save_experiments(gui, tmp_path):
    configFile = tmp_path / "default.sreg"
    original = configFile.read_text()
    os.chmod(configFile, 0o640)

    rightDrag(remoteWidget(gui, MovablePushButton), QPoint(10, 0))
    gui.remotePanel.removeWidget(remoteWidget(gui, MovableSlider))
    assert gui.saveExperiments()

    saved = savedExperiments(configFile)
    assert [e['Name'] for e in saved] == ['First', 'Second']
    assert saved[0]['Dummy'] == {'gain': 2.0}
    assert saved[0]['Remote'] == {'Go': {'widgetType': 'PushButton', 'Module': 'Dummy', 'Parameter': 'gain',
                                         'valueOn': '1', 'shortcut-Gp': 'S', 'position': [160, 60]}}
    # the hand written file is kept once, the file mode stays
    assert (tmp_path / "default.sreg.bak").read_text() == original
    assert stat.S_IMODE(configFile.stat().st_mode) == 0o640

    # a second save does not replace the backup
    assert gui.saveExperiments()
    assert (tmp_path / "default.sreg.bak").read_text() == original

    # the saved file loads with the same widgets
    form = pw.MainGui()
    try:
        assert [w.widgetName for w in form.remotePanel.widgets] == ['Go']
        assert form.remotePanel.widgets[0].position() == [160, 60]
    finally:
        form.close()


def test_save_stores_unmoved_widget_positions(gui, tmp_path):
    assert gui.saveExperiments()
    assert savedExperiments(tmp_path / "default.sreg")[0]['Remote']['Gain']['position'] == [0, 0]


def test_save_keeps_skipped_experiments(qtbot, cleanRegistry, tmp_path):
    pw.registerConnection(DummyConnection)
    pw.registerExperimentModule(Dummy)
    (tmp_path / "default.sreg").write_text(textwrap.dedent("""
        - Name: Valid
          Dummy:
        - Name: Broken
          NotRegistered:
            x: 1
    """))
    with mock.patch("pywisp.gui.QMessageBox.warning"):
        form = pw.MainGui()
    qtbot.addWidget(form)
    assert form.experimentList.count() == 1
    assert form.saveExperiments()
    saved = savedExperiments(tmp_path / "default.sreg")
    assert [e['Name'] for e in saved] == ['Valid', 'Broken']
    assert saved[1]['NotRegistered'] == {'x': 1}


OTHER_SREG = """
- Name: Other
  Dummy:
    gain: 4.0
- Name: Broken
  NotRegistered:
"""


def experimentNames(gui):
    return [gui.experimentList.item(i).text() for i in range(gui.experimentList.count())]


def test_config_argument(qtbot, cleanRegistry, tmp_path, monkeypatch):
    pw.registerExperimentModule(Dummy)
    (tmp_path / "default.sreg").write_text(SREG)
    other = tmp_path / "other.sreg"
    other.write_text(OTHER_SREG)
    monkeypatch.setattr(QCoreApplication, 'arguments', lambda: ['main.py', '-platform', 'offscreen', '-c', str(other)])
    with mock.patch("pywisp.gui.QMessageBox.warning"):
        form = pw.MainGui()
    qtbot.addWidget(form)
    assert experimentNames(form) == ['Other']
    assert form._configFile == str(other)


def test_config_argument_without_path(cleanRegistry, tmp_path, monkeypatch, capsys):
    pw.registerExperimentModule(Dummy)
    (tmp_path / "default.sreg").write_text(SREG)
    monkeypatch.setattr(QCoreApplication, 'arguments', lambda: ['main.py', '-c'])
    # the program does not start, it says why
    with pytest.raises(SystemExit) as exitInfo:
        pw.MainGui()
    assert exitInfo.value.code == 2
    assert "argument -c/--config: expected one argument" in capsys.readouterr().err


def test_missing_config_argument(qtbot, cleanRegistry, tmp_path, monkeypatch):
    pw.registerExperimentModule(Dummy)
    (tmp_path / "default.sreg").write_text(SREG)
    monkeypatch.setattr(QCoreApplication, 'arguments', lambda: ['main.py', '--config', str(tmp_path / "x.sreg")])
    with mock.patch("pywisp.gui.QMessageBox.critical") as critical:
        form = pw.MainGui()
    qtbot.addWidget(form)
    critical.assert_called_once()
    assert experimentNames(form) == []


def test_missing_default_config_shows_no_dialog(qtbot, cleanRegistry):
    with mock.patch("pywisp.gui.QMessageBox") as box:
        form = pw.MainGui()
    qtbot.addWidget(form)
    assert not box.critical.called and not box.warning.called
    assert not form.actSaveExperiments.isEnabled()
    assert not form.actSaveExperimentsAs.isEnabled()


def test_open_experiments(gui, tmp_path):
    other = tmp_path / "other.sreg"
    other.write_text(OTHER_SREG)
    with mock.patch("pywisp.gui.QMessageBox.warning") as warning:
        assert gui.openExperiments(str(other))
    assert experimentNames(gui) == ['Other']
    assert gui.exp.getExperiment() == {'Name': 'Other', 'Dummy': {'gain': 4.0}}
    assert gui._configFile == str(other)
    assert gui.actSaveExperiments.isEnabled()
    # the skipped experiment is named, the details are in the log
    warning.assert_called_once()
    assert "Broken" in warning.call_args.args[2]


def test_open_menu_entry(gui, tmp_path, monkeypatch):
    other = tmp_path / "other.sreg"
    other.write_text("- Name: Other\n  Dummy:\n")
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(other), ''))
    gui.actOpenExperiments.trigger()
    assert experimentNames(gui) == ['Other']


def test_open_without_valid_experiment_keeps_the_old_ones(gui, tmp_path):
    broken = tmp_path / "broken.sreg"
    broken.write_text("- Name: Broken\n  NotRegistered:\n")
    with mock.patch("pywisp.gui.QMessageBox.critical") as critical:
        assert not gui.openExperiments(str(broken))
        assert not gui.openExperiments(str(tmp_path / "missing.sreg"))
    assert critical.call_count == 2
    assert experimentNames(gui) == ['First', 'Second']
    assert gui._configFile == str(tmp_path / "default.sreg")


def test_open_is_disabled_while_running(gui):
    assert gui.actOpenExperiments.isEnabled()
    startExperiment(gui)
    assert not gui.actOpenExperiments.isEnabled()
    gui.stopExperiment()
    assert gui.actOpenExperiments.isEnabled()


def test_save_stores_the_parameters(gui, tmp_path):
    gui.exp.setParameter('Dummy', 'gain', 3.0)
    assert gui.saveExperiments()
    saved = savedExperiments(tmp_path / "default.sreg")
    assert saved[0]['Dummy'] == {'gain': 3.0}
    # an unchanged default is not added
    gui.experimentDoubleClicked(gui.experimentList.item(1))
    assert gui.saveExperiments()
    assert savedExperiments(tmp_path / "default.sreg")[1]['Dummy'] is None
    gui.exp.setParameter('Dummy', 'gain', 5.0)
    assert gui.saveExperiments()
    assert savedExperiments(tmp_path / "default.sreg")[1]['Dummy'] == {'gain': 5.0}


def test_status_bar_shows_the_changed_config_file(gui, tmp_path):
    label = gui.configFileLabel
    assert label.text() == "default.sreg"
    assert label.toolTip() == str(tmp_path / "default.sreg")
    gui.exp.setParameter('Dummy', 'gain', 3.0)
    gui._updateConfigFileLabel()
    assert label.text() == "default.sreg*"
    # checking does not write the parameter back
    assert gui._experiments[0]['Dummy'] == {'gain': 2.0}
    assert gui.saveExperiments()
    assert label.text() == "default.sreg"
    gui.remotePanel.removeWidget(gui.remotePanel.widgets[0])
    gui._updateConfigFileLabel()
    assert label.text() == "default.sreg*"


def test_save_after_last_measurement_keeps_the_parameters(gui, tmp_path):
    startExperiment(gui)
    gui.stopExperiment()
    gui.loadLastMeas(gui.lastMeasList.topLevelItem(0))
    gui.exp.setParameter('Dummy', 'gain', 7.0)
    assert gui.saveExperiments()
    assert savedExperiments(tmp_path / "default.sreg")[0]['Dummy'] == {'gain': 2.0}


def test_save_experiments_as(gui, tmp_path, monkeypatch):
    target = tmp_path / "other"
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(target), ''))
    assert gui.saveExperimentsAs()
    assert savedExperiments(tmp_path / "other.sreg")[1]['Name'] == 'Second'
    assert gui._configFile == str(tmp_path / "other.sreg")
    # nothing to back up for a new file
    assert not (tmp_path / "other.sreg.bak").exists()

    # aborting the dialog saves nothing
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: ('', ''))
    assert not gui.saveExperimentsAs()


def test_save_failure_keeps_file(gui, tmp_path, caplog):
    configFile = tmp_path / "default.sreg"
    original = configFile.read_text()
    with mock.patch.object(pw.gui, 'dumpExperiments', side_effect=yaml.YAMLError("broken")):
        assert not gui.saveExperiments()
    assert "Cannot save experiments" in caplog.text
    assert configFile.read_text() == original
    assert not gui.saveExperiments(str(tmp_path / "missing" / "x.sreg"))
    assert [p.name for p in tmp_path.iterdir() if p.suffix == '.sreg'] == ['default.sreg']


def test_copy_remote_source(gui):
    gui.copyRemoteSource()
    text = QApplication.clipboard().text()
    assert text.startswith("  Remote:\n    Gain:\n")
    remote = yaml.safe_load(textwrap.dedent(text))['Remote']
    assert set(remote) == {'Gain', 'Go'}
    assert 'name' not in remote['Go']
    assert remote['Go']['position'] == [150, 60]


def test_frames_go_to_the_active_connection(gui):
    inst = mock.Mock()
    gui.connectionManager.connection = inst
    gui.connectionManager.heartbeat()
    gui.connectionManager.write({'id': 10, 'msg': b'x'})
    assert [c.args[0] for c in inst.writeData.call_args_list] == [{'id': 1, 'msg': b'\x02'}, {'id': 10, 'msg': b'x'}]
    gui.connectionManager.connection = None


def test_measurement_list(gui):
    startExperiment(gui)
    item = gui.lastMeasList.topLevelItem(0)
    measurement = item.data(0, Qt.ItemDataRole.UserRole)
    assert measurement is gui.measurements[0] and measurement.running
    assert item.text(0) == "First ~current~"
    assert gui.session.currentBuffers is measurement.dataPointBuffers

    gui.stopExperiment()
    assert not measurement.running
    assert item.text(0) == "First"

    startExperiment(gui)
    assert gui.lastMeasList.topLevelItem(1).text(0) == "First ~current~"
    gui.stopExperiment()


def test_running_measurement_does_not_depend_on_the_text(gui):
    startExperiment(gui)
    gui.lastMeasList.topLevelItem(0).setText(0, "renamed")
    with mock.patch.object(gui.exp, 'sendParameterExperiment') as send:
        gui.sendParameter()
    send.assert_called_once()
    gui.stopExperiment()
    # the measurement is finished although its text has changed
    assert not gui.measurements[0].running
    assert gui.lastMeasList.topLevelItem(0).text(0) == "First"


def test_parameters_only_go_to_the_shown_running_experiment(gui, caplog):
    startExperiment(gui)
    gui.stopExperiment()
    startExperiment(gui)
    # show the first, finished measurement while the second one runs
    gui._currentLastMeasItem = gui.lastMeasList.topLevelItem(0)
    with mock.patch.object(gui.exp, 'sendChangedParameterExperiment') as send:
        gui.sendChangedParameter()
    send.assert_not_called()
    assert "doesn't match current running Experiment 'First'" in caplog.text
    gui.stopExperiment()

    with mock.patch.object(gui.exp, 'sendParameterExperiment') as send:
        gui.sendParameter()
    send.assert_not_called()
    assert "No experiment is running" in caplog.text


def test_load_last_measurement(gui):
    startExperiment(gui)
    gui.updateData([frame(1000, 1.0)])
    gui.stopExperiment()

    # switch to the second experiment, then restore the measurement of the first one
    gui.experimentDoubleClicked(gui.experimentList.item(1))
    gui.loadLastMeas(gui.lastMeasList.topLevelItem(0))
    assert gui.exp.getExperiment()['Name'] == 'First'
    assert gui._currentMeasurement() is gui.measurements[0]
    assert list(gui.plotManager.currentBuffers()['x'].values) == [1.0]


def test_measurement_columns(gui):
    assert gui.lastMeasList.columnCount() == 3
    startExperiment(gui)
    gui.updateData([frame(1500, 1.0)])
    item = gui.lastMeasList.topLevelItem(0)
    assert item.text(2) == ""
    gui.stopExperiment()
    assert item.text(1).startswith(time.strftime("%Y-"))
    assert item.text(2) == "1.5 s"


def test_measurements_database_next_to_the_config(gui, tmp_path):
    assert gui.session.store is not None and (tmp_path / "measurements.db").is_file()


def test_measurement_is_stored(gui, qtbot, monkeypatch):
    startExperiment(gui)
    gui.updateData([frame(1000, 1.0)])
    gui.session._appendToStore()
    gui.updateData([frame(2000, 2.0)])
    gui.stopExperiment()
    # a crash while the second one runs, the database keeps what was written
    startExperiment(gui)

    restarted = pw.MainGui()
    qtbot.addWidget(restarted)
    first, second = restarted.measurements
    assert not first.loaded and first.number == 1 and first.stopTime is not None
    # the second one was still running when the gui closed
    assert restarted.lastMeasList.topLevelItem(1).text(0) == "First (aborted)"
    restarted.loadLastMeas(restarted.lastMeasList.topLevelItem(0))
    assert first.loaded and list(first.dataPointBuffers['x'].values) == [1.0, 2.0]
    assert list(restarted.plotManager.currentBuffers()['x'].values) == [1.0, 2.0]
    # the first gui still writes to the folder, the second one does not delete or store anything
    assert restarted.session.storeReadOnly
    menus = []
    monkeypatch.setattr(QMenu, 'exec', lambda menu, *args: menus.append(menu))
    item = restarted.lastMeasList.topLevelItem(0)
    restarted._lastMeasContextMenu(restarted.lastMeasList.visualItemRect(item).center())
    assert not menus[0].actions()[1].isEnabled()
    # the numbering continues
    startExperiment(restarted)
    assert restarted.measurements[-1].number == 3 and restarted.measurements[-1].storeId is None
    restarted.stopExperiment()
    assert len(gui.session.store.list()) == 2


def test_running_measurement_is_written_periodically(gui):
    startExperiment(gui)
    gui.updateData([frame(1000, 1.0)])
    gui.session._appendToStore()
    stored = gui.session.store.list()[0]
    assert stored.lastTime == 1.0 and stored.stopTime is None
    gui.session.store.load(stored)
    assert list(stored.dataPointBuffers['x'].values) == [1.0]
    gui.stopExperiment()


def test_delete_measurement(gui, monkeypatch):
    startExperiment(gui)
    gui.stopExperiment()
    startExperiment(gui)
    gui.stopExperiment()
    gui.loadLastMeas(gui.lastMeasList.topLevelItem(0))
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.No)
    assert not gui.deleteLastMeas([gui.lastMeasList.topLevelItem(0)])
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    assert gui.deleteLastMeas([gui.lastMeasList.topLevelItem(0)])
    assert [m.number for m in gui.measurements] == [2] and gui.lastMeasList.topLevelItemCount() == 1
    assert [m.number for m in gui.session.store.list()] == [2]
    # the deleted measurement was shown
    assert gui._currentMeasurement() is None


def test_running_measurement_cannot_be_deleted(gui, monkeypatch):
    startExperiment(gui)
    menus = []
    item = gui.lastMeasList.topLevelItem(0)
    monkeypatch.setattr(QMenu, 'exec', lambda menu, *args: menus.append(menu))
    gui._lastMeasContextMenu(gui.lastMeasList.visualItemRect(item).center())
    # the right-clicked item gets selected
    assert item.isSelected()
    assert [a.text() for a in menus[0].actions()] == ["Load", "Delete"]
    assert not menus[0].actions()[1].isEnabled()
    assert not gui.deleteLastMeas([item])
    assert not gui.session.deleteMeasurement(gui.measurements[0])
    gui.stopExperiment()
    gui._lastMeasContextMenu(gui.lastMeasList.visualItemRect(item).center())
    assert menus[1].actions()[1].isEnabled()


def test_delete_selected_measurements_with_key(gui, qtbot, monkeypatch):
    for _ in range(3):
        startExperiment(gui)
        gui.stopExperiment()
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    gui.lastMeasList.topLevelItem(0).setSelected(True)
    gui.lastMeasList.topLevelItem(2).setSelected(True)
    gui.show()
    gui.activateWindow()
    gui.lastMeasList.setFocus()
    qtbot.waitUntil(gui.lastMeasList.hasFocus)
    qtbot.keyClick(gui.lastMeasList, Qt.Key.Key_Delete)
    assert [m.number for m in gui.measurements] == [2] and gui.lastMeasList.topLevelItemCount() == 1


def test_store_errors_do_not_stop_the_run(gui, monkeypatch, caplog):
    def broken(*args):
        raise sqlite3.OperationalError("disk full")
    monkeypatch.setattr(gui.session.store, 'append', broken)
    startExperiment(gui)
    gui.updateData([frame(1000, 1.0)])
    gui.session._appendToStore()
    gui.session._appendToStore()
    assert caplog.text.count("disk full") == 1
    gui.stopExperiment()
    assert not gui.measurements[0].running


def test_second_instance_opens_the_store_read_only(cleanRegistry, tmp_path, caplog):
    first = pw.Session()
    assert first.openStore(str(tmp_path)) and not first.storeReadOnly
    measurement = Measurement(1, {'Name': 'A'}, ['x'])
    first.store.create(measurement)
    measurement.finish()
    first.store.finish(measurement)

    second = pw.Session()
    assert second.openStore(str(tmp_path)) and second.storeReadOnly
    assert f"pid {os.getpid()}" in caplog.text
    stub, = second.measurements
    assert second.loadMeasurement(stub)
    assert not second.deleteMeasurement(stub)
    assert not second._storeCall('create', Measurement(2, {'Name': 'B'}, ['x']))
    assert [m.number for m in first.store.list()] == [1]
    # the lock of a running instance is not taken over
    assert not second.takeOverStoreLock() and second.storeReadOnly
    second.closeStore()

    first.closeStore()
    third = pw.Session()
    assert third.openStore(str(tmp_path)) and not third.storeReadOnly
    third.closeStore()


def test_take_over_store_lock(plainGui, tmp_path, monkeypatch):
    plainGui.session.closeStore()
    # a lock left over by an instance whose pid is in use again (here: this process)
    lockPath = tmp_path / "measurements.db.lock"
    other = QLockFile(str(lockPath))
    assert other.tryLock(0)
    content = lockPath.read_bytes()
    other.unlock()
    lockPath.write_bytes(content)
    plainGui._storeDir = None
    # the user ignores the warning
    plainGui._openStore()
    assert plainGui.session.storeReadOnly and plainGui.session.storeLockOwner[0] == os.getpid()
    startExperiment(plainGui)
    plainGui.stopExperiment()

    def clickTakeOver(box):
        assert str(os.getpid()) in box.text()
        next(b for b in box.buttons() if b.text() == "Take over lock").click()
    monkeypatch.setattr(QMessageBox, 'exec', clickTakeOver)
    assert plainGui._askStoreTakeOver()
    assert not plainGui.session.storeReadOnly
    # the measurement recorded meanwhile is stored now
    assert [m.number for m in plainGui.session.store.list()] == [1]


def test_take_over_store_lock_fails(plainGui, monkeypatch):
    plainGui.session.storeReadOnly, plainGui.session.storeLockOwner = True, (1, "host", "app")
    monkeypatch.setattr(plainGui.session, 'takeOverStoreLock', lambda: False)
    monkeypatch.setattr(QMessageBox, 'exec',
                        lambda box: next(b for b in box.buttons() if b.text() == "Take over lock").click())
    with mock.patch("pywisp.gui.QMessageBox.warning") as warning:
        assert not plainGui._askStoreTakeOver()
    warning.assert_called_once()


def test_unwritable_store_folder(cleanRegistry, tmp_path, caplog):
    session = pw.Session()
    assert not session.openStore(str(tmp_path / "missing"))
    assert session.store is None and "Measurements are not stored" in caplog.text


def test_multi_button_sets_all_targets(gui):
    config = {'name': 'Stop', 'widgetType': 'MultiButton', 'shortcut': '',
              'targets': [{'Module': 'Dummy', 'Parameter': 'gain', 'value': '0'}]}
    gui.remotePanel.addWidget(config)
    button = remoteWidget(gui, MovableMultiButton)
    slider = remoteWidget(gui, MovableSlider)
    assert slider.value == 2.0

    with mock.patch.object(gui, 'sendChangedParameter') as send:
        gui.actSendParameter.setEnabled(True)
        button.click()
    assert gui.exp.getExperiment()['Dummy']['gain'] == '0'
    # the sliders of the parameter follow and everything is sent at once
    assert slider.value == 0
    send.assert_called_once()
    assert button.getData()['targets'] == config['targets']


def test_log_from_worker_thread(gui, qtbot):
    """ records of other threads are appended to the log box in the gui thread """
    import threading
    appended = []
    origAppend = gui.logBox.append
    gui.logBox.append = lambda msg: (appended.append(threading.current_thread()), origAppend(msg))

    worker = threading.Thread(target=lambda: logging.getLogger("Worker").warning("from the worker"))
    worker.start()
    worker.join()
    qtbot.waitUntil(lambda: "from the worker" in gui.logBox.toPlainText(), timeout=2000)
    assert appended == [threading.main_thread()]


@pytest.fixture
def customWidget():
    """ a widget type registered by an application, it sends twice the configured value """
    from pywisp.widgets.remote import REMOTE_WIDGETS

    class Doubler(MovablePushButton):
        widgetType = 'Doubler'

        def updates(self):
            return [(self.module, self.parameter, 2 * float(self.valueOn))]

    pw.registerRemoteWidget(Doubler)
    yield Doubler
    del REMOTE_WIDGETS['Doubler']


def test_custom_widget_type(gui, customWidget):
    exp = {'Name': 'Custom', 'Dummy': {'gain': 1.0},
           'Remote': {'Twice': {'widgetType': 'Doubler', 'Module': 'Dummy', 'Parameter': 'gain', 'valueOn': '3'}}}
    valid = pw.config.validateExperiments([exp], {'Dummy': Dummy}, {})
    assert valid and 'Twice' in valid[0]['Remote']

    gui.remotePanel.addWidget(dict(valid[0]['Remote']['Twice'], name='Twice'))
    widget = remoteWidget(gui, customWidget)
    widget.click()
    assert gui.exp.getExperiment()['Dummy']['gain'] == 6.0


def test_switch_sends_both_values(gui):
    gui.remotePanel.addWidget({'name': 'Sw', 'widgetType': 'Switch', 'Module': 'Dummy', 'Parameter': 'gain',
                         'valueOn': '5', 'valueOff': '0', 'shortcut': ''})
    switch = remoteWidget(gui, MovableSwitch)
    slider = remoteWidget(gui, MovableSlider)
    switch.click()
    assert gui.exp.getExperiment()['Dummy']['gain'] == '5'
    assert switch.text() == 'Sw\n0'
    assert slider.value == 5
    switch.click()
    assert gui.exp.getExperiment()['Dummy']['gain'] == '0'
    assert switch.text() == 'Sw\n5'


def test_push_button_reset_value(gui):
    button = remoteWidget(gui, MovablePushButton)
    button.valueReset = '0.5'
    with mock.patch.object(gui.exp, 'updateSendParameter') as updateSend:
        button.click()
    # the value is sent, afterwards the reset value is set without sending it
    assert gui.exp.getExperiment()['Dummy']['gain'] == '0.5'
    updateSend.assert_called_once_with('Dummy', 'gain', '0.5')


def treeItem(pm, name):
    return pm.dataPointTree.findItems(name, Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive)[0]


def test_plot_manager_shows_measurement(gui, qtbot):
    pm = gui.plotManager
    startExperiment(gui)
    gui.updateData([frame(1000, 1.0), frame(2000, 2.0)])
    tree = pm.dataPointTree
    assert [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())] == ['x']
    assert pm.currentPlot is None and tree.headerItem().text(0) == "Shown in: no plot"

    # without a plot, checking a data point creates one
    item = treeItem(pm, 'x')
    item.setCheckState(0, Qt.CheckState.Checked)
    assert list(pm.plotDocks) == ['plot_000'] and pm.currentPlot == 'plot_000'
    assert [d for d in gui.plotArea.tabifiedDockWidgets(gui.animationDock) if d not in pm.addTabDocks] \
        == [pm.plotDocks['plot_000']]
    assert tree.headerItem().text(0) == "Shown in: plot_000" and not item.icon(0).isNull()
    gui.updateDataPlots()
    x, y = pm.plotCharts['plot_000'].plotCurves['x'].getData()
    assert list(x) == [1.0, 2.0] and list(y) == [1.0, 2.0]
    gui.stopExperiment()
    # the tree was rebuilt when the parameters of the run were logged
    item = treeItem(pm, 'x')

    # a new plot is the current one, the checkboxes follow the current plot
    assert pm.addPlot() == 'plot_001'
    assert item.checkState(0) == Qt.CheckState.Unchecked and item.icon(0).isNull()
    pm.setCurrentPlot('plot_000')
    assert item.checkState(0) == Qt.CheckState.Checked
    item.setCheckState(0, Qt.CheckState.Unchecked)
    assert pm.plotCharts['plot_000'].plotCurves == {}

    # closing the current plot makes another one current
    pm.plotDocks['plot_000'].close()
    assert list(pm.plotDocks) == ['plot_001'] and pm.currentPlot == 'plot_001'
    with qtbot.waitSignal(pm.allPlotsClosed, timeout=2000):
        pm.closeAllPlots()
    assert pm.plotCharts == {} and pm.plotDocks == {} and pm.currentPlot is None


def test_curve_color_and_interpolation(gui, monkeypatch):
    from PyQt6.QtGui import QColor
    from pywisp.widgets import plotmanager
    pm = gui.plotManager
    startExperiment(gui)
    gui.updateData([frame(1000, 1.0)])
    gui.stopExperiment()
    item = treeItem(pm, 'x')

    # without a curve in the current plot there is nothing to change
    menu = pm._contextMenu(item)
    assert not menu.actions()[0].isEnabled() and not menu.actions()[1].isEnabled()

    item.setCheckState(0, Qt.CheckState.Checked)
    chart = pm.plotCharts[pm.currentPlot]
    monkeypatch.setattr(plotmanager.QColorDialog, 'getColor', lambda *args: QColor('#123456'))
    pm._contextMenu(item).actions()[0].trigger()
    assert chart.plotCurves['x'].opts['pen'].color().name() == '#123456'
    assert item.icon(0).pixmap(12).toImage().pixelColor(6, 6).name() == '#123456'

    def interpolations():
        return pm._contextMenu(item).actions()[1].menu().actions()

    assert [a.text() for a in interpolations() if a.isChecked()] == ['Linear']
    interpolations()[1].trigger()
    assert chart.curveStepMode('x') == 'left'
    assert [a.text() for a in interpolations() if a.isChecked()] == ['Zero-order hold']
    interpolations()[0].trigger()
    assert chart.curveStepMode('x') is None

    def downsamplings():
        return pm._contextMenu(item).actions()[2].menu().actions()

    assert [a.text() for a in downsamplings()] == ['Off', 'Subsample', 'Mean', 'Peak']
    downsamplings()[1].trigger()
    assert chart.curveDownsampling('x') == 'subsample'
    assert [a.text() for a in downsamplings() if a.isChecked()] == ['Subsample']
    downsamplings()[0].trigger()
    assert chart.curveDownsampling('x') == 'off'

    def ownAxis():
        return pm._contextMenu(item).actions()[3]

    assert ownAxis().isCheckable() and not ownAxis().isChecked()
    ownAxis().trigger()
    assert chart.hasOwnAxis('x') and list(chart.axisViews) == ['x']
    assert ownAxis().isChecked()
    ownAxis().trigger()
    assert not chart.hasOwnAxis('x') and chart.axisViews == {}


def test_curve_scale_menu(gui, monkeypatch):
    from pywisp.widgets import plotmanager
    pm = gui.plotManager
    startExperiment(gui)
    gui.updateData([frame(1000, 1.0)])
    gui.stopExperiment()
    item = treeItem(pm, 'x')
    assert not pm._contextMenu(item).actions()[4].isEnabled()

    item.setCheckState(0, Qt.CheckState.Checked)
    chart = pm.plotCharts[pm.currentPlot]
    raw = list(chart.buffers['x'].values)
    asked = []
    monkeypatch.setattr(plotmanager.QInputDialog, 'getDouble',
                        lambda *args: (asked.append(args[3]) or 10.0, True))
    pm._contextMenu(item).actions()[4].trigger()
    assert asked == [1.0] and chart.curveScale('x') == 10.0
    assert list(chart.plotCurves['x'].getData()[1]) == [10 * v for v in raw]
    assert list(chart.buffers['x'].values) == raw
    pm._contextMenu(item).actions()[4].trigger()
    assert asked == [1.0, 10.0]

    monkeypatch.setattr(plotmanager.QInputDialog, 'getDouble', lambda *args: (1.0, True))
    pm._contextMenu(item).actions()[4].trigger()
    assert list(chart.plotCurves['x'].getData()[1]) == raw


def test_chosen_curve_color_is_kept(gui):
    from PyQt6.QtGui import QColor
    from pywisp.buffer import DataPointBuffer
    from pywisp.widgets.plotchart import PlotChart
    chart = PlotChart('t', {})
    for name in 'abc':
        chart.addCurve(name, DataPointBuffer())
    chart.setCurveColor('c', '#123456')
    chart.removeCurve('a')
    # the other curves take the palette color of their new position, the chosen color stays
    assert chart.curveColor('b') == chart.settings.color(0)
    assert chart.curveColor('c') == QColor('#123456')
    assert chart.plotCurves['c'].opts['pen'].color() == QColor('#123456')
    # also when the curve is shown again
    chart.removeCurve('c')
    chart.addCurve('c', DataPointBuffer())
    assert chart.curveColor('c') == QColor('#123456')


def plotTabs(gui):
    """ the tab groups of the plot area: {tab titles: (tab bar, title of the shown tab)} """
    # Qt keeps tab bars of dissolved tab groups outside of the window
    return {tuple(bar.tabText(i) for i in range(bar.count())): (bar, bar.tabText(bar.currentIndex()))
            for bar in gui.plotArea.findChildren(QTabBar) if bar.isVisible() and bar.x() >= 0 and bar.count()}


def test_rename_plot_in_place(gui, qtbot):
    from PyQt6.QtWidgets import QLineEdit
    pm = gui.plotManager
    gui.show()
    pm.addPlot()
    pm.addPlot()
    qtbot.waitUntil(lambda: ('Animation', 'plot_000', 'plot_001', '+') in plotTabs(gui))
    bar, _ = plotTabs(gui)[('Animation', 'plot_000', 'plot_001', '+')]

    # a double click edits the title on the tab, enter applies it, the object name stays for the saved view
    qtbot.mouseDClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(1).center())
    edit = pm._titleEdit
    assert isinstance(edit, QLineEdit) and edit.parent() is bar and edit.text() == 'plot_000'
    assert edit.geometry() == bar.tabRect(1)
    edit.setText("Speed")
    qtbot.keyClick(edit, Qt.Key.Key_Return)
    dock = pm.plotDocks['plot_000']
    assert dock.windowTitle() == "Speed" and dock.objectName() == 'plot_000'
    assert pm.plotCharts['plot_000'].title == "Speed" and pm._titleEdit is None

    # escape keeps the title
    pm.editTitle(bar, 2)
    pm._titleEdit.setText("Other")
    qtbot.keyClick(pm._titleEdit, Qt.Key.Key_Escape)
    assert pm._titleEdit is None and pm.plotDocks['plot_001'].windowTitle() == 'plot_001'

    # titles are unique, the ones of "+" and the animation cannot be taken
    for title in ("Speed", "+", "Animation", " "):
        pm.renamePlot('plot_001', title)
        assert pm.plotDocks['plot_001'].windowTitle() == 'plot_001'
    # the animation is not renamed
    qtbot.mouseDClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(0).center())
    assert pm._titleEdit is None and gui.animationDock.windowTitle() == 'Animation'


def test_tab_context_menu_and_middle_click(gui, qtbot, monkeypatch):
    from PyQt6.QtGui import QContextMenuEvent
    from PyQt6.QtWidgets import QMenu
    pm = gui.plotManager
    gui.show()
    pm.addPlot()
    pm.addPlot()
    qtbot.waitUntil(lambda: ('Animation', 'plot_000', 'plot_001', '+') in plotTabs(gui))
    bar, _ = plotTabs(gui)[('Animation', 'plot_000', 'plot_001', '+')]
    shown = []
    monkeypatch.setattr(QMenu, 'exec', lambda menu, *args: shown.append([a.text() for a in menu.actions()]))

    def rightClick(index):
        pos = bar.tabRect(index).center()
        QApplication.sendEvent(bar, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, bar.mapToGlobal(pos)))

    # a plot tab can be renamed and closed, the animation and the "+" have no menu
    for index in range(bar.count()):
        rightClick(index)
    assert shown == [["&Rename", "&Close"]] * 2
    menu = pm._tabMenu(bar, 1)
    menu.actions()[0].trigger()
    assert pm._titleEdit.text() == 'plot_000'
    pm._finishTitleEdit(False)
    menu.actions()[1].trigger()
    assert list(pm.plotDocks) == ['plot_001']

    # the close buttons of the plot tabs and the middle button close them, the animation stays
    qtbot.waitUntil(lambda: ('Animation', 'plot_001', '+') in plotTabs(gui))
    side = QTabBar.ButtonPosition.RightSide
    assert [bar.tabButton(i, side) is not None for i in range(bar.count())] == [False, True, False]
    bar.tabButton(1, side).click()
    assert pm.plotDocks == {}
    pm.addPlot()
    qtbot.waitUntil(lambda: ('Animation', 'plot_000', '+') in plotTabs(gui))
    qtbot.mouseClick(bar, Qt.MouseButton.MiddleButton, pos=bar.tabRect(0).center())
    qtbot.mouseClick(bar, Qt.MouseButton.MiddleButton, pos=bar.tabRect(1).center())
    assert pm.plotDocks == {} and gui.animationDock.isVisible()

    # the middle button closes on release, exactly the clicked tab of several
    pm.addPlot()
    pm.addPlot()
    qtbot.waitUntil(lambda: ('Animation', 'plot_000', 'plot_001', '+') in plotTabs(gui))
    qtbot.mousePress(bar, Qt.MouseButton.MiddleButton, pos=bar.tabRect(1).center())
    assert list(pm.plotDocks) == ['plot_000', 'plot_001']
    qtbot.mouseRelease(bar, Qt.MouseButton.MiddleButton, pos=bar.tabRect(1).center())
    assert list(pm.plotDocks) == ['plot_001']


def test_no_menu_to_hide_docks(gui, qtbot):
    from PyQt6.QtGui import QContextMenuEvent
    from PyQt6.QtWidgets import QMenu
    gui.show()
    qtbot.waitExposed(gui)
    assert gui.createPopupMenu() is None
    # a right click on the title of a dock of the window or of the plot area
    for dock in (gui.logDock, gui.animationDock):
        pos = QPoint(5, 5)
        QApplication.sendEvent(dock, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, dock.mapToGlobal(pos)))
        QCoreApplication.processEvents()
        assert QApplication.activePopupWidget() is None
        assert not [m for m in gui.findChildren(QMenu) if m.isVisible()]


def test_plot_area_without_visualizer(plainGui, qtbot):
    from PyQt6.QtWidgets import QPushButton
    gui = plainGui
    pm = gui.plotManager
    gui.show()
    # neither an animation nor a choice of visualizers
    assert gui.visComboBox not in [gui.toolbarExp.widgetForAction(a) for a in gui.toolbarExp.actions()]
    assert gui.animationDock not in gui.plotArea.findChildren(QDockWidget) and not gui.animationDock.isVisible()
    # and no plot at the start, the plot area offers to add one like after closing all plots
    QCoreApplication.processEvents()
    assert not pm.plotDocks
    lone = next(filter(pm._inLayout, pm.addTabDocks))
    qtbot.waitUntil(lambda: not plotTabs(gui) and lone.isVisible())
    qtbot.mouseClick(lone.findChild(QPushButton), Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: plotTabs(gui).get(('plot_000', '+'), (None, None))[1] == 'plot_000')
    assert list(pm.plotDocks) == ['plot_000'] and pm.currentPlot == 'plot_000'
    assert not pm.plotDocks['plot_000'].features() & QDockWidget.DockWidgetFeature.DockWidgetFloatable

    pm.closeAllPlots()
    qtbot.waitUntil(lambda: not plotTabs(gui) and lone.isVisible())


def test_array_checked_before_its_elements_are_known(gui, monkeypatch):
    pm = gui.plotManager
    monkeypatch.setattr(gui.exp, 'getDataPoints', lambda: ['x', 'state'])
    monkeypatch.setattr(gui.exp, 'getDataPointElements', lambda: {})
    monkeypatch.setattr(gui.exp, 'handleFrame',
                        lambda f: {'Time': f[0], 'DataPoints': {'state': np.array(f[1:])}})
    startExperiment(gui)
    gui.updateDataPoints(['x', 'state'])
    # before the first frame the array has no elements and is checked like any data point
    treeItem(pm, 'state').setCheckState(0, Qt.CheckState.Checked)
    gui.updateData([(1000, 1.0, 10.0), (2000, 2.0, 20.0)])

    # its elements take its place, the curve of the whole array could not be drawn
    chart = pm.plotCharts['plot_000']
    assert set(chart.plotCurves) == {'state.1', 'state.2'}
    assert treeItem(pm, 'state').checkState(0) == Qt.CheckState.Checked
    gui.updateDataPlots()
    x, y = chart.plotCurves['state.2'].getData()
    assert list(x) == [1.0, 2.0] and list(y) == [10.0, 20.0]
    gui.stopExperiment()


@pytest.mark.parametrize('names', [None, ['pos', 'phi']])
def test_array_data_points(gui, monkeypatch, names):
    pm = gui.plotManager
    # without names the elements are called state.1 ..., given names come first
    e1, e2, e3 = (elementName('state', i, names) for i in range(3))
    monkeypatch.setattr(gui.exp, 'getDataPoints', lambda: ['x', 'state'])
    monkeypatch.setattr(gui.exp, 'getDataPointElements', lambda: {'state': names} if names else {})
    monkeypatch.setattr(gui.exp, 'handleFrame',
                        lambda f: {'Time': f[0], 'DataPoints': {'state': np.array(f[1:])}})
    gui.show()  # hidden plots are not updated
    startExperiment(gui)
    gui.updateData([(1000, 1.0, 10.0), (2000, 2.0, 20.0)])
    tree = pm.dataPointTree

    def children(item):
        return [item.child(i).text(0) for i in range(item.childCount())]

    assert [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())] == ['x', 'state', 'Parameters']
    assert children(tree.topLevelItem(0)) == []
    assert children(tree.topLevelItem(1)) == [e1, e2]

    # a single element is plotted over time
    tree.topLevelItem(1).child(1).setCheckState(0, Qt.CheckState.Checked)
    assert tree.topLevelItem(1).checkState(0) == Qt.CheckState.PartiallyChecked

    # a longer array adds elements, the expansion and the checks are kept
    tree.topLevelItem(1).setExpanded(True)
    gui.updateData([(3000, 3.0, 30.0, 300.0)])
    state = tree.topLevelItem(1)
    assert children(state) == [e1, e2, e3]
    assert state.isExpanded() and state.child(1).checkState(0) == Qt.CheckState.Checked
    gui.updateDataPlots()
    x, y = pm.plotCharts['plot_000'].plotCurves[e2].getData()
    assert list(x) == [1.0, 2.0, 3.0] and list(y) == [10.0, 20.0, 30.0]

    # the parent checks all of its elements
    state.setCheckState(0, Qt.CheckState.Checked)
    assert set(pm.plotCharts['plot_000'].plotCurves) == {e1, e2, e3}
    x, y = pm.plotCharts['plot_000'].plotCurves[e3].getData()
    # earlier frames did not contain this element
    assert list(x) == [1.0, 2.0, 3.0] and np.isnan(y[:2]).all() and y[2] == 300.0
    gui.stopExperiment()

    # a new run shows the elements once they arrive, the old measurement keeps its elements
    startExperiment(gui)
    assert children(tree.topLevelItem(1)) == []
    gui.stopExperiment()
    gui.loadLastMeas(gui.lastMeasList.topLevelItem(0))
    assert children(tree.topLevelItem(1)) == [e1, e2, e3]


def test_plot_manager_export_ends(gui, qtbot, tmp_path, monkeypatch):
    from pywisp.widgets.dialogs import ExportDialog
    from pywisp.widgets.fileselector import FileSelector
    pm = gui.plotManager
    startExperiment(gui)
    gui.updateData([frame(1000, 1.0)])
    gui.stopExperiment()
    monkeypatch.setattr(FileSelector, 'getSaveFileName', lambda self: str(tmp_path / "x.csv"))
    monkeypatch.setattr(ExportDialog, 'getDataPoints', staticmethod(lambda shown, parameters=(), parent=None: ([shown[0][0]], list(parameters))))
    with qtbot.waitSignal(pm.exportDone, timeout=60000) as blocker:
        gui.actExport.trigger()
    assert blocker.args == [True]
    assert pm.exporter is None
    assert gui.statusbarLabel.text() == "Export successful."
    assert (tmp_path / "x.csv").exists()


@pytest.mark.parametrize("payload, text", [
    (b"\x00", "missed the heartbeat"),
    (b"\x00\x00", "missed the heartbeat"),
    (b"\x00\x07", "the rig stopped the experiment (error code 7)"),
])
def test_missed_heartbeat_stops_but_keeps_the_connection(gui, qtbot, monkeypatch, payload, text):
    """ the rig reports the stop with a control frame, the second byte is the reason (0 or missing: heartbeat) """
    manager = gui.connectionManager
    # the socket of the dummy has no peer, sending would close the connection
    monkeypatch.setattr(DummyConnection, "writeData", lambda self, data: None)
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        connectRig(gui, qtbot)
    try:
        # the rig has answered, so only the missed heartbeat turns the light yellow
        manager.answered = True
        startExperiment(gui)
        assert gui.exp.runningExperiment
        with qtbot.waitSignal(gui.exp.rigStopped, timeout=0, raising=False) as stopped:
            manager.connection.receivedFrames.emit([pw.Frame(pw.CONTROL_FRAME_ID, payload)])
        assert stopped.args == [payload[1] if len(payload) > 1 else 0]
        assert not gui.exp.runningExperiment
        assert not gui.actStopExperiment.isEnabled() and gui.actStartExperiment.isEnabled()
        assert manager.state == manager.CONNECTED
        assert gui.connectionLedState == 'yellow' and text in gui.connectionLed.toolTip()
        # the heartbeat goes on, servers like the B&R example drop a silent client
        assert manager.heartbeatTimer.isActive()
        assert manager.heartbeatTimer.interval() == DummyConnection.heartbeatInterval
    finally:
        gui.disconnectRig()


def test_heartbeat_while_connected(gui, qtbot, monkeypatch):
    """ idle interval while connected, HeartbeatTime during a run, none when disconnected """
    manager = gui.connectionManager
    timer = manager.heartbeatTimer
    monkeypatch.setattr(DummyConnection, "writeData", lambda self, data: None)
    startExperiment(gui)
    gui.stopExperiment()
    assert not timer.isActive()
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        connectRig(gui, qtbot)
    try:
        assert timer.isActive() and timer.interval() == DummyConnection.heartbeatInterval == 500
        gui.config['HeartbeatTime'] = 100
        startExperiment(gui)
        assert timer.isActive() and timer.interval() == 100
        gui.stopExperiment()
        assert timer.isActive() and timer.interval() == 500
        # 0: no heartbeat during the run, the idle heartbeat comes back after it
        gui.config['HeartbeatTime'] = 0
        startExperiment(gui)
        assert not timer.isActive()
        gui.stopExperiment()
        assert timer.isActive() and timer.interval() == 500
    finally:
        gui.disconnectRig()
    assert not timer.isActive()


def test_connection_without_heartbeat(gui, qtbot, monkeypatch):
    """ a rig without heartbeat support gets none, neither while idle nor during a run with HeartbeatTime 0 """
    manager = gui.connectionManager
    monkeypatch.setattr(DummyConnection, "writeData", lambda self, data: None)
    monkeypatch.setattr(DummyConnection, "heartbeatInterval", 0)
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        connectRig(gui, qtbot)
    try:
        assert manager.state == manager.CONNECTED and not manager.heartbeatTimer.isActive()
        gui.config['HeartbeatTime'] = 0
        startExperiment(gui)
        assert not manager.heartbeatTimer.isActive()
        gui.stopExperiment()
        assert not manager.heartbeatTimer.isActive()
    finally:
        gui.disconnectRig()


def test_heartbeat_starts_with_the_connection(gui, qtbot):
    """ the heartbeat is sent while still waiting for the answer of the rig """
    manager = gui.connectionManager
    with mock.patch.object(DummyConnection, "_connect", return_value=True), \
            mock.patch.object(DummyConnection, "writeData") as writeData, \
            mock.patch.object(DummyConnection, "heartbeatInterval", 20):
        gui.connectRig()
        try:
            qtbot.waitUntil(lambda: pw.controlFrame(pw.Control.HEARTBEAT) in
                            [c.args[0] for c in writeData.call_args_list], timeout=2000)
            assert manager.state == manager.CONNECTING
        finally:
            gui.disconnectRig()


def refuseSession(self, frames):
    """ closes when the rig refuses the session, as a connection with connectFrames can """
    if any(f.id == 62 and f.payload[:1] == b"\x00" for f in frames):
        self.close()
        return []
    return frames


def test_refused_session_ends_the_connection(gui, qtbot, monkeypatch, caplog):
    """ a refusal in filterFrames while connecting is no answer of the rig, the connection was not established """
    manager = gui.connectionManager
    monkeypatch.setattr(DummyConnection, "writeData", lambda self, data: None)
    monkeypatch.setattr(DummyConnection, "filterFrames", refuseSession)
    lost = []
    manager.connectionLost.connect(lambda: lost.append(True))
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        gui.connectRig()
        # opened, waiting for the answer of the rig
        qtbot.waitUntil(manager._answerTimer.isActive, timeout=2000)
        assert manager.state == manager.CONNECTING
        with caplog.at_level(logging.WARNING):
            manager.connection._onFrames([pw.Frame(62, b"\x00")])
            qtbot.waitUntil(lambda: manager.state == manager.DISCONNECTED, timeout=2000)
    assert not manager.answered and not lost
    assert f"No connection for {manager.activeConnection} established" in caplog.text


def test_filter_frames(gui, caplog):
    conn = DummyConnection()
    got = []
    conn.receivedFrames.connect(got.append)
    conn.filterFrames = lambda frames: [f for f in frames if f.id != 3]
    conn._onFrames([pw.Frame(3, b""), pw.Frame(15, b"")])
    conn._onFrames([pw.Frame(3, b"")])
    assert [[f.id for f in fs] for fs in got] == [[15]]
    # a failing filter passes the frames on
    conn.filterFrames = lambda frames: 1 / 0
    conn._onFrames([pw.Frame(3, b"")])
    assert len(got) == 2 and "filterFrames failed" in caplog.text


def test_connection_manager_reports_lost_connections(gui, qtbot):
    manager = gui.connectionManager
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        connectRig(gui, qtbot)
    assert manager.state == manager.CONNECTED and gui.actDisconnect.isEnabled()

    startExperiment(gui)
    inst = manager.connection
    with qtbot.waitSignal(manager.connectionLost, timeout=2000):
        # e.g. the rig has closed the connection
        inst.close()
    assert manager.state == manager.DISCONNECTED
    assert not gui.actStopExperiment.isEnabled() and gui.actConnect.isEnabled()
    assert gui.connectionLedState == 'red'
    assert gui.connectionLed.toolTip() == "Not connected"
    assert manager.connection is None


START = pw.controlFrame(pw.Control.START)


def rigStatus(gui, **kwargs):
    """ a status frame of the rig, see tests/test_status.py """
    gui.connectionManager._onFrames([statusFrame(**kwargs)])


def rigCell(gui):
    """ text and background color of the rig value of the setting gain """
    model = gui.targetView.targetModel
    index = model.index(0, 2, model.index(0, 0))
    brush = model.data(index, Qt.ItemDataRole.BackgroundRole)
    return model.data(index), brush.color() if brush is not None else None


@pytest.fixture
def sent(gui):
    """ the frames sent by the experiment """
    frames = []
    gui.exp.sendData.connect(frames.append)
    return frames


def startConfirmed(gui, sent):
    """ start with a rig supporting syncs, which confirms the parameters and the start """
    rigStatus(gui, sync=(0, 0, 0))
    startExperiment(gui)
    rigStatus(gui, sync=(gui.session._startSyncId, *pw.frameCrc(sent)))
    rigStatus(gui, running=True, seq=1, sync=(gui.connectionManager._syncId, 0, 0))
    assert gui.session._startConfirmed


def test_start_waits_for_the_sync(gui, sent):
    green = pw.ExperimentView.RIG_COLORS[True]
    red = pw.ExperimentView.RIG_COLORS[False]
    rigStatus(gui, sync=(0, 0, 0))
    assert rigCell(gui) == ("", red)
    startExperiment(gui)
    assert sent == [{'id': 10, 'msg': struct.pack('<d', 2.0)}]
    assert gui.session._startSyncId is not None and gui.measurements == []
    assert gui.actStopExperiment.isEnabled()

    rigStatus(gui, sync=(gui.session._startSyncId, *pw.frameCrc(sent)))
    assert sent[-1] == START
    assert gui.exp.runningExperiment and gui.session.runningMeasurement is gui.measurements[-1]
    assert gui.measurements[-1].parameters == {'Dummy.gain': [(0.0, 2.0)]}
    assert gui.exp.rigSettings == {'Dummy': {'gain': 2.0}}
    assert rigCell(gui) == ("2.0", green)
    # the sync reset the counter of the rig, it reports no frames with the start
    rigStatus(gui, running=True, seq=1, sync=(gui.connectionManager._syncId, 0, 0))
    assert gui.session._startConfirmed
    gui.stopExperiment()


@pytest.mark.parametrize("confirm", [True, False])
def test_start_without_confirmed_parameters(gui, sent, qtbot, confirm):
    rigStatus(gui, sync=(0, 0, 0))
    gui.connectionManager.startTimeout = 100
    with mock.patch("pywisp.gui.QMessageBox.warning") as warning:
        startExperiment(gui)
        if confirm:
            # other parameters arrived
            rigStatus(gui, sync=(gui.session._startSyncId, 1, 0x123))
        else:
            qtbot.waitUntil(lambda: warning.called, timeout=2000)
    warning.assert_called_once()
    assert "not confirmed" in warning.call_args.args[2]
    assert START not in sent
    assert gui.measurements == [] and not gui.exp.runningExperiment
    assert not gui.actStopExperiment.isEnabled()
    assert "not confirmed" in gui._commError


def test_silent_sync_rig_does_not_start(gui, sent, qtbot, monkeypatch):
    """ a rig with sync support that stopped answering is not started unchecked, nothing shows as confirmed """
    rigStatus(gui, sync=(0, 0, 0))
    monkeypatch.setattr(gui.connectionManager, 'statusTimeout', 0)
    gui.connectionManager.startTimeout = 100
    with mock.patch("pywisp.gui.QMessageBox.warning") as warning:
        startExperiment(gui)
        qtbot.waitUntil(lambda: warning.called, timeout=2000)
    assert START not in sent
    assert gui.measurements == [] and not gui.exp.runningExperiment
    assert not gui.exp.rigSettings


def test_rig_rejecting_a_parameter_does_not_start(gui, sent):
    """ the handler of the rig rejects a value, the rig does not count its frame and logs a warning """
    rigStatus(gui, sync=(0, 0, 0))
    with mock.patch("pywisp.gui.QMessageBox.warning") as warning:
        startExperiment(gui)
        syncId = gui.session._startSyncId
        params = [f for f in sent if f['id'] != pw.CONTROL_FRAME_ID]
        assert params
        rigStatus(gui, sync=(syncId, *pw.frameCrc(params[1:])))
    warning.assert_called_once()
    assert "not confirmed" in warning.call_args.args[2]
    assert START not in sent
    assert gui.measurements == [] and not gui.exp.runningExperiment
    assert not gui.exp.rigSettings


def test_rig_without_sync_starts_with_a_warning(gui, sent, caplog):
    rigStatus(gui)
    startExperiment(gui)
    assert sent[-1] == START
    assert "no sync support" in caplog.text
    # the sent values are logged, but not shown as confirmed
    assert gui.measurements[-1].parameters == {'Dummy.gain': [(0.0, 2.0)]}
    assert rigCell(gui) == ("", None)
    gui.stopExperiment()


def test_changed_parameters_are_logged_once_confirmed(gui, sent):
    green = pw.ExperimentView.RIG_COLORS[True]
    red = pw.ExperimentView.RIG_COLORS[False]
    startConfirmed(gui, sent)
    gui.updateData([frame(1500, 1.0)])
    gui.exp.setParameter('Dummy', 'gain', 3.0)
    assert rigCell(gui) == ("2.0", red)
    count = len(sent)
    gui.sendChangedParameter()
    syncId = gui.connectionManager._syncId
    # not confirmed yet
    assert gui.measurements[-1].parameters == {'Dummy.gain': [(0.0, 2.0)]}
    rigStatus(gui, running=True, seq=1, sync=(syncId, *pw.frameCrc(sent[count:])))
    assert gui.measurements[-1].parameters == {'Dummy.gain': [(0.0, 2.0), (1.5, 3.0)]}
    assert rigCell(gui) == ("3.0", green)
    gui.stopExperiment()


def test_rejected_parameter_during_the_run_keeps_running(gui, sent, caplog):
    """ e.g. a typo: the rig rejects the value and does not count it, nothing is sent again, the run goes on """
    red = pw.ExperimentView.RIG_COLORS[False]
    startConfirmed(gui, sent)
    gui.exp.setParameter('Dummy', 'gain', 3.0)
    count = len(sent)
    gui.sendChangedParameter()
    assert len(sent) == count + 1
    syncId = gui.connectionManager._syncId
    rigStatus(gui, running=True, seq=1, sync=(syncId, 0, 0))
    assert len(sent) == count + 1
    assert gui.exp.runningExperiment and gui.actStopExperiment.isEnabled()
    assert gui.measurements[-1].parameters == {'Dummy.gain': [(0.0, 2.0)]}
    assert rigCell(gui) == ("2.0", red)
    assert "the rig keeps its previous values" in caplog.text
    gui.stopExperiment()


def test_rig_warning_during_the_run_keeps_confirmed_parameters(gui, sent):
    """ during the run a warning (e.g. trajectory changed while running) does not decide, count and CRC do """
    startConfirmed(gui, sent)
    gui.exp.setParameter('Dummy', 'gain', 3.0)
    count = len(sent)
    gui.sendChangedParameter()
    syncId = gui.connectionManager._syncId
    gui.connectionManager._onFrames([pw.Frame(pw.LOG_FRAME_ID, bytes([2]) + b"trajectory changed during the run")])
    rigStatus(gui, running=True, seq=1, sync=(syncId, *pw.frameCrc(sent[count:])))
    assert gui.measurements[-1].parameters == {'Dummy.gain': [(0.0, 2.0), (0.0, 3.0)]}
    assert gui.exp.runningExperiment
    gui.stopExperiment()


def test_rig_values_are_cleared(gui, sent, qtbot):
    with mock.patch.object(DummyConnection, "_connect", return_value=True):
        connectRig(gui, qtbot)
    startConfirmed(gui, sent)
    gui.stopExperiment()
    # a restart of the rig loses the parameters
    rigStatus(gui, uptime=10, sync=(0, 0, 0))
    assert gui.exp.rigSettings is None
    gui.exp.confirmSettings({'Dummy': {'gain': 2.0}})
    gui.disconnectRig()
    assert gui.exp.rigSettings is None
    assert rigCell(gui) == ("", None)


def test_start_retry_keeps_one_measurement(gui, sent):
    rigStatus(gui, sync=(0, 0, 0))
    startExperiment(gui)
    rigStatus(gui, sync=(gui.session._startSyncId, *pw.frameCrc(sent)))
    assert len(gui.measurements) == 1
    # the rig reports other frames with the start, the start is tried again with a new sync
    rigStatus(gui, running=True, seq=1, count=3, crc=0x123, sync=(gui.connectionManager._syncId, 0, 0))
    assert gui.session._startRetried and gui.session._startSyncId is not None
    count = len(sent)
    rigStatus(gui, seq=1, sync=(gui.session._startSyncId, *pw.frameCrc(sent[count - 1:])))
    assert sent[-1] == START
    assert len(gui.measurements) == 1 and gui.lastMeasList.topLevelItemCount() == 1
    assert gui.session.runningMeasurement is gui.measurements[0] and gui.measurements[0].running
    gui.stopExperiment()
    # the dropped first start leaves nothing in the database
    assert [m.number for m in gui.session.store.list()] == [1]


def test_standard_dock_layout(gui):
    left, right, bottom = (Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea,
                           Qt.DockWidgetArea.BottomDockWidgetArea)
    # experiments and last measurements share a tab, the log spans the whole width at the bottom
    assert gui.tabifiedDockWidgets(gui.experimentDock) == [gui.lastMeasDock]
    assert [gui.dockWidgetArea(d) for d in (gui.experimentDock, gui.propertyDock, gui.remoteDock)] == [left] * 3
    assert gui.dockWidgetArea(gui.logDock) == bottom
    assert gui.corner(Qt.Corner.BottomLeftCorner) == gui.corner(Qt.Corner.BottomRightCorner) == bottom
    # the data points right of the plot area, which has only the animation and the "+" after it
    assert gui.dockWidgetArea(gui.dataPointDock) == right
    assert gui.plotArea.dockWidgetArea(gui.animationDock) == left
    assert {d.objectName() for d in gui.plotArea.findChildren(QDockWidget) if not d.isHidden()} == {'Animation', '+'}


def test_standard_dock_sizes(gui, qtbot):
    gui.resize(1600, 1000)
    gui.show()
    qtbot.waitUntil(lambda: abs(gui.experimentDock.width() - 1600 * 2 // 9) < 20)
    assert gui.logDock.height() < 1000 // 10
    qtbot.waitUntil(lambda: abs(gui.dataPointDock.width() - 1600 // 6) < 20)


def test_dock_state_is_saved_as_default(gui, qtbot):
    left, right = Qt.DockWidgetArea.LeftDockWidgetArea, Qt.DockWidgetArea.RightDockWidgetArea
    gui.addDockWidget(right, gui.remoteDock)
    gui.saveDockState()
    gui.addDockWidget(left, gui.remoteDock)
    gui.loadStandardDockState()
    assert gui.dockWidgetArea(gui.remoteDock) == right

    # the saved view is restored after a restart, a reset removes it
    restarted = pw.MainGui()
    qtbot.addWidget(restarted)
    assert restarted.dockWidgetArea(restarted.remoteDock) == right
    restarted.resetDockState()
    assert not restarted._settings.contains("view/main_state")
    assert restarted.dockWidgetArea(restarted.remoteDock) == left
    assert restarted.tabifiedDockWidgets(restarted.experimentDock) == [restarted.lastMeasDock]


def test_broken_dock_state_falls_back_to_standard(gui, qtbot):
    from PyQt6.QtCore import QByteArray
    gui._settings.setValue("view/main_state", QByteArray(b"broken"))
    gui._settings.setValue("view/plot_state", QByteArray(b"broken"))
    # the view of older versions is removed
    gui._settings.setValue("view/dock_state", "{}")
    restarted = pw.MainGui()
    qtbot.addWidget(restarted)
    assert restarted.dockWidgetArea(restarted.remoteDock) == Qt.DockWidgetArea.LeftDockWidgetArea
    assert not restarted._settings.contains("view/dock_state")


def test_saved_view_places_new_plots(gui):
    pm = gui.plotManager
    name = pm.addPlot()
    gui.plotArea.addDockWidget(Qt.DockWidgetArea.TopDockWidgetArea, pm.plotDocks[name])
    gui.saveDockState()
    pm.closeAllPlots()
    gui.loadStandardDockState()

    # a plot that did not exist when the view was loaded takes its saved place once it is created
    assert pm.addPlot() == name
    assert gui.plotArea.dockWidgetArea(pm.plotDocks[name]) == Qt.DockWidgetArea.TopDockWidgetArea
    # others are tabbed with the current plot
    other = pm.addPlot()
    assert gui.plotArea.tabifiedDockWidgets(pm.plotDocks[name]) == [pm.plotDocks[other]]


@pytest.fixture
def visuGui(qtbot, cleanRegistry, tmp_path):
    """ with the visualizer selected in the experiment, like the generic example """
    pw.registerConnection(DummyConnection)
    pw.registerExperimentModule(Dummy)
    pw.registerVisualizer(DummyVisualizer)
    (tmp_path / "default.sreg").write_text("- Name: First\n  Dummy:\n  Visu:\n    DummyVisualizer:\n")
    form = pw.MainGui()
    qtbot.addWidget(form)
    assert isinstance(form.visualizer, DummyVisualizer)
    form.resize(1600, 1000)
    form.show()
    qtbot.waitExposed(form)
    return form


def test_add_tab_stays_last_with_a_visualizer(visuGui, qtbot):
    gui = visuGui
    qtbot.waitUntil(lambda: plotTabs(gui).get(('Animation', '+'), (None, None))[1] == 'Animation')
    for count in range(1, 4):
        (bar, _), = plotTabs(gui).values()
        qtbot.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(bar.count() - 1).center())
        expected = ('Animation',) + tuple(f'plot_{i:03d}' for i in range(count)) + ('+',)
        qtbot.waitUntil(lambda expected=expected: plotTabs(gui).get(expected, (None, None))[1] == expected[-2])


def test_add_tab_adds_to_its_own_group(visuGui, qtbot):
    gui = visuGui
    pm = gui.plotManager
    pm.addPlot()
    area = gui.plotArea
    area.removeDockWidget(pm.plotDocks['plot_000'])
    area.splitDockWidget(gui.animationDock, pm.plotDocks['plot_000'], Qt.Orientation.Horizontal)
    pm.plotDocks['plot_000'].show()
    qtbot.waitUntil(lambda: set(plotTabs(gui)) == {('Animation', '+'), ('plot_000', '+')})
    assert pm.currentPlot == 'plot_000'
    # the "+" of the animation's group, not the group of the current plot
    bar, _ = plotTabs(gui)[('Animation', '+')]
    qtbot.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(bar.count() - 1).center())
    qtbot.waitUntil(lambda: set(plotTabs(gui)) == {('Animation', 'plot_001', '+'), ('plot_000', '+')})


def drag(widget, start, globalTarget, dock):
    """
    drags with the left button held from the given point of the widget, like a user
    :return: `True` if the given dock floated during the drag
    """
    from PyQt6.QtGui import QMouseEvent

    def send(typ, receiver, globalPos, button, buttons):
        QApplication.sendEvent(receiver, QMouseEvent(typ, QPointF(receiver.mapFromGlobal(globalPos)),
                                                     QPointF(globalPos), button, buttons, Qt.KeyboardModifier.NoModifier))

    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    start = widget.mapToGlobal(start)
    floated = False
    # sent events do not update the buttons Qt reports as held, real ones do
    with mock.patch.object(QGuiApplication, 'mouseButtons', lambda: left):
        send(QEvent.Type.MouseButtonPress, widget, start, left, left)
        for k in range(1, 31):
            send(QEvent.Type.MouseMove, QWidget.mouseGrabber() or widget, start + (globalTarget - start) * k / 30,
                 none, left)
            QCoreApplication.processEvents()
            floated = floated or dock.isFloating()
        receiver = QWidget.mouseGrabber() or widget
    send(QEvent.Type.MouseButtonRelease, receiver, globalTarget, left, none)
    QCoreApplication.processEvents()
    return floated


def dragTitle(dock, globalTarget):
    """ drags the dock by its title bar """
    return drag(dock, QPoint(40, 8), globalTarget, dock)


def dragTab(gui, title, globalTarget):
    """ drags the tab with the given title """
    (bar, _), = [value for key, value in plotTabs(gui).items() if title in key]
    index = [bar.tabText(i) for i in range(bar.count())].index(title)
    return drag(bar, bar.tabRect(index).center(), globalTarget, gui.plotManager.plotDocks[title])


def test_tab_dragged_past_the_add_tab(visuGui, qtbot):
    gui = visuGui
    pm = gui.plotManager
    pm.addPlot()
    pm.addPlot()
    qtbot.waitUntil(lambda: ('Animation', 'plot_000', 'plot_001', '+') in plotTabs(gui))
    (bar, _), = plotTabs(gui).values()
    # the tabs are reordered while the tab is held, the "+" is placed after the release, this used to crash
    assert not dragTab(gui, 'plot_000', bar.mapToGlobal(QPoint(bar.tabRect(bar.count() - 1).right() + 200, 5)))
    qtbot.waitUntil(lambda: set(plotTabs(gui)) == {('Animation', 'plot_001', 'plot_000', '+')})
    assert pm._pressedBar is None


def test_tab_dragged_out_splits_the_plot_area(visuGui, qtbot):
    gui = visuGui
    pm = gui.plotManager
    area = gui.plotArea
    pm.addPlot()
    pm.addPlot()
    qtbot.waitUntil(lambda: ('Animation', 'plot_000', 'plot_001', '+') in plotTabs(gui))
    # the plot floats while it is dragged, only that tab, and is dropped beside the others with a "+" of its own
    dock = pm.plotDocks['plot_000']
    assert dragTab(gui, 'plot_000', area.mapToGlobal(QPoint(area.width() - 30, area.height() // 2)))
    qtbot.waitUntil(lambda: set(plotTabs(gui)) == {('Animation', 'plot_001', '+'), ('plot_000', '+')})
    assert not dock.isFloating() and dock.x() > gui.animationDock.x()
    assert not any(tab.isFloating() for tab in pm.addTabDocks)


def test_tab_dragged_out_gets_the_same_room(visuGui, qtbot):
    gui = visuGui
    pm = gui.plotManager
    area = gui.plotArea
    for _ in range(3):
        pm.addPlot()
    qtbot.waitUntil(lambda: ('Animation', 'plot_000', 'plot_001', 'plot_002', '+') in plotTabs(gui))
    # Qt would give the dropped tab the smallest size, the tab groups share the plot area instead
    assert dragTab(gui, 'plot_000', area.mapToGlobal(QPoint(area.width() - 30, area.height() // 2)))
    right = pm.plotDocks['plot_000']
    qtbot.waitUntil(lambda: abs(right.width() - area.width() / 2) < 0.1 * area.width())
    # the docks are animated (AnimatedDocks), a tab is not dragged while they move
    qtbot.wait(300)
    # dropped below it, both share its height
    r = right.geometry()
    assert dragTab(gui, 'plot_002', area.mapToGlobal(QPoint(r.center().x(), r.bottom() - 20)))
    qtbot.waitUntil(lambda: set(plotTabs(gui)) == {('Animation', 'plot_001', '+'), ('plot_000', '+'),
                                                   ('plot_002', '+')})
    below = pm.plotDocks['plot_002']
    qtbot.waitUntil(lambda: abs(right.height() - below.height()) < 0.1 * area.height())
    assert abs(right.width() - area.width() / 2) < 0.1 * area.width()


def test_tab_dragged_out_with_release_elsewhere(visuGui, qtbot):
    gui = visuGui
    pm = gui.plotManager
    area = gui.plotArea
    pm.addPlot()
    qtbot.waitUntil(lambda: ('Animation', 'plot_000', '+') in plotTabs(gui))
    # some platforms deliver the release of a tab dragged out to another widget, the bar stays pressed
    (bar, _), = plotTabs(gui).values()
    pm._pressedBar = bar
    dock = pm.plotDocks['plot_000']
    area.removeDockWidget(dock)
    area.splitDockWidget(gui.animationDock, dock, Qt.Orientation.Horizontal)
    dock.show()
    # the plot still gets its "+" once no button is held
    qtbot.waitUntil(lambda: set(plotTabs(gui)) == {('Animation', '+'), ('plot_000', '+')})
    assert pm._pressedBar is None


def test_dragged_plot_stays_in_the_plot_area(visuGui, qtbot):
    gui = visuGui
    pm = gui.plotManager
    pm.addPlot()
    pm.addPlot()
    qtbot.waitUntil(lambda: ('Animation', 'plot_000', 'plot_001', '+') in plotTabs(gui))
    windows = set(QApplication.topLevelWidgets())
    # the docks have no title bar, it would drag the whole tab group into a window of its own
    for dock in [gui.animationDock] + list(pm.plotDocks.values()) + pm.addTabDocks:
        bar = dock.titleBarWidget()
        assert bar is not None and type(bar) is QWidget and bar.sizeHint().height() <= 0
    area = gui.plotArea
    assert not dragTitle(pm.plotDocks['plot_001'], area.mapToGlobal(QPoint(area.width() - 20, area.height() // 2)))

    # a tab dropped outside of the plot area floats, it goes back at once
    dock = pm.plotDocks['plot_000']
    assert dragTab(gui, 'plot_000', gui.experimentList.mapToGlobal(QPoint(30, 30)))
    qtbot.waitUntil(lambda: not dock.isFloating() and area.dockWidgetArea(dock) != Qt.DockWidgetArea.NoDockWidgetArea)
    qtbot.waitUntil(lambda: [tabs[-1] for tabs in plotTabs(gui)] == ['+'] and 'plot_000' in next(iter(plotTabs(gui))))
    assert not any(tab.isFloating() for tab in pm.addTabDocks)
    assert {w for w in QApplication.topLevelWidgets() if w.isVisible()} <= windows


def test_add_tab_after_the_last_tab(gui, qtbot):
    pm = gui.plotManager
    gui.resize(1600, 1000)
    gui.show()
    qtbot.waitUntil(lambda: plotTabs(gui).get(('Animation', '+'), (None, None))[1] == 'Animation')
    for expected in (('Animation', 'plot_000', '+'), ('Animation', 'plot_000', 'plot_001', '+')):
        (bar, _), = plotTabs(gui).values()
        qtbot.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(bar.count() - 1).center())
        # the new plot is shown and the current one, the "+" stays the last tab
        qtbot.waitUntil(lambda expected=expected: plotTabs(gui).get(expected, (None, None))[1] == expected[-2])
        assert pm.currentPlot == expected[-2]

    # a plot moved beside the others has its own "+"
    plot = pm.plotDocks['plot_001']
    gui.plotArea.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, plot)
    qtbot.waitUntil(lambda: set(plotTabs(gui)) == {('Animation', 'plot_000', '+'), ('plot_001', '+')})
    # a tab dropped after the "+" moves it to the end again, the dissolved group needs no "+" anymore
    plus = next(tab for tab in gui.plotArea.tabifiedDockWidgets(gui.animationDock) if tab in pm.addTabDocks)
    # Qt 6.12 keeps a dock tabbed that is in the layout already
    gui.plotArea.removeDockWidget(plot)
    gui.plotArea.tabifyDockWidget(plus, plot)
    plot.show()
    qtbot.waitUntil(lambda: set(plotTabs(gui)) == {('Animation', 'plot_000', 'plot_001', '+')})
    assert sum(map(pm._inLayout, pm.addTabDocks)) == 1

    # the standard view shows the plots as tabs next to the animation
    gui.plotArea.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, plot)
    gui.resetDockState()
    qtbot.waitUntil(lambda: set(plotTabs(gui)) == {('Animation', 'plot_000', 'plot_001', '+')})


def test_hidden_plots_and_visualizer_are_skipped(gui, qtbot):
    calls = []

    class CountingVisualizer:
        def update(self, dataPoints):
            calls.append(1)
    gui.visualizer = CountingVisualizer()
    pm = gui.plotManager
    # without a running experiment there is no data, showing the animation does not update it
    gui.show()
    gui.animationDock.raise_()
    QCoreApplication.processEvents()
    assert calls == [] and gui.visualizer is not None
    gui.session.currentBuffers = {}
    pm.addPlot()
    pm.addPlot()
    gui.show()
    qtbot.waitExposed(gui)
    first, second = (pm.plotCharts[n] for n in ('plot_000', 'plot_001'))
    pm.plotDocks['plot_001'].raise_()
    QCoreApplication.processEvents()
    updated = []
    first.updateCurves = lambda buffers: updated.append('plot_000')
    second.updateCurves = lambda buffers: updated.append('plot_001')
    gui.updateDataPlots()
    # the animation is a tab behind the plots
    assert updated == ['plot_001'] and calls == []

    # a plot or the animation that is shown again catches up at once
    pm.plotDocks['plot_000'].raise_()
    QCoreApplication.processEvents()
    assert updated[-1] == 'plot_000'
    gui.animationDock.raise_()
    QCoreApplication.processEvents()
    assert len(calls) == 1
    gui.updateDataPlots()
    assert len(calls) == 2

    # the minimized animation is skipped, unless the frames are saved
    gui.showMinimized()
    QCoreApplication.processEvents()
    gui.updateDataPlots()
    assert len(calls) == 2
    gui.actSaveAnimation.blockSignals(True)
    gui.actSaveAnimation.setChecked(True)
    gui.updateDataPlots()
    assert len(calls) == 3


def test_moving_window_in_data_tab(gui):
    pm = gui.plotManager
    check, size = pm.movingWindowCheck, pm.movingWindowSize
    pm.closeAllPlots()
    QCoreApplication.processEvents()
    assert not check.isEnabled() and not size.isEnabled()

    firstName = pm.addPlot()
    first = pm.plotCharts[firstName]
    assert check.isEnabled() and check.isChecked() == first.movingWindowEnable
    size.setValue(17)
    assert first.movingWindowWidth == 17

    # each plot has its own window, the tab shows the one of the current plot
    secondName = pm.addPlot()
    second = pm.plotCharts[secondName]
    second.setMovingWindowWidth(5)
    pm.setCurrentPlot(secondName)
    assert size.value() == 5
    check.setChecked(False)
    assert not second.movingWindowEnable and not size.isEnabled() and first.movingWindowEnable
    pm.setCurrentPlot(firstName)
    assert size.value() == 17 and check.isChecked()

    # a change in the menu of the plot shows up in the tab
    first.setMovingWindowWidth(42)
    assert size.value() == 42


def test_many_plot_tabs_scroll(gui, qtbot):
    gui.resize(1200, 800)
    gui.show()
    qtbot.waitExposed(gui)
    for _ in range(30):
        gui.plotManager.addPlot()
    QCoreApplication.processEvents()
    bar = max((b for b in gui.plotArea.findChildren(QTabBar) if b.isVisible()), key=QTabBar.count)
    # the animation, the plots and the "+"
    assert bar.count() == 32
    # the tabs keep a readable width instead of shrinking to "pl...", the bar scrolls
    assert bar.usesScrollButtons()
    assert bar.tabRect(1).width() >= bar.fontMetrics().horizontalAdvance("plot_000")
    assert sum(bar.tabRect(i).width() for i in range(bar.count())) > bar.width()


def test_vtk_animation_renders_into_qt_widget(qtbot, cleanRegistry, tmp_path):
    vtk = pytest.importorskip("vtk")
    from PyQt6.QtGui import QWheelEvent

    class VtkVis(pw.VtkVisualizer):
        def __init__(self, renderer):
            super().__init__(renderer)
            source = vtk.vtkSphereSource()
            mapper = vtk.vtkPolyDataMapper()
            mapper.SetInputConnection(source.GetOutputPort())
            actor = vtk.vtkActor()
            actor.SetMapper(mapper)
            renderer.AddActor(actor)
            renderer.ResetCamera()

        def update(self, dataPoints):
            ...

        def saveIfChecked(self):
            ...

    pw.registerConnection(DummyConnection)
    pw.registerExperimentModule(Dummy)
    pw.registerVisualizer(VtkVis)
    (tmp_path / "default.sreg").write_text(SREG.replace("  Remote:\n", "  Visu: [VtkVis]\n  Remote:\n"))
    form = pw.MainGui()
    qtbot.addWidget(form)
    form.show()
    widget = form.vtkWidget
    assert isinstance(widget, pw.visualization.QVtkOpenGLWidget)
    # no native window of its own, it has to move with the tabs of the plot area, also without X11
    assert not widget.testAttribute(Qt.WidgetAttribute.WA_NativeWindow)
    qtbot.waitUntil(lambda: form.vtkRenderer.GetSize()[0] > 0)

    camera = form.vtkRenderer.GetActiveCamera()
    distance = camera.GetDistance()
    pos = QPointF(widget.width() / 2, widget.height() / 2)
    QApplication.sendEvent(widget, QWheelEvent(pos, widget.mapToGlobal(pos), QPoint(), QPoint(0, 120),
                                               Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                               Qt.ScrollPhase.NoScrollPhase, False))
    assert camera.GetDistance() < distance

    # switching the experiment keeps the widget (and its OpenGL context) and shows only the new renderer
    form.experimentDoubleClicked(form.experimentList.item(1))
    assert form.vtkWidget is widget and widget.parent() is form.animationFrame
    assert list(widget.GetRenderWindow().GetRenderers()) == [form.vtkRenderer]


def test_vtk_animation_saves_frames(qtbot, cleanRegistry, tmp_path, monkeypatch):
    vtk = pytest.importorskip("vtk")

    class VtkVis(pw.VtkVisualizer):
        def __init__(self, renderer):
            super().__init__(renderer)
            source = vtk.vtkSphereSource()
            mapper = vtk.vtkPolyDataMapper()
            mapper.SetInputConnection(source.GetOutputPort())
            actor = vtk.vtkActor()
            actor.SetMapper(mapper)
            renderer.AddActor(actor)
            renderer.ResetCamera()

        def update(self, dataPoints):
            self.saveIfChecked()

    pw.registerConnection(DummyConnection)
    pw.registerExperimentModule(Dummy)
    pw.registerVisualizer(VtkVis)
    (tmp_path / "default.sreg").write_text(SREG.replace("  Remote:\n", "  Visu: [VtkVis]\n  Remote:\n"))
    form = pw.MainGui()
    qtbot.addWidget(form)
    form.show()
    qtbot.waitUntil(lambda: form.vtkRenderer.GetSize()[0] > 0)
    assert form.visualizer.widget is form.vtkWidget
    form.optMenu.aboutToShow.emit()
    assert form.actSaveAnimation.isVisible()

    folder = tmp_path / "frames"
    folder.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(folder))
    form.actSaveAnimation.setChecked(True)
    form.visualizer.startAnimation()
    form.visualizer.update({})
    files = list(folder.iterdir())
    assert [f.name for f in files] == [form.visualizer.timeStamp + "0000.png"]
    # no OpenGL on the offscreen platform, test_vtk_animation_frame_content checks the content
    assert files[0].read_bytes()[:4] == b'\x89PNG'

    # the vtk widget stays in the layout for its OpenGL context, but not beside a matplotlib animation
    form.setVisualizer(DummyVisualizer)
    assert form.vtkWidget.isHidden()
    form.setVisualizer(VtkVis)
    assert not form.vtkWidget.isHidden()


VTK_RENDER_CHECK = """
import json, os, time
import numpy as np
import vtk
from PyQt6.QtCore import QSettings
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication
import pywisp as pw

QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, os.path.join(os.getcwd(), "settings"))


class MplVis(pw.MplVisualizer):
    def update(self, dataPoints):
        pass


class VtkVis(pw.VtkVisualizer):
    def __init__(self, renderer):
        super().__init__(renderer)
        source = vtk.vtkSphereSource()
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputConnection(source.GetOutputPort())
        actor = vtk.vtkActor()
        actor.SetMapper(mapper)
        actor.GetProperty().SetColor(1, 0, 0)
        actor.GetProperty().SetAmbient(1)
        actor.GetProperty().SetDiffuse(0)
        renderer.AddActor(actor)
        renderer.ResetCamera()

    def updateTheme(self):
        self.ren.SetBackground(0, 0, 1)

    def update(self, dataPoints):
        self.saveIfChecked()


def wait(cond, timeout=10):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end
        app.processEvents()
        time.sleep(0.01)


app = QApplication([])
pw.registerVisualizer(MplVis)
pw.registerVisualizer(VtkVis)
with open("default.sreg", "w") as f:
    f.write("- Name: Exp\\n  Visu: [MplVis, VtkVis]\\n")
form = pw.MainGui()
form.show()
# the first vtk visualizer in an already shown window, after the matplotlib one
wait(lambda: isinstance(form.visualizer, MplVis) and form.windowHandle().isExposed())
form.visComboBox.setCurrentIndex(form.visComboBox.findText("VtkVis"))
wait(lambda: form.vtkRenderer.GetSize()[0] > 0)
for _ in range(20):
    app.processEvents()
    time.sleep(0.01)
form.visualizer.framePath = os.getcwd()
form.visualizer.startAnimation()
form.visualizer.update({})
image = QImage(os.path.join(os.getcwd(), form.visualizer.timeStamp + "0000.png"))
image = image.convertToFormat(QImage.Format.Format_RGB888)
bits = image.constBits()
bits.setsize(image.sizeInBytes())
pixels = np.frombuffer(bits, np.uint8).reshape(image.height(), image.bytesPerLine())[:, :3 * image.width()]
pixels = pixels.reshape(image.height(), image.width(), 3)
print(json.dumps([pixels[2, 2].tolist(), pixels[image.height() // 2, image.width() // 2].tolist()]))
"""


def test_vtk_animation_frame_content(tmp_path):
    """ the saved frame shows the scene, also for the first vtk visualizer after a matplotlib one """
    pytest.importorskip("vtk")
    if shutil.which("xvfb-run") is None:
        pytest.skip("needs xvfb-run: Qt has no OpenGL on the offscreen platform the other tests use")
    env = dict(os.environ, QT_QPA_PLATFORM="xcb")
    res = subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 1400x900x24", sys.executable, "-c", VTK_RENDER_CHECK],
                         cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    corner, center = json.loads(res.stdout.splitlines()[-1])
    # background and sphere in their colors, not an empty or garbage picture
    assert corner == [0, 0, 255]
    assert center == [255, 0, 0]


def test_reset_camera_only_for_vtk_animation(gui, qtbot):
    gui.optMenu.aboutToShow.emit()
    assert not gui.actResetCamera.isVisible()

    gui.visualizer = mock.Mock(spec=pw.VtkVisualizer)
    gui.vtkWidget = mock.Mock()
    gui.optMenu.aboutToShow.emit()
    assert gui.actResetCamera.isVisible()
    gui.actResetCamera.trigger()
    gui.visualizer.resetCamera.assert_called_once()
    gui.vtkWidget.update.assert_called_once()


class FrameVisualizer(pw.MplVisualizer):
    """ records the frames instead of writing them """
    def __init__(self, qWidget, qLayout):
        super().__init__(qWidget, qLayout)
        self.saved = []

    def update(self, dataPoints):
        self.saveIfChecked()

    def saveFrame(self, fileName):
        self.saved.append(fileName)


class OldVisualizer(pw.MplVisualizer):
    """ overrides saveIfChecked like visualizers of the old api """
    def update(self, dataPoints):
        self.saveIfChecked()

    def saveIfChecked(self):
        pass


def test_save_animation_only_for_visualizers_saving_frames(gui):
    gui.setVisualizer(OldVisualizer)
    assert not gui.actSaveAnimation.isVisible()
    gui.setVisualizer(FrameVisualizer)
    assert gui.actSaveAnimation.isVisible()
    # a disabled visualizer saves nothing
    gui.visualizer = None
    gui.optMenu.aboutToShow.emit()
    assert not gui.actSaveAnimation.isVisible()


def test_save_animation_into_chosen_folder(gui, tmp_path, monkeypatch):
    folder = tmp_path / "frames"
    folder.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(folder))
    gui.setVisualizer(FrameVisualizer)
    gui.actSaveAnimation.setChecked(True)
    gui.visualizer.startAnimation()
    gui.visualizer.update({})
    gui.visualizer.update({})
    stamp = gui.visualizer.timeStamp
    assert gui.visualizer.saved == [str(folder / f"{stamp}0000.png"), str(folder / f"{stamp}0001.png")]

    # a new visualizer instance keeps saving into the folder
    gui.setVisualizer(FrameVisualizer)
    assert gui.actSaveAnimation.isChecked() and gui.visualizer.framePath == str(folder)
    # a visualizer without saveFrame stops saving
    gui.setVisualizer(OldVisualizer)
    assert not gui.actSaveAnimation.isChecked() and gui.visualizer.framePath is None

    # unchecking stops saving
    gui.setVisualizer(FrameVisualizer)
    gui.actSaveAnimation.setChecked(True)
    gui.actSaveAnimation.setChecked(False)
    gui.visualizer.update({})
    assert gui.visualizer.saved == [] and gui.visualizer.framePath is None


def test_save_animation_cancelled(gui, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: "")
    gui.setVisualizer(FrameVisualizer)
    gui.actSaveAnimation.setChecked(True)
    assert not gui.actSaveAnimation.isChecked()
    assert gui.visualizer.framePath is None


def test_no_directory_without_saving(gui, tmp_path):
    class SavingVisualizer(pw.MplVisualizer):
        def update(self, dataPoints):
            self.draw()
            self.saveIfChecked()

    before = sorted(tmp_path.iterdir())
    gui.setVisualizer(SavingVisualizer)
    gui.visualizer.startAnimation()
    gui.visualizer.update({})
    assert sorted(tmp_path.iterdir()) == before


def test_add_tab_appends_at_the_end_of_its_group(visuGui, qtbot):
    gui = visuGui
    pm = gui.plotManager
    pm.addPlot()
    pm.addPlot()
    qtbot.waitUntil(lambda: ('Animation', 'plot_000', 'plot_001', '+') in plotTabs(gui))
    pm.setCurrentPlot('plot_000')
    bar, _ = plotTabs(gui)[('Animation', 'plot_000', 'plot_001', '+')]
    qtbot.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(bar.count() - 1).center())
    qtbot.waitUntil(lambda: ('Animation', 'plot_000', 'plot_001', 'plot_002', '+') in plotTabs(gui))


def test_add_button_adds_to_its_own_group(visuGui, qtbot):
    gui = visuGui
    pm = gui.plotManager
    pm.addPlot()
    area = gui.plotArea
    area.removeDockWidget(pm.plotDocks['plot_000'])
    area.splitDockWidget(gui.animationDock, pm.plotDocks['plot_000'], Qt.Orientation.Horizontal)
    pm.plotDocks['plot_000'].show()
    qtbot.waitUntil(lambda: set(plotTabs(gui)) == {('Animation', '+'), ('plot_000', '+')})
    # the group of the current plot is a different one than the one of the button
    addDock = next(d for d in pm.addTabDocks if gui.animationDock in area.tabifiedDockWidgets(d))
    addDock.widget().findChild(QPushButton).click()
    qtbot.waitUntil(lambda: set(plotTabs(gui)) == {('Animation', 'plot_001', '+'), ('plot_000', '+')})


def test_parameters_are_plotted(gui, sent, tmp_path):
    gui.show()  # hidden plots are not updated
    pm = gui.plotManager
    tree = pm.dataPointTree
    startConfirmed(gui, sent)
    gui.updateData([frame(1000, 1.0), frame(2000, 2.0)])
    gui.updateDataPlots()
    # the confirmed parameters follow the data points, grouped by module
    assert [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())] == ['x', 'Parameters']
    module = tree.topLevelItem(1).child(0)
    assert module.text(0) == 'Dummy' and [module.child(i).text(0) for i in range(module.childCount())] \
        == ['Dummy.gain']

    item = treeItem(pm, 'Dummy.gain')
    item.setCheckState(0, Qt.CheckState.Checked)
    chart = pm.plotCharts[pm.currentPlot]
    x, y = chart.plotCurves['Dummy.gain'].getData()
    assert list(x) == [0.0, 2.0] and list(y) == [2.0, 2.0]
    assert pm._contextMenu(item).actions()[0].isEnabled()

    # a change confirmed during the run is shown with the next update as a step
    gui.exp.setParameter('Dummy', 'gain', 3.0)
    count = len(sent)
    gui.sendChangedParameter()
    rigStatus(gui, running=True, seq=1, sync=(gui.connectionManager._syncId, *pw.frameCrc(sent[count:])))
    gui.updateData([frame(3000, 3.0)])
    gui.updateDataPlots()
    x, y = chart.plotCurves['Dummy.gain'].getData()
    assert list(x) == [0.0, 2.0, 2.0, 3.0] and list(y) == [2.0, 2.0, 3.0, 3.0]
    gui.stopExperiment()

    chart.saveImage(str(tmp_path / "params.png"))
    assert (tmp_path / "params.png").stat().st_size > 0
    # shown again with the measurement from the list of measurements
    pm.closeAllPlots()
    gui.loadLastMeas(gui.lastMeasList.topLevelItem(0))
    treeItem(pm, 'Dummy.gain').setCheckState(0, Qt.CheckState.Checked)
    x, y = pm.plotCharts[pm.currentPlot].plotCurves['Dummy.gain'].getData()
    assert list(x) == [0.0, 2.0, 2.0, 3.0] and list(y) == [2.0, 2.0, 3.0, 3.0]


def test_help_menu_and_export_in_experiment_menu(gui, monkeypatch):
    from pywisp.gui import DOCS_URL
    menus = {act.text(): act.menu() for act in gui.menuBar().actions()}
    assert menus["&Experiment"].actions()[-1] is gui.actExport
    assert menus["&Experiment"].actions()[-2].isSeparator()
    helpActions = menus["&Help"].actions()
    assert [act.text() for act in helpActions] == ["&Help", "", "&About PyWisp"]
    opened = []
    monkeypatch.setattr("pywisp.gui.QDesktopServices.openUrl", lambda url: opened.append(url.toString()))
    helpActions[0].trigger()
    assert opened == [DOCS_URL]
