#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""acasinfo GUI - ACAS card information viewer (read-only)."""

import datetime
import hashlib
import sys
import tkinter as tk
from tkinter import ttk, messagebox

from smartcard.System import readers
from smartcard.util import toHexString

CMD_INIT = [0x90, 0x30, 0x00, 0x02, 0x00]
CMD_CARD_ID = [0x90, 0x32, 0x00, 0x01, 0x00]
CMD_PWR_ON = [0x90, 0x80, 0x00, 0x01, 0x01, 0x00, 0x00]
CMD_AUTO_MSG = [0x90, 0x3A, 0x00, 0x01, 0x04, 0x00, 0x00, 0x01, 0x00, 0x00]
ACAS_MASTER_KEY = bytes.fromhex(
    "4F4C7CEB34FEB0A31E411951E135151287D33D33D49B4F520577F9EFE5561F32")
A0_PUB_KEY = bytes.fromhex("D925d88217674149")
A0_FIXED = bytes.fromhex("0000000100008AF7")


def be16(p, o=0):
    return (p[o] << 8) | p[o + 1]


def be48(p, o=0):
    v = 0
    for i in range(6):
        v = (v << 8) | p[o + i]
    return v


def hx(data, width=16):
    return "\n".join(" ".join(f"{b:02x}" for b in data[i:i + width])
                     for i in range(0, len(data), width))


def mjd_to_date(m):
    try:
        return (datetime.date(1858, 11, 17) + datetime.timedelta(days=m)).isoformat()
    except Exception:
        return "?"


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


def contract_text(code):
    return CONTRACT_CODES.get(code, f"unknown ({code:04X})")


