/** @file TrajType.h
 *
 * Copyright (c) 2024 IACE
 */
#ifndef TRAJTYPE_H
#define TRAJTYPE_H

#include <ctrl/trajectory.h>
#include <core/experiment.h>
#include <variant>
#include <cmath>

#include "Pendulum.h"

struct TrajType {
    using Des = Reference<2>;
    using Out = Pendulum::Input;

    Des des;
    Out out{};

    std::variant<LinearTrajectory, SmoothTrajectory> traj{2};
    enum Type:uint8_t {NONE, LIN, POLY} type{NONE};

    void step(uint32_t time, uint32_t) {
        double t = time * 0.001;
        switch(type) {
            case LIN: {
                des = std::get<LinearTrajectory>(traj).getValue(t);
                break;
            }
            case POLY: {
                des = std::get<SmoothTrajectory>(traj).getValue(t);
                break;
            }
            case NONE:
                return;
        }
        out = des[0];
    }

    void reset() {
        this->out = {};
        this->des = {0, 0};
    }

    void mkType(Type t) {
        if (type == t) return;
        type = (Type) t;
        reset();

        switch(t) {
            case LIN: {
                traj = LinearTrajectory(2);
                break;
            }
            case POLY: {
                traj = SmoothTrajectory({3, -2}, 3);
                break;
            }
            case NONE: break;
        }
    }

    /// false rejects the frame: the rig does not confirm it to pyWisp
    bool setData(Frame &f) {
        static SeriesUnpacker<double> dData;
        const bool first = dData.start;
        if (!dData.unpack(f)) {
            // a first frame that does not start a series has an invalid length
            if (first && dData.start) {
                k.log.warn("invalid length of the trajectory data\n");
                return false;
            }
            return true;
        }
        for (size_t i = 0; i < dData.buf.len; ++i) {
            if (!std::isfinite(dData.buf.buf[i])) {
                k.log.warn("trajectory data not finite, not used\n");
                return false;
            }
        }
        if (type == NONE) {
            k.log.warn("trajectory data without a trajectory type, not used\n");
            return false;
        }
        if (e.state == e.RUN) k.log.warn("trajectory data changed during the run\n");
        if (type == LIN) std::get<LinearTrajectory>(traj).setData(std::move(dData.buf));
        else std::get<SmoothTrajectory>(traj).setData(std::move(dData.buf));
        return true;
    }
};

#endif //TRAJTYPE_H
