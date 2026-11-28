#!/usr/bin/env python3
"""AstraCas APDU proxy - expose a physical ACAS chip over TCP.

This is a foundation for AstraCas. It forwards APDUs to the physical card
via PC/SC so that multiple processes can share one ACAS chip.

Protocol (big-endian):
  request : 2-byte length + APDU bytes
  response: 2-byte length + response bytes + 2-byte SW

Usage:
  python astracas_proxy.py [--port 40773] [--reader 0]
"""

import argparse
import socket
import struct
import sys
import threading

from smartcard.System import readers

A0_FIXED = bytes.fromhex("0000000100008AF7")
A0_PUB_KEY = bytes.fromhex("D925d88217674149")
ACAS_MASTER_KEY = bytes.fromhex(
    "4F4C7CEB34FEB0A31E411951E135151287D33D33D49B4F520577F9EFE5561F32")


def derive_kck(a0response):
    """KCK = SHA256(master_key | pub_key | a0response)."""
    import hashlib
    return hashlib.sha256(ACAS_MASTER_KEY + A0_PUB_KEY + a0response).digest()


class Proxy:
    def __init__(self, reader, verbose=False):
        self.reader = reader
        self.verbose = verbose
        self.lock = threading.Lock()
        self.kck = None

    def exchange(self, apdu):
        with self.lock:
            con = self.reader.createConnection()
            try:
                con.connect()
                data, sw1, sw2 = con.transmit(list(apdu))
            finally:
                try:
                    con.disconnect()
                except Exception:
                    pass
        return bytes(data), (sw1 << 8) | sw2

    def handle(self, apdu):
        data, sw = self.exchange(apdu)
        # Cache KCK when an A0 authentication succeeds
        if len(apdu) >= 5 and apdu[0] == 0x90 and apdu[1] == 0xA0 and sw == 0x9000:
            if len(data) >= 14:
                self.kck = derive_kck(data[6:14])
                if self.verbose:
                    print(f"A0 auth OK, KCK={self.kck.hex()}", file=sys.stderr)
        return data, sw

    def client(self, conn):
        try:
            while True:
                head = conn.recv(2)
                if len(head) < 2:
                    break
                (ln,) = struct.unpack(">H", head)
                apdu = b""
                while len(apdu) < ln:
                    chunk = conn.recv(ln - len(apdu))
                    if not chunk:
                        return
                    apdu += chunk
                if self.verbose:
                    print(f"APDU {apdu.hex()}", file=sys.stderr)
                data, sw = self.handle(apdu)
                body = data + struct.pack(">H", sw)
                conn.sendall(struct.pack(">H", len(body)) + body)
        finally:
            conn.close()


def main():
    ap = argparse.ArgumentParser(description="AstraCas APDU proxy")
    ap.add_argument("--port", type=int, default=40773)
    ap.add_argument("--reader", type=int, default=0)
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    rl = readers()
    if not rl:
        print("no smart card reader found", file=sys.stderr)
        return 1
    if not 0 <= args.reader < len(rl):
        print("invalid reader index", file=sys.stderr)
        return 1
    reader = rl[args.reader]
    print(f"reader: {reader}", file=sys.stderr)

    proxy = Proxy(reader, args.verbose)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", args.port))
    srv.listen(8)
    print(f"listening on 127.0.0.1:{args.port}", file=sys.stderr)
    try:
        while True:
            conn, _ = srv.accept()
            threading.Thread(target=proxy.client, args=(conn,), daemon=True).start()
    except KeyboardInterrupt:
        pass
    finally:
        srv.close()


if __name__ == "__main__":
    sys.exit(main())
