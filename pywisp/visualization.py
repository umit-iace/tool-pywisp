# -*- coding: utf-8 -*-
import os
import time
from abc import ABCMeta, abstractmethod

from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QApplication

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure

__all__ = ["Visualizer", "MplVisualizer", "VtkVisualizer"]

try:
    import vtk
    from vtkmodules.qt.QVTKRenderWindowInteractor import _keysyms, _keysyms_for_ascii
except ImportError:
    vtk = None

if vtk is not None:
    from PyQt6.QtCore import QSize, Qt, QTimer
    from PyQt6.QtGui import QSurfaceFormat
    from PyQt6.QtOpenGLWidgets import QOpenGLWidget

    class QVtkOpenGLWidget(QOpenGLWidget):
        """
        Shows a vtk render window in a `QOpenGLWidget`, like `QVTKOpenGLNativeWidget` of the vtk C++ api.

        vtk renders into the framebuffer of the widget instead of a native window of its own, so it works without
        X11 (e.g. native Wayland) and moves with docks and tabs like any other widget. Render with :meth:`update`
        (or ``GetRenderWindow().GetInteractor().Render()``), a direct ``Render()`` of the render window outside of
        :meth:`paintGL` does nothing.
        """
        _BUTTONS = {Qt.MouseButton.LeftButton: "LeftButton", Qt.MouseButton.RightButton: "RightButton",
                    Qt.MouseButton.MiddleButton: "MiddleButton"}

        def __init__(self, parent=None):
            super().__init__(parent)
            # vtk needs a core profile of OpenGL 3.2 or newer
            fmt = QSurfaceFormat()
            fmt.setVersion(3, 2)
            fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
            fmt.setDepthBufferSize(24)
            fmt.setStencilBufferSize(8)
            self.setFormat(fmt)

            self._renderWindow = vtk.vtkGenericOpenGLRenderWindow()
            # renders into the framebuffer qt binds for paintGL
            self._renderWindow.SetFrameBlitModeToBlitToCurrent()
            self._renderWindow.SetReadyForRendering(False)
            self._renderWindow.SetMultiSamples(0)
            self._renderWindow.AddObserver("WindowMakeCurrentEvent", lambda *args: self._makeCurrent())
            self._renderWindow.AddObserver("CursorChangedEvent", lambda *args: QTimer.singleShot(0, self._setCursor))

            self._interactor = vtk.vtkGenericRenderWindowInteractor()
            self._interactor.SetRenderWindow(self._renderWindow)
            # every render request repaints the widget, vtk renders in paintGL
            self._interactor.EnableRenderOff()
            self._interactor.AddObserver("RenderEvent", lambda *args: self.update())
            self._timer = QTimer(self)
            self._timer.timeout.connect(self._interactor.TimerEvent)
            self._interactor.AddObserver("CreateTimerEvent", lambda *args: self._timer.start(10))
            self._interactor.AddObserver("DestroyTimerEvent", lambda *args: self._timer.stop())

            self._initialized = False
            self._wheelDelta = 0
            self.setMouseTracking(True)
            self.setFocusPolicy(Qt.FocusPolicy.WheelFocus)

        def _makeCurrent(self):
            self.makeCurrent()
            # makeCurrent also binds the framebuffer of the widget, behind the back of vtk: with its cached binding
            # vtk would set up its own framebuffer in the one of the widget and draw nothing until the next resize
            if self.isValid():
                self._renderWindow.GetState().ResetFramebufferBindings()

        def GetRenderWindow(self):
            return self._renderWindow

        def sizeHint(self):
            return QSize(400, 400)

        def initializeGL(self):
            # the context is created anew e.g. when the widget moves to another window, the old one takes the
            # graphics resources of vtk with it
            self.context().aboutToBeDestroyed.connect(self._releaseGraphicsResources)
            self._renderWindow.SetIsCurrent(True)
            self._renderWindow.OpenGLInitContext()
            if not self._initialized:
                self._interactor.Initialize()
                self._initialized = True
            self._resizeRenderWindow()

        def resizeGL(self, w, h):
            self._resizeRenderWindow()

        def paintGL(self):
            self._renderWindow.SetIsCurrent(True)
            self._renderWindow.SetReadyForRendering(True)
            try:
                self._renderWindow.Render()
            finally:
                self._renderWindow.SetReadyForRendering(False)

        def _resizeRenderWindow(self):
            scale = self.devicePixelRatioF()
            w, h = round(self.width() * scale), round(self.height() * scale)
            self._renderWindow.SetDPI(round(72 * scale))
            self._renderWindow.SetSize(w, h)
            self._interactor.SetSize(w, h)
            self._interactor.ConfigureEvent()

        def _releaseGraphicsResources(self):
            self.makeCurrent()
            self._renderWindow.SetIsCurrent(True)
            self._renderWindow.ReleaseGraphicsResources(self._renderWindow)
            self.doneCurrent()

        def _setCursor(self):
            cursors = {1: Qt.CursorShape.ArrowCursor, 2: Qt.CursorShape.SizeBDiagCursor,
                       3: Qt.CursorShape.SizeFDiagCursor, 4: Qt.CursorShape.SizeBDiagCursor,
                       5: Qt.CursorShape.SizeFDiagCursor, 6: Qt.CursorShape.SizeVerCursor,
                       7: Qt.CursorShape.SizeHorCursor, 8: Qt.CursorShape.SizeAllCursor,
                       9: Qt.CursorShape.PointingHandCursor, 10: Qt.CursorShape.CrossCursor}
            self.setCursor(cursors.get(self._renderWindow.GetCurrentCursor(), Qt.CursorShape.ArrowCursor))

        def _setEventInformation(self, ev, pos=None, key="\0", keySym=None, repeat=0):
            pos = pos if pos is not None else self.mapFromGlobal(self.cursor().pos()).toPointF()
            mods = ev.modifiers() if hasattr(ev, "modifiers") else Qt.KeyboardModifier.NoModifier
            scale = self.devicePixelRatioF()
            self._interactor.SetEventInformationFlipY(round(pos.x() * scale), round(pos.y() * scale),
                                                      bool(mods & Qt.KeyboardModifier.ControlModifier),
                                                      bool(mods & Qt.KeyboardModifier.ShiftModifier),
                                                      key, repeat, keySym)

        def enterEvent(self, ev):
            self._setEventInformation(ev, ev.position())
            self._interactor.EnterEvent()

        def leaveEvent(self, ev):
            self._setEventInformation(ev)
            self._interactor.LeaveEvent()

        def mousePressEvent(self, ev):
            repeat = int(ev.type() == ev.Type.MouseButtonDblClick)
            self._setEventInformation(ev, ev.position(), repeat=repeat)
            button = self._BUTTONS.get(ev.button())
            if button is not None:
                getattr(self._interactor, button + "PressEvent")()

        def mouseReleaseEvent(self, ev):
            self._setEventInformation(ev, ev.position())
            button = self._BUTTONS.get(ev.button())
            if button is not None:
                getattr(self._interactor, button + "ReleaseEvent")()

        def mouseMoveEvent(self, ev):
            self._setEventInformation(ev, ev.position())
            self._interactor.MouseMoveEvent()

        def wheelEvent(self, ev):
            # a notch is 120, touchpads send fractions of it
            self._wheelDelta += ev.angleDelta().y()
            if abs(self._wheelDelta) >= 120:
                self._setEventInformation(ev, ev.position())
                if self._wheelDelta > 0:
                    self._interactor.MouseWheelForwardEvent()
                else:
                    self._interactor.MouseWheelBackwardEvent()
                self._wheelDelta = 0

        def _keyInformation(self, ev):
            # as QVTKRenderWindowInteractor: the char of the key, else its qt key code, as vtk keysym
            text = ev.text()
            keySym = _keysyms_for_ascii[ord(text[0])] if text and ord(text[0]) < 128 else None
            return (text[0] if text else "\0"), keySym or _keysyms.get(ev.key()) or "None"

        def keyPressEvent(self, ev):
            key, keySym = self._keyInformation(ev)
            self._setEventInformation(ev, key=key, keySym=keySym)
            self._interactor.KeyPressEvent()
            self._interactor.CharEvent()

        def keyReleaseEvent(self, ev):
            key, keySym = self._keyInformation(ev)
            self._setEventInformation(ev, key=key, keySym=keySym)
            self._interactor.KeyReleaseEvent()

