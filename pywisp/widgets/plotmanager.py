# -*- coding: utf-8 -*-
"""
The plots of the plot area and the data point tree that fills them, and the export of data points.
"""
import logging

from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QActionGroup, QColor, QGuiApplication, QIcon, QPixmap
from PyQt6.QtWidgets import QCheckBox, QColorDialog, QDockWidget, QHBoxLayout, QInputDialog, QLineEdit, \
    QMenu, QPushButton, QSpinBox, QTabBar, QTreeWidget, QTreeWidgetItem, QTreeWidgetItemIterator, QVBoxLayout, QWidget

from ..buffer import DataPointBuffer, ElementBuffer
from ..export import Exporter
from .common import TreeWidgetStyledItemDelegate
from .dialogs import ExportDialog
from .fileselector import FileSelector
from .plotchart import PlotChart

__all__ = ["PlotManager"]

# the selection of the tree is drawn by TreeWidgetStyledItemDelegate
TREE_STYLE_SHEET = """
    QTreeView {
        selection-background-color: transparent;
    }
    QTreeView::item:selected { }
    QTreeView::item:hover { }
    QTreeView::item:hover:selected { }
"""

#: title of the tab after the last tab of each tab group of the plot area that adds a plot
ADD_TAB = "+"
#: smallest width of a plot tab, more tabs than fit are scrolled
TAB_MIN_WIDTH = "6em"
#: interval in ms to check again whether a pressed tab was released
PLACE_RETRY_MS = 100

#: interpolation between the points of a curve, the value is the pyqtgraph step mode
INTERPOLATIONS = {"Linear": None, "Zero-order hold": "left"}
#: downsampling of the curve when it has more points than pixels, the value is the method of the chart
DOWNSAMPLINGS = {"Off": "off", "Subsample": "subsample", "Mean": "mean", "Peak": "peak"}


class PlotDock(QDockWidget):
    """ dock of a plot, the plot is deleted when the dock is closed """
    closed = pyqtSignal()

    def closeEvent(self, event):
        super().closeEvent(event)
        self.closed.emit()


