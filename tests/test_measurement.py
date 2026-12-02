import numpy as np
import pytest

from pywisp.measurement import Measurement, addDataPointValue, elementName


def test_running_measurement():
    exp = {'Name': 'First', 'Dummy': {'gain': 2.0}}
    meas = Measurement(3, exp, ['x', 'y'])
    assert meas.running
    assert meas.name == 'First'
    assert meas.label() == "3: First ~current~"
    assert set(meas.dataPointBuffers) == {'x', 'y'}
    # the settings are a copy, later changes of the experiment do not leak in
    exp['Dummy']['gain'] = 5.0
    assert meas.experiment['Dummy']['gain'] == 2.0


def test_finish():
    meas = Measurement(1, {'Name': 'A'}, [])
    meas.finish()
    stopTime = meas.stopTime
    assert not meas.running
    assert meas.label() == "1: A"
    meas.finish()
    assert meas.stopTime == stopTime


def test_array_data_point():
    buffers = Measurement(1, {'Name': 'A'}, ['x', 'state']).dataPointBuffers
    assert not addDataPointValue(buffers, 'x', 1.0, 5.0)
    assert addDataPointValue(buffers, 'state', 1.0, np.array([1.0, 2.0]))
    assert not addDataPointValue(buffers, 'state', 2.0, [3.0, 4.0])
    assert list(buffers) == ['x', 'state', 'state.1', 'state.2']
    assert list(buffers['x'].values) == [5.0]
    assert list(buffers['state'].values[-1]) == [3.0, 4.0]
    assert list(buffers['state.1'].time) == [1.0, 2.0] and list(buffers['state.1'].values) == [1.0, 3.0]
    assert list(buffers['state.2'].values) == [2.0, 4.0]

    # a longer array adds elements, earlier values are missing
    assert addDataPointValue(buffers, 'state', 3.0, (5.0, 6.0, 7.0))
    assert list(buffers['state.3'].time) == [1.0, 2.0, 3.0] and buffers['state.3'].values[-1] == 7.0
    assert np.isnan(buffers['state.3'].values[0])


@pytest.mark.parametrize('names, expected', [
    (None, ['state.1', 'state.2', 'state.3', 'state.4', 'state.5']),
    ([], ['state.1', 'state.2', 'state.3', 'state.4', 'state.5']),
    (['phi', 'theta'], ['state.phi', 'state.theta', 'state.3', 'state.4', 'state.5']),
    (['a', 'b', 'c', 'd', 'e'], ['state.a', 'state.b', 'state.c', 'state.d', 'state.e']),
    (['a', 'b', 'c', 'd', 'e', 'unused'], ['state.a', 'state.b', 'state.c', 'state.d', 'state.e']),
])
def test_element_name(names, expected):
    assert [elementName('state', i, names) for i in range(5)] == expected


def test_named_array_elements():
    buffers = Measurement(1, {'Name': 'A'}, ['state']).dataPointBuffers
    assert addDataPointValue(buffers, 'state', 1.0, [1.0, 2.0], ['phi'])
    assert addDataPointValue(buffers, 'state', 2.0, [3.0, 4.0, 5.0], ['phi'])
    assert list(buffers) == ['state', 'state.phi', 'state.2', 'state.3']
    assert buffers['state.phi'].parent is buffers['state'] and list(buffers['state.phi'].values) == [1.0, 3.0]
    assert list(buffers['state.2'].values) == [2.0, 4.0]


def test_invalid_data_point_values():
    buffers = Measurement(1, {'Name': 'A'}, ['state']).dataPointBuffers
    with pytest.raises(KeyError):
        addDataPointValue(buffers, 'unknown', 0.0, 1.0)
    with pytest.raises(ValueError):
        addDataPointValue(buffers, 'state', 0.0, np.zeros((2, 2)))
    # a bad element adds nothing
    with pytest.raises(ValueError):
        addDataPointValue(buffers, 'state', 0.0, [1.0, 'a'])
    assert list(buffers) == ['state'] and len(buffers['state']) == 0


def test_log_parameters():
    meas = Measurement(1, {'Name': 'A'}, [])
    assert meas.parameters == {} and meas.lastTime == 0.0
    values = [1, 2]
    meas.logParameters(0.0, [('Dummy', 'gain', 2.0), ('Dummy', 'list', values)])
    values.append(3)
    meas.logParameters(1.5, [('Dummy', 'gain', 3.0)])
    assert meas.parameters == {'Dummy.gain': [(0.0, 2.0), (1.5, 3.0)], 'Dummy.list': [(0.0, [1, 2])]}


def test_parameter_buffers():
    meas = Measurement(1, {'Name': 'A'}, [])
    assert meas.parameterBuffers() == {}
    meas.logParameters(0.0, [('Dummy', 'gain', 2.0), ('Dummy', 'on', True), ('Dummy', 'mode', 'fast'),
                             ('Dummy', 'vec', [1, 2])])
    assert list(meas.parameterBuffers()['Dummy.gain'].values) == [2.0, 2.0]
    meas.lastTime = 1.0
    meas.logParameters(1.0, [('Dummy', 'gain', 3.0), ('Dummy', 'vec', [4, 5])])
    meas.lastTime = 2.5
    buffers = meas.parameterBuffers()
    # strings cannot be plotted, arrays are split into their elements like data points
    assert set(buffers) == {'Dummy.gain', 'Dummy.on', 'Dummy.vec', 'Dummy.vec.1', 'Dummy.vec.2'}
    # each value is held up to the next one, the last one up to the last data
    assert list(buffers['Dummy.gain'].time) == [0.0, 1.0, 1.0, 2.5]
    assert list(buffers['Dummy.gain'].values) == [2.0, 2.0, 3.0, 3.0]
    assert list(buffers['Dummy.on'].time) == [0.0, 2.5] and list(buffers['Dummy.on'].values) == [1.0, 1.0]
    assert list(buffers['Dummy.vec.2'].values) == [2.0, 2.0, 5.0, 5.0]
