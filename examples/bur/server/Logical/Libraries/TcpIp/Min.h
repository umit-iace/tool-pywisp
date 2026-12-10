/** @file Min.h
 *  @brief MIN framing of frames on a byte stream, as pywisp.min and tool-libs comm/min.h
 *
 *	Wire format: AA AA AA | id len payload crc32 | 55, the CRC32 (zlib, big endian) covers id, len and payload.
 *	After two AA in a row the sender inserts a 55 (stuffing), header and EOF are not stuffed.
 *	C++98 without B&R headers, so it can be tested on a PC (tests/test_bur_min.py).
 */
#ifndef MIN_H
#define MIN_H

#include "../Transport/Frame.h"

/** largest frame id, ids 64..255 are MIN transport frames and not used */
#define MIN_MAX_ID (63)
/** maximum number of bytes minEncode writes for a payload of len bytes */
#define MIN_MAX_ENCODED(len) (3 + (6 + (len)) * 3 / 2 + 1)

static const unsigned char MIN_HDR = 0xAA;
static const unsigned char MIN_STF = 0x55;

/** CRC32 as zlib's crc32, chained: pass the result of the previous call, ~0 to start, finalize with ~ */
inline unsigned long minCrc32(unsigned long crc, const unsigned char *data, unsigned int len)
{
	/* bitwise, reflected polynomial 0xEDB88320: at most 130 bytes per frame are cheap enough */
	for (unsigned int i = 0; i < len; ++i)
	{
		crc ^= data[i];
		for (int k = 0; k < 8; ++k)
			crc = (crc >> 1) ^ (0xEDB88320UL & (0UL - (crc & 1UL)));
	}
	return crc & 0xFFFFFFFFUL;
}

/** CRC32 (finalized) over id, len and payload of a frame */
inline unsigned long minFrameCrc(const Frame &frame)
{
	unsigned long crc = minCrc32(0xFFFFFFFFUL, &frame.data.id, 1);
	crc = minCrc32(crc, &frame.data.len, 1);
	crc = minCrc32(crc, frame.data.payload, frame.data.len);
	return crc ^ 0xFFFFFFFFUL;
}

/**
 * @brief writes frame id, frame.data.len bytes of the payload and the CRC as MIN frame to out
 * @return number of bytes written, 0 if the frame is invalid or out has less than MIN_MAX_ENCODED(len) bytes
 */
inline unsigned int minEncode(const Frame &frame, unsigned char *out, unsigned int max)
{
	const unsigned int len = frame.data.len;
	if (frame.data.id > MIN_MAX_ID || len > MAX_PAYLOAD || max < MIN_MAX_ENCODED(len))
		return 0;
	unsigned char body[2 + MAX_PAYLOAD + 4];
	body[0] = frame.data.id;
	body[1] = (unsigned char)len;
	memcpy(body + 2, frame.data.payload, len);
	const unsigned long crc = minFrameCrc(frame);
	for (int i = 0; i < 4; ++i)
		body[2 + len + i] = (unsigned char)(crc >> (24 - 8 * i));

	unsigned int n = 0;
	out[n++] = MIN_HDR;
	out[n++] = MIN_HDR;
	out[n++] = MIN_HDR;
	unsigned int hdrCount = 0;
	for (unsigned int i = 0; i < 2 + len + 4; ++i)
	{
		out[n++] = body[i];
		if (body[i] != MIN_HDR)
		{
			hdrCount = 0;
		}
		else if (++hdrCount == 2)
		{
			out[n++] = MIN_STF;
			hdrCount = 0;
		}
	}
	out[n++] = MIN_STF; /* EOF */
	return n;
}

/**
 * @class MinDecoder
 * @brief decodes MIN frames from a byte stream: bytes up to a header AA AA AA are ignored, frames with an id > 63,
 * a length > MAX_PAYLOAD or a wrong CRC are dropped. The EOF byte is not checked.
 */
class MinDecoder {
	public:
	/** the last decoded frame, valid after push returned true */
	Frame frame;

	MinDecoder() { reset(); }

	/** forgets a partially received frame and waits for the next header */
	void reset()
	{
		state = IDLE;
		hdrCount = 0;
		pos = 0;
		crc = 0;
	}

	/** passes the next received byte, true if it completes a valid frame */
	bool push(unsigned char b)
	{
		if (hdrCount == 2)
		{
			hdrCount = 0;
			if (b == MIN_HDR)
			{
				/* AA AA AA: start of a frame, also in the middle of another one */
				state = ID;
				return false;
			}
			if (b == MIN_STF)
				return false; /* stuff byte */
			/* AA AA without stuffing: broken frame */
			state = IDLE;
			return false;
		}
		if (b == MIN_HDR)
			hdrCount++;
		else
			hdrCount = 0;

		switch (state)
		{
		case ID:
			frame.data.id = b;
			state = b > MIN_MAX_ID ? IDLE : LEN;
			break;
		case LEN:
			frame.data.len = b;
			pos = 0;
			crc = 0;
			state = b > MAX_PAYLOAD ? IDLE : (b ? PAYLOAD : CRC);
			break;
		case PAYLOAD:
			frame.data.payload[pos++] = b;
			if (pos == frame.data.len)
			{
				pos = 0;
				state = CRC;
			}
			break;
		case CRC:
			crc = (crc << 8) | b;
			if (++pos == 4)
			{
				/* the EOF byte that follows is ignored in IDLE */
				state = IDLE;
				return (crc & 0xFFFFFFFFUL) == minFrameCrc(frame);
			}
			break;
		default:
			break;
		}
		return false;
	}

	private:
	enum State { IDLE, ID, LEN, PAYLOAD, CRC };
	State state;
	unsigned int hdrCount;	///< number of AA bytes in a row
	unsigned int pos;		///< position in payload or CRC
	unsigned long crc;		///< received CRC
};

#endif //MIN_H
