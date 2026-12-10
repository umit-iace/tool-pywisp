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
	/** @return whether the frame was handled, the TcpIpServer counts only those for the start check of pyWisp */
	virtual bool handleFrame(const Frame &frame) = 0;
};

#endif
