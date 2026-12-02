# -*- coding: utf-8 -*-
import matplotlib as mpl
import matplotlib.patches
import matplotlib.transforms
import numpy as np
import vtk
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import QApplication

from pywisp.visualization import MplVisualizer, VtkVisualizer

from exampleData import settings as st


class MplDoublePendulumVisualizer(MplVisualizer):
    def __init__(self, q_widget, q_layout):
        MplVisualizer.__init__(self, q_widget, q_layout)
        self.axes.set_xlim(st.xMinPlot, st.xMaxPlot)
        self.axes.set_ylim(st.yMinPlot, st.yMaxPlot)
        self.axes.set_aspect("equal")

        self.beam = mpl.patches.Rectangle(xy=(-st.beamLength / 2,
                                              -(st.beamHeight
                                                + st.cartHeight / 2)),
                                          width=st.beamLength,
                                          height=st.beamHeight,
                                          color="lightgrey")

        self.cart = mpl.patches.Rectangle(xy=(-st.cartLength / 2,
                                              -st.cartHeight / 2),
                                          width=st.cartLength,
                                          height=st.cartHeight,
                                          color="dimgrey")

        self.pendulumShaft = mpl.patches.Circle(
            xy=(0, 0),
            radius=st.pendulumShaftRadius,
            color="lightgrey",
            zorder=3)

        self.pendulum1 = mpl.patches.Rectangle(
            xy=(-st.pendulum1Radius, 0),
            width=2 * st.pendulum1Radius,
            height=st.pendulum1Height,
            color="#E87B14",  # TUD CD HKS 07_K
            zorder=2)
        self.pendulum1Shaft = mpl.patches.Circle(
            xy=(0, st.pendulum1Height),
            radius=st.pendulumShaftRadius / 2,
            color="#000000",  # TUD CD HKS 07_K
            zorder=3)
        self.pendulum2 = mpl.patches.Rectangle(
            xy=(-st.pendulum2Radius, st.pendulum1Height),
            width=2 * st.pendulum2Radius,
            height=st.pendulum2Height,
            color="#0059A3",  # TUD CD HKS 44_K
            zorder=1)
        self.pendulum2Shaft = mpl.patches.Circle(
            xy=(0, st.pendulum1Height + st.pendulum2Height),
            radius=st.pendulumShaftRadius / 2,
            color="#000000",  # TUD CD HKS 07_K
            zorder=3)

        self.axes.add_patch(self.beam)
        self.axes.add_patch(self.cart)
        self.axes.add_patch(self.pendulumShaft)
        self.axes.add_patch(self.pendulum1)
        self.axes.add_patch(self.pendulum1Shaft)
        self.axes.add_patch(self.pendulum2)
        self.axes.add_patch(self.pendulum2Shaft)
        # the beam does not move, it is part of the cached background
        self.setAnimated(self.cart, self.pendulumShaft, self.pendulum2, self.pendulum1, self.pendulum1Shaft,
                         self.pendulum2Shaft)

        self.canvas.draw_idle()

    def update(self, dataPoints):
        x = phi1 = phi2 = 0
        state = dataPoints.get('state')
        if state is not None and state.values:
            x, phi1, phi2 = state.values[-1] * [1, -1, -1]

        x0 = np.array([x, 0])
        x1 = x0 + np.array([-np.sin(phi1), np.cos(phi1)]) * st.pendulum1Height
        x2 = x1 + np.array([-np.sin(phi2), np.cos(phi2)]) * st.pendulum2Height

        # cart and shaft
        self.cart.set_x(-st.cartLength / 2 + x)
        self.pendulumShaft.center = [x, 0]

        # pendulum 1
        t_phi1 = (mpl.transforms.Affine2D().rotate_around(x, 0, phi1)
                  + self.axes.transData)
        self.pendulum1.set_xy(x0 - np.array([st.pendulum1Radius, 0]))
        self.pendulum1.set_transform(t_phi1)
        self.pendulum1Shaft.set_center(x1)

        # # pendulum 2
        t_phi2 = (mpl.transforms.Affine2D().rotate_around(x1[0], x1[1], phi2)
                  + self.axes.transData)
        self.pendulum2.set_xy(x1 - np.array([st.pendulum2Radius, 0]))
        self.pendulum2.set_transform(t_phi2)
        self.pendulum2Shaft.set_center(x2)

        self.draw()
        self.saveIfChecked()