else:
    QVtkOpenGLWidget = None


class Visualizer(metaclass=ABCMeta):
    """
    Base class for all visualizations
    """
    def __init__(self):
        self.frameCounter = 0
        self.timeStamp = ''
        # folder the frames are saved to, set by the gui from Options > Save Animation, None: not saving
        self.framePath = None

    @property
    def canSaveFrames(self):
        """
        True if the visualizer saves frames, i.e. it implements :meth:`saveFrame`. A subclass that still overrides
        :meth:`saveIfChecked` (the old api) does not, Options > Save Animation is hidden for it.
        """
        cls = type(self)
        return cls.saveFrame is not Visualizer.saveFrame and cls.saveIfChecked is Visualizer.saveIfChecked

    @property
    def saveAnimation(self):
        """ True while frames are saved, kept for old visualizers """
        return self.framePath is not None

    def startAnimation(self):
        """ called at the start of every measurement, the frames of a measurement share a time stamp """
        self.frameCounter = 0
        self.timeStamp = time.strftime("%d_%m_%Y_%H_%M_%S") + '_'

    def saveFrame(self, fileName):
        """
        Optional hook, saves the current frame as png to `fileName`. Implement it to support Options > Save
        Animation and call :meth:`saveIfChecked` after drawing in :meth:`update`.
        """
        raise NotImplementedError

    def saveIfChecked(self):
        """
        Saves the current frame with :meth:`saveFrame` as ``<folder>/<time stamp>_<NNNN>.png`` if Options > Save
        Animation is checked. Call it at the end of :meth:`update`, after drawing.
        """
        if self.framePath is None or not self.canSaveFrames:
            return
        self.saveFrame(os.path.join(self.framePath, f"{self.timeStamp}{self.frameCounter:04d}.png"))
        self.frameCounter += 1

    def updateTheme(self):  # noqa: B027, an optional hook
        """
        Hook to adapt the visualization to the colors of the current theme,
        called after loading the visualizer and after every theme switch.
        """
        pass

    @abstractmethod
    def update(self, dataPoints: dict):
        """
        Update the canvas with new measurement values.

        :param dataPoints: All measurements from the current time step
        :type dataPoints: dict
        """
        pass


