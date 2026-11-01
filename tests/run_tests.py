"""MGA の偽物（fake_mga.py）に mgadump を向けて振る舞いを確かめる（Linux 専用）。

使い方: python3 run_tests.py <mgadump の実行ファイル> <mga_profiles.json>
ダンプの期待値は、mgadump のコードではなく、プロファイルの JSON の値と
偽物の rom_byte() から作る。
"""
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True   # 作業ツリーに __pycache__ を残さない
from fake_mga import rom_byte  # noqa: E402

MGADUMP = os.path.abspath(sys.argv[1])
PROFILES = os.path.abspath(sys.argv[2])


def num(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def expected_dump(name):
    """プロファイルの手順どおりに偽物の ROM を読んだときの内容"""
    prof = next(p for p in json.load(open(PROFILES, encoding="utf-8"))["profiles"]
                if p["name"] == name)
    out = bytearray(b"\xff" * num(prof["total_size"]))
    regs = {}
    for bank in prof["banks"]:
        for sw in bank.get("switches", []):
            regs[num(sw["reg_addr"])] = num(sw["value"])
        addr, length, off = num(bank["slot_addr"]), num(bank["length"]), num(bank["output_offset"])
        bank_no = sum(regs.values())
        out[off:off + length] = bytes(rom_byte((addr + i) & 0xFFFF, bank_no) for i in range(length))
    return bytes(out)


def run(fake_opts, args, dump=False):
    """偽物を立てて mgadump を走らせる。(終了コード, 標準出力, 標準エラー, 受けたコマンド, 秒, ダンプ)"""
    with tempfile.TemporaryDirectory() as d:
        path_file = os.path.join(d, "path")
        log_file = os.path.join(d, "log")
        out_file = os.path.join(d, "out.rom")
        fake = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_mga.py"),
                                 path_file, log_file] + fake_opts)
        try:
            for _ in range(100):
                if os.path.exists(path_file) and os.path.getsize(path_file) > 0:
                    break
                time.sleep(0.05)
            dev = open(path_file).read()
            cmd = [MGADUMP, "-p", dev, "-P", PROFILES, "-t", "2000"] + args
            if dump:
                cmd += ["-o", out_file]
            t = time.time()
            p = subprocess.run(cmd, capture_output=True, timeout=60)
            elapsed = time.time() - t
            log = open(log_file).read().split()
            data = open(out_file, "rb").read() if os.path.exists(out_file) else None
        finally:
            fake.kill()
            fake.wait()
    return p.returncode, p.stdout, p.stderr.decode(errors="replace"), log, elapsed, data


INFO = (b"HARDWARE NAME : FAKE MGA\nHARDWARE VER : REV_B2\nFIRMWARE VER : 202609271002\n"
        b"SLOTNUM,1\nMEMWAIT,0\nRDWAIT,100\nWRWAIT,18\nP6MODDE,0\n")
DUMP = ["-m", "konami128"]

results = []


def check(name, cond, detail=""):
    results.append(cond)
    print(f"{'PASS' if cond else 'FAIL'}: {name}" + ("" if cond else f"  -- {detail}"))


def test_normal():
    rc, out, err, log, _, data = run([], DUMP, dump=True)
    check("normal dump matches profile", rc == 0 and data == expected_dump("konami128"),
          f"rc={rc} err={err!r}")
    check("normal dump sends no HSET", not any(c.startswith("HSET") for c in log), log)


def test_stale():
    rc, out, err, *_ = run(["--stale", "59010"], ["--info"])
    check("stale data before first reply: --info", rc == 0 and out == INFO,
          f"rc={rc} out={out[:80]!r} err={err!r}")
    rc, out, err, _, _, data = run(["--stale", "200000"], DUMP, dump=True)
    check("stale data before first reply: dump", rc == 0 and data == expected_dump("konami128"),
          f"rc={rc} err={err!r}")


def test_error_terminators():
    for resp in ("Bad Parameter", "Unknow Error", "Unknown command: [SCHK]", "FAIL"):
        rc, out, err, _, elapsed, _ = run(["--override", f"SCHK={resp}"], ["--check"])
        check(f"error terminator '{resp}'",
              rc == 1 and resp in err and elapsed < 1.9,
              f"rc={rc} elapsed={elapsed:.2f} err={err!r}")


def test_transfer_corruption():
    rc, out, err, _, _, data = run(["--corrupt", "1"], DUMP, dump=True)
    check("corrupted transfer is re-read",
          rc == 0 and data == expected_dump("konami128") and "hash mismatch" in err,
          f"rc={rc} err={err!r}")
    rc, out, err, _, _, data = run(["--corrupt", "3"], DUMP, dump=True)
    check("persistent corruption fails without output",
          rc == 1 and data is None and "Hash mismatch" in err, f"rc={rc} err={err!r}")


def test_old_firmware():
    rc, out, err, log, _, data = run(["--old"], DUMP, dump=True)
    check("firmware without SMTH falls back to SMTR",
          rc == 0 and data == expected_dump("konami128") and "SMTR" in "".join(log)
          and "does not support SMTH" in err, f"rc={rc} err={err!r}")


def test_hset():
    rc, out, err, log, _, data = run([], DUMP + ["--rd-wait", "200"], dump=True)
    hs = [c for c in log if c.startswith("HSET")]
    check("--rd-wait is sent and restored", rc == 0 and hs == ["HSET,1,C8", "HSET,1"], hs)
    rc, out, err, log, _, data = run(["--corrupt", "3"], DUMP + ["--rd-wait", "200"], dump=True)
    hs = [c for c in log if c.startswith("HSET")]
    check("--rd-wait is restored after an error", rc == 1 and hs == ["HSET,1,C8", "HSET,1"], hs)
    rc, out, err, *_ = run(["--old"], DUMP + ["--rd-wait", "200"], dump=True)
    check("firmware without HSET is an error", rc == 1 and "does not support HSET" in err, err)
    rc, out, err, *_ = run(["--dummy-hset"], DUMP + ["--rd-wait", "200"], dump=True)
    check("dummy HSET is detected", rc == 1 and "did not apply RDWAIT" in err, err)


def test_mute():
    rc, out, err, *_ = run(["--mute"], ["--info"])
    check("silent device asks for replug", rc == 1 and "replug" in err, f"rc={rc} err={err!r}")


for t in (test_normal, test_stale, test_error_terminators, test_transfer_corruption,
          test_old_firmware, test_hset, test_mute):
    t()

print(f"{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