class App:
    def __init__(self, root):
        self.root = root
        root.title("acasinfo GUI - ACAS card viewer")
        root.geometry("820x680")
        root.minsize(640, 520)

        top = ttk.Frame(root, padding=8)
        top.pack(fill=tk.X)
        ttk.Label(top, text="Reader:").pack(side=tk.LEFT)
        self.reader_cb = ttk.Combobox(top, width=56, state="readonly")
        self.reader_cb.pack(side=tk.LEFT, padx=6)
        ttk.Button(top, text="Rescan", command=self.rescan).pack(side=tk.LEFT)
        ttk.Button(top, text="Read card", command=self.read_card).pack(side=tk.LEFT, padx=6)

        self.status = ttk.Label(root, text="Ready", anchor=tk.W, padding=(8, 2))
        self.status.pack(fill=tk.X)

        nb = ttk.Notebook(root)
        nb.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))

        # --- Information tab ---
        info = ttk.Frame(nb)
        nb.add(info, text="Information")
        self.info_txt = tk.Text(info, wrap=tk.NONE, font=("Consolas", 10))
        sc = ttk.Scrollbar(info, command=self.info_txt.yview)
        self.info_txt.configure(yscrollcommand=sc.set)
        sc.pack(side=tk.RIGHT, fill=tk.Y)
        self.info_txt.pack(fill=tk.BOTH, expand=True)

        # --- Contract tab ---
        ct = ttk.Frame(nb)
        nb.add(ct, text="Contract")

        am = ttk.LabelFrame(ct, text="Auto message (90 3a P2=01)", padding=6)
        am.pack(fill=tk.X, padx=6, pady=6)
        ttk.Button(am, text="Query", command=self.query_message).pack(side=tk.LEFT)
        self.msg_lbl = ttk.Label(am, text="(not queried)")
        self.msg_lbl.pack(side=tk.LEFT, padx=10)

        cv = ttk.LabelFrame(ct, text="Contract verification (90 3c P2=01)", padding=6)
        cv.pack(fill=tk.X, padx=6, pady=6)
        ttk.Label(cv, text="CVI:").pack(side=tk.LEFT)
        self.cvi = ttk.Entry(cv, width=36)
        self.cvi.insert(0, "05020797ae50ca15e8e329")
        self.cvi.pack(side=tk.LEFT, padx=4)
        ttk.Label(cv, text="MJD:").pack(side=tk.LEFT)
        self.mjd = ttk.Entry(cv, width=8)
        self.mjd.insert(0, "60000")
        self.mjd.pack(side=tk.LEFT, padx=4)
        ttk.Button(cv, text="Query", command=self.query_contract).pack(side=tk.LEFT)
        self.contract_lbl = ttk.Label(cv, text="(not queried)")
        self.contract_lbl.pack(side=tk.LEFT, padx=10)

        bl = ttk.LabelFrame(ct, text="Contract list from bsi.txt (casinfo style)", padding=6)
        bl.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        bar = ttk.Frame(bl)
        bar.pack(fill=tk.X)
        self.bsi_path = ttk.Entry(bar, width=58)
        self.bsi_path.insert(0, r"C:\DTV\B-CAS\casinfo Mk-II\64ビット版\bsi.txt")
        self.bsi_path.pack(side=tk.LEFT, padx=4)
        ttk.Button(bar, text="Load & check", command=self.query_bsi).pack(side=tk.LEFT)
        self.bsi_txt = tk.Text(bl, wrap=tk.NONE, font=("Consolas", 9), height=10)
        sc3 = ttk.Scrollbar(bl, command=self.bsi_txt.yview)
        self.bsi_txt.configure(yscrollcommand=sc3.set)
        sc3.pack(side=tk.RIGHT, fill=tk.Y)
        self.bsi_txt.pack(fill=tk.BOTH, expand=True)

        ec = ttk.LabelFrame(ct, text="ECM contract check (90 34 P2=02)", padding=6)
        ec.pack(fill=tk.X, padx=6, pady=6)
        ttk.Label(ec, text="ECM body:").pack(side=tk.LEFT)
        self.ecm = ttk.Entry(ec, width=52)
        self.ecm.pack(side=tk.LEFT, padx=4)
        ttk.Button(ec, text="Check", command=self.query_ecm).pack(side=tk.LEFT)
        self.ecm_lbl = ttk.Label(ct, text="\nNote: contract verification uses P2=02 (ACAS mode).\n"
                                         "A103=no Kw, 8901=outside tier, 8902=expired, 0800=contracted.\n"
                                         "ECM check: return code 0800 means VIEWABLE (contracted).",
                                 justify=tk.LEFT, foreground="#444")
        self.ecm_lbl.pack(fill=tk.X, padx=10, pady=6)

        # --- Raw APDU tab ---
        raw = ttk.Frame(nb)
        nb.add(raw, text="Raw APDU")
        bar = ttk.Frame(raw, padding=6)
        bar.pack(fill=tk.X)
        ttk.Label(bar, text="APDU:").pack(side=tk.LEFT)
        self.apdu = ttk.Entry(bar, width=48)
        self.apdu.insert(0, "90 30 00 02 00")
        self.apdu.pack(side=tk.LEFT, padx=6)
        ttk.Button(bar, text="Send", command=self.send_raw).pack(side=tk.LEFT)
        self.raw_txt = tk.Text(raw, wrap=tk.NONE, font=("Consolas", 10))
        sc2 = ttk.Scrollbar(raw, command=self.raw_txt.yview)
        self.raw_txt.configure(yscrollcommand=sc2.set)
        sc2.pack(side=tk.RIGHT, fill=tk.Y)
        self.raw_txt.pack(fill=tk.BOTH, expand=True)

        # --- 4K tab ---
        f4 = ttk.Frame(nb)
        nb.add(f4, text="4K (STD-B61)")
        a0f = ttk.LabelFrame(f4, text="A0 mutual authentication", padding=6)
        a0f.pack(fill=tk.X, padx=6, pady=6)
        ttk.Button(a0f, text="Authenticate", command=self.query_a0).pack(side=tk.LEFT)
        self.a0_lbl = ttk.Label(a0f, text="(not authenticated)")
        self.a0_lbl.pack(side=tk.LEFT, padx=10)
        e4f = ttk.LabelFrame(f4, text="4K ECM check (90 34 P2=01)", padding=6)
        e4f.pack(fill=tk.X, padx=6, pady=6)
        ttk.Label(e4f, text="ECM body:").pack(side=tk.LEFT)
        self.ecm4 = ttk.Entry(e4f, width=56)
        self.ecm4.pack(side=tk.LEFT, padx=4)
        ttk.Button(e4f, text="Check", command=self.query_ecm4).pack(side=tk.LEFT)
        self.ecm4_lbl = ttk.Label(f4, text="\n4K has no contract-list command.\n"
                                       "If ECM decryption yields keys, the channel is viewable.\n"
                                       "Uses the public ACAS master key from DumpTS-ACAS.",
                                 justify=tk.LEFT, foreground="#444")
        self.ecm4_lbl.pack(fill=tk.X, padx=10, pady=6)
        self.kck = None

        self.conn = None
        self.rescan()

    def rescan(self):
        try:
            self.readers = readers()
        except Exception as e:
            messagebox.showerror("Error", repr(e))
            return
        names = [str(r) for r in self.readers]
        self.reader_cb["values"] = names
        if names:
            self.reader_cb.current(0)
        self.status.config(text=f"{len(names)} reader(s) found")

    def connect(self):
        if self.conn:
            try:
                self.conn.disconnect()
            except Exception:
                pass
            self.conn = None
        i = self.reader_cb.current()
        if i < 0:
            raise RuntimeError("no reader selected")
        con = self.readers[i].createConnection()
        con.connect()
        self.conn = con
        return con

    def transmit(self, con, cmd):
        data, sw1, sw2 = con.transmit(cmd)
        return data, (sw1 << 8) | sw2

    def read_card(self):
        try:
            con = self.connect()
            atr = list(con.getATR())
        except Exception as e:
            messagebox.showerror("Connect failed", repr(e))
            return

        out = []
        out.append("ATR      : " + toHexString(atr))
        out.append("Reader   : " + str(self.readers[self.reader_cb.current()]))
        out.append("")

        d, sw = self.transmit(con, CMD_INIT)
        out.append(f"INITIAL SETTING CONDITIONS  90 30 00 02 00 -> {sw:04X} ({len(d)} bytes)")
        if sw == 0x9000 and len(d) >= 56:
            out.append(f"  card_status   : {be16(d, 2):04x}")
            out.append(f"  ca_system_id  : {be16(d, 6):04x}")
            out.append(f"  card_id       : 0x{be48(d, 8):012x} ({be48(d, 8)})")
            out.append("  system_key    : " + " ".join(f"{b:02x}" for b in d[16:48]))
            out.append("  init_cbc      : " + " ".join(f"{b:02x}" for b in d[48:56]))
        out.append("")

        d, sw = self.transmit(con, CMD_CARD_ID)
        out.append(f"CARD ID INFORMATION         90 32 00 01 00 -> {sw:04X} ({len(d)} bytes)")
        if sw == 0x9000 and len(d) >= 7:
            p = 7
            for i in range(d[6]):
                if p + 10 > len(d):
                    break
                work = be48(d, p + 2)
                mk = chr(d[p]) if 0x20 <= d[p] < 0x7f else f"{d[p]:02x}"
                out.append(f"  card_id[{i}] : type={mk}{d[p+1]:03d} "
                           f"card_type={(work >> 45) & 7} "
                           f"id=0x{work & 0x1fffffffffff:011x} "
                           f"check={be16(d, p+8):04x}")
                p += 10
        out.append("")

        d, sw = self.transmit(con, CMD_PWR_ON)
        out.append(f"POWER ON CONTROL            90 80 00 01 01 00 00 -> {sw:04X} ({len(d)} bytes)")
        if sw == 0x9000:
            out.append("  " + ("no power_on_control" if be16(d, 4) == 0xA101
                               else " ".join(f"{b:02x}" for b in d)))

        self.info_txt.delete("1.0", tk.END)
        self.info_txt.insert(tk.END, "\n".join(out))
        self.status.config(text="Read complete")

    def query_message(self):
        try:
            con = self.conn if self.conn else self.connect()
            d, sw = self.transmit(con, CMD_AUTO_MSG)
        except Exception as e:
            messagebox.showerror("Error", repr(e))
            return
        if sw != 0x9000 or len(d) < 14:
            self.msg_lbl.config(text=f"SW={sw:04X}")
            return
        limit = be16(d, 6)
        lines = [f"bgid=1 expired={limit} ({mjd_to_date(limit)})"]
        for bgid in [2, 3, 0x17]:
            cmd = [0x90, 0x3A, 0x00, 0x02, 0x04, 0xEA, 0x60, bgid, 0x00, 0x00]
            d2, sw2 = self.transmit(con, cmd)
            if sw2 == 0x9000 and len(d2) >= 13 and be16(d2, 4) == 0x2100:
                lim = be16(d2, 6)
                txt = "no limit" if lim == 0xFFFF else mjd_to_date(lim)
                lines.append(f"bgid={bgid} expired={lim} ({txt})")
        self.msg_lbl.config(text="\n".join(lines))

    def query_contract(self):
        try:
            cvi = bytes.fromhex(self.cvi.get().replace(" ", ""))
            mjd = int(self.mjd.get())
            cmd = [0x90, 0x3C, 0x00, 0x02, len(cvi) + 2,
                   (mjd >> 8) & 0xFF, mjd & 0xFF] + list(cvi) + [0x00]
            con = self.conn if self.conn else self.connect()
            d, sw = self.transmit(con, cmd)
        except Exception as e:
            messagebox.showerror("Error", repr(e))
            return
        if sw != 0x9000 or len(d) < 6:
            self.contract_lbl.config(text=f"SW={sw:04X}")
            return
        rc = be16(d, 4)
        self.contract_lbl.config(text=f"SW={sw:04X} code={rc:04X}  {contract_text(rc)}")

    def _contract(self, cvi, mjd):
        cmd = [0x90, 0x3C, 0x00, 0x02, len(cvi) + 2,
               (mjd >> 8) & 0xFF, mjd & 0xFF] + list(cvi) + [0x00]
        con = self.conn if self.conn else self.connect()
        d, sw = self.transmit(con, cmd)
        if sw != 0x9000 or len(d) < 6:
            return None
        return be16(d, 4)

    def query_bsi(self):
        import datetime
        path = self.bsi_path.get()
        entries = []
        try:
            with open(path, "r", encoding="cp932", errors="replace") as f:
                for line in f:
                    p = line.rstrip("\r\n").split("\t")
                    if len(p) < 4:
                        continue
                    try:
                        tsid = int(p[0].strip(), 16)
                        sid = int(p[2].strip())
                    except ValueError:
                        continue
                    hexstr = p[4].strip() if len(p) > 4 else ""
                    try:
                        cvi = bytes.fromhex(hexstr) if hexstr else None
                    except ValueError:
                        continue
                    entries.append((tsid, sid, p[3].strip(), cvi))
        except Exception as e:
            messagebox.showerror("Error", repr(e))
            return
        if not entries:
            messagebox.showinfo("Info", "no entries found")
            return
        self.bsi_txt.delete("1.0", tk.END)
        self.bsi_txt.insert(tk.END, f"{len(entries)} services\n")
        self.bsi_txt.insert(tk.END, "-" * 72 + "\n")
        for tsid, sid, name, cvi in entries:
            if cvi is None:
                code, expiry = None, "FTA"
            else:
                try:
                    lo = self._contract(cvi, 51604)
                    hi = self._contract(cvi, 65535)
                    if lo in CONTRACTED:
                        if hi in CONTRACTED:
                            expiry = "no limit"
                        else:
                            a, b = 51604, 65535
                            while b - a > 1:
                                m = (a + b) // 2
                                if self._contract(cvi, m) in CONTRACTED:
                                    a = m
                                else:
                                    b = m
                            expiry = str(datetime.date(1858, 11, 17) + datetime.timedelta(days=a))
                        code = lo
                    else:
                        code, expiry = lo, "-"
                except Exception as e:
                    code, expiry = None, repr(e)[:20]
            nw = {4: "BS", 6: "CS", 7: "CS"}.get((tsid >> 12) & 0xF, "  ")
            status = "FTA (free, no CVI)" if code is None else contract_text(code)
            line = f"{nw} {sid:5d}  {status:<28} {expiry:<12} {name}\n"
            self.bsi_txt.insert(tk.END, line)
            self.bsi_txt.update_idletasks()
        self.status.config(text=f"checked {len(entries)} services")

    def query_a0(self):
        try:
            con = self.conn if self.conn else self.connect()
            cmd = [0x90, 0xA0, 0x00, 0x01, 0x10] + list(A0_FIXED) + list(A0_PUB_KEY) + [0]
            d, sw = self.transmit(con, cmd)
        except Exception as e:
            messagebox.showerror("Error", repr(e))
            return
        if sw != 0x9000 or len(d) < 46:
            self.a0_lbl.config(text=f"SW={sw:04X} FAILED")
            return
        a0resp = bytes(d[6:14])
        kck = hashlib.sha256(ACAS_MASTER_KEY + A0_PUB_KEY + a0resp).digest()
        ok = hashlib.sha256(kck + A0_PUB_KEY).digest() == bytes(d[14:46])
        self.a0_lbl.config(text=f"SW={sw:04X} hash={'OK' if ok else 'FAIL'} "
                                f"KCK={kck.hex()[:16]}...")
        if ok:
            self.kck = kck

    def query_ecm4(self):
        if self.kck is None:
            messagebox.showinfo("Info", "Run A0 authentication first")
            return
        try:
            ecm = bytes.fromhex(self.ecm4.get().replace(" ", ""))
            cmd = [0x90, 0x34, 0x00, 0x01, len(ecm)] + list(ecm) + [0]
            con = self.conn if self.conn else self.connect()
            d, sw = self.transmit(con, cmd)
        except Exception as e:
            messagebox.showerror("Error", repr(e))
            return
        if sw != 0x9000 or len(d) < 38:
            self.ecm4_lbl.config(text=f"SW={sw:04X} len={len(d)} (invalid ECM?)")
            return
        h = hashlib.sha256(self.kck + bytes(ecm[4:27])).digest()
        keys = bytes(a ^ b for a, b in zip(h, bytes(d[6:38])))
        status = "NOT VIEWABLE" if (not any(keys) or all(b == 0xFF for b in keys)) else "VIEWABLE"
        self.ecm4_lbl.config(text=f"code={be16(d,4):04X} {status}\n"
                                 f"odd ={keys[:16].hex()}\n"
                                 f"even={keys[16:].hex()}")

    def query_ecm(self):
        try:
            ecm = bytes.fromhex(self.ecm.get().replace(" ", ""))
            cmd = [0x90, 0x34, 0x00, 0x02, len(ecm)] + list(ecm) + [0x00]
            con = self.conn if self.conn else self.connect()
            d, sw = self.transmit(con, cmd)
        except Exception as e:
            messagebox.showerror("Error", repr(e))
            return
        if sw != 0x9000 or len(d) < 25:
            self.ecm_lbl.config(text=f"SW={sw:04X} len={len(d)} (invalid ECM?)")
            return
        rc = be16(d, 4)
        status = "VIEWABLE (contracted)" if rc == 0x0800 else "NOT VIEWABLE"
        self.ecm_lbl.config(text=f"SW={sw:04X}  return_code={rc:04X}  {status}\n"
                                 f"Ks={toHexString(list(d[6:22]))}")

    def send_raw(self):
        txt = self.apdu.get().strip()
        try:
            cmd = [int(x, 16) for x in txt.replace(",", " ").split()]
        except ValueError:
            messagebox.showerror("Error", "Invalid hex string")
            return
        try:
            con = self.conn if self.conn else self.connect()
            d, sw = self.transmit(con, cmd)
        except Exception as e:
            messagebox.showerror("Error", repr(e))
            return
        self.raw_txt.delete("1.0", tk.END)
        self.raw_txt.insert(tk.END, f"APDU : {toHexString(cmd)}\nSW   : {sw:04X}\nLEN  : {len(d)}\n\n")
        self.raw_txt.insert(tk.END, hx(d))
        self.status.config(text=f"RAW -> {sw:04X}")


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
