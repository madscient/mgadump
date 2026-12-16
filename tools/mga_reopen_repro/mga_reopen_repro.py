#!/usr/bin/env python3
"""MSXPLAYer Game Cartridge Adapter (MGA) が、BSND の途中でポートを閉じて開き直すことを繰り返すと
応答しなくなる現象の再現プログラム (Linux)。

スロットの電源は入れず (SPON を送らない)、カートリッジのバスに触らない。送るのは BSND と HVER だけ。
1 回ごとに「BSND,0,FFFF を送って 256 バイトだけ読んで閉じる → 1 秒待つ → 開き直して、受信が 300ms
途切れるまで読み捨てる → HVER を送る」を行い、HVER に答えなくなるまで (または指定の回数まで) 繰り返す。
答えなくなったら、同じ fd のまま 10 秒待って HVER を送り、閉じて開き直して HVER を送る。
break は送らない。Python 3 の標準ライブラリだけを使う。

使い方:
  python3 mga_reopen_repro.py <ポート (/dev/ttyACM0 など)> [回数 (既定 20)]
"""
import fcntl
import os
import select
import sys
import termios
import time

READ_BEFORE_CLOSE = 256
IDLE_S = 0.3
DRAIN_LIMIT_S = 10.0
RESPONSE_TIMEOUT_S = 3.0
WRITE_TIMEOUT_S = 5.0
REOPEN_DELAY_S = 1.0
TERMINATORS = ("OK", "FAIL", "Bad Parameter", "Unknow Error")


def is_mga_port(path):
    """USB の VID:PID が 0B49:26D2 の tty か。"""
    name = os.path.basename(os.path.realpath(path))
    intf = os.path.realpath(f"/sys/class/tty/{name}/device")
    usbdev = os.path.dirname(intf)
    try:
        with open(os.path.join(usbdev, "idVendor")) as f:
            vid = f.read().strip().lower()
        with open(os.path.join(usbdev, "idProduct")) as f:
            pid = f.read().strip().lower()
    except OSError:
        return False
    return (vid, pid) == ("0b49", "26d2")


def open_port(path):
    """raw・115200・8N1 で開き、tcflush する。"""
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    fl = fcntl.fcntl(fd, fcntl.F_GETFL)
    fcntl.fcntl(fd, fcntl.F_SETFL, fl & ~os.O_NONBLOCK)
    iflag, oflag, cflag, lflag, _, _, cc = termios.tcgetattr(fd)
    iflag &= ~(termios.IGNBRK | termios.BRKINT | termios.PARMRK | termios.ISTRIP |
               termios.INLCR | termios.IGNCR | termios.ICRNL | termios.IXON)
    oflag &= ~termios.OPOST
    lflag &= ~(termios.ECHO | termios.ECHONL | termios.ICANON | termios.ISIG | termios.IEXTEN)
    cflag &= ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | termios.CRTSCTS)
    cflag |= termios.CS8 | termios.CLOCAL | termios.CREAD
    cc[termios.VMIN] = 0
    cc[termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW,
                      [iflag, oflag, cflag, lflag, termios.B115200, termios.B115200, cc])
    termios.tcflush(fd, termios.TCIOFLUSH)
    return fd


def write_all(fd, data):
    """書き切れば None、書けなければ理由の文字列を返す。"""
    deadline = time.monotonic() + WRITE_TIMEOUT_S
    while data:
        left = deadline - time.monotonic()
        if left <= 0:
            return f"write timed out ({WRITE_TIMEOUT_S:.0f} s)"
        _, w, _ = select.select([], [fd], [], left)
        if not w:
            continue
        try:
            n = os.write(fd, data)
        except OSError as e:
            return f"write failed ({e})"
        data = data[n:]
    return None


def read_some(fd, n, timeout):
    r, _, _ = select.select([fd], [], [], timeout)
    if not r:
        return b""
    try:
        return os.read(fd, n)
    except OSError:
        return b""


