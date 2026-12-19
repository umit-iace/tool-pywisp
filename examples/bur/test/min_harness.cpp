/** @file min_harness.cpp
 *  @brief PC test harness of the server's MIN codec (Min.h), used by tests/test_bur_min.py
 *
 *	Reads lines from stdin, all bytes in hex:
 *	  E <id> <len> <payload>  encodes a frame, prints the wire bytes, or ERR if minEncode rejects it
 *	  D <wire>                decodes a byte stream, prints "<id> <payload>" per frame, then END
 *	Build: g++ -std=c++98 -DBUR_HOST_TEST -I<server>/Logical/Libraries/TcpIp min_harness.cpp
 */
#include <stdio.h>
#include <string.h>
#include "Min.h"

static unsigned char hexByte(const char *s)
{
	unsigned int v = 0;
	sscanf(s, "%2x", &v);
	return (unsigned char)v;
}

static void printHex(const unsigned char *p, unsigned int n)
{
	for (unsigned int i = 0; i < n; ++i)
		printf("%02x", p[i]);
}

int main()
{
	static char line[8192];
	static unsigned char out[1024];
	MinDecoder decoder;
	while (fgets(line, sizeof(line), stdin))
	{
		char *nl = strchr(line, '\n');
		if (nl)
			*nl = 0;
		if (line[0] == 'E')
		{
			unsigned int id = 0, len = 0;
			char hex[600] = "";
			sscanf(line + 2, "%x %x %599s", &id, &len, hex);
			Frame f((unsigned char)id);
			f.data.len = (unsigned char)len;
			const size_t hexLen = strlen(hex);
			for (unsigned int i = 0; i < len && i < MAX_PAYLOAD && 2 * i + 1 < hexLen; ++i)
				f.data.payload[i] = hexByte(hex + 2 * i);
			unsigned int n = id > 255 || len > 255 ? 0 : minEncode(f, out, sizeof(out));
			if (n)
				printHex(out, n);
			else
				printf("ERR");
			printf("\n");
		}
		else if (line[0] == 'D')
		{
			const char *hex = line + 2;
			const size_t hexLen = strlen(hex);
			for (unsigned int i = 0; 2 * i + 1 < hexLen; ++i)
			{
				if (decoder.push(hexByte(hex + 2 * i)))
				{
					printf("%02x ", decoder.frame.data.id);
					printHex(decoder.frame.data.payload, decoder.frame.data.len);
					printf("\n");
				}
			}
			printf("END\n");
		}
		fflush(stdout);
	}
	return 0;
}
