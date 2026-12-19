import time

import numpy as np
import pytest
from PyQt6.QtCore import QEvent, QPointF

from pywisp.buffer import DataPointBuffer
from pywisp.export import plotDataPoints
from pywisp.settings import Settings
import pywisp.widgets.plotchart as plotchart
from pywisp.widgets.plotchart import PlotChart

METHODS = ['peak', 'subsample', 'mean', 'off']


@pytest.fixture
def makeChart(qtbot):
    def make(**config):
        chart = PlotChart("test", config)
        qtbot.addWidget(chart)
        return chart
    return make


def signal(n, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(n) * 0.01
    return t, np.sin(t) + rng.normal(0, 0.1, n)


def curveData(chart, name):
    x, y = chart.plotCurves[name].getData()
    return np.asarray(x), np.asarray(y)


def reference(method, ds, x, y):
    """ straight forward implementation of the downsampling methods """
    n = len(x) // ds
    if ds <= 1 or method == 'off':
        return x, y
    xs, ys = [], []
    for i in range(n):
        bx, by = x[i * ds:(i + 1) * ds], y[i * ds:(i + 1) * ds]
        if method == 'subsample':
            xs.append(bx[0])
            ys.append(by[0])
        elif method == 'mean':
            xs.append(bx[ds // 2])
            ys.append(by.mean())
        elif method == 'peak':
            xs += [bx[ds // 2]] * 2
            ys += [by.max(), by.min()]
    return np.array(xs), np.array(ys)


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("ds", [1, 2, 7])
def test_downsample(makeChart, method, ds):
    chart = makeChart(downsamplingMethod=method)
    x, y = signal(1003)
    rx, ry = reference(method, ds, x, y)
    dx, dy = chart._downsample(ds, x, y)
    np.testing.assert_allclose(dx, rx)
    np.testing.assert_allclose(dy, ry)


def test_peak_keeps_extrema(makeChart):
    chart = makeChart(downsamplingMethod='peak')
    x, y = signal(1000)
    _, dy = chart._downsample(10, x, y)
    assert dy.max() == y.max()
    assert dy.min() == y.min()


@pytest.mark.parametrize("method", METHODS)
def test_cached_sample_matches_full_computation(makeChart, monkeypatch, method):
    """ adding data in chunks gives the same result as downsampling everything at once """
    chart = makeChart(downsamplingMethod=method)
    monkeypatch.setattr(chart, '_sampleStep', lambda x: 5)
    x, y = signal(1000)

    rng = np.random.default_rng(1)
    end = 0
    while end < len(x):
        end = min(len(x), end + int(rng.integers(1, 40)))
        cx, cy = chart._cachedSample('a', x[:end], y[:end])

        full = end // 5 * 5
        rx, ry = reference(method, 5, x[:full], y[:full])
        np.testing.assert_allclose(cx, np.concatenate((rx, x[full:end])))
        np.testing.assert_allclose(cy, np.concatenate((ry, y[full:end])))


def test_cached_sample_resets(makeChart, monkeypatch):
    chart = makeChart(downsamplingMethod='mean')
    x, y = signal(100)
    monkeypatch.setattr(chart, '_sampleStep', lambda x: 5)
    chart._cachedSample('a', x, y)

    # a different factor invalidates the cache
    monkeypatch.setattr(chart, '_sampleStep', lambda x: 10)
    cx, _ = chart._cachedSample('a', x, y)
    np.testing.assert_allclose(cx, reference('mean', 10, x, y)[0])

    # so does a buffer that got shorter, i.e. cleared
    cx, _ = chart._cachedSample('a', x[:30], y[:30])
    np.testing.assert_allclose(cx, reference('mean', 10, x[:30], y[:30])[0])


def test_update_curves_shows_all_data(makeChart, monkeypatch):
    chart = makeChart(MovingWindowEnable=False)
    monkeypatch.setattr(chart, '_sampleStep', lambda x: 1)
    buf = DataPointBuffer()
    chart.addCurve('a', buf)

    x, y = signal(500)
    for i in range(0, 500, 50):
        buf.extend(x[i:i + 50], y[i:i + 50])
        chart.updateCurves({'a': buf})
    cx, cy = curveData(chart, 'a')
    np.testing.assert_array_equal(cx, x)
    np.testing.assert_array_equal(cy, y)


def test_curve_downsampling_per_curve(makeChart, monkeypatch):
    chart = makeChart(MovingWindowEnable=False, downsamplingMethod='off')
    monkeypatch.setattr(chart, '_sampleStep', lambda x: 5)
    x, y = signal(100)
    a, b = DataPointBuffer(x, y), DataPointBuffer(x, y)
    chart.addCurve('a', a)
    chart.addCurve('b', b)
    assert chart.curveDownsampling('a') == 'off'
    chart.setCurveDownsampling('a', 'mean')
    assert chart.curveDownsampling('b') == 'off'
    np.testing.assert_allclose(curveData(chart, 'a')[1], reference('mean', 5, x, y)[1])
    np.testing.assert_array_equal(curveData(chart, 'b')[1], y)


def test_update_curves_moving_window(makeChart, monkeypatch):
    chart = makeChart(MovingWindowEnable=True, MovingWindowSize=2)
    monkeypatch.setattr(chart, '_sampleStep', lambda x: 1)
    x, y = signal(1000)
    a = DataPointBuffer(x, y)
    # a curve ending earlier is cut relative to the latest time stamp of all curves
    b = DataPointBuffer(x[:800], y[:800])
    chart.addCurve('a', a)
    chart.addCurve('b', b)
    chart.updateCurves({'a': a, 'b': b})

    ax, ay = curveData(chart, 'a')
    # the curve starts at the window edge, then the samples in the window follow
    assert ax[0] == x[-1] - 2 and ax[-1] == x[-1]
    np.testing.assert_array_equal(ay[1:], y[x >= ax[1]])
    bx, _ = curveData(chart, 'b')
    assert bx[0] >= x[-1] - 2 and bx[-1] == x[799]


def test_update_curves_ignores_empty_and_unknown(makeChart):
    chart = makeChart()
    chart.addCurve('a', DataPointBuffer())
    chart.updateCurves({'a': DataPointBuffer(), 'unknown': DataPointBuffer([0.0], [1.0])})
    x, _ = chart.plotCurves['a'].getData()
    assert x is None or len(x) == 0


def test_curve_colors(makeChart):
    chart = makeChart()
    settings = Settings()
    for name in 'abc':
        chart.addCurve(name, DataPointBuffer([0.0], [0.0]))

    def colors():
        return [c.opts['pen'].color().name() for c in chart.plotCurves.values()]

    expected = [settings.color(i).name() for i in range(3)]
    assert colors() == expected

    # the remaining curves keep the color cycle without gaps
    chart.removeCurve('a')
    assert list(chart.plotCurves) == ['b', 'c']
    assert colors() == expected[:2]

    # removing an unknown curve is ignored
    chart.removeCurve('unknown')
    assert list(chart.plotCurves) == ['b', 'c']


def test_moving_window_width(makeChart, caplog):
    chart = makeChart(MovingWindowSize=5)
    chart.setMovingWindowWidth("12")
    assert chart.getMovingWindowWidth() == 12
    chart.setMovingWindowWidth("abc")
    assert chart.getMovingWindowWidth() == 12
    assert "Invalid moving window width" in caplog.text


@pytest.mark.parametrize("ext, magic", [('png', b'\x89PNG'), ('jpg', b'\xff\xd8'), ('pdf', b'%PDF')])
def test_chart_save_image(makeChart, tmp_path, monkeypatch, ext, magic):
    chart = makeChart(MovingWindowEnable=True, MovingWindowSize=1)
    buf = DataPointBuffer([0.5, 1.0, 5.0], [1.0, 2.0, 3.0])
    chart.addCurve('a', buf)
    chart.addCurve('empty', DataPointBuffer())

    # the image contains the complete data, not only the moving window
    plotted = {}
    def plot(dataPoints, *args):
        plotted.update(dataPoints)
        return plotDataPoints(dataPoints, *args)
    monkeypatch.setattr(plotchart, 'plotDataPoints', plot)

    fileName = tmp_path / f"chart.{ext}"
    chart.saveImage(str(fileName))
    assert fileName.read_bytes().startswith(magic)
    np.testing.assert_array_equal(plotted['a'].time, [0.5, 1.0, 5.0])


def test_save_image_like_the_plot(makeChart, tmp_path, monkeypatch):
    figs = []
    monkeypatch.setattr(plotchart, 'plotDataPoints', lambda *args: figs.append(plotDataPoints(*args)) or figs[-1])
    chart = makeChart()
    chart.addCurve('a', DataPointBuffer([0.5, 1.0], [1.0, 2.0]))
    chart.addCurve('b', DataPointBuffer([0.5, 1.0], [10.0, 20.0]))
    chart.setOwnAxis('b', True)
    chart.setCurveScale('b', 10)
    chart.saveImage(str(tmp_path / "own.png"))
    assert (tmp_path / "own.png").stat().st_size > 0
    # own axis and scale of the plot, the buffer stays raw
    main, own = figs[0].axes
    assert [line.get_label() for line in main.get_lines()] == ['a']
    (line,), = [own.get_lines()]
    assert line.get_label() == 'b ×10' and own.get_ylabel() == 'b ×10'
    assert list(line.get_ydata()) == [100.0, 200.0]
    assert list(chart.buffers['b'].values) == [10.0, 20.0]


def test_plot_data_points_starts_at_zero():
    fig = plotDataPoints({'a': DataPointBuffer([2.0, 3.0], [1.0, 2.0])})
    assert fig.axes[0].get_xlim()[0] == 0


@pytest.mark.slow
@pytest.mark.parametrize("moving", [False, True])
@pytest.mark.parametrize("method", METHODS)
def test_incremental_update_timing(makeChart, qtbot, moving, method):
    """ benchmark of feeding a plot like during an experiment """
    chart = makeChart(MovingWindowEnable=moving, MovingWindowSize=30, downsamplingMethod=method)
    chart.show()
    x, y = signal(25000)
    bufs = {f"dp{i}": DataPointBuffer() for i in range(10)}
    for name, buf in bufs.items():
        chart.addCurve(name, buf)

    t0 = time.perf_counter()
    for i in range(0, len(x), 20):
        for buf in bufs.values():
            buf.extend(x[i:i + 20], y[i:i + 20])
        chart.updateCurves(bufs)
        qtbot.wait(0)
    dt = time.perf_counter() - t0
    print(f"\n{method=}, {moving=}: {dt / (len(x) / 20) * 1e3:.2f} ms per update")

    cx, _ = curveData(chart, 'dp0')
    assert cx[-1] == x[-1]
    if moving:
        assert cx[0] >= x[-1] - 30


def test_grid_lines_at_the_axis_ticks(makeChart):
    chart = makeChart()
    chart.resize(400, 300)
    chart.setXRange(0, 10, padding=0)
    chart.setYRange(-1, 1, padding=0)
    # the grid of the axes is replaced, it is too expensive
    assert chart.getAxis('bottom').grid is False and chart.getAxis('left').grid is False
    lines = []

    class Recorder:
        def setPen(self, pen):
            self.alpha = pen.color().alpha()

        def drawLines(self, lineList):
            lines.extend((self.alpha, line) for line in lineList)

    chart.gridLines.paint(Recorder())
    major, minor = chart.getAxis('bottom').tickValues(0, 10, chart.getViewBox().width())[:2]
    vertical = [(a, line.x1()) for a, line in lines if line.x1() == line.x2()]
    assert sorted(x for a, x in vertical if a == plotchart.Grid.MAJOR_ALPHA) == sorted(major[1])
    assert sorted(x for a, x in vertical if a == plotchart.Grid.MINOR_ALPHA) == sorted(minor[1])
    assert any(line.y1() == line.y2() for _, line in lines)
    # it is painted below the curves without errors
    chart.grab()


def test_no_plot_options_and_mouse_mode_in_menu(makeChart):
    from types import SimpleNamespace
    chart = makeChart()
    vb = chart.getPlotItem().vb
    # the menu as it is shown, with the menus pyqtgraph adds from the plot item and the scene
    menu = chart.scene().addParentContextMenus(vb, vb.getMenu(None), SimpleNamespace(acceptedItem=vb))
    names = [act.text() for act in menu.actions()]
    assert 'Plot Options' not in names and 'Mouse Mode' not in names
    assert 'View All' in names and 'Moving Window' in names


def test_coords(makeChart, qtbot):
    chart = makeChart()
    with qtbot.waitSignal(chart.coords) as blocker:
        chart.scene().sigMouseMoved.emit(QPointF(10, 10))
    assert len(blocker.args[0]) == 2
    with qtbot.waitSignal(chart.coords) as blocker:
        chart.leaveEvent(QEvent(QEvent.Type.Leave))
    assert blocker.args == [None]


def test_own_axes(makeChart, qtbot):
    chart = makeChart()
    chart.resize(600, 400)
    chart.show()
    qtbot.waitExposed(chart)
    plotItem = chart.getPlotItem()
    for i, name in enumerate('ab'):
        chart.addCurve(name, DataPointBuffer([0.0, 1.0, 2.0], [0.0, 10.0 ** i, 0.0]))

    chart.setOwnAxis('b', True)
    assert chart.hasOwnAxis('b') and not chart.hasOwnAxis('a')
    # the second curve gets its own view box and axis in its color, the main axis the color of the other one
    assert list(chart.axisViews) == ['b']
    viewBox, axis = chart.axisViews['b']
    assert chart.plotCurves['b'].getViewBox() is viewBox
    assert chart.plotCurves['a'].getViewBox() is plotItem.vb
    assert axis.linkedView() is viewBox and chart.curveAxis('b') is axis
    assert axis.pen().color() == chart.curveColor('b')
    assert chart.curveAxis('a').pen().color() == chart.curveColor('a')
    assert viewBox.autoRangeEnabled()[1]
    qtbot.waitUntil(lambda: viewBox.geometry() == plotItem.vb.sceneBoundingRect())

    # data still goes through the moving window path, x follows the main view
    chart.updateCurves({'b': DataPointBuffer([0.0, 1.0, 2.0, 3.0], [0.0, 5.0, 0.0, 5.0])})
    assert np.array_equal(curveData(chart, 'b')[1], [0.0, 5.0, 0.0, 5.0])
    plotItem.vb.setXRange(1, 2, padding=0)
    assert np.allclose(viewBox.viewRange()[0], plotItem.vb.viewRange()[0])

    # a range set by the user turns auto range off for that axis only, auto range all resets it
    viewBox.setYRange(-100, 100)
    chart.updateCurves({'b': DataPointBuffer([0.0, 1.0], [0.0, 1.0])})
    assert not viewBox.autoRangeEnabled()[1]
    assert plotItem.vb.autoRangeEnabled()[1]
    chart.setAutoRange()
    assert viewBox.autoRangeEnabled()[1]

    # recoloring recolors the axis
    chart.setCurveColor('b', '#123456')
    assert axis.pen().color().name() == '#123456'

    # added curves share the main axis, which goes neutral with two curves
    chart.addCurve('c', DataPointBuffer([0.0], [1.0]))
    assert list(chart.axisViews) == ['b']
    assert plotItem.getAxis('left').labelText == ''
    chart.setOwnAxis('c', True)
    assert list(chart.axisViews) == ['b', 'c']
    assert chart.curveAxis('a').pen().color() == chart.curveColor('a')
    # a removed curve loses its axis, it gets it back when shown again
    chart.removeCurve('b')
    assert list(chart.axisViews) == ['c']
    assert viewBox.scene() is None and axis.scene() is None
    chart.addCurve('b', DataPointBuffer([0.0], [1.0]))
    assert list(chart.axisViews) == ['c', 'b']
    # all curves may have an own axis
    chart.setOwnAxis('a', True)
    assert list(chart.axisViews) == ['c', 'b', 'a']

    # off: the curves share the main axis again
    for name in 'abc':
        chart.setOwnAxis(name, False)
    assert chart.axisViews == {}
    assert all(c.getViewBox() is plotItem.vb for c in chart.plotCurves.values())
    assert set(plotItem.listDataItems()) == set(chart.plotCurves.values())
    assert plotItem.getAxis('left').labelText == ''


def test_separate_axes_from_config(makeChart):
    chart = makeChart(SeparateYAxes=True)
    for name in 'abc':
        chart.addCurve(name, DataPointBuffer([0.0], [0.0]))
    # all curves but the first one get an own axis, the plot menu has no global switch any more
    assert list(chart.axisViews) == ['b', 'c']
    assert not any('Y Axes' in getattr(a, 'text', lambda: '')() for a in chart.scene().contextMenu)
    chart.setOwnAxis('b', False)
    assert list(chart.axisViews) == ['c']


@pytest.mark.parametrize("own", ['b', 'ab'])
def test_moving_window_follows_curves_with_own_axis(makeChart, qtbot, own):
    """ the main view box has to take its time range from the curves with an own axis too """
    chart = makeChart(MovingWindowSize=10)
    chart.resize(600, 400)
    chart.show()
    qtbot.waitExposed(chart)
    viewBox = chart.getPlotItem().vb
    t = np.arange(0, 5, 0.1)
    for name in 'ab':
        chart.addCurve(name, DataPointBuffer(list(t), list(np.sin(t))))
    for name in own:
        chart.setOwnAxis(name, True)
    for end in (20, 30):
        t = np.arange(0, end, 0.1)
        chart.updateCurves({name: DataPointBuffer(list(t), list(np.sin(t))) for name in 'ab'})
        qtbot.wait(20)
        lo, hi = viewBox.viewRange()[0]
        assert lo == pytest.approx(end - 10.1, abs=1) and hi == pytest.approx(end, abs=1)


def test_curve_scale(makeChart):
    from pywisp.buffer import DataPointBuffer
    chart = makeChart(MovingWindowEnable=False)
    buf = DataPointBuffer()
    for i in range(5):
        buf.addValue(float(i), float(i))
    chart.addCurve('a', buf)
    chart.setOwnAxis('a', True)
    chart.setCurveScale('a', 2.5)
    assert list(chart.plotCurves['a'].getData()[1]) == [2.5 * i for i in range(5)]
    assert chart.curveLabel('a') == 'a \u00d72.5' and chart.curveAxis('a').labelText == 'a \u00d72.5'
    assert list(buf.values) == [0.0, 1.0, 2.0, 3.0, 4.0]
    # kept when the curve is removed and shown again
    chart.removeCurve('a')
    chart.addCurve('a', buf)
    assert chart.curveScale('a') == 2.5 and chart.plotCurves['a'].getData()[1][-1] == 10.0
    chart.setCurveScale('a', 1)
    assert chart.curveLabel('a') == 'a'


def test_update_curves_with_another_buffer(makeChart, monkeypatch):
    # e.g. another measurement or rebuilt parameter buffers, the cached samples of the old one are dropped
    chart = makeChart(MovingWindowEnable=False)
    monkeypatch.setattr(chart, '_sampleStep', lambda x: 1)
    chart.addCurve('a', DataPointBuffer([0.0, 1.0, 2.0], [1.0, 1.0, 1.0]))
    chart.updateCurves({'a': DataPointBuffer([0.0, 3.0, 4.0, 5.0], [5.0, 5.0, 6.0, 6.0])})
    x, y = curveData(chart, 'a')
    assert list(x) == [0.0, 3.0, 4.0, 5.0] and list(y) == [5.0, 5.0, 6.0, 6.0]


def test_moving_window_starts_at_edge(makeChart, monkeypatch):
    # a parameter unchanged for longer than the window still shows its held value across the window
    chart = makeChart(MovingWindowEnable=True, MovingWindowSize=10)
    monkeypatch.setattr(chart, '_sampleStep', lambda x: 1)
    chart.addCurve('p', DataPointBuffer())
    chart.addCurve('d', DataPointBuffer())
    chart.updateCurves({'p': DataPointBuffer([0.0, 100.0], [3.0, 3.0]),
                        'd': DataPointBuffer([0.0, 20.0, 100.0], [0.0, 1.0, 2.0])})
    x, y = curveData(chart, 'p')
    assert list(x) == [90.0, 100.0] and list(y) == [3.0, 3.0]
    x, y = curveData(chart, 'd')
    assert list(x) == [90.0, 100.0] and list(y) == [1.875, 2.0]
    chart.setCurveStepMode('d', 'left')
    chart.updateCurves({'d': DataPointBuffer([0.0, 20.0, 100.0], [0.0, 1.0, 2.0])})
    assert list(curveData(chart, 'd')[1]) == [1.0, 2.0]
