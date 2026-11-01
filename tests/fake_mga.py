"""MGA の偽物。pty を開き、mgadump からのコマンドに応答する（Linux 専用）。

使い方: python3 fake_mga.py <slave のパスを書くファイル> <受けたコマンドのログ> [オプション]
  --stale N         最初のコマンドの応答の前に、N バイトのごみと "\nOK\n" を流す
                    （中断した前回の BSND の残りが届くのを真似る。ごみを改行で
                    終えるのは、末尾の OK が独立した行になって応答と取り違えうる
                    最悪の場合を作るため）
  --corrupt N       最初の N 回の BSND で 1 バイト化けさせる
  --old             SMTH・HSET を知らないファームのふりをする
  --dummy-hset      HSET に OK を返すが何もしないファーム（260524 より前）のふりをする
  --mute            何にも応答しない
  --override C=R    コマンド C にだけ、終端の行 R を返す

ROM の値は rom_byte() が決める。20 秒コマンドが来なければ終わる。
"""
import os
import select
import sys
import time


def rom_byte(addr, bank):
    """スロットの addr を、バンクレジスタの値の合計が bank のときに読んだ値"""
    return (addr * 7 + bank * 131 + (addr >> 8)) & 0xFF


def smth_hash(data):
    h = 0x5381
    for b in data:
        h = (((h << 5) + h) ^ b) & 0xFFFFFFFF
    return h


def main():
    argv = sys.argv
    path_file, log_file = argv[1], argv[2]

    def opt_int(name):
        return int(argv[argv.index(name) + 1]) if name in argv else 0

    stale_len = opt_int("--stale")
    corrupt = opt_int("--corrupt")
    old = "--old" in argv
    dummy_hset = "--dummy-hset" in argv
    mute = "--mute" in argv
    override = {}
    for i, a in enumerate(argv):
        if a == "--override":
            k, v = argv[i + 1].split("=", 1)
            override[k.upper()] = v

    master, slave = os.openpty()
    with open(path_file, "w") as f:
        f.write(os.ttyname(slave))
    log = open(log_file, "w")

    regs = {}
    buf = bytearray(65536)
    defaults = {0: 0, 1: 100, 2: 18}
    hset = dict(defaults)
    first = True

    def write_all(data):
        view = memoryview(data)
        while view:
            n = os.write(master, view)
            view = view[n:]

    def handle(line):
        nonlocal corrupt
        name = line.split(",")[0].upper()
        a = [int(x, 16) if x else None for x in line.split(",")[1:]]
        if name in override:
            return override[name].encode() + b"\n"
        if name == "HVER":
            return (b"HARDWARE NAME : FAKE MGA\nHARDWARE VER : REV_B2\n"
                    b"FIRMWARE VER : 202609271002\nOK\n")
        if name == "HINF":
            if old or dummy_hset:
                return b"SLOTNUM,1\nOK\n"
            return (f"SLOTNUM,1\nMEMWAIT,{hset[0]}\nRDWAIT,{hset[1]}\n"
                    f"WRWAIT,{hset[2]}\nP6MODDE,0\nOK\n").encode()
        if name == "SPON":
            return b"OK\n"
        if name == "SPOFF":
            regs.clear()
            return b"OK\n"
        if name == "SCHK":
            return b"0010\nOK\n"
        if name == "SMWR":
            regs[a[0]] = a[1]
            return f"{a[0]:04x} : {a[1]:02x}\nOK\n".encode()
        if name in ("SMTR", "SMTH"):
            if name == "SMTH" and old:
                return b"Unknown command: [SMTH]\n"
            addr, length, b0 = a[0], a[1], a[2] or 0
            bank = sum(regs.values())
            data = bytes(rom_byte((addr + i) & 0xFFFF, bank) for i in range(length))
            buf[b0:b0 + length] = data
            if name == "SMTH":
                return f"{length:04x} : {smth_hash(data):08x}\nOK\n".encode()
            return b"OK\n"
        if name == "BSND":
            b0, length = a[0], a[1]
            data = bytearray(buf[b0:b0 + length])
            if corrupt > 0:
                corrupt -= 1
                data[length // 2] ^= 0x01
            return bytes(data) + b"OK\n"
        if name == "HSET":
            if old:
                return b"Unknown command: [HSET]\n"
            if dummy_hset:
                return b"OK\n"
            if a[0] not in hset:
                return b"FAIL\n"
            hset[a[0]] = defaults[a[0]] if len(a) < 2 or a[1] is None else a[1]
            return b"OK\n"
        return f"Unknown command: [{name}]\n".encode()

    pending = b""
    last = time.time()
    while time.time() - last < 20:
        r, _, _ = select.select([master], [], [], 0.1)
        if not r:
            continue
        try:
            pending += os.read(master, 4096)
        except OSError:
            break
        while True:
            cuts = [i for i in (pending.find(b"\r"), pending.find(b"\n")) if i >= 0]
            if not cuts:
                break
            cut = min(cuts)
            line, pending = pending[:cut].decode(errors="replace"), pending[cut + 1:]
            if not line:
                continue
            last = time.time()
            log.write(line + "\n")
            log.flush()
            if mute:
                continue
            if first:
                first = False
                if stale_len:
                    junk = bytes((i * 37 + 11) & 0xFF for i in range(stale_len))
                    write_all(junk.replace(b"OK", b"Ok") + b"\nOK\n")
            write_all(handle(line))


if __name__ == "__main__":
    main()