class VtkDoublePendulumVisualizer(VtkVisualizer):
    """ the same cart with double pendulum as :class:`MplDoublePendulumVisualizer`, rendered with vtk """

    def __init__(self, renderer):
        VtkVisualizer.__init__(self, renderer)
        depth = 2 * st.pendulumShaftRadius
        self._addBox(st.beamLength, st.beamHeight, depth / 2, (0.83, 0.83, 0.83),
                     center=(0, -(st.beamHeight + st.cartHeight) / 2, -depth))
        self.cart = self._addBox(st.cartLength, st.cartHeight, depth, (0.41, 0.41, 0.41))
        # in front of each other like the zorder of the matplotlib patches, the viewer looks along -z
        self.pendulumShaft = self._addShaft(st.pendulumShaftRadius, (0.83, 0.83, 0.83), 2 * depth)
        # the pendulums point up from their pivot (the origin of the actor), the actor turns around it
        self.pendulum1 = self._addBox(2 * st.pendulum1Radius, st.pendulum1Height, 2 * st.pendulum1Radius,
                                      (0.91, 0.48, 0.08), center=(0, st.pendulum1Height / 2, 1.5 * depth))
        self.pendulum1Shaft = self._addShaft(st.pendulumShaftRadius / 2, (0, 0, 0), 2 * depth)
        self.pendulum2 = self._addBox(2 * st.pendulum2Radius, st.pendulum2Height, 2 * st.pendulum2Radius,
                                      (0, 0.35, 0.64), center=(0, st.pendulum2Height / 2, depth))
        self.pendulum2Shaft = self._addShaft(st.pendulumShaftRadius / 2, (0, 0, 0), 2 * depth)

        # view from the front on the plot area of the matplotlib visualizer
        camera = self.ren.GetActiveCamera()
        camera.ParallelProjectionOn()
        camera.SetPosition(0, 0, 1)
        camera.SetFocalPoint(0, 0, 0)
        camera.SetViewUp(0, 1, 0)
        camera.SetParallelScale(st.yMaxPlot)
        self.ren.ResetCameraClippingRange()
        self.saveCameraPose()
        # rest pose until the first data arrives, otherwise all actors sit at the origin and pendulum 2 is hidden
        self.update({})

    def _addBox(self, length, height, depth, color, center=(0, 0, 0)):
        source = vtk.vtkCubeSource()
        source.SetXLength(length)
        source.SetYLength(height)
        source.SetZLength(depth)
        source.SetCenter(center)
        return self._addActor(source, color)

    def _addShaft(self, radius, color, z):
        source = vtk.vtkCylinderSource()
        source.SetRadius(radius)
        source.SetHeight(st.pendulumShaftRadius / 2)
        source.SetResolution(40)
        actor = self._addActor(source, color)
        # the axis of the cylinder points to the viewer
        actor.RotateX(90)
        actor.SetPosition(0, 0, z)
        return actor

    def _addActor(self, source, color):
        mapper = vtk.vtkPolyDataMapper()
        mapper.SetInputConnection(source.GetOutputPort())
        actor = vtk.vtkActor()
        actor.SetMapper(mapper)
        actor.GetProperty().SetColor(color)
        self.ren.AddActor(actor)
        return actor

    def updateTheme(self):
        self.ren.SetBackground(QApplication.palette().color(QPalette.ColorRole.Window).getRgbF()[:3])

    def update(self, dataPoints):
        x = phi1 = phi2 = 0
        state = dataPoints.get('state')
        if state is not None and state.values:
            x, phi1, phi2 = state.values[-1] * [1, -1, -1]

        x1 = np.array([x, 0]) + np.array([-np.sin(phi1), np.cos(phi1)]) * st.pendulum1Height
        x2 = x1 + np.array([-np.sin(phi2), np.cos(phi2)]) * st.pendulum2Height

        for actor, (px, py) in ((self.cart, (x, 0)), (self.pendulumShaft, (x, 0)), (self.pendulum1, (x, 0)),
                                (self.pendulum1Shaft, x1), (self.pendulum2, x1), (self.pendulum2Shaft, x2)):
            actor.SetPosition(px, py, actor.GetPosition()[2])
        self.pendulum1.SetOrientation(0, 0, np.degrees(phi1))
        self.pendulum2.SetOrientation(0, 0, np.degrees(phi2))

        # the gui renders the scene after update, saving renders it itself
        self.saveIfChecked()
