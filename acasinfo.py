#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""acasinfo - ACAS (A-CAS) card information logger, casinfo Mk-II style.

Tested with: SCR3310 + Acasic card (ACAS chip), ATR
    3B F0 13 00 FF 91 81 B1 FE 46 1F 03 19

Usage:
    python acasinfo.py                          dump card information
    python acasinfo.py --reader 1               select reader by index
    python acasinfo.py --cvi HEX --mjd N        contract verification (90 3c)
    python acasinfo.py --bsi bsi.txt            contract list (casinfo style)
    python acasinfo.py --ecm HEX                ECM contract check (90 34)
    python acasinfo.py --raw "90 30 00 02 00"   send a raw APDU

Note: ACAS uses non-zero P2 bytes.  Contract verification must use P2=02.
"""

import argparse
import datetime
import hashlib
import sys

from smartcard.System import readers
from smartcard.util import toHexString

CMD_INIT = [0x90, 0x30, 0x00, 0x02, 0x00]
CMD_CARD_ID = [0x90, 0x32, 0x00, 0x01, 0x00]
CMD_PWR_ON = [0x90, 0x80, 0x00, 0x01, 0x01, 0x00, 0x00]
CMD_AUTO_MSG = [0x90, 0x3A, 0x00, 0x01, 0x04, 0x00, 0x00, 0x01, 0x00, 0x00]

# Public ACAS master key used by DumpTS-ACAS / Xview4K (ARIB STD-B61 A0 auth)
ACAS_MASTER_KEY = bytes.fromhex(
    "4F4C7CEB34FEB0A31E411951E135151287D33D33D49B4F520577F9EFE5561F32")
A0_PUB_KEY = bytes.fromhex("D925d88217674149")
A0_FIXED = bytes.fromhex("0000000100008AF7")

# ARIB TR-B15 Table 4.22-1 + ACAS specific
CONTRACT_CODES = {
    0x0800: "CONTRACTED",
    0x0400: "CONTRACTED (rec ctrl 1)",
    0x0200: "CONTRACTED (rec ctrl 2)",
    0x8500: "PPV payable",
    0x8300: "PPV payable",
    0xA103: "NOT CONTRACTED (no Kw)",
    0x8901: "NOT CONTRACTED (outside tier)",
    0x8902: "NOT CONTRACTED (expired)",
    0xA101: "no relevant match",
    0xA102: "non-usable card",
    0xA1FE: "non-usable card",
    0xA1FF: "non-usable card",
    0xA104: "ACAS data not recognized",
}
CONTRACTED = {0x0800, 0x0400, 0x0200}


def hex_dump(data, indent="    ", width=16):
    out = []
    for i in range(0, len(data), width):
        chunk = data[i:i + width]
        h = " ".join(f"{b:02x}" for b in chunk)
        a = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)
        out.append(f"{indent}{i:04x}  {h:<{width * 3}}  {a}")
    return "\n".join(out)


def be16(p, off=0):
    return (p[off] << 8) | p[off + 1]


def be48(p, off=0):
    v = 0
    for i in range(6):
        v = (v << 8) | p[off + i]
    return v


def mjd_to_date(mjd):
    try:
        return (datetime.date(1858, 11, 17) + datetime.timedelta(days=mjd)).isoformat()
    except Exception:
        return "?"


def contract_text(code):
    return CONTRACT_CODES.get(code, f"不明なコード ({code:04X})")


def send(con, cmd, label, quiet=False):
    data, sw1, sw2 = con.transmit(cmd)
    sw = (sw1 << 8) | sw2
    if not quiet:
        print(f"\n=== {label}")
        print(f"    APDU: {toHexString(cmd)}")
        print(f"    SW  : {sw:04X}   (len={len(data)})")
        if sw != 0x9000:
            print("    !! command failed")
    return data, sw


def build_contract_cmd(cvi, mjd, p2=0x02):
    return [0x90, 0x3C, 0x00, p2, len(cvi) + 2,
            (mjd >> 8) & 0xFF, mjd & 0xFF] + list(cvi) + [0x00]


def build_ecm_cmd(ecm):
    return [0x90, 0x34, 0x00, 0x02, len(ecm)] + list(ecm) + [0x00]


ECM_HDR = bytes.fromhex("0000932d1e01")


def find_ecm_in_file(path, max_mb=200):
    """Find the first STD-B61 ECM body in a TLV/mmts recording."""
    with open(path, "rb") as f:
        buf = b""
        for _ in range(max_mb):
            chunk = f.read(1 << 20)
            if not chunk:
                break
            buf = (buf + chunk)[-2_000_000:]
            i = buf.find(ECM_HDR)
            if i >= 0:
                ecm = bytes(buf[i + 2:i + 2 + 148])
                if len(ecm) >= 0x1B:
                    return ecm
    return None


def scan_mmts(con, path):
    """Extract ECM from an mmts file and check 4K contract status."""
    import os
    ecm = find_ecm_in_file(path)
    if ecm is None:
        print(f"  NO ECM FOUND : {os.path.basename(path)}")
        return None
    print(f"  ECM          : {ecm[:16].hex()}... ({len(ecm)} bytes)")
    if con is None:
        return None
    kck = None
    d, sw = send(con, [0x90, 0xA0, 0x00, 0x01, 0x10] + list(A0_FIXED)
                 + list(A0_PUB_KEY) + [0x00], "", quiet=True)
    if sw == 0x9000 and len(d) >= 46:
        cand = hashlib.sha256(ACAS_MASTER_KEY + A0_PUB_KEY + bytes(d[6:14])).digest()
        if hashlib.sha256(cand + A0_PUB_KEY).digest() == bytes(d[14:46]):
            kck = cand
    if kck is None:
        print("  A0 AUTH     : FAILED")
        return None
    cmd = [0x90, 0x34, 0x00, 0x01, len(ecm)] + list(ecm) + [0x00]
    d, sw = send(con, cmd, "", quiet=True)
    if sw != 0x9000 or len(d) < 38:
        print(f"  ECM RESP    : SW={sw:04X} len={len(d)}")
        return None
    h = hashlib.sha256(kck + ecm[4:27]).digest()
    keys = bytes(a ^ b for a, b in zip(h, bytes(d[6:38])))
    code = be16(d, 4)
    viewable = any(keys) and not all(b == 0xFF for b in keys)
    print(f"  code={code:04X}  {'VIEWABLE' if viewable else 'NOT VIEWABLE'}  "
          f"odd={keys[:8].hex()} even={keys[16:24].hex()}")
    return code, viewable


def a0_auth(con):
    """ARIB STD-B61 A0 mutual authentication. Returns KCK (32 bytes) or None."""
    cmd = [0x90, 0xA0, 0x00, 0x01, 0x10] + list(A0_FIXED) + list(A0_PUB_KEY) + [0x00]
    d, sw = send(con, cmd, "4K A0 MUTUAL AUTH (90 A0 P2=01)")
    if sw != 0x9000 or len(d) < 46:
        print("    !! A0 failed")
        return None
    a0resp = bytes(d[6:14])
    kck = hashlib.sha256(ACAS_MASTER_KEY + A0_PUB_KEY + a0resp).digest()
    verify = hashlib.sha256(kck + A0_PUB_KEY).digest()
    print("    a0response : " + a0resp.hex())
    print("    hash check : " + ("OK" if verify == bytes(d[14:46]) else "FAILED"))
    if verify != bytes(d[14:46]):
        return None
    print("    KCK        : " + kck.hex())
    return kck


def ecm4k(con, kck, ecm):
    """4K ECM request (P2=01). Returns 32-byte scramble key or None."""
    cmd = [0x90, 0x34, 0x00, 0x01, len(ecm)] + list(ecm) + [0x00]
    d, sw = send(con, cmd, "4K ECM REQUEST (90 34 P2=01)")
    if sw != 0x9000 or len(d) < 38:
        print("    !! no ECM response")
        return None
    h = hashlib.sha256(kck + bytes(ecm[4:27])).digest()
    keys = bytes(a ^ b for a, b in zip(h, bytes(d[6:38])))
    print("    card code  : %04X" % be16(d, 4))
    print("    odd key    : " + keys[:16].hex())
    print("    even key   : " + keys[16:].hex())
    if all(b == 0 for b in keys) or all(b == 0xFF for b in keys):
        print("    status     : NOT VIEWABLE (no keys)")
    else:
        print("    status     : keys available (contracted)")
    return keys


def check_contract(con, cvi, mjd):
    d, sw = send(con, build_contract_cmd(cvi, mjd), "", quiet=True)
    if sw != 0x9000 or len(d) < 6:
        return None
    return be16(d, 4)


def dump_init(data):
    if len(data) < 56:
        print("    !! short response")
        return
    print(f"    card_status   : {be16(data, 2):04x}")
    print(f"    ca_system_id  : {be16(data, 6):04x}")
    print(f"    card_id       : 0x{be48(data, 8):012x} ({be48(data, 8)})")
    print("    system_key    :")
    print(hex_dump(data[16:48], indent="        "))
    print("    init_cbc      :")
    print(hex_dump(data[48:56], indent="        "))
    if len(data) > 56:
        print(f"    extra         : {toHexString(data[56:])}")


def dump_card_id(data):
    if len(data) < 7:
        print("    !! short response")
        return
    num = data[6]
    print(f"    count         : {num}")
    p = 7
    for i in range(num):
        if p + 10 > len(data):
            break
        maker = chr(data[p]) if 0x20 <= data[p] < 0x7F else f"{data[p]:02x}"
        work = be48(data, p + 2)
        card_id = work & 0x1FFFFFFFFFFF
        print(f"    card_id[{i}] : type={maker}{data[p+1]:03d} "
              f"card_type={(work >> 45) & 7} id=0x{card_id:011x} "
              f"check={be16(data, p+8):04x}")
        p += 10


def dump_pwr_on(data):
    code = be16(data, 4) if len(data) >= 6 else 0
    if code == 0xA101:
        print("    no power_on_control")
        return
    if code != 0x2100:
        print(f"    !! unexpected code {code:04x}")
        return
    num = data[7] + 1
    print(f"    total {num} power_on_control (showing first entry)")
    if len(data) >= 18:
        ref = (data[9] << 8) | data[10]
        start = ref - data[11]
        limit = start + data[12] - 1
        nid = (data[14] << 8) | data[15]
        tid = (data[16] << 8) | data[17]
        print(f"    bgid={data[8]:02x} network={nid:04x} ts={tid:04x} "
              f"mjd={start}..{limit} hold={data[13]}h")


def dump_auto_msg(data):
    if len(data) < 14:
        print("    !! short response")
        return
    code = be16(data, 4)
    print(f"    return_code   : {code:04x}")
    if code == 0x2100:
        limit = be16(data, 6)
        print(f"    expired_limit : {limit} ({mjd_to_date(limit)})")
        print(f"    format_num    : {be16(data, 8):04x}")
    print("    raw           : " + toHexString(list(data)))


def auto_message_scan(con):
    print("\n=== AUTO MESSAGE per broadcaster group (90 3a P2=02)")
    print(f"    {'bgid':>5}  {'code':<6} {'expired_limit':<14} date")
    print("    " + "-" * 48)
    for bgid in list(range(0x00, 0x08)) + [0x10, 0x17, 0x1D, 0x1E, 0xFF]:
        cmd = [0x90, 0x3A, 0x00, 0x02, 0x04, 0xEA, 0x60, bgid, 0x00, 0x00]
        d, sw = send(con, cmd, "", quiet=True)
        if sw != 0x9000 or len(d) < 13:
            continue
        code = be16(d, 4)
        if code != 0x2100:
            continue
        limit = be16(d, 6)
        date = "no limit" if limit == 0xFFFF else mjd_to_date(limit)
        print(f"    {bgid:5d}  {code:04X}  {limit:<14} {date}")


def load_bsi(path):
    entries = []
    with open(path, "r", encoding="cp932", errors="replace") as f:
        for line in f:
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) < 4:
                continue
            try:
                tsid = int(parts[0].strip(), 16)
                stype = int(parts[1].strip(), 16)
                sid = int(parts[2].strip())
            except ValueError:
                continue
            cvi_hex = parts[4].strip() if len(parts) > 4 else ""
            cvi = None
            if cvi_hex:
                try:
                    cvi = bytes.fromhex(cvi_hex)
                except ValueError:
                    continue
            # cvi=None means free-to-air (no contract verification info)
            entries.append((tsid, stype, sid, parts[3].strip(), cvi))
    return entries


def contract_list(con, path):
    entries = load_bsi(path)
    if not entries:
        print("no entries in bsi.txt")
        return
    print(f"loaded {len(entries)} services from {path}")
    print("-" * 76)
    print(f"{'network':>8} {'SID':>5} {'status':<24} {'expiry':<12} name")
    print("-" * 76)
    cache = {}
    for tsid, stype, sid, name, cvi in entries:
        if cvi is None:
            code, expiry = None, "FTA"  # no CVI in bsi.txt = free channel
        else:
            bgid = cvi[1] if len(cvi) > 1 else 0
            key = (bgid, cvi.hex())
            if key in cache:
                code, expiry = cache[key]
            else:
                lo, hi = 51604, 65535  # 2000-03-01 .. 2038-04-22
                c_lo = check_contract(con, cvi, lo)
                c_hi = check_contract(con, cvi, hi)
                if c_lo in CONTRACTED:
                    if c_hi in CONTRACTED:
                        expiry = "no limit"
                    else:
                        while hi - lo > 1:
                            mid = (lo + hi) // 2
                            if check_contract(con, cvi, mid) in CONTRACTED:
                                lo = mid
                            else:
                                hi = mid
                        expiry = mjd_to_date(lo)
                    code = c_lo
                elif c_hi in CONTRACTED:
                    code, expiry = c_hi, "in term"
                else:
                    code, expiry = c_lo, "-"
                cache[key] = (code, expiry)
        nw = {4: "BS", 6: "CS", 7: "CS"}.get((tsid >> 12) & 0xF, "  ")
        status = "FTA (free, no CVI)" if code is None else contract_text(code)
        print(f"{nw:>8} {sid:5d} {status:<24} {expiry:<12} {name}")
    print("-" * 76)


def main():
    ap = argparse.ArgumentParser(description="ACAS card information logger")
    ap.add_argument("--reader", type=int, default=None)
    ap.add_argument("--raw", default=None)
    ap.add_argument("--cvi", default=None)
    ap.add_argument("--mjd", type=int, default=60000)
    ap.add_argument("--p2", type=int, default=0x02, help="P2 for 90 3c (ACAS=2)")
    ap.add_argument("--ecm", default=None)
    ap.add_argument("--a0", action="store_true", help="4K A0 mutual authentication")
    ap.add_argument("--ecm4k", default=None, help="4K ECM body (hex) after A0 auth")
    ap.add_argument("--mmts", default=None, help="mmts file or directory to scan for 4K contract")
    ap.add_argument("--bsi", default=None, help="bsi.txt for contract list")
    args = ap.parse_args()

    rl = readers()
    if not rl:
        print("no smart card reader found", file=sys.stderr)
        return 1
    for i, r in enumerate(rl):
        print(f"[{i}] {r}")

    idx = args.reader if args.reader is not None else 0
    if not 0 <= idx < len(rl):
        print("invalid reader index", file=sys.stderr)
        return 1

    con = rl[idx].createConnection()
    try:
        con.connect()
    except Exception as e:
        print(f"connect failed: {e!r}", file=sys.stderr)
        return 1
    print("\nATR: " + toHexString(list(con.getATR())))

    if args.raw:
        cmd = [int(x, 16) for x in args.raw.replace(",", " ").split()]
        send(con, cmd, "RAW APDU")
        con.disconnect()
        return 0

    if args.ecm is not None:
        ecm = bytes.fromhex(args.ecm.replace(" ", ""))
        d, sw = send(con, build_ecm_cmd(ecm), "ECM CONTRACT CHECK (90 34 P2=02)")
        if sw == 0x9000 and len(d) >= 25:
            rc = be16(d, 4)
            print(f"    return_code : {rc:04x}  "
                  f"{'VIEWABLE' if rc == 0x0800 else 'NOT VIEWABLE'}")
            print("    Ks          : " + toHexString(list(d[6:22])))
        con.disconnect()
        return 0

    if args.mmts:
        import os
        p = args.mmts
        files = ([p] if os.path.isfile(p) else
                 sorted(os.path.join(p, f) for f in os.listdir(p)
                        if f.lower().endswith(".mmts")))
        print(f"\n=== 4K CONTRACT SCAN: {p} ({len(files)} file(s))")
        ok = 0
        for f in files:
            print("\n" + os.path.basename(f))
            r = scan_mmts(con, f)
            if r and r[1]:
                ok += 1
        print(f"\nSUMMARY: {ok}/{len(files)} viewable")
        con.disconnect()
        return 0

    if args.a0 or args.ecm4k:
        kck = a0_auth(con)
        if kck is None:
            con.disconnect()
            return 1
        if args.ecm4k:
            ecm = bytes.fromhex(args.ecm4k.replace(" ", ""))
            ecm4k(con, kck, ecm)
        con.disconnect()
        return 0

    if args.bsi:
        contract_list(con, args.bsi)
        con.disconnect()
        return 0

    cvi = bytes.fromhex(args.cvi.replace(" ", "")) if args.cvi else bytes.fromhex(
        "05020797ae50ca15e8e329")
    d, sw = send(con, build_contract_cmd(cvi, args.mjd, args.p2),
                 f"CONTRACT VERIFICATION (90 3c P2={args.p2:02X}, MJD={args.mjd})")
    if sw == 0x9000 and len(d) >= 6:
        rc = be16(d, 4)
        print(f"    return_code : {rc:04x}  {contract_text(rc)}")
        print("    raw         : " + toHexString(list(d)))

    d, sw = send(con, CMD_INIT, "INITIAL SETTING CONDITIONS (90 30 P2=02)")
    if sw == 0x9000:
        dump_init(d)
    d, sw = send(con, CMD_CARD_ID, "CARD ID INFORMATION (90 32 P2=01)")
    if sw == 0x9000:
        dump_card_id(d)
    d, sw = send(con, CMD_PWR_ON, "POWER ON CONTROL (90 80 P2=01)")
    if sw == 0x9000:
        dump_pwr_on(d)
    d, sw = send(con, CMD_AUTO_MSG, "AUTO MESSAGE (90 3a P2=01)")
    if sw == 0x9000:
        dump_auto_msg(d)
    auto_message_scan(con)

    con.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(main())