class VtkVisualizer(Visualizer):
    """
    Base Class with some functionality the help visualizing the system using vtk
    """

    def __init__(self, renderer):
        Visualizer.__init__(self)

        assert isinstance(renderer, vtk.vtkRenderer)
        self.ren = renderer
        # an opaque background, otherwise saved frames are transparent there
        self.ren.SetBackgroundAlpha(1)
        # the QVtkOpenGLWidget showing the renderer, set by the gui, needed to save frames
        self.widget = None

        self.canResetView = False
        self.position = None
        self.focalPoint = None
        self.viewUp = None
        self.viewAngle = None
        self.parallelProjection = None
        self.parallelScale = None
        self.clippingRange = None

    def resetCamera(self):
        """
        Reset camera to original view.
         
        Will be available if you implement the attributes below and set the
        'canResetView' flag.
        """
        if self.canResetView:
            camera = self.ren.GetActiveCamera()
            camera.SetPosition(self.position)
            camera.SetFocalPoint(self.focalPoint)
            camera.SetViewUp(self.viewUp)
            camera.SetViewAngle(self.viewAngle)
            camera.SetParallelProjection(self.parallelProjection)
            camera.SetParallelScale(self.parallelScale)
            camera.SetClippingRange(self.clippingRange)
        else:
            self.ren.ResetCamera()

    def saveCameraPose(self):
        # add camera reset functionality
        camera = self.ren.GetActiveCamera()
        self.position = camera.GetPosition()
        self.focalPoint = camera.GetFocalPoint()
        self.viewUp = camera.GetViewUp()
        self.viewAngle = camera.GetViewAngle()
        self.parallelProjection = camera.GetParallelProjection()
        self.parallelScale = camera.GetParallelScale()
        self.clippingRange = camera.GetClippingRange()

        self.canResetView = True

    def saveFrame(self, fileName):
        """ renders the scene into the framebuffer of the widget and saves it, vtk renders only in its paintGL """
        self.widget.grabFramebuffer().save(fileName)


