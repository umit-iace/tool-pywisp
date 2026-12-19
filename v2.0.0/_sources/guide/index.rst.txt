=====
Guide
=====

This guide shows how to configure the remote part for a test rig.
Most of the time this is some kind of PC that is connected to the rig and can be used
to start and stop experiments as well as to collect and visualize measurements.
Regarding the code on the test rig itself, please refer to the `tool-libs
<https://github.com/umit-iace/tool-libs>`_ documentation.

To visualize and control a test rig with PyWisp some files are needed that are summarized in a project. Each project
must include the following files:

- ``connection.py``: The implementation of all :mod:`pywisp.connection`.
- Files for the :mod:`pywisp.experimentModules`: It is recommended to have one file for each module, i.e. `controller`,
  `testbench`. For detailed information see :ref:`chapter_examples`.
- ``visualization.py``: The implementation of all :mod:`pywisp.visualization`.
- ``default.sreg``: The definition of all experiments.
- ``main.py``: Main file to register all needed :mod:`pywisp.experimentModules`, :mod:`pywisp.connection`,
  :mod:`pywisp.visualization` and starts the GUI.

PyWisp is based on PyQt6. Projects written for former versions using PyQt5 have to be adapted, since both cannot be
used in the same program:

- Import Qt classes from ``PyQt6`` instead of ``PyQt5``, e.g. ``from PyQt6.QtWidgets import QApplication``.
- Call ``app.exec()`` instead of ``app.exec_()``.
- Enums have to be fully qualified, e.g. ``Qt.AlignmentFlag.AlignLeft`` instead of ``Qt.AlignLeft``.
- Visualizers using matplotlib directly import the canvas from ``matplotlib.backends.backend_qtagg``.

Connection
----------

Before anything can happen, it is necessary to implement a communication channel to the rig.
PyWisp already comes with generic connection types like
:class:`pywisp.connection.SerialConnection` for communication over serial ports like USB as well
:class:`pywisp.connection.TcpConnection` or :class:`pywisp.connection.UdpConnection` for Socket based communication.

To implement your specific connection, just derive from
:class:`pywisp.connection.Connection` or one of the classes mentioned above.
Its ``_connect`` method is called in the reader thread of the connection, so it may block, e.g. until a
timeout, but must not access the gui. Scripts without a gui can use the blocking
:meth:`pywisp.connection.Connection.open` instead of :meth:`pywisp.connection.Connection.openAsync`.
The actual settings such as ports and baud rate can also be changed in the GUI later on.
The generic example offers its rig over UDP and TCP:

.. literalinclude:: ../../examples/generic/visu/connection.py
   :language: python
   :lines: 5-22

Register every connection the rig offers in ``main.py``, the first one is selected by default:

.. code-block:: python

    pw.registerConnection(Udp)
    pw.registerConnection(Tcp)

The user selects the active connection in the ``Connections`` menu or in the drop-down of the toolbar while
disconnected, the choice is remembered. Only the active connection is opened, all experiment modules use it.
The entry of a serial connection in the menu opens a list of the available serial devices (e.g. ``/dev/ttyUSB0``),
choosing one sets the port of the connection and selects it. ``Settings`` below the connections opens a dialog
with the settings of the registered connections: choose a connection in its drop-down to edit its ip address and
port (socket) or its port and baud rate (serial). OK stores the values in the ``settings`` of the connection
classes, the active connection stays the same. The menu entries are disabled while connected.

ExperimentModule
----------------

The experiment module class is needed to implement the different parts of the test rig, like trajectory, controller and
testbench handling itself. To implement your functionality, derive from it and then implement the following:

First, declare the following member variables:

- :attr:`publicSettings`:``dict`` -- Settings for the module that will be exposed in the GUI and can be changed by the user (e.g.
  controller gains).
- :attr:`dataPoints`:``list[str]`` -- Labels of the measurements that come from the test rig to be used for plots.
- :attr:`dataPointElements`:``dict[str, list[str]]`` -- Optional names of the elements of array data points, see below.

A module does not name its connection, it sends and receives via the active one. Its name (the name of the
connection class) is available as ``self.connection`` and updated when the user selects another connection,
e.g. to pack frames differently per connection. The former class attribute ``connection`` is not needed any more,
it is ignored and logged as deprecated.

Then, implement the following methods that are invoked when data is sent *from* PyWisp *to* the test rig:

- :meth:`getStartParams`: return parameters that should be set on experiment start.
- :meth:`getStopParams`: return parameters that should be set on experiment end.
- :meth:`getParams`: return parameters that should be set after start and during the experiment.

All of these 3 functions must return a list of dicts each representing a data frame to be sent to the rig.
They receive one positional argument, which is a list of the currently set :attr:`publicSettings` of the module.
For more information on data frames, please refer to :ref:`communication_layer`. To just send one bool value, an implementation
could look like