class PlotManager(QWidget):
    """
    The data points of the experiment as a tree with checkboxes and the plots of the plot area.
    A checked data point is shown in the current plot, the plot that was shown or clicked last.
    """
    #: coordinates of the mouse in a plot
    coords = pyqtSignal(object)  # (x, y) or None
    #: the last plot has been closed
    allPlotsClosed = pyqtSignal()
    #: an export has ended, `True` if successful
    exportDone = pyqtSignal(bool)

    def __init__(self, plotArea, anchorDock, settings, currentMeasurement, dataPointNames, plotConfig, parent=None):
        """
        :param plotArea: main window the plot docks are added to, it holds only them and the anchor dock
        :param anchorDock: dock of the plot area the first plot is tabbed with (the animation) or `None`
        :param settings: :class:`pywisp.settings.Settings` with the plot colors
        :param currentMeasurement: function returning the measurement shown in the gui or `None`
        :param dataPointNames: function returning the names of the data points of the experiment
        :param plotConfig: function returning the config of new plots
        """
        super().__init__(parent)
        self._logger = logging.getLogger(self.__class__.__name__)
        self.plotArea = plotArea
        self.anchorDock = anchorDock
        self._settings = settings
        self._currentMeasurement = currentMeasurement
        self._dataPointNames = dataPointNames
        self._plotConfig = plotConfig
        # charts and docks by the object name of the dock, which stays when a plot is renamed
        self.plotCharts = {}
        self.plotDocks = {}
        self._lastBuffers = {}
        self.currentPlot = None
        self.exporter = None
        # names shown in the data point tree: [(name, [element names])]
        self._shownDataPoints = None
        # parameters shown in the data point tree, like the data points
        self._shownParameters = None
        # set while the tree is synchronized with the current plot, the changes are not user input
        self._syncing = False

        # data points, array data points have a child item per element
        self.dataPointTree = QTreeWidget()
        self.dataPointTree.setItemDelegate(TreeWidgetStyledItemDelegate(self.dataPointTree))
        self.dataPointTree.setStyleSheet(TREE_STYLE_SHEET)
        self.dataPointTree.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        self.dataPointTree.itemChanged.connect(self._onItemChanged)
        self.dataPointTree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.dataPointTree.customContextMenuRequested.connect(
            lambda pos: self._showContextMenu(self.dataPointTree.itemAt(pos),
                                              self.dataPointTree.viewport().mapToGlobal(pos)))

        # moving window of the current plot, it is often changed during a run, the plot menu has it too
        self.movingWindowCheck = QCheckBox("Moving window")
        self.movingWindowCheck.toggled.connect(
            lambda on: self.currentPlot and self.plotCharts[self.currentPlot].setEnableMovingWindow(on))
        self.movingWindowSize = QSpinBox()
        self.movingWindowSize.setRange(1, 10000)
        self.movingWindowSize.setSuffix(" s")
        # applied on enter, focus loss or the arrows, not on every typed digit
        self.movingWindowSize.setKeyboardTracking(False)
        self.movingWindowSize.valueChanged.connect(
            lambda value: self.currentPlot and self.plotCharts[self.currentPlot].setMovingWindowWidth(value))
        windowRow = QHBoxLayout()
        windowRow.setContentsMargins(4, 2, 4, 2)
        windowRow.addWidget(self.movingWindowCheck)
        windowRow.addStretch()
        windowRow.addWidget(self.movingWindowSize)

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.dataPointTree)
        layout.addLayout(windowRow)
        self.setLayout(layout)
        self._updateHeader()

        # the tab bars of the plot area are created by Qt when docks are tabbed, their mouse events are handled here
        self.plotArea.installEventFilter(self)
        # like JupyterLab, a "+" tab after the last tab of each tab group adds a plot, the tab itself is never shown.
        # Docks are the tabs, so these are docks too, placed again whenever the layout of the plot area changes
        self.addTabDocks = []
        self._placePending = False
        # field that edits the title of a tab in place and the object name of its plot
        self._titleEdit = None
        self._titleEditPlot = None
        # tab bar with a pressed tab, which may be dragged
        self._pressedBar = None
        # the pressed tab was released since the last placing, it may have been dragged to another tab group
        self._dragEnded = False
        # the plots of each tab group at the last placing
        self._groupLayout = None
        # tab bar and title of the tab pressed with the middle button, closed on release
        self._middlePressed = None
        self.placeAddTabs()

    def updateDataPoints(self, dataPointNames):
        """
        Shows the given data point names in the data point tree. The elements of array data
        points (the element buffers of the shown measurement) are added as children.
        The tree is only rebuilt if the names have changed.
        :param dataPointNames: list of data point names
        """
        self._updateTree(dataPointNames, self.currentBuffers())

    def _updateTree(self, dataPointNames, buffers):
        """
        Shows the data points and the plottable parameters of the shown measurement (below the node
        "Parameters", one node per module) in the tree, see :meth:`updateDataPoints`.
        :param buffers: buffers of the data points and parameters
        """
        if not dataPointNames:
            return

        def withElements(names):
            return [(name, [key for key, buf in buffers.items()
                            if isinstance(buf, ElementBuffer) and buf.parent is buffers.get(name)])
                    for name in names]

        measurement = self._currentMeasurement()
        shown = withElements(dataPointNames)
        parameters = withElements(name for name in (measurement.parameters if measurement else ()) if name in buffers)
        if (shown, parameters) == (self._shownDataPoints, self._shownParameters):
            return
        self._shownDataPoints, self._shownParameters = shown, parameters

        # an array data point checked before its elements were known is shown by its elements, the curve of
        # the whole array cannot be drawn
        for chart in self.plotCharts.values():
            for name, elements in shown + parameters:
                if elements and name in chart.plotCurves:
                    chart.removeCurve(name)
                    for element in elements:
                        if element not in chart.plotCurves:
                            chart.addCurve(element, buffers[element])

        tree = self.dataPointTree
        expanded = {item.text(0) for item in self._items() if item.isExpanded()}
        self._syncing = True
        tree.clear()
        for name, elements in shown:
            tree.addTopLevelItem(_curveItem(name, elements))
        if parameters:
            top = QTreeWidgetItem(["Parameters"])
            tree.addTopLevelItem(top)
        modules = {}
        for name, elements in parameters:
            module = name.partition('.')[0]
            if module not in modules:
                modules[module] = QTreeWidgetItem([module])
                top.addChild(modules[module])
            modules[module].addChild(_curveItem(name, elements))
        for item in self._items():
            item.setExpanded(item.text(0) in expanded)
        self._syncing = False
        self._syncTree()

    def _items(self):
        """ all items of the tree """
        iterator = QTreeWidgetItemIterator(self.dataPointTree)
        while iterator.value():
            yield iterator.value()
            iterator += 1

    def _leafItems(self):
        """ the items of the tree that stand for a curve: data points, parameters and the elements of arrays """
        return [item for item in self._items() if not item.childCount()]

    def _syncTree(self):
        """ checks the data points shown in the current plot and shows their colors """
        chart = self.plotCharts.get(self.currentPlot)
        self._syncing = True
        for item in self._leafItems():
            name = item.text(0)
            shown = chart is not None and name in chart.plotCurves
            item.setCheckState(0, Qt.CheckState.Checked if shown else Qt.CheckState.Unchecked)
            item.setIcon(0, _colorIcon(chart.curveColor(name)) if shown else QIcon())
        self._syncing = False

    def _onItemChanged(self, item, column):
        # a data point with elements is checked through them
        if self._syncing or item.childCount():
            return
        name = item.text(0)
        checked = item.checkState(0) == Qt.CheckState.Checked
        if self.currentPlot is None:
            if not checked:
                return
            self.addPlot()
        chart = self.plotCharts[self.currentPlot]
        if checked and name not in chart.plotCurves:
            # elements of an array data point may not have arrived yet, the curve gets their data later
            chart.addCurve(name, self.currentBuffers().get(name, DataPointBuffer()))
        elif not checked and name in chart.plotCurves:
            chart.removeCurve(name)
        self._syncTree()

    def _contextMenu(self, item):
        """ menu to change color, interpolation, downsampling and y axis of the curve of the item in the current plot """
        name = item.text(0)
        chart = self.plotCharts.get(self.currentPlot)
        shown = chart is not None and name in chart.plotCurves
        menu = QMenu(self)
        actColor = menu.addAction("&Color ...")
        actColor.setEnabled(shown)
        actColor.triggered.connect(lambda: self._chooseColor(chart, name))
        interpolationMenu = menu.addMenu("&Interpolation")
        interpolationMenu.setEnabled(shown)
        group = QActionGroup(interpolationMenu)
        for label, mode in INTERPOLATIONS.items():
            act = interpolationMenu.addAction(label)
            act.setCheckable(True)
            act.setChecked(shown and chart.curveStepMode(name) == mode)
            act.triggered.connect(lambda _, mode=mode: chart.setCurveStepMode(name, mode))
            group.addAction(act)
        downsamplingMenu = menu.addMenu("&Downsampling")
        downsamplingMenu.setEnabled(shown)
        group = QActionGroup(downsamplingMenu)
        for label, method in DOWNSAMPLINGS.items():
            act = downsamplingMenu.addAction(label)
            act.setCheckable(True)
            act.setChecked(shown and chart.curveDownsampling(name) == method)
            act.triggered.connect(lambda _, method=method: chart.setCurveDownsampling(name, method))
            group.addAction(act)
        actAxis = menu.addAction("Own &Y axis")
        actAxis.setCheckable(True)
        actAxis.setEnabled(shown)
        actAxis.setChecked(shown and chart.hasOwnAxis(name))
        actAxis.toggled.connect(lambda on: chart.setOwnAxis(name, on))
        actScale = menu.addAction("&Scale ...")
        actScale.setEnabled(shown)
        actScale.triggered.connect(lambda: self._chooseScale(chart, name))
        return menu

    def _showContextMenu(self, item, globalPos):
        # a data point with elements has no curve of its own
        if item is None or item.childCount():
            return
        self._contextMenu(item).exec(globalPos)

    def _chooseColor(self, chart, name):
        color = QColorDialog.getColor(chart.curveColor(name), self, f"Color of '{name}'")
        if color.isValid():
            chart.setCurveColor(name, color)
            self._syncTree()

    def _chooseScale(self, chart, name):
        scale, ok = QInputDialog.getDouble(self, f"Scale of '{name}'", "Factor:", chart.curveScale(name),
                                           -1e12, 1e12, 6)
        if ok:
            chart.setCurveScale(name, scale)
            self._syncTree()

    def _updateHeader(self):
        title = self.plotDocks[self.currentPlot].windowTitle() if self.currentPlot else "no plot"
        self.dataPointTree.setHeaderLabels([f"Shown in: {title}"])
        self._syncMovingWindow()

    def _syncMovingWindow(self):
        """ shows the moving window of the current plot """
        chart = self.plotCharts.get(self.currentPlot)
        for widget in (self.movingWindowCheck, self.movingWindowSize):
            widget.setEnabled(chart is not None)
            widget.blockSignals(True)
        if chart is not None:
            self.movingWindowCheck.setChecked(chart.movingWindowEnable)
            self.movingWindowSize.setValue(chart.movingWindowWidth)
            self.movingWindowSize.setEnabled(chart.movingWindowEnable)
        for widget in (self.movingWindowCheck, self.movingWindowSize):
            widget.blockSignals(False)

    def setCurrentPlot(self, name):
        """ makes the plot with the given object name the one the checked data points are shown in """
        if name == self.currentPlot or name not in self.plotCharts:
            return
        self.currentPlot = name
        self._updateHeader()
        self._syncTree()

    def addPlot(self, nextTo=None):
        """
        Adds an empty plot to the plot area, as a tab next to the given dock, otherwise at its saved place or
        next to the current plot, and makes it the current plot
        :return: object name of the plot
        """
        index = 0
        while f"plot_{index:03d}" in self.plotDocks:
            index += 1
        name = f"plot_{index:03d}"

        chart = PlotChart(name, self._plotConfig())
        chart.coords.connect(self.coords)
        chart.scene().sigMouseClicked.connect(lambda _: self.setCurrentPlot(name))
        dock = PlotDock(name, self.plotArea)
        dock.setObjectName(name)
        # not floatable, plots stay in the plot area
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable
                         | QDockWidget.DockWidgetFeature.DockWidgetMovable)
        # dragged by its tab only, like in JupyterLab, the title bar would drag the whole tab group into a window
        dock.setTitleBarWidget(QWidget())
        dock.setWidget(chart)
        dock.closed.connect(lambda: self._removePlot(name))
        dock.visibilityChanged.connect(lambda visible: visible and self.setCurrentPlot(name))
        # catch up on the updates skipped while the plot was hidden
        dock.visibilityChanged.connect(lambda visible: visible and chart.updateCurves(self._lastBuffers))
        self.plotCharts[name] = chart
        self.plotDocks[name] = dock
        chart.movingWindowChanged.connect(lambda: name == self.currentPlot and self._syncMovingWindow())

        if nextTo is not None:
            self.plotArea.tabifyDockWidget(nextTo, dock)
        elif not self.plotArea.restoreDockWidget(dock):
            # next to the current plot, the animation or the "+" of the empty plot area
            target = self.plotDocks.get(self.currentPlot) or self.anchorDock \
                or next(filter(self._inLayout, self.addTabDocks), None)
            if target is None:
                self.plotArea.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
            else:
                self.plotArea.tabifyDockWidget(target, dock)
        dock.show()
        dock.raise_()
        self.setCurrentPlot(name)
        self._schedulePlacing()
        return name

    def _contentDocks(self):
        """ the docks of the plot area besides the "+" tabs """
        return ([self.anchorDock] if self.anchorDock else []) + list(self.plotDocks.values())

    def _inLayout(self, dock):
        return self.plotArea.dockWidgetArea(dock) != Qt.DockWidgetArea.NoDockWidgetArea

    def _dockByTitle(self, title):
        return next((dock for dock in self._contentDocks() if dock.windowTitle() == title), None)

    def _plotByTitle(self, title):
        """ object name of the plot with the given title or `None` """
        return next((name for name, dock in self.plotDocks.items() if dock.windowTitle() == title), None)

    def _newAddTab(self):
        dock = QDockWidget(ADD_TAB, self.plotArea)
        # the first keeps the name of older versions
        dock.setObjectName(f"{ADD_TAB}{len(self.addTabDocks) or ''}")
        dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        dock.setTitleBarWidget(QWidget())
        # only shown in the empty plot area
        button = QPushButton("Add plot")
        # the new plot goes into the tab group of this "+"
        button.clicked.connect(lambda: self.addPlot(dock))
        page = QWidget()
        QVBoxLayout(page).addWidget(button, alignment=Qt.AlignmentFlag.AlignCenter)
        dock.setWidget(page)
        self.addTabDocks.append(dock)
        return dock

    def _tabAfter(self, dock, tab):
        """ moves the "+" tab after the given dock, the shown tab stays """
        group = [dock] + self.plotArea.tabifiedDockWidgets(dock)
        shown = group[0] if len(group) == 1 else next(
            (self._dockByTitle(bar.tabText(bar.currentIndex())) for bar in self._tabBars(group)), None)
        # Qt 6.12 ignores tabbing a dock that is in the layout already, e.g. to move it to the end of its group
        self.plotArea.removeDockWidget(tab)
        self.plotArea.tabifyDockWidget(dock, tab)
        tab.show()
        if shown is not None:
            shown.raise_()

    def _tabBars(self, group):
        """ the tab bars showing the given docks, Qt keeps the bars of dissolved tab groups """
        titles = sorted(d.windowTitle() for d in group)
        return [bar for bar in self.plotArea.findChildren(QTabBar)
                if sorted(bar.tabText(i) for i in range(bar.count())) == titles]

    def _schedulePlacing(self):
        if not self._placePending:
            self._placePending = True
            QTimer.singleShot(0, self.placeAddTabs)

    def placeAddTabs(self):
        """
        Keeps one "+" tab at the end of each tab group of the plot area, or a single "+" dock if the area is empty.
        Removes the close buttons Qt gives the "+" and the animation tabs.
        """
        self._placePending = False
        area = self.plotArea
        # QTabBar keeps the index of a pressed tab, which may be dragged, and a tab dragged out of its bar floats until
        # it is dropped. Changing the layout meanwhile crashes Qt, the release places the tabs
        if self._pressedBar is not None:
            if QGuiApplication.mouseButtons() & Qt.MouseButton.LeftButton:
                # retried, the release may not reach the pressed bar
                QTimer.singleShot(PLACE_RETRY_MS, self._schedulePlacing)
                return
            # the release went to another widget, e.g. while Qt dragged the tab out (seen on some platforms)
            self._pressedBar = None
            self._dragEnded = True
        # plots never stay a window of their own, e.g. a tab dropped outside of the plot area goes back
        for dock in self._contentDocks():
            if dock.isFloating():
                dock.setFloating(False)
        groups, seen = [], set()
        for dock in self._contentDocks():
            if dock not in seen:
                group = [dock] + area.tabifiedDockWidgets(dock)
                seen.update(group)
                groups.append(group)
        free, missing = list(self.addTabDocks), []
        for group in groups:
            tab = next((tab for tab in group if tab in free), None)
            if tab is None:
                missing.append(group)
            else:
                free.remove(tab)
        for group in missing:
            self._tabAfter(group[0], free.pop(0) if free else self._newAddTab())
        if not groups:
            lone = free.pop(0) if free else self._newAddTab()
            if not self._inLayout(lone):
                area.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, lone)
                lone.show()
        # e.g. of the tab groups of a restored view whose plots do not exist, or a second one in a group
        for tab in free:
            if self._inLayout(tab):
                area.removeDockWidget(tab)
        layout = {frozenset(dock for dock in group if dock not in self.addTabDocks) for group in groups}
        if self._dragEnded and self._groupLayout is not None and layout != self._groupLayout and len(groups) > 1:
            # Qt gives a tab dropped beside the others the smallest size, all tab groups get the same room instead
            size = area.width() + area.height()
            for orientation in (Qt.Orientation.Horizontal, Qt.Orientation.Vertical):
                area.resizeDocks([group[0] for group in groups], [size] * len(groups), orientation)
        self._groupLayout, self._dragEnded = layout, False

        for bar in area.findChildren(QTabBar):
            # connected here, connections made when Qt created a bar were found lost after it reused the bar
            for signal, slot in ((bar.tabCloseRequested, self._onTabCloseRequested), (bar.tabMoved, self._onTabMoved)):
                try:
                    signal.connect(slot, Qt.ConnectionType.UniqueConnection)
                except TypeError:
                    pass  # connected already
            titles = [bar.tabText(i) for i in range(bar.count())]
            real = next(filter(None, map(self._dockByTitle, titles)), None)
            group = [real] + area.tabifiedDockWidgets(real) if real else []
            tab = next((tab for tab in group if tab in self.addTabDocks), None)
            if tab is not None and bar in self._tabBars(group):
                if titles[-1] != ADD_TAB:
                    self._tabAfter(self._dockByTitle(titles[-1]), tab)
                elif bar.tabText(bar.currentIndex()) == ADD_TAB:
                    # Qt shows the tab tabbed last, or a neighbor of a closed one
                    self._tabInsteadOf(tab).raise_()
            # Qt relabels tabs when it reorders them, the close buttons stay where they were
            sides = (QTabBar.ButtonPosition.LeftSide, QTabBar.ButtonPosition.RightSide)
            closable = [self._plotByTitle(title) is not None for title in titles]
            if bar.tabsClosable() and any(c and not any(bar.tabButton(i, s) for s in sides)
                                          for i, c in enumerate(closable)):
                # gives each tab a close button again
                bar.setTabsClosable(False)
                bar.setTabsClosable(True)
            for i in [i for i, c in enumerate(closable) if not c]:
                for side in sides:
                    button = bar.tabButton(i, side)
                    if button is not None:
                        bar.setTabButton(i, side, None)
                        button.deleteLater()

    def tabPlots(self):
        """ shows the plots as tabs next to the anchor dock, e.g. in the standard view, which has no plots """
        # without an animation the standard view has the "+" of the empty plot area
        anchor = self.anchorDock or next(filter(self._inLayout, self.addTabDocks), None)
        for dock in self.plotDocks.values():
            if anchor is None:
                self.plotArea.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
                anchor = dock
            else:
                # like _tabAfter, Qt 6.12 does not move a dock that is in the layout
                self.plotArea.removeDockWidget(dock)
                self.plotArea.tabifyDockWidget(anchor, dock)
            dock.show()
        if self.currentPlot is not None:
            self.plotDocks[self.currentPlot].raise_()
        self._schedulePlacing()

    def _tabInsteadOf(self, tab):
        """ the tab to show instead of the given "+" tab: the current plot or the last other tab of its group """
        others = [dock for dock in self.plotArea.tabifiedDockWidgets(tab) if dock not in self.addTabDocks]
        current = self.plotDocks.get(self.currentPlot)
        return current if current in others else (others[-1] if others else None)

    def _removePlot(self, name):
        dock = self.plotDocks.pop(name, None)
        if dock is None:
            return
        self.plotCharts.pop(name, None)
        self.plotArea.removeDockWidget(dock)
        # until it is deleted, the dock would take the saved place of a new plot with its name
        dock.setObjectName("")
        dock.deleteLater()
        if self.currentPlot == name:
            # the current plot is chosen again when another plot is shown or clicked
            self.currentPlot = next(reversed(self.plotDocks), None)
            self._updateHeader()
            self._syncTree()
        if not self.plotDocks:
            self.allPlotsClosed.emit()
        self._schedulePlacing()

    def renamePlot(self, name, title):
        """ gives the plot with the given object name a new title, the titles of the tabs are unique """
        dock = self.plotDocks[name]
        title = title.strip()
        if not title or title == dock.windowTitle():
            return
        if title == ADD_TAB or self._dockByTitle(title) is not None:
            self._logger.error(f"A tab with the title '{title}' exists")
            return
        dock.setWindowTitle(title)
        self.plotCharts[name].title = title
        self._updateHeader()

    def editTitle(self, bar, index):
        """ edits the title of the plot of the given tab in place, enter or leaving the field applies it, escape not """
        name = self._plotByTitle(bar.tabText(index))
        if name is None:
            return
        self._finishTitleEdit(False)
        edit = QLineEdit(bar.tabText(index), bar)
        edit.setGeometry(bar.tabRect(index))
        edit.selectAll()
        edit.installEventFilter(self)
        edit.editingFinished.connect(lambda: self._finishTitleEdit(True))
        self._titleEdit, self._titleEditPlot = edit, name
        edit.show()
        edit.setFocus()

    def _finishTitleEdit(self, apply):
        edit, self._titleEdit = self._titleEdit, None
        if edit is None:
            return
        # hiding it loses the focus, which finishes the edit again
        edit.hide()
        edit.deleteLater()
        if apply and self._titleEditPlot in self.plotDocks:
            self.renamePlot(self._titleEditPlot, edit.text())

    def _closeTab(self, bar, index):
        name = self._plotByTitle(bar.tabText(index))
        if name is not None:
            self.plotDocks[name].close()

    def _tabMenu(self, bar, index):
        """ menu of a plot tab, `None` for the other tabs """
        if self._plotByTitle(bar.tabText(index)) is None:
            return None
        menu = QMenu(self)
        menu.addAction("&Rename", lambda: self.editTitle(bar, index))
        menu.addAction("&Close", lambda: self._closeTab(bar, index))
        return menu

    def _initTabBar(self, bar):
        if bar.tabsClosable():
            return
        bar.installEventFilter(self)
        # many plots: tabs keep a readable width and the bar scrolls with arrows, like browser tabs
        bar.setUsesScrollButtons(True)
        bar.setStyleSheet(f"QTabBar::tab {{ min-width: {TAB_MIN_WIDTH}; }}")
        # a close button on each plot tab, placeAddTabs removes the others
        bar.setTabsClosable(True)
        self._schedulePlacing()

    @pyqtSlot(int)
    def _onTabCloseRequested(self, index):
        self._closeTab(self.sender(), index)

    @pyqtSlot(int, int)
    def _onTabMoved(self, *_):
        self._schedulePlacing()

    def eventFilter(self, obj, event):
        typ = event.type()
        if not hasattr(self, "plotArea"):
            # the Python side is already gone while Qt deletes the window
            pass
        elif obj is self.plotArea:
            if typ == QEvent.Type.ChildPolished and isinstance(event.child(), QTabBar):
                self._initTabBar(event.child())
            elif typ == QEvent.Type.LayoutRequest:
                # docks have been moved, tabbed, closed or a view restored
                self._schedulePlacing()
        elif obj is self._titleEdit:
            if typ == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self._finishTitleEdit(False)
                return True
        elif isinstance(obj, QTabBar):
            if typ == QEvent.Type.ChildAdded:
                # e.g. a close button of a new tab
                self._schedulePlacing()
            elif typ == QEvent.Type.ContextMenu:
                # no menu of the plot area to show and hide docks
                menu = self._tabMenu(obj, obj.tabAt(event.pos()))
                if menu is not None:
                    menu.exec(event.globalPos())
                return True
            elif typ == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.MiddleButton:
                # closed on release over the tab that was pressed, like a click: closing on the press shifts the
                # next tab under the mouse, which got the release (and the following click) then
                index = obj.tabAt(event.position().toPoint())
                if self._middlePressed == (obj, obj.tabText(index)):
                    self._closeTab(obj, index)
                self._middlePressed = None
                return True
            elif typ == QEvent.Type.MouseButtonRelease and obj is self._pressedBar:
                self._pressedBar = None
                self._dragEnded = True
                self._schedulePlacing()
            elif typ in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
                index = obj.tabAt(event.position().toPoint())
                title = obj.tabText(index)
                if title == ADD_TAB and typ == QEvent.Type.MouseButtonPress \
                        and event.button() == Qt.MouseButton.LeftButton:
                    # the new plot goes into the tab group of the clicked "+"
                    self.addPlot(next(filter(None, (self._dockByTitle(obj.tabText(i)) for i in range(obj.count()))),
                                      None))
                    return True
                if event.button() == Qt.MouseButton.MiddleButton:
                    self._middlePressed = (obj, title)
                    return True
                if typ == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton \
                        and self._plotByTitle(title) is not None:
                    self.editTitle(obj, index)
                    return True
                if event.button() == Qt.MouseButton.LeftButton:
                    self._pressedBar = obj
        return super().eventFilter(obj, event)

    def showData(self, dataPointBuffers):
        """ shows the given data and the parameters of the shown measurement in all plots, e.g. of another one """
        self._lastBuffers = {**dataPointBuffers, **self._parameterBuffers()}
        for chart in self.plotCharts.values():
            chart.cache.clear()
            chart.updateCurves(self._lastBuffers)

    def updateCharts(self, dataPointBuffers):
        """ adds new data to the visible plots, hidden ones (e.g. other tabs) catch up when they are shown """
        # the parameters follow the changes of the run, new ones appear in the tree
        self._lastBuffers = {**dataPointBuffers, **self._parameterBuffers()}
        self._updateTree(self._dataPointNames(), self._lastBuffers)
        for name, chart in self.plotCharts.items():
            if isShown(self.plotDocks[name]):
                chart.updateCurves(self._lastBuffers)

    def closeAllPlots(self):
        """ closes all plots """
        for dock in list(self.plotDocks.values()):
            dock.close()

    def waitForExport(self):
        if self.exporter is not None:
            self._logger.warning("Export in progress, waiting!")
            self.exporter.wait()

    def currentBuffers(self):
        """ the buffers of the data points and parameters of the shown measurement, empty buffers if there is none """
        measurement = self._currentMeasurement()
        if measurement is None:
            return {name: DataPointBuffer() for name in self._dataPointNames()}
        return {**measurement.dataPointBuffers, **measurement.parameterBuffers()}

    def _parameterBuffers(self):
        """ buffers of the parameters of the shown measurement, see :meth:`.Measurement.parameterBuffers` """
        measurement = self._currentMeasurement()
        return measurement.parameterBuffers() if measurement is not None else {}

    def exportDataPoints(self):
        """ asks for the data points to export with :class:`ExportDialog`, then for the file """
        if self.exporter is not None:
            self._logger.error("There is already an export job running")
            return

        measurement = self._currentMeasurement()
        if measurement is None:
            self._logger.error("Nothing to export!")
            return

        selection = ExportDialog.getDataPoints(self._shownDataPoints or [], self)
        if selection is None:
            return
        expLabels, withParameters = selection
        if not expLabels:
            self._logger.error("Can't export data set: no data set selected.")
            return
        dataPointBuffers = measurement.dataPointBuffers

        self._logger.info(f"Measurements selected for export are: {expLabels}")
        dataPoints = {lbl: dataPointBuffers[lbl] for lbl in expLabels if lbl in dataPointBuffers}

        # snapshots share the memory, but are not affected by data that is still being added
        expData = {lbl: buf.snapshot() for lbl, buf in dataPoints.items()}
        # copied, confirmed parameters may still be logged during the export
        parameters = {key: list(values) for key, values in measurement.parameters.items()} if withParameters else None
        fileName = FileSelector(["CSV Data (*.csv)"]).getSaveFileName()
        self.exporter = Exporter(dataPoints=expData, parameters=parameters, fileName=fileName)
        self.exporter.done.connect(self._onExportDone)
        self.exporter.runExport()

    def _onExportDone(self, success):
        self.exporter = None
        self.exportDone.emit(success)


def _curveItem(name, elements):
    """ checkable tree item of a data point or parameter, an array has a child item per element """
    item = QTreeWidgetItem([name])
    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
    for element in elements:
        child = QTreeWidgetItem([element])
        child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.addChild(child)
    return item


def isShown(dock):
    """
    `True` if the dock is shown, e.g. not a hidden tab, which Qt moves out of its window. Without a title bar the
    visible region of a dock is empty, its contents cover it.
    """
    return dock.isVisible() and not dock.window().isMinimized() \
        and dock.geometry().intersects(dock.parentWidget().rect())


def _colorIcon(color):
    pixmap = QPixmap(12, 12)
    pixmap.fill(QColor(color))
    return QIcon(pixmap)