def drain(fd):
    """受信が IDLE_S 途切れるまで読み捨てる。(バイト数, DRAIN_LIMIT_S で打ち切ったか) を返す。"""
    total = 0
    deadline = time.monotonic() + DRAIN_LIMIT_S
    while time.monotonic() < deadline:
        got = read_some(fd, 4096, IDLE_S)
        if not got:
            return total, False
        total += len(got)
    return total, True


def ask_hver(fd, verbose):
    """HVER を送り、FIRMWARE VER の行の後に OK が来れば答えたとみなす。"""
    err = write_all(fd, b"HVER\r\n")
    if err:
        print(f"  HVER: {err}")
        return False
    rx = b""
    lines = []
    deadline = time.monotonic() + RESPONSE_TIMEOUT_S
    done = False
    while not done and time.monotonic() < deadline:
        rx += read_some(fd, 1024, 0.02)
        while b"\n" in rx and not done:
            line, rx = rx.split(b"\n", 1)
            line = line.rstrip(b"\r").decode("ascii", "replace")
            lines.append(line)
            if line in TERMINATORS or line.startswith("Unknown command:"):
                done = True
    saw_version = False
    answered = False
    for line in lines:
        if line.startswith("FIRMWARE VER"):
            saw_version = True
        elif saw_version and line == "OK":
            answered = True
    if verbose or not answered:
        text = " / ".join(lines) if lines else "(nothing)"
        print(f"  HVER -> {text}{'' if answered else '   [no answer]'}")
    return answered


def interrupt_bsnd(fd):
    """BSND,0,FFFF を送り、READ_BEFORE_CLOSE バイトだけ読んで閉じる。読めたバイト数を返す。"""
    err = write_all(fd, b"BSND,0,FFFF\r\n")
    got = 0
    if err:
        print(f"  BSND: {err}")
    else:
        deadline = time.monotonic() + RESPONSE_TIMEOUT_S
        while got < READ_BEFORE_CLOSE and time.monotonic() < deadline:
            got += len(read_some(fd, READ_BEFORE_CLOSE - got, 0.1))
    os.close(fd)
    return got


def main():
    if len(sys.argv) < 2:
        print("usage: mga_reopen_repro.py <port> [repetitions (default 20)]")
        return 2
    port = sys.argv[1]
    reps = max(1, int(sys.argv[2])) if len(sys.argv) >= 3 else 20

    if not is_mga_port(port):
        print(f"{port} is not an MGA (VID:PID 0B49:26D2). Nothing was sent.")
        return 2

    fd = open_port(port)
    pre, _ = drain(fd)
    print(f"before the test: {pre} bytes were waiting")
    if not ask_hver(fd, True):
        print("the MGA does not answer before the test")
        return 2
    os.close(fd)

    print("\nrep  read_before_close  stale_after_reopen  HVER")
    for i in range(1, reps + 1):
        before = interrupt_bsnd(open_port(port))
        time.sleep(REOPEN_DELAY_S)

        fd = open_port(port)
        stale, overrun = drain(fd)
        print(f"{i:3d}  {before:17d}  {stale:18d}{'+' if overrun else ' '}  ", end="", flush=True)
        if ask_hver(fd, False):
            print("OK")
            after, _ = drain(fd)
            if after:
                print(f"     ({after} more bytes after HVER)")
            os.close(fd)
            continue

        print(f"\nthe MGA stopped answering at repetition {i}")
        print("same fd, after waiting 10 s:")
        time.sleep(10)
        waited, _ = drain(fd)
        print(f"  {waited} bytes arrived")
        ask_hver(fd, True)
        os.close(fd)

        print("closed, waited 1 s, reopened:")
        time.sleep(1)
        fd = open_port(port)
        reopened, _ = drain(fd)
        print(f"  {reopened} bytes arrived")
        ask_hver(fd, True)
        os.close(fd)
        return 1

    print(f"\nthe MGA answered after all {reps} repetitions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
