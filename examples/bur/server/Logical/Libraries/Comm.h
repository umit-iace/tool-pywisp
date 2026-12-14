/**
 * @file Comm.h
 */
#ifndef COMM_H
#define COMM_H

#include "Transport/Frame.h"

/**
 * @class Comm
 * @brief defines an interface class which lets the TcpIpServer communicate with the transport protocol
 */
class Comm {
	public:
	/** what became of a frame, as tool-libs FrameRegistry::Result */
	enum Result { UNHANDLED, REJECTED, ACCEPTED };
	/** @return the TcpIpServer counts only accepted frames for the start check of pyWisp, a rejected one
	 *  (e.g. an invalid value) or one without a handler is not confirmed, so pyWisp does not start */
	virtual Result handleFrame(const Frame &frame) = 0;
};

#endif