.. literalinclude:: ../../examples/generic/visu/testbench.py
   :language: python
   :lines: 21-32

Finally, the measurement data from the rig must be processed, to do so implement :meth:`handleFrame`
to handle frames from test rig such that it can be shown in the GUI. It returns ``None`` for frames that are not
meant for the module. A data point may also hold a 1d array, e.g.
``{'Time': t, 'DataPoints': {'state': np.array(data[1:])}}``. Its elements are shown as ``state.1`` ... ``state.n``
below ``state`` in the data point list and can be plotted and exported like any other data point. To name them,
declare e.g. ``dataPointElements = {'state': ['pos', 'phi1', 'phi2']}``, they are prefixed with the data point,
``state.pos`` etc.; elements beyond the given names keep the default name, e.g. ``state.4``. The names must be unique
within the data point and must not be a number other than its own position. Visualizers
get the whole arrays, ``buffers['state'].values[-1]`` is the latest one.

All four methods are optional, the default implementations send nothing and ignore all frames.

PyWisp creates an instance of the module when an experiment using it is applied and keeps it until another
experiment is applied. Hence, state like a cached trajectory can be stored in attributes, initialize them in
``__init__`` after calling ``super().__init__()``. The member variables listed above have to remain class attributes.

The current values of the settings are available by name in :attr:`settings`, e.g. ``self.settings['gain']``. They hold
the values of the applied experiment and are updated right before one of the three parameter methods is called, so
:meth:`handleFrame` always sees the values that have been sent to the rig last.

For actual implementations please refer to the :ref:`chapter_examples` section.

Visualizer
----------

It is possible to have different visualizers registered.
They can be selected in GUI at runtime.
Currently, only visualizers based on matplotlib are available.
To visualize your rig, derive from
:class:`~pywisp.visualization.MplVisualizer` and implement
:func:`~pywisp.visualization.MplVisualizer.update`.
To update the canvas, it is recommended to use

.. code-block:: python

    self.canvas.draw_idle()

The GUI offers light and dark themes (``View`` → ``Theme``), the button at the right end of the toolbar
switches between the last used light and dark theme. The axes of a
:class:`~pywisp.visualization.MplVisualizer` follow the theme, visualizers drawing further elements in theme
colors override :func:`~pywisp.visualization.Visualizer.updateTheme`, it is called after loading the
visualizer and after every switch.

``Options`` → ``Save Animation`` saves every frame of the animation as png into a folder chosen when checking it,
named ``<start time>_<NNNN>.png``. Unchecking stops saving. The item is only shown if the visualizer implements
:func:`~pywisp.visualization.Visualizer.saveFrame` (``MplVisualizer`` saves its figure, ``VtkVisualizer`` the
rendered scene), and the visualizer has to call :func:`~pywisp.visualization.Visualizer.saveIfChecked` at the end of
:func:`~pywisp.visualization.Visualizer.update`, after drawing:

.. code-block:: python

    def update(self, dataPoints):
        ...
        self.draw()
        self.saveIfChecked()

A visualizer that still overrides ``saveIfChecked`` itself (formerly required for vtk visualizers) is treated as not
saving frames, remove the override and implement ``saveFrame(fileName)`` instead.

For detailed information see the :ref:`chapter_examples` section.

Remote Widgets
--------------

The `Remote Widgets` give the opportunity to change the :attr:`publicSettings` of the
:mod:`pywisp.experimentModules` without editing them by hand in the tree view.

Currently, the following types are available:

* Push Button
* Slider
* Switch

To use the widgets, either right click in the ``Remote`` dock container in the GUI,
select ``Add widget`` and follow the wizard, or manually define them under the ``Remote`` part
of your experiment configuration (an ``.sreg`` as explained below) like so:

.. literalinclude:: ../../examples/bur/client/default.sreg
   :language: yaml
   :lines: 23-45

Widgets can be moved by dragging them with the right mouse button. Their place is stored in the optional
``position`` entry, given as ``[x, y]`` in pixels. Widgets without a position are arranged in two columns.

Widgets created, changed, moved or removed in the GUI are not saved automatically. Use ``File`` →
``Save experiments`` (``Ctrl+S``) to write all
experiments back to the loaded ``.sreg`` file, ``Save experiments as ...`` writes them to a new file. The current
parameter values of the applied experiment are saved as well, a setting is written if it is already in the file or
differs from the default of its module. After restoring a past measurement the parameters are not saved. Experiments
that could not be loaded are written unchanged. Since comments and formatting of the file are lost, the original file is
kept as ``.sreg.bak`` before it is overwritten for the first time. To only export the widgets of the current
experiment, ``Copy remote source`` in the context menu copies them to the clipboard.

