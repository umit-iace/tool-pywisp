===================================================================
PyWisp - Python based Weird visualisation for test bench prototypes
===================================================================

.. image:: https://github.com/umit-iace/tool-pywisp/actions/workflows/test.yml/badge.svg?branch=master
   :target: https://github.com/umit-iace/tool-pywisp/actions/workflows/test.yml
   :alt: Tests

.. image:: https://img.shields.io/pypi/v/pywisp.svg
   :target: https://pypi.org/project/pywisp/
   :alt: PyPI

.. image:: https://github.com/umit-iace/tool-pywisp/actions/workflows/docs.yml/badge.svg?branch=master
   :target: https://umit-iace.github.io/tool-pywisp/
   :alt: Documentation

.. readme-intro-start

PyWisp stands for *Python based Weird visualisation for test bench prototypes*.

PyWisp is targeted at students and researchers working in control engineering.
It helps to implement and run a communication and visualization for a test bench.
Inspired by `PyMoskito <https://github.com/cklb/pymoskito>`_ it is easy to use, if you run your simulations in it.
It uses a modular structure to design a control flow for the test bench or rig.

.. readme-intro-end

Documentation can be found at https://umit-iace.github.io/tool-pywisp/.

.. image:: https://raw.githubusercontent.com/umit-iace/tool-pywisp/master/docs/images/pywisp.png
   :alt: Image showing the toolbox at work

.. readme-features-start

Features
--------

* Connects to the rig over serial (USB), TCP or UDP, several connections can be registered and switched in the GUI
* Experiments with their parameters are defined in YAML files (``.sreg``), parameters can be changed while running
* Plots the data of the rig live with downsampling and export of the data
* 2D and 3D visualization of the rig with Matplotlib or VTK, also saved as animation
* Remote widgets (buttons, sliders, switches) and gamepad control to change parameters at runtime
* Measurements are stored in a database next to the experiment file and can be reloaded later
* Log messages of the rig are shown in the GUI
* Reliable protocol (MIN framing) with heartbeat, start confirmation and a checksum of all sent parameters

The rig side, on a microcontroller (e.g. STM32) or as a desktop simulation, is written in C++ with
`tool-libs <https://github.com/umit-iace/tool-libs>`_, which implements the counterpart of the protocol.

.. readme-features-end

.. readme-start-start

Getting Started
---------------

Install PyWisp from PyPI::

    $ pip install pywisp

Write a small script that registers the classes of your rig and starts the GUI::

    import sys
    import pywisp as pw
    from PyQt6.QtWidgets import QApplication

    from connection import MyConnection      # a pw.SerialConnection, pw.TcpConnection or pw.UdpConnection
    from testbench import MyModel            # a pw.ExperimentModule

    if __name__ == '__main__':
        pw.registerConnection(MyConnection)
        pw.registerExperimentModule(MyModel)
        app = QApplication(sys.argv)
        form = pw.MainGui()
        form.show()
        app.exec()

and start it next to a ``default.sreg`` with your experiments::

    $ python main.py

A complete example with a simulated double pendulum, the rig code built on tool-libs and the PyWisp application,
is in `examples/generic <https://github.com/umit-iace/tool-pywisp/tree/master/examples/generic>`_.

.. readme-start-end
