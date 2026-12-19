"""
MIN codec of the B&R example server (examples/bur/server/.../TcpIp/Min.h) against pywisp.min,
compiled as C++98 like Automation Studio 4.4 (GCC 4.1.2) on the PC.
"""
import random
import shutil
import struct
import subprocess
from pathlib import Path
from zlib import crc32

import pytest

from pywisp.min import Bytewise, HDRStuf, Packer, Unpacker
from pywisp.utils import coroutine, pipe

BUR = Path(__file__).resolve().parent.parent / 'examples' / 'bur'
LIBS = BUR / 'server' / 'Logical' / 'Libraries'
CXXFLAGS = ['-std=c++98', '-Wall', '-Wextra', '-Werror', '-pedantic', '-DBUR_HOST_TEST']

pytestmark = pytest.mark.skipif(shutil.which('g++') is None, reason='needs g++')


@pytest.fixture(scope='module')
def harness(tmp_path_factory):
    exe = tmp_path_factory.mktemp('bur') / 'min_harness'
    subprocess.run(['g++', *CXXFLAGS, '-I', str(LIBS / 'TcpIp'), str(BUR / 'test' / 'min_harness.cpp'),
                    '-o', str(exe)], check=True)
    proc = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    yield proc
    proc.stdin.close()
    proc.wait()


def ask(proc, line):
    proc.stdin.write(line + '\n')
    proc.stdin.flush()
    return proc.stdout.readline().strip()


def cppEncode(proc, id, payload, length=None):
    out = ask(proc, f'E {id:x} {len(payload) if length is None else length:x} {payload.hex()}')
    return None if out == 'ERR' else bytes.fromhex(out)


def cppDecode(proc, wire):
    proc.stdin.write(f'D {wire.hex()}\n')
    proc.stdin.flush()
    frames = []
    while (line := proc.stdout.readline().strip()) != 'END':
        id, _, payload = line.partition(' ')
        frames.append((int(id, 16), bytes.fromhex(payload)))
    return frames


def pyEncode(id, payload):
    out = []

    @coroutine
    def sink():
        while True:
            out.append((yield))

    pipe([Packer, sink]).send((id, payload))
    return b''.join(out)


def pyDecode(wire):
    out = []

    @coroutine
    def sink():
        while True:
            out.append((yield))

    pipe([Bytewise, HDRStuf, Unpacker, sink]).send(wire)
    return out


def rawEncode(id, length, payload):
    """ MIN frame without the range checks of Packer """
    body = bytes([id, length]) + payload
    body += struct.pack('>I', crc32(body))
    out, count = bytearray(b'\xaa\xaa\xaa'), 0
    for b in body:
        out.append(b)
        count = count + 1 if b == 0xaa else 0
        if count == 2:
            out.append(0x55)
            count = 0
    return bytes(out + b'\x55')


rng = random.Random(1)
PAYLOADS = [b'', b'\xaa', b'\xaa' * 128, bytes(range(128)), b'\x55\xaa\xaa\x55\xaa',
            bytes(rng.randrange(256) for _ in range(77)), bytes(rng.choice([0xaa, 0x55]) for _ in range(100))]


@pytest.mark.parametrize('payload', PAYLOADS)
def testRoundTrip(harness, payload):
    wire = cppEncode(harness, 14, payload)
    assert wire == pyEncode(14, payload)
    assert pyDecode(wire) == [(14, payload)]
    assert cppDecode(harness, wire) == [(14, payload)]


def testStream(harness):
    """ garbage before the header is skipped, a corrupted frame is dropped and the next one decoded """
    frames = [(id, p) for id, p in zip(range(6, 13), PAYLOADS)]
    good = [pyEncode(id, p) for id, p in frames]
    bad = bytearray(pyEncode(20, b'\x01\x02\x03'))
    bad[-2] ^= 0xff  # CRC
    wire = b'\x00\x12\x55\xaa\x01' + good[0] + bytes(bad) + b''.join(good[1:])
    assert cppDecode(harness, wire) == frames
    # a frame split over several reads
    assert cppDecode(harness, wire[:40]) + cppDecode(harness, wire[40:]) == frames


def testRejected(harness):
    assert cppEncode(harness, 64, b'') is None
    assert cppEncode(harness, 1, b'', length=129) is None
    after = pyEncode(7, b'ok')
    assert cppDecode(harness, rawEncode(64, 1, b'\x01') + after) == [(7, b'ok')]
    assert cppDecode(harness, rawEncode(3, 129, bytes(129)) + after) == [(7, b'ok')]
    # AA AA without stuffing breaks the frame
    assert cppDecode(harness, b'\xaa\xaa\xaa\x05\x02\xaa\xaa\x01' + after) == [(7, b'ok')]


def testTransportSyntax(tmp_path):
    """ the server's transport compiles as C++98, with stubs of the Automation Studio declarations """
    (tmp_path / 'AsDefault.h').write_text("""
        struct _benchData { unsigned long lTime; double dValue1; float fValue2; short iValue3; unsigned char cValue4;
                 double dValueNan; double dValueInf; } benchData;
        struct _trajData { double dStartValue; unsigned long lStartTime; double dEndValue; unsigned long lEndTime;
                 double dOutput; double adSeries[256]; unsigned short uiSeriesPoints; double dSeriesOutput; } trajData;
        """)
    subprocess.run(['g++', *CXXFLAGS, '-D_DEFAULT_INCLUDES', '-I', str(tmp_path), '-fsyntax-only',
                    str(LIBS / 'Transport' / 'Transport.cpp')], check=True)
