"""
Dialogs for settings and the configuration of remote widgets.
"""
import importlib.metadata
import platform
import re

from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR, Qt, QRegularExpression
from PyQt6.QtGui import QGuiApplication, QIcon, QIntValidator, QKeySequence, QPixmap, QRegularExpressionValidator
import serial.tools.list_ports
from PyQt6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLayout, \
    QLineEdit, QMessageBox, QPushButton, QSizePolicy, QStackedWidget, QTabWidget, QTreeWidget, QTreeWidgetItem, \
    QVBoxLayout, QWidget

from ..connection import SerialConnection, SocketConnection
from ..utils import getResource
from .remote import REMOTE_WIDGETS

__all__ = ["AboutDialog", "ConnectionSettingsDialog", "DataIntDialog", "DataTcpIpDialog", "ExportDialog", "RemoteWidgetEdit", "ShortcutCreator"]


IP_RANGE = "(?:[0-1]?[0-9]?[0-9]|2[0-4][0-9]|25[0-5])"
IP_REGEX = "^" + "\\.".join([IP_RANGE] * 4) + "$"


class DataIntDialog(QDialog):
    """
    Qt Dialog handler for integer settings with a min and max value
    """

    def __init__(self, **kwargs):
        parent = kwargs.get("parent")
        super(DataIntDialog, self).__init__(parent)

        self.minValue = kwargs.get("min", 1)
        self.maxValue = kwargs.get("max", 1000)
        self.currentValue = kwargs.get("current", 0)
        self.unit = kwargs.get("unit", "")
        self.title = kwargs.get("title", "pywisp")

        self.setWindowTitle(self.title)

        mainLayout = QVBoxLayout(self)
        labelLayout = QHBoxLayout()
        inputLayout = QHBoxLayout()

        minLabel = QLabel(self)
        minLabel.setText(f"min. value: {self.minValue}")
        labelLayout.addWidget(minLabel)
        maxLabel = QLabel(self)
        maxLabel.setText(f"max. value: {self.maxValue}")
        labelLayout.addWidget(maxLabel)
        mainLayout.addLayout(labelLayout)

        self.data = QLineEdit(self)
        self.data.setText(str(self.currentValue))

        self.data.setValidator(QIntValidator(self.minValue, self.maxValue, self))

        inputLayout.addWidget(self.data)

        if not self.unit == "":
            unitLabel = QLabel(self)
            unitLabel.setText(self.unit)
            inputLayout.addWidget(unitLabel)

        mainLayout.addLayout(inputLayout)

        # OK and Cancel buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            Qt.Orientation.Horizontal, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        mainLayout.addWidget(buttons)

        resPath = getResource("icon.svg")
        self.icon = QIcon(resPath)
        self.setWindowIcon(self.icon)

    def _getData(self):
        return self.data.text()

    @staticmethod
    def getData(**kwargs):
        dialog = DataIntDialog(**kwargs)
        result = dialog.exec()
        data = dialog._getData()

        return data, result == QDialog.DialogCode.Accepted