Measurements database
---------------------

Measurements are stored in ``measurements.db`` (SQLite) in the folder of the loaded ``.sreg`` file, in the working
directory if none is loaded. Opening or saving experiments in another folder switches to the database there. The list
``Last Measurements`` shows experiment, start time and duration of the stored measurements, their data is loaded
when a measurement is restored with a double click. A running measurement is written every 5 s and when it stops,
so after a crash it is listed as ``(aborted)`` with the data written up to then. ``Delete`` in the context menu
removes a finished measurement permanently.

The tables are ``measurement`` (one row per run: number, name, start/stop time, duration and the experiment as JSON),
``parameter`` (the settings confirmed by the rig with their time) and ``chunk`` (the samples of each data point as
float64 blocks). The schema version is kept in ``PRAGMA user_version``.

One instance writes to a folder, it holds the lock file ``measurements.db.lock``. Another instance on the same folder
shows the measurements read-only and does not store its own, it offers to take over the lock if the first one no
longer runs.

To store measurements elsewhere, register a subclass of :class:`pywisp.store.MeasurementStore` with
:func:`pywisp.registerMeasurementStore` before starting the gui.

Heartbeat
---------

While connected and no experiment runs, `PyWisp` sends a heartbeat every 500 ms, from opening the connection
until it is closed. Servers that serve one client at a time, like the B&R example (:doc:`../examples/tcp`), drop a
client that sends nothing for 3 s. A connection sets the interval with
:attr:`~pywisp.connection.Connection.heartbeatInterval`, ``0`` sends none, e.g. for a rig that does not support
heartbeats:

.. code-block:: python

    class Serial(SerialConnection):
        heartbeatInterval = 0  # the rig does not support heartbeats

A rig can stop the experiment by itself if the heartbeat stops during a run, e.g. because the connection is
interrupted. The ``Config`` section of the ``.sreg`` file sets the interval of the heartbeat during a run:

.. code-block:: yaml

    HeartbeatTime: 100  # send a heartbeat every 100ms during a run

With zero or without the entry no heartbeat is sent during the run, after it the heartbeat of the connection
continues. ``Heartbeat`` below the experiment list shows the interval of the applied experiment and changes it, also
during a run, ``Save experiments`` writes it to the file. Rigs built on tool-libs without heartbeat timeout ignore heartbeats. The B&R servers stop a run that
gets no heartbeat for 1 s and drop a silent client after 3 s, so they need both. If the rig misses the heartbeat, it stops the experiment and reports it with a control
frame (see :ref:`control_frame`): `PyWisp` stops the experiment in the GUI and keeps the connection.
Note that the embedded code on the rig itself also has to be configured to expect such a packet.
Refer to the `tool-libs <https://github.com/umit-iace/tool-libs>`_ documentation for details.

Logging
~~~~~~~

Importing pywisp does not touch the logging configuration. When the :class:`pywisp.MainGui` is created, it sets up
console output with level ``INFO``, unless the application has configured logging before, e.g. with
``logging.basicConfig()``. Scripts that do not create the GUI can call :func:`pywisp.setupLogging` to get the same
output.

Plots and View
~~~~~~~~~~~~~~

The plots are shown as tabs in the plot area in the center of the GUI, between the docks on the left and the ``Data``
dock on the right. If a visualizer is registered, the plot area starts with the animation, otherwise with an ``Add plot`` button
like after closing all plots (and the visualizer selection in the toolbar is left out). The ``+`` after the last tab of each tab group adds a plot.
A double click on a plot tab edits its title in place (``Enter`` applies it, ``Esc`` cancels), a right click offers
``Rename`` and ``Close``, and the ``×`` of the tab or a middle click closes the plot. The animation cannot be closed.
The ``Data`` dock lists the data points of the experiment. A checked data point is shown in the current plot, that is the plot
that was shown or clicked last, its name is shown above the list. Checking a data point without a plot adds one. A
right click on a checked data point changes the color of its curve or its interpolation, linear or zero-order hold.
Below the list, the moving window of the current plot is switched on or off and its length is set in seconds, the
same as in the context menu of the plot.

``Own Y axis`` in the context menu of a checked data point shows its curve on its own y axis to the right, in the
color of the curve, the other curves keep the left axis. The axes scale automatically. Dragging or
scrolling on an axis changes its range and turns its automatic scaling off, ``Auto Range All`` turns it on again for
all axes, a right click on an axis offers it for that axis alone. Dragging and scrolling in the plot itself moves the
time axis and the left axis.

