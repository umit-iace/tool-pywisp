==============================
Server for the TCP-B&R example
==============================

.. sphinx-marker

Requirements
^^^^^^^^^^^^

For the usage of the B&R code the following programs are needed:

- B&R Automation Studio 4.4 (the project is saved with 4.4.6.71 SP)

Usage
^^^^^

Open ``br_server.apj`` in Automation Studio and build it. Start the simulation (ARsim) or a PLC and transfer the
project to it. The server listens on TCP port 50007, the ip is set in the ``connection.py`` of the client
(``127.0.0.1`` for ARsim on the same pc).

``../test/arsim_test.py`` does build, ARsim start and a TCP integration test in one step, see its README.

Structure
^^^^^^^^^

Both tasks run in ``Cyclic#4`` (100 ms), ``ControlLoop`` before ``TcpIpServer``:

- ``ControlLoop`` computes the ramp (``trajData.dOutput``) and interpolates the received series
  (``trajData.dSeriesOutput``) at ``benchData.lTime`` [ms].
- ``TcpIpServer`` runs the ``TcpIpServer`` library, which accepts one client at a time and handles the experiment
  control of pyWisp (start, stop, heartbeat, sync, status frame), and passes all other frames to ``Transport``.
  Frames are sent and received as MIN frames (``TcpIp/Min.h``, as ``pywisp.TcpConnection``), with up to 128 bytes
  payload.
  While the experiment runs it sends the data frames every cycle and counts ``benchData.lTime`` up by 100 ms,
  a start resets it to 0.
- ``Transport`` packs and unpacks the data frames, ``Frame`` packs little endian, as ``struct`` format ``<``.

The experiment control works like the ``Experiment`` of tool-libs:

- Without heartbeat for 1 s the experiment stops and the server sends a control frame with payload 0 (missed
  heartbeat), pyWisp stops the experiment and keeps the connection. ``HeartbeatTime`` in ``default.sreg`` must be
  above 0 and below 1000 ms.
- The server serves one client at a time and drops a client that sends nothing for 3 s (``CLIENT_TIMEOUT``),
  idle or running, e.g. one that vanished without closing the connection. pyWisp sends a heartbeat every 500 ms
  while connected (``heartbeatInterval`` of the connection, must not be 0 for this server).
- The status frame (``pywisp.min.RigStatus``) is sent every 250 ms (with a 100 ms cycle every 300 ms), at a start
  and at a sync. It carries the number and the CRC32 of the frames received before the start or sync, so pyWisp
  can check that the parameters arrived. Only frames the transport accepts are counted (``Comm::handleFrame``
  returns ``ACCEPTED``). Frames without a handler (``UNHANDLED``) or with a value it cannot use (``REJECTED``, e.g. a
  series that is too long) are not counted, so the sync does not match and pyWisp does not start, and they are
  reported with a warning in a log frame (id 3).
