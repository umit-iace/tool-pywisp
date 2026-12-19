import re

import pytest
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from pywisp.visualization import MplVisualizer, Visualizer


class LineVisualizer(MplVisualizer):
    """ minimal visualizer as users write them """

    def __init__(self, qWidget, qLayout):
        super().__init__(qWidget, qLayout)
        self.line, = self.axes.plot([], [])

    def update(self, dataPoints):
        self.line.set_data([0, 1], [0, dataPoints['y']])
        self.canvas.draw_idle()
        self.saveIfChecked()


@pytest.fixture
def visu(qtbot):
    widget = QWidget()
    qtbot.addWidget(widget)
    return LineVisualizer(widget, QVBoxLayout())


def test_base_class_is_abstract():
    with pytest.raises(TypeError):
        Visualizer()

    class NoFrames(Visualizer):
        def update(self, dataPoints):
            pass

    # saving frames is optional
    assert not NoFrames().canSaveFrames


def test_canvas_is_embedded(visu):
    assert visu.qWidget.layout() is visu.qLayout
    assert visu.qLayout.indexOf(visu.canvas) == 0
    assert visu.canvas.parent() is visu.qWidget


def test_no_pictures_by_default(visu, tmp_path):
    assert visu.canSaveFrames
    visu.startAnimation()
    visu.update({'y': 1.0})
    assert visu.frameCounter == 0
    assert not visu.saveAnimation
    # no directory is ever created
    assert list(tmp_path.iterdir()) == []


def test_save_animation(visu, tmp_path):
    visu.framePath = str(tmp_path / 'frames')
    (tmp_path / 'frames').mkdir()
    assert visu.saveAnimation
    visu.startAnimation()
    assert re.fullmatch(r"\d{2}_\d{2}_\d{4}_\d{2}_\d{2}_\d{2}_", visu.timeStamp)
    for y in (1.0, 2.0):
        visu.update({'y': y})
    files = sorted(p.name for p in (tmp_path / 'frames').iterdir())
    assert files == [visu.timeStamp + '0000.png', visu.timeStamp + '0001.png']
    assert (tmp_path / 'frames' / files[0]).read_bytes()[:4] == b'\x89PNG'
    assert visu.frameCounter == 2

    # a new run starts counting again
    visu.startAnimation()
    assert visu.frameCounter == 0


def test_save_frame_hook(tmp_path):
    class Visu(Visualizer):
        def __init__(self):
            super().__init__()
            self.saved = []

        def update(self, dataPoints):
            self.saveIfChecked()

        def saveFrame(self, fileName):
            self.saved.append(fileName)

    visu = Visu()
    assert visu.canSaveFrames
    visu.update({})
    assert visu.saved == []
    visu.framePath = str(tmp_path)
    visu.startAnimation()
    visu.update({})
    assert visu.saved == [str(tmp_path / (visu.timeStamp + '0000.png'))]


def test_old_save_if_checked_override_does_not_save_frames():
    class Old(Visualizer):
        def update(self, dataPoints):
            self.saveIfChecked()

        def saveIfChecked(self):
            if self.saveAnimation:
                raise AssertionError

        def saveFrame(self, fileName):
            raise AssertionError

    visu = Old()
    assert not visu.canSaveFrames
    visu.update({})


class TestVtk:
    @pytest.fixture
    def renderer(self):
        vtk = pytest.importorskip("vtk")
        return vtk.vtkRenderer()

    @pytest.fixture
    def visuClass(self, renderer):
        from pywisp.visualization import VtkVisualizer

        class Visu(VtkVisualizer):
            def update(self, dataPoints):
                pass

        return Visu

    @pytest.fixture
    def visu(self, visuClass, renderer):
        return visuClass(renderer)

    def test_requires_renderer(self, visuClass):
        with pytest.raises(AssertionError):
            visuClass(object())

    def test_reset_camera_restores_pose(self, visu, renderer):
        camera = renderer.GetActiveCamera()
        camera.SetPosition(1, 2, 3)
        camera.SetFocalPoint(0, 0, 0)
        visu.saveCameraPose()
        assert visu.canResetView

        camera.SetPosition(10, 10, 10)
        visu.resetCamera()
        assert camera.GetPosition() == pytest.approx((1, 2, 3))

    def test_saves_frames(self, visu):
        assert visu.canSaveFrames and visu.widget is None

    def test_reset_camera_without_pose(self, visu, renderer):
        assert not visu.canResetView
        visu.resetCamera()


def test_update_theme(visu):
    from PyQt6.QtGui import QPalette
    from PyQt6.QtWidgets import QApplication
    visu.updateTheme()
    fg = QApplication.palette().color(QPalette.ColorRole.WindowText).name()
    assert visu.axes.xaxis.label.get_color() == fg
    assert visu.axes.spines['left'].get_edgecolor()[:3] == pytest.approx(
        tuple(int(fg[i:i + 2], 16) / 255 for i in (1, 3, 5)))


class BlitVisualizer(LineVisualizer):
    def __init__(self, qWidget, qLayout):
        super().__init__(qWidget, qLayout)
        self.setAnimated(self.line)

    def update(self, dataPoints):
        self.line.set_data([0, 1], [0, dataPoints['y']])
        self.draw()
        self.saveIfChecked()


def test_blitting_redraws_only_the_animated_artists(qtbot, monkeypatch):
    widget = QWidget()
    qtbot.addWidget(widget)
    visu = BlitVisualizer(widget, QVBoxLayout())
    widget.resize(300, 300)
    widget.show()
    fullDraws = []
    visu.canvas.mpl_connect('draw_event', fullDraws.append)
    blits = []
    blit = visu.canvas.blit
    monkeypatch.setattr(visu.canvas, 'blit', lambda bbox=None: (blits.append(1), blit(bbox)))

    # the first update needs a full redraw for the background
    visu.update({'y': 1.0})
    qtbot.waitUntil(lambda: bool(fullDraws) and visu._background is not None)
    assert visu.line.get_animated()
    count = len(fullDraws)
    visu.update({'y': 2.0})
    visu.update({'y': 3.0})
    qtbot.wait(50)
    assert len(fullDraws) == count and len(blits) == 2

    # a resize invalidates the background
    widget.resize(400, 350)
    qtbot.waitUntil(lambda: len(fullDraws) > count)
    assert visu._background is not None


def test_blitting_saves_complete_pictures(qtbot, tmp_path):
    widget = QWidget()
    qtbot.addWidget(widget)
    visu = BlitVisualizer(widget, QVBoxLayout())
    visu.line.set_linewidth(20)
    visu.line.set_color('red')
    visu.framePath = str(tmp_path)
    visu.startAnimation()
    visu.update({'y': 1.0})
    from matplotlib.image import imread
    image = imread(next(tmp_path.iterdir()))
    assert ((image[..., 0] > 0.8) & (image[..., 1] < 0.2)).any()
