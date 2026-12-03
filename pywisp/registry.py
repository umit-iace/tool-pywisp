# -*- coding: utf-8 -*-
from .experimentModules import ExperimentModule
from .connection import Connection

class Registry(dict):
    # keyed by the name of the base class, so the core does not import the visualizers (QtWidgets)
    def __init__(self):
        super().__init__(ExperimentModule={}, Connection={}, Visualizer={}, MeasurementStore={})

    def register(self, type, mod):
        if not issubclass(mod, type):
            raise TypeError(f"Cannot register {mod} as {type}!")
        classes = self[type.__name__]
        if mod in classes.values():
            raise ValueError(f'class {mod} already registered as {type}')
        if mod.__name__ in classes:
            raise ValueError(f'another class named {mod.__name__} is already registered as {type}')
        classes[mod.__name__] = mod

_registry = Registry()

def registerExperimentModule(expCls):
    """
    hook to register a module in the pywisp framework
    :param expCls: class to be registered
    """
    _registry.register(ExperimentModule, expCls)

def getRegisteredExperimentModules():
    """
    hook to retrieve registered experiment modules
    :return: list of experiment modules
    """
    return _registry['ExperimentModule']


def registerConnection(connCls):
    """
    hook to register a connection in the pywisp framework, several connections can be registered,
    the user selects the active one in the gui, the first one is the default
    :param connCls: class to be registered
    """
    _registry.register(Connection, connCls)

def getRegisteredConnections():
    """
    hook to retrieve registered connections
    :return: list of connection classes
    """
    return _registry['Connection']


def registerMeasurementStore(storeCls):
    """
    hook to register the store persisting the measurements (default: :class:`pywisp.store.SqliteStore`)
    :param storeCls: subclass of :class:`pywisp.store.MeasurementStore`
    """
    from .store import MeasurementStore
    _registry.register(MeasurementStore, storeCls)

def getMeasurementStoreClass():
    """
    :return: the registered measurement store class (the first one), else :class:`pywisp.store.SqliteStore`
    """
    from .store import SqliteStore
    return next(iter(_registry['MeasurementStore'].values()), SqliteStore)


def registerVisualizer(visCls):
    """
    hook to register a visualizer for the experiment GUI
    :param visCls: class to be registered
    """
    from .visualization import Visualizer
    _registry.register(Visualizer, visCls)

def getRegisteredVisualizers():
    """
    hook to retrieve registered visualizers
    :return: list of visualizer classes
    """
    return _registry['Visualizer']
