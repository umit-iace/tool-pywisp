# -*- coding: utf-8 -*-
"""
Measurements recorded by running an experiment.
"""
import copy
import time

from .buffer import DataPointBuffer

__all__ = ["Measurement", "addDataPointValue", "elementName"]


def elementName(name, index, names=None):
    """
    Name of the element `index` (counted from 0) of the array data point `name`: `name.<names[index]>`
    if given, else `name.<index + 1>`.
    """
    return f"{name}.{names[index] if names and index < len(names) else index + 1}"


def addDataPointValue(buffers, name, time, value, elementNames=None):
    """
    Adds the value of the data point `name` to its buffer in `buffers`.

    A buffer receiving 1d arrays (e.g. numpy arrays or lists) stores them as rows, its
    elements are added to `buffers` as :class:`pywisp.buffer.ElementBuffer`, named by
    :func:`elementName` from `elementNames` (default `name.1` ... `name.n`).

    :return: `True` if new element buffers have been added
    :raises KeyError: if `name` has no buffer
    :raises TypeError, ValueError: if the value is neither a number nor a 1d array of numbers
    """
    buf = buffers[name]
    buf.addValue(time, value)
    created = False
    for idx in range(buf.columns or 0):
        key = elementName(name, idx, elementNames)
        if key not in buffers:
            buffers[key] = buf.column(idx)
            created = True
    return created


class Measurement:
    """
    Data and settings of one run of an experiment.

    :param number: running number of the measurement, shown in the gui
    :param experiment: settings of the experiment as returned by
        :meth:`pywisp.experiments.ExperimentInteractor.getExperiment`, a copy is stored
    :param dataPointNames: names of the data points to record
    """

    def __init__(self, number, experiment, dataPointNames):
        self.number = number
        self.experiment = copy.deepcopy(experiment)
        self.dataPointBuffers = {name: DataPointBuffer() for name in dataPointNames}
        self.startTime = time.time()
        self.stopTime = None
        #: values of the settings confirmed by the rig: {'Module.setting': [(time, value), ...]}
        self.parameters = {}
        #: [s] time of the last received data, changed parameters are logged at this time
        self.lastTime = 0.0

    def logParameters(self, t, changes):
        """
        Logs changed settings.
        :param t: [s] time of the change
        :param changes: list of (module, setting, value)
        """
        for module, key, value in changes:
            self.parameters.setdefault(f"{module}.{key}", []).append((t, copy.deepcopy(value)))

    def parameterBuffers(self):
        """
        The logged settings as buffers to plot like data points: each value is held up to the next one, the
        last one up to :attr:`lastTime`. Bools are 0/1, arrays are split into their elements (see
        :func:`addDataPointValue`), settings with other values are left out.
        :return: {'Module.setting': buffer, 'Module.setting.1': element buffer, ...}, built anew on each call
        """
        buffers = {}
        for name, log in self.parameters.items():
            buffers[name] = DataPointBuffer()
            ends = [t for t, _ in log[1:]] + [max(self.lastTime, log[-1][0])]
            for (t, value), end in zip(log, ends):
                try:
                    addDataPointValue(buffers, name, t, value)
                    addDataPointValue(buffers, name, end, value)
                except (TypeError, ValueError):
                    pass
            if not len(buffers[name]):
                del buffers[name]
        return buffers

    @property
    def name(self):
        return self.experiment.get('Name', '')

    @property
    def running(self):
        return self.stopTime is None

    def finish(self):
        """ marks the measurement as finished, calling it again has no effect """
        if self.running:
            self.stopTime = time.time()

    def label(self):
        """ text shown in the list of measurements """
        text = f"{self.number}: {self.name}"
        return text + " ~current~" if self.running else text