class ExportDialog(QDialog):
    """
    Selection of the data points to export, array data points have a checkable child per element.
    The logged parameters are below the node "Parameters" (checked by default), one node per module, as in the data
    point tree. The checkbox "All" checks or unchecks everything.

    :param shown: data points as ``[(name, [element names])]``
    :param parameters: names of the logged parameters (``'Module.setting'``)
    """

    def __init__(self, shown, parameters=(), parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export")
        self.setWindowIcon(QIcon(getResource("icon.svg")))
        self.resize(450, 500)
        layout = QHBoxLayout(self)

        self.tree = QTreeWidget(self)
        self.tree.setHeaderLabels(["DataPoint"])
        for name, elements in shown:
            item = self._addItem(self.tree, name)
            for element in elements:
                self._addItem(item, element)
        self.paramsItem = None
        if parameters:
            self.paramsItem = self._addItem(self.tree, "Parameters")
            modules = {}
            for name in parameters:
                module = name.partition('.')[0]
                if module not in modules:
                    modules[module] = self._addItem(self.paramsItem, module)
                self._addItem(modules[module], name)
            self.paramsItem.setCheckState(0, Qt.CheckState.Checked)
        self.tree.itemChanged.connect(self._updateAllCheckBox)
        layout.addWidget(self.tree)

        sideLayout = QVBoxLayout()
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            Qt.Orientation.Vertical, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        # a vertical button box stretches, which would push "All" down
        buttons.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        sideLayout.addWidget(buttons)
        self.allCheckBox = QCheckBox("All", self)
        self.allCheckBox.clicked.connect(lambda: self._checkAll())
        sideLayout.addWidget(self.allCheckBox)
        self._updateAllCheckBox()
        sideLayout.addStretch()
        layout.addLayout(sideLayout)

    @staticmethod
    def _addItem(parent, text):
        item = QTreeWidgetItem(parent, [text])
        # auto tristate: checking a parent checks its children, the parent shows their state
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
        item.setCheckState(0, Qt.CheckState.Unchecked)
        return item

    def _topLevelItems(self):
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def _checkAll(self):
        # a click checks all, unless all are checked, the partial state is never set by a click
        allChecked = all(item.checkState(0) == Qt.CheckState.Checked for item in self._topLevelItems())
        state = Qt.CheckState.Unchecked if allChecked else Qt.CheckState.Checked
        for item in self._topLevelItems():
            item.setCheckState(0, state)

    def _updateAllCheckBox(self):
        states = {item.checkState(0) for item in self._topLevelItems()}
        self.allCheckBox.setCheckState(states.pop() if len(states) == 1 else Qt.CheckState.PartiallyChecked)
        self.allCheckBox.setTristate(self.allCheckBox.checkState() == Qt.CheckState.PartiallyChecked)

    def checkedDataPoints(self):
        """ names of the checked buffers, the elements of an array data point or the data point itself """
        names = []
        for item in self._topLevelItems():
            if item is self.paramsItem:
                continue
            for it in [item.child(j) for j in range(item.childCount())] or [item]:
                if it.checkState(0) == Qt.CheckState.Checked:
                    names.append(it.text(0))
        return names

    def checkedParameters(self):
        """ names of the checked parameters """
        if self.paramsItem is None:
            return []
        return [param.text(0) for module in [self.paramsItem.child(i) for i in range(self.paramsItem.childCount())]
                for param in [module.child(j) for j in range(module.childCount())]
                if param.checkState(0) == Qt.CheckState.Checked]

    @staticmethod
    def getDataPoints(shown, parameters=(), parent=None):
        """ checked buffer names and checked parameter names, or `None` if cancelled """
        dialog = ExportDialog(shown, parameters, parent)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.checkedDataPoints(), dialog.checkedParameters()


class DataTcpIpDialog(QDialog):
    """
    Qt Dialog handler for tcp settings
    """

    def __init__(self, **kwargs):
        parent = kwargs.get('parent')
        super(DataTcpIpDialog, self).__init__(parent)

        self.ipValue = kwargs.get("ip", '127.0.0.1')
        self.portValue = kwargs.get("port", 0)

        ipValidator = QRegularExpressionValidator(QRegularExpression(IP_REGEX), self)

        mainLayout = QVBoxLayout(self)

        self.ipData = QLineEdit(self)
        self.ipData.setText(str(self.ipValue))
        self.ipData.setValidator(ipValidator)

        self.portData = QLineEdit(self)
        self.portData.setText(str(self.portValue))
        self.portData.setValidator(QIntValidator(0, 65535, self))

        horizontalLayout = QHBoxLayout()

        horizontalLayout.addWidget(self.ipData)
        horizontalLayout.addWidget(self.portData)
        mainLayout.addLayout(horizontalLayout)

        # OK and Cancel buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            Qt.Orientation.Horizontal, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        mainLayout.addWidget(buttons)

        resPath = getResource("icon.svg")
        self.icon = QIcon(resPath)
        self.setWindowIcon(self.icon)

    def _getData(self):
        return self.ipData.text(), self.portData.text()

    @staticmethod
    def getData(**kwargs):
        dialog = DataTcpIpDialog(**kwargs)
        result = dialog.exec()
        ipData, portData = dialog._getData()

        return ipData, portData, result == QDialog.DialogCode.Accepted


class ConnectionSettingsDialog(QDialog):
    """
    Edits the settings of the registered connections: the drop-down selects the connection, below it are its
    settings (ip and port of a socket, port and baud rate of a serial connection).
    :meth:`apply` writes the edited values of all connections to their `settings`.

    :param connections: registered connection classes by name
    :param current: name of the connection shown first
    """

    def __init__(self, connections, current=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Connection settings")
        self.setWindowIcon(QIcon(getResource("icon.svg")))
        self._connections = connections
        # input widgets by connection name
        self._fields = {}

        mainLayout = QVBoxLayout(self)
        #: selects the connection whose settings are shown
        self.connList = QComboBox(self)
        self.connList.addItems(list(connections))
        mainLayout.addWidget(self.connList)
        self.pages = QStackedWidget(self)
        mainLayout.addWidget(self.pages)
        for name, cls in connections.items():
            page = QWidget()
            layout = QFormLayout(page)
            if issubclass(cls, SocketConnection):
                ip = QLineEdit(str(cls.settings['ip']))
                ip.setValidator(QRegularExpressionValidator(QRegularExpression(IP_REGEX), ip))
                port = QLineEdit(str(cls.settings['port']))
                port.setValidator(QIntValidator(0, 65535, port))
                for field in (ip, port):
                    field.textChanged.connect(self._checkInput)
                layout.addRow("IP:", ip)
                layout.addRow("Port:", port)
                self._fields[name] = (ip, port)
            elif issubclass(cls, SerialConnection):
                port = QComboBox()
                # a device that is not plugged in yet can be typed
                port.setEditable(True)
                port.addItems([p.device for p in serial.tools.list_ports.comports()])
                port.setCurrentText(cls.settings['port'])
                baud = QComboBox()
                baud.addItems([str(b) for b in SerialConnection.supportedBaudrates])
                baud.setCurrentText(str(cls.settings['baud']))
                layout.addRow("Port:", port)
                layout.addRow("Baud rate:", baud)
                self._fields[name] = (port, baud)
            else:
                layout.addRow(QLabel("No settings"))
            self.pages.addWidget(page)
        self.connList.currentIndexChanged.connect(self.pages.setCurrentIndex)
        if current in connections:
            self.connList.setCurrentText(current)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            Qt.Orientation.Horizontal, self)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        mainLayout.addWidget(self.buttons)

    def _checkInput(self):
        """ OK is only possible if the ip addresses and ports of all sockets are valid """
        valid = all(f.hasAcceptableInput() for name, fields in self._fields.items()
                    if issubclass(self._connections[name], SocketConnection) for f in fields)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(valid)

    def apply(self):
        """ writes the edited values to the settings of the connection classes """
        for name, (first, second) in self._fields.items():
            settings = self._connections[name].settings
            if issubclass(self._connections[name], SocketConnection):
                settings['ip'] = first.text()
                settings['port'] = int(second.text())
            else:
                settings['port'] = first.currentText()
                settings['baud'] = int(second.currentText())


class RemoteWidgetEdit(QDialog):
    """
    Creates a dialog to add and edit remote widgets of different types.

    The settings of a widget type are added by the `editor` of its class in :data:`REMOTE_WIDGETS`
    using the `add...` methods of the dialog.
    """
    # floating point numbers
    numberRegex = "[-+]?[0-9]*\\.?[0-9]+([eE][-+]?[0-9]+)?"

    def __init__(self, editWidget=False, usedNames=(), **kwargs):
        parent = kwargs.get('parent')
        super(RemoteWidgetEdit, self).__init__(parent)
        # names of the other widgets, the name is the key of the widget in the experiment
        self.usedNames = set(usedNames)
        # config of the widget the fields are filled with
        self.initial = kwargs
        self.widgetType = kwargs.get('widgetType', 'PushButton')
        self.name = kwargs.get('name', 'New')
        self.shortcutGp = kwargs.get('shortcut-Gp')
        self.targets = [dict(t) for t in kwargs.get('targets') or []]

        self.curModule = kwargs.get('Module')
        self.curParameter = kwargs.get('Parameter')

        self.editWidget = editWidget

        self.targetLayout = None
        self.targetRows = []
        # reads the settings of the selected widget type, set by its editor
        self._readSettings = dict

        mainLayout = QFormLayout()

        self.nameText = QLineEdit(self.name)
        mainLayout.addRow(QLabel("Name"), self.nameText)
        self.nameText.mousePressEvent = lambda event: self.nameText.selectAll()

        self.typeList = QComboBox()
        self.typeList.addItems(list(REMOTE_WIDGETS))
        self.typeList.setCurrentText(self.widgetType)
        self.typeList.currentIndexChanged.connect(self.typeListChanged)
        self.typeList.setEnabled(not self.editWidget)
        mainLayout.addRow(QLabel("Widget type"), self.typeList)

        self.moduleList = QComboBox()
        self.paramList = QComboBox()
        self.modules = dict()
        exp = kwargs.get('exp') or {}
        for key, value in exp.items():
            self.modules[key] = [k for k, v in value.items()]

            self.moduleList.addItem(key)

        self.moduleList.currentIndexChanged.connect(self.moduleChanged)
        if self.curModule is None:
            self.moduleList.setCurrentIndex(0)
            self.moduleChanged()
        else:
            self.moduleList.setCurrentText(self.curModule)
            self.moduleChanged()

        if self.curParameter is not None:
            self.paramList.setCurrentText(self.curParameter)

        mainLayout.addRow(QLabel("Modules:"), self.moduleList)
        mainLayout.addRow(QLabel("Parameter:"), self.paramList)
        self.mainLayout = mainLayout

        self.settingsWidget = QWidget()
        self.settingsWidgetLayout = QFormLayout()
        self.settingsWidget.setLayout(self.settingsWidgetLayout)
        mainLayout.addRow(self.settingsWidget)

        self.typeListChanged()

        self.setLayout(mainLayout)

        # OK and Cancel buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            Qt.Orientation.Horizontal, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        mainLayout.addWidget(buttons)

        self.setWindowTitle("Add Remote Widget ...")
        resPath = getResource("icon.svg")
        self.icon = QIcon(resPath)
        self.setWindowIcon(self.icon)
        # the size follows the settings of the selected widget type
        mainLayout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

    def widgetClass(self):
        """ class of the selected widget type """
        return REMOTE_WIDGETS[self.typeList.currentText()]

    def typeListChanged(self):
        while self.settingsWidgetLayout.rowCount():
            self.settingsWidgetLayout.removeRow(0)
        self.targetRows = []

        cls = self.widgetClass()
        # widgets with targets have their own module and parameter for every target
        self.mainLayout.setRowVisible(self.moduleList, not cls.hasTargets)
        self.mainLayout.setRowVisible(self.paramList, not cls.hasTargets)
        self._readSettings = cls.editor(self)

    def addValueField(self, attr, label, key, default):
        """ adds a field for a number, stored as attribute `attr` and filled with the setting `key` """
        field = self.addTextField(attr, label, key, default)
        field.setValidator(QRegularExpressionValidator(QRegularExpression(self.numberRegex), self))
        field.mousePressEvent = lambda event: field.selectAll()
        return field

    def addTextField(self, attr, label, key, default):
        """ adds a text field, stored as attribute `attr` and filled with the setting `key` """
        field = QLineEdit(str(self.initial.get(key, default)))
        self.settingsWidgetLayout.addRow(QLabel(label), field)
        setattr(self, attr, field)
        return field

    def addShortcutField(self, attr, label, key):
        """ adds a field recording a shortcut, stored as attribute `attr` and filled with the setting `key` """
        field = ShortcutCreator()
        field.setText(str(self.initial.get(key, "")))
        self.settingsWidgetLayout.addRow(QLabel(label), field)
        setattr(self, attr, field)
        return field

    def addTargetList(self):
        """ adds the list of targets, each with module, parameter and value, see :meth:`readTargets` """
        targetWidget = QWidget()
        self.targetLayout = QVBoxLayout()
        self.targetLayout.setContentsMargins(0, 0, 0, 0)
        targetWidget.setLayout(self.targetLayout)
        self.settingsWidgetLayout.addRow(QLabel("Targets:"), targetWidget)
        for target in self.targets or [{}]:
            self.addTargetRow(**target)
        addButton = QPushButton("Add target")
        addButton.clicked.connect(lambda: self.addTargetRow())
        self.settingsWidgetLayout.addRow(None, addButton)

    def readTargets(self):
        return [{'Module': moduleList.currentText(),
                 'Parameter': paramList.currentText(),
                 'value': valueText.text()}
                for _, moduleList, paramList, valueText in self.targetRows]

    def addTargetRow(self, Module=None, Parameter=None, value=0.0):
        """
        Adds a row with module, parameter and value to the targets
        """
        row = QWidget()
        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        row.setLayout(layout)

        moduleList = QComboBox()
        moduleList.addItems(list(self.modules))
        paramList = QComboBox()

        def moduleChanged():
            paramList.clear()
            paramList.addItems(self.modules.get(moduleList.currentText(), []))

        moduleList.currentIndexChanged.connect(moduleChanged)
        if Module is not None:
            moduleList.setCurrentText(Module)
        moduleChanged()
        if Parameter is not None:
            paramList.setCurrentText(Parameter)

        valueText = QLineEdit(str(value))
        valueText.setValidator(QRegularExpressionValidator(QRegularExpression(self.numberRegex), self))
        valueText.setFixedWidth(80)
        removeButton = QPushButton("-")
        removeButton.setFixedWidth(30)

        layout.addWidget(moduleList)
        layout.addWidget(paramList)
        layout.addWidget(valueText)
        layout.addWidget(removeButton)

        entry = (row, moduleList, paramList, valueText)
        removeButton.clicked.connect(lambda: self.removeTargetRow(entry))
        self.targetRows.append(entry)
        self.targetLayout.addWidget(row)

    def removeTargetRow(self, entry):
        self.targetRows.remove(entry)
        self.targetLayout.removeWidget(entry[0])
        entry[0].deleteLater()

    def moduleChanged(self):
        self.paramList.clear()
        module = self.moduleList.currentText()

        for p in self.modules.get(module, []):
            self.paramList.addItem(p)

    def accept(self):
        name = self.nameText.text()
        if not name or name in self.usedNames:
            QMessageBox.warning(self, "Remote widget", f"The name '{name}' is empty or used by another widget.")
            return
        super().accept()

    def _getData(self):
        msg = dict()
        msg['name'] = self.nameText.text()
        msg['widgetType'] = self.typeList.currentText()
        if not self.widgetClass().hasTargets:
            msg['Module'] = self.moduleList.currentText()
            msg['Parameter'] = self.paramList.currentText()
        msg['shortcut-Gp'] = self.shortcutGp
        msg.update(self._readSettings())
        return msg

    @staticmethod
    def getData(exp=None, editWidget=False, usedNames=(), **kwargs):
        dialog = RemoteWidgetEdit(exp=exp, editWidget=editWidget, usedNames=usedNames, **kwargs)
        result = dialog.exec()
        msg = dialog._getData()
        dialog.widgetClass().completeConfig(msg, exp)

        return msg, result == QDialog.DialogCode.Accepted


class ShortcutCreator(QLineEdit):
    """
    Line edit that records the key pressed in it as shortcut. Backspace and Delete clear the shortcut.

    Escape and Space are recorded as well, e.g. Escape for an emergency stop, so Escape does not
    close the dialog while this field has the focus.
    """
    # keys that are no shortcut on their own
    modifierKeys = (Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_AltGr, Qt.Key.Key_Shift, Qt.Key.Key_Meta,
                    Qt.Key.Key_CapsLock)
    clearKeys = (Qt.Key.Key_Backspace, Qt.Key.Key_Delete)

    def __init__(self, parent=None):
        super(ShortcutCreator, self).__init__(parent)
        self.keySequence = None
        self.setPlaceholderText("press a key, Backspace clears")

    def keyPressEvent(self, event):
        key = event.key()
        if key in self.modifierKeys or key in self.clearKeys:
            self.setText('')
        else:
            self.keySequence = QKeySequence(key).toString()
            self.setText(self.keySequence)

    def getKeySequence(self):
        return self.keySequence

    def setText(self, text):
        self.keySequence = text
        super(ShortcutCreator, self).setText(text)


def _metadata():
    try:
        return importlib.metadata.metadata("pywisp")
    except importlib.metadata.PackageNotFoundError:
        # running from a source tree that is not installed
        return None


def aboutInfo():
    """ version and system information for :class:`AboutDialog` as ``[(label, value)]`` """
    from .. import TOOL_LIBS_VERSION, __version__
    try:
        system = platform.freedesktop_os_release()["PRETTY_NAME"]
    except (OSError, AttributeError, KeyError):
        system = platform.platform(terse=True)
    return [
        ("Version", __version__),
        ("tool-libs", TOOL_LIBS_VERSION),
        ("Python", platform.python_version()),
        ("Qt", QT_VERSION_STR),
        ("PyQt", PYQT_VERSION_STR),
        ("Operating system", system),
        ("Architecture", platform.machine()),
    ]


def libraryVersions():
    """ installed versions of the dependencies of pywisp as ``[(name, version)]`` """
    meta = _metadata()
    names = [re.split(r"[<>=!~;\[ ]", req)[0] for req in (meta.get_all("Requires-Dist") or [])
             if "extra ==" not in req] if meta else []
    versions = []
    for name in names:
        try:
            versions.append((name, importlib.metadata.version(name)))
        except importlib.metadata.PackageNotFoundError:
            versions.append((name, "not installed"))
    return versions


class AboutDialog(QDialog):
    """ About dialog with logo, version and system information, the libraries and the license """

    def __init__(self, parent=None):
        from .. import __version__
        super().__init__(parent)
        self.setWindowTitle("About PyWisp")
        self.setWindowIcon(QIcon(getResource("icon.svg")))
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget(self)
        layout.addWidget(self.tabs)

        about = QWidget()
        aboutLayout = QVBoxLayout(about)
        banner = QHBoxLayout()
        banner.addStretch()
        logo = QLabel()
        logo.setPixmap(QPixmap(getResource("icon128.png")))
        banner.addWidget(logo)
        title = QLabel(f"<span style='font-size:32pt; font-weight:bold'>PyWisp</span><br>version {__version__}")
        banner.addWidget(title)
        banner.addStretch()
        aboutLayout.addLayout(banner)
        meta = _metadata()
        authors = ", ".join(name.strip() for name in re.findall(r"([^,<]+?)\s*<", meta.get("Author-email") or "")) if meta else ""
        copyright = QLabel(f"PyWisp (C) {authors or 'UMIT TIROL'}")
        copyright.setAlignment(Qt.AlignmentFlag.AlignCenter)
        aboutLayout.addWidget(copyright)
        aboutLayout.addLayout(self._infoForm(aboutInfo()))
        copyButton = QPushButton("Copy to clipboard")
        copyButton.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.infoText()))
        aboutLayout.addWidget(copyButton, alignment=Qt.AlignmentFlag.AlignLeft)
        aboutLayout.addStretch()
        self.tabs.addTab(about, "About")

        libraries = QWidget()
        libLayout = QVBoxLayout(libraries)
        libLayout.addLayout(self._infoForm(libraryVersions()))
        libLayout.addStretch()
        self.tabs.addTab(libraries, "Libraries")

        license = QLabel(
            f"PyWisp is free software, licensed under the {(meta and meta.get('License-Expression')) or 'GPL-3.0-only'}"
            " license.<br><br>"
            "<a href='https://github.com/umit-iace/tool-pywisp/blob/master/LICENSE'>License text</a><br>"
            "<a href='https://www.gnu.org/licenses/gpl-3.0.html'>GNU General Public License v3.0</a>")
        license.setWordWrap(True)
        license.setOpenExternalLinks(True)
        license.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.tabs.addTab(license, "License")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok, self)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

    @staticmethod
    def _infoForm(rows):
        form = QFormLayout()
        for label, value in rows:
            field = QLabel(f"<b>{value}</b>")
            field.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(label, field)
        return form

    @staticmethod
    def infoText():
        """ the information of the About and Libraries tabs as text, e.g. for bug reports """
        return "\n".join(f"{label}: {value}" for label, value in aboutInfo() + libraryVersions())