class MplVisualizer(Visualizer):
    """
    Base Class with some function the help visualizing the system using matplotlib
    """

    def __init__(self, qWidget, qLayout):
        Visualizer.__init__(self)
        self.qWidget = qWidget
        self.qLayout = qLayout
        self.dpi = 100
        self.fig = Figure((5.0, 4.0), dpi=self.dpi)

        self.fig.patch.set_alpha(0)

        self.canvas = FigureCanvas(self.fig)
        self.canvas.setParent(self.qWidget)

        self.axes = self.fig.add_subplot(111)

        self.canvas.setStyleSheet("background-color:transparent;")

        self.qLayout.addWidget(self.canvas)
        self.qWidget.setLayout(self.qLayout)

        # blitting, see setAnimated
        self._animated = []
        self._background = None
        self.canvas.mpl_connect('draw_event', self._onDraw)
        self.canvas.mpl_connect('resize_event', self._onResize)

    def setAnimated(self, *artists):
        """
        Marks the artists that change in :meth:`update`. :meth:`draw` then only redraws them on a cached
        background (blitting) instead of the whole figure, which is much cheaper. Everything else, e.g. the
        axes, is drawn only on a full redraw (resize, theme change, ``self.canvas.draw_idle()``).
        """
        for artist in artists:
            artist.set_animated(True)
        self._animated = list(artists)

    def draw(self):
        """ shows the changes of :meth:`update`, call it at the end of it instead of ``self.canvas.draw_idle()`` """
        if not self._animated or self._background is None:
            # the full redraw also caches the background in _onDraw
            self.canvas.draw_idle()
            return
        self.canvas.restore_region(self._background)
        self._drawAnimated()
        self.canvas.blit(self.fig.bbox)

    def _drawAnimated(self):
        for artist in self._animated:
            self.fig.draw_artist(artist)

    def _onDraw(self, event):
        # a full redraw skips the animated artists, keep it as background and add them
        if self._animated:
            self._background = self.canvas.copy_from_bbox(self.fig.bbox)
            self._drawAnimated()

    def _onResize(self, event):
        self._background = None

    def updateTheme(self):
        """ draws the axes in the colors of the theme, the figure itself is transparent """
        palette = QApplication.palette()
        fg = palette.color(QPalette.ColorRole.WindowText).name()
        bg = palette.color(QPalette.ColorRole.Window).name()
        self.axes.set_facecolor(bg)
        for spine in self.axes.spines.values():
            spine.set_color(fg)
        self.axes.tick_params(color=fg, labelcolor=fg, which="both")
        self.axes.xaxis.label.set_color(fg)
        self.axes.yaxis.label.set_color(fg)
        self.axes.title.set_color(fg)
        self.canvas.draw_idle()

    def saveFrame(self, fileName):
        """ saves the figure, the visualizer has to draw it before, see :meth:`saveIfChecked` """
        self.fig.savefig(fileName, format='png', dpi=self.dpi)