All docks can be moved: dragged onto another dock they become tabs, dragged to its side they are shown next to it.
In the plot area a plot or the animation is moved by its tab: dragged along the tab bar it changes its place among
the tabs, dragged out of the bar onto the side of another plot it is shown left, right, above or below it, like in
JupyterLab. Plots and the animation stay in the plot area, a tab dropped elsewhere goes back. The other docks are
arranged around the plot area. Views saved by versions with the ``Data`` dock inside the plot area are not
restored, the standard view is used instead.
``View > Save view as default`` stores the arrangement for the user, it is restored at the next start and by
``View > Load default view``. ``View > Reset default view`` returns to the standard view.

Plot Configuration
~~~~~~~~~~~~~~~~~~

Additionally, the plot and visualization have some configuration parameters. These are:

* RefreshTime: Update interval of the visualization/plot data
* MovingWindow: Moving Window of the plot visualization

They can be set interactively by right-clicking the plot in the GUI and in the Config menu.
To save the configuration the ``default.sreg`` ``Config`` section can be extended with the keys:

.. code-block:: yaml

    RefreshTime:         <time in ms>
    MovingWindowSize:    <time in s>
    MovingWindowEnable:  <True..enable moving window, False..disable moving window>
    downsamplingMethod:  <peak, mean, subsample or off>
    SeparateYAxes:       <True..each curve but the first on its own y axis, False..one y axis for all curves>

The configuration file is checked when it is loaded. Unknown keys, settings that do not
exist in a module and malformed remote widgets are reported in the log. Experiments that
reference experiment modules which are not registered are skipped, a dialog names them. If no experiment
can be loaded, an error dialog appears and the experiments loaded before are kept.

For detailed information see the :ref:`chapter_examples` section.

default.sreg
------------

The ``default.sreg`` file constitutes the standard configuration file for `PyWisp`. It uses a ``yaml`` syntax.
At startup `PyWisp` loads the file given with ``-c/--config <file>``, e.g. ``uv run main.py -c other.sreg``,
otherwise ``default.sreg`` from the working directory or the directory of the main script. Without one it starts
with an empty list. ``File`` → ``Open experiments ...`` (``Ctrl+O``) loads another ``.sreg`` file while no experiment
runs.
Below an example configuration with two experiments is presented:

.. code-block:: yaml

    # default experiment file that is loaded when the gui starts up

    - Name: TestSystem

      Test:
        Value1: 11.2
        Value2: 22.1
        Value3: 4
        Value4: 1

    - Name: RunSystem

      SeriesTrajectory:
       StartTime: 5
       StartValue: 28.0
       EndTime: 70
       EndValue: 5.0

      Test:
        Value1: 11.2
        Value2: 22.1
        Value3: 4
        Value4: 1

      Remote:
        PushExample:
          Module: Test
          Parameter: Value1
          valueOn: '99.99'
          widgetType: PushButton
          shortcut: P

      Visu:
        MplExampleVisualizer:

      Config:
        RefreshTime: 40  # [] = ms, update interval of the GUI plots
        MovingWindowSize: 5  # [] = s
        MovingWindowEnable: True

In this example `Test` and `SeriesTrajectory` are derived :mod:`pywisp.experimentModules` classes. The settings below
of `Remote` configures a Push Button, that is connected to ´Value1` of the :mod:`pywisp.experimentModules` class
`Test`. The 'Config' section shows the settings for the plot configuration.

A `MultiButton` sets several parameters with a single click, e.g. as an emergency stop that sets the speed of
multiple motors to zero. Instead of `Module` and `Parameter` it has a list of `targets`, all of them are sent
to the bench at once:

.. code-block:: yaml

      Remote:
        Stop:
          widgetType: MultiButton
          shortcut: Esc
          targets:
            - {Module: Motor1, Parameter: speed, value: 0}
            - {Module: Motor2, Parameter: speed, value: 0}

In the widget editor the shortcut is recorded by pressing a key in the shortcut field, Backspace or Delete clear it.
Escape and Space can be used as shortcuts as well.

Own widget types can be added by deriving from :class:`pywisp.MovableWidget` and a Qt widget and registering the
class with :func:`pywisp.registerRemoteWidget`. The class defines its ``widgetType`` used in the config files, its
required and optional keys, how it is created from its config, the settings in the widget editor and the parameters
it sets when activated, see :class:`pywisp.widgets.remote.MovablePushButton` for an example. The config files, the
widget editor and the remote dock then handle the new type like the built in ones:

.. code-block:: python

    import pywisp as pw
    from pywisp.widgets.remote import MovablePushButton

    class Doubler(MovablePushButton):
        """ sends twice the configured value """
        widgetType = 'Doubler'

        def updates(self):
            return [(self.module, self.parameter, 2 * float(self.valueOn))]

    pw.registerRemoteWidget(Doubler)

For detailed information see the :ref:`chapter_examples` section.


