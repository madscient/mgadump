// MSXPLAYer Game Cartridge Adapter (MGA) が、BSND の途中でポートを閉じて開き直すことを繰り返すと
// 応答しなくなる現象の再現プログラム。
//
// スロットの電源は入れず (SPON を送らない)、カートリッジのバスに触らない。送るのは BSND と HVER だけ。
// 1 回ごとに「BSND,0,FFFF を送って 256 バイトだけ読んで閉じる → 1 秒待つ → 開き直して、受信が 300ms
// 途切れるまで読み捨てる → HVER を送る」を行い、HVER に答えなくなるまで (または指定の回数まで) 繰り返す。
// 答えなくなったら、同じハンドルのまま 10 秒待って HVER を送り、閉じて開き直して HVER を送る。
// Windows の API だけを使う。
//
// 組み方 (Visual Studio の開発者コマンドプロンプト):
//   cl /std:c++17 /EHsc /O2 /utf-8 mga_reopen_repro.cpp setupapi.lib advapi32.lib
// 使い方:
//   mga_reopen_repro <COMx> [回数 (既定 20)]

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <setupapi.h>

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cwctype>
#include <string>
#include <thread>
#include <vector>

using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;

namespace {

constexpr DWORD       kWriteTimeoutMs  = 5000;
constexpr auto        kResponseTimeout = 3s;
constexpr std::size_t kReadBeforeClose = 256;
constexpr DWORD       kIdleMs          = 300;
constexpr auto        kDrainLimit      = 10s;
constexpr auto        kReopenDelay     = 1s;

double msSince(Clock::time_point t) { return std::chrono::duration<double, std::milli>(Clock::now() - t).count(); }

// ─── MGA のポートか (VID:PID = 0B49:26D2) ──────────────────────────────────────

// GUID_DEVINTERFACE_COMPORT。ntddser.h は windows.h のマクロを定義し直して警告が出るので、値だけを写した
constexpr GUID kComPortInterface = {0x86E0D1E0, 0x8089, 0x11D0, {0x9C, 0xE4, 0x08, 0x00, 0x3E, 0x30, 0x1F, 0x73}};

bool isMgaPort(const std::string& port)
{
    std::wstring want(port.begin(), port.end());
    std::transform(want.begin(), want.end(), want.begin(), [](wchar_t c) { return static_cast<wchar_t>(std::towupper(c)); });
    bool found = false;
    HDEVINFO set = SetupDiGetClassDevsW(&kComPortInterface, nullptr, nullptr, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE);
    if (set == INVALID_HANDLE_VALUE) return false;
    SP_DEVINFO_DATA info{};
    info.cbSize = sizeof(info);
    for (DWORD i = 0; !found && SetupDiEnumDeviceInfo(set, i, &info); ++i) {
        DWORD size = 0;
        SetupDiGetDeviceRegistryPropertyW(set, &info, SPDRP_HARDWAREID, nullptr, nullptr, 0, &size);
        if (size == 0) continue;
        std::wstring ids(size / sizeof(wchar_t) + 2, L'\0');
        if (!SetupDiGetDeviceRegistryPropertyW(set, &info, SPDRP_HARDWAREID, nullptr,
                                               reinterpret_cast<BYTE*>(ids.data()), size, nullptr))
            continue;
        bool mga = false;
        for (const wchar_t* p = ids.c_str(); *p != L'\0'; p += wcslen(p) + 1) {
            std::wstring id(p);
            std::transform(id.begin(), id.end(), id.begin(), [](wchar_t c) { return static_cast<wchar_t>(std::towupper(c)); });
            if (id.find(L"VID_0B49&PID_26D2") != std::wstring::npos) mga = true;
        }
        if (!mga) continue;
        HKEY key = SetupDiOpenDevRegKey(set, &info, DICS_FLAG_GLOBAL, 0, DIREG_DEV, KEY_READ);
        if (key == INVALID_HANDLE_VALUE) continue;
        wchar_t name[64] = {};
        DWORD nameSize = sizeof(name) - sizeof(wchar_t);
        DWORD type = 0;
        if (RegQueryValueExW(key, L"PortName", nullptr, &type, reinterpret_cast<BYTE*>(name), &nameSize) == ERROR_SUCCESS &&
            type == REG_SZ) {
            std::wstring n(name);
            std::transform(n.begin(), n.end(), n.begin(), [](wchar_t c) { return static_cast<wchar_t>(std::towupper(c)); });
            found = (n == want);
        }
        RegCloseKey(key);
    }
    SetupDiDestroyDeviceInfoList(set);
    return found;
}

// ─── シリアルポート ──────────────────────────────────────────────────────────

class Port {
public:
    ~Port() { close(); }

    bool open(const std::string& name)
    {
        const std::string path = "\\\\.\\" + name;
        h_ = CreateFileA(path.c_str(), GENERIC_READ | GENERIC_WRITE, 0, nullptr, OPEN_EXISTING, 0, nullptr);
        if (h_ == INVALID_HANDLE_VALUE) return false;
        DCB dcb{};
        dcb.DCBlength = sizeof(dcb);
        GetCommState(h_, &dcb);
        dcb.BaudRate = CBR_115200;
        dcb.ByteSize = 8;
        dcb.Parity = NOPARITY;
        dcb.StopBits = ONESTOPBIT;
        dcb.fBinary = TRUE;
        dcb.fParity = FALSE;
        dcb.fOutxCtsFlow = FALSE;
        dcb.fOutxDsrFlow = FALSE;
        dcb.fDtrControl = DTR_CONTROL_ENABLE;
        dcb.fRtsControl = RTS_CONTROL_ENABLE;
        dcb.fDsrSensitivity = FALSE;
        dcb.fOutX = FALSE;
        dcb.fInX = FALSE;
        dcb.fErrorChar = FALSE;
        dcb.fNull = FALSE;
        dcb.fAbortOnError = FALSE;
        SetCommState(h_, &dcb);
        PurgeComm(h_, PURGE_RXCLEAR | PURGE_TXCLEAR);
        readMs_ = 0;
        return true;
    }

    void close()
    {
        if (h_ != INVALID_HANDLE_VALUE) CloseHandle(h_);
        h_ = INVALID_HANDLE_VALUE;
    }

    // 書き切れば true。失敗か時間切れ (書けたバイト数が足りない) なら false で、err に GetLastError の値
    bool write(const void* data, DWORD len, DWORD& err)
    {
        setTimeouts(readMs_ == 0 ? 1 : readMs_);
        DWORD n = 0;
        err = 0;
        if (!WriteFile(h_, data, len, &n, nullptr)) {
            err = GetLastError();
            return false;
        }
        if (n != len) {
            err = ERROR_TIMEOUT;
            return false;
        }
        return true;
    }

    // 1 バイトでも届けばすぐ戻り、何も届かなければ timeoutMs で 0 を返す
    std::size_t read(void* buf, DWORD len, DWORD timeoutMs)
    {
        setTimeouts(std::max<DWORD>(1, timeoutMs));
        DWORD n = 0;
        if (!ReadFile(h_, buf, len, &n, nullptr)) return 0;
        return n;
    }

private:
    void setTimeouts(DWORD readMs)
    {
        if (readMs == readMs_) return;
        COMMTIMEOUTS t{};
        t.ReadIntervalTimeout = MAXDWORD;
        t.ReadTotalTimeoutMultiplier = MAXDWORD;
        t.ReadTotalTimeoutConstant = readMs;
        t.WriteTotalTimeoutMultiplier = 0;
        t.WriteTotalTimeoutConstant = kWriteTimeoutMs;
        SetCommTimeouts(h_, &t);
        readMs_ = readMs;
    }

    HANDLE h_ = INVALID_HANDLE_VALUE;
    DWORD  readMs_ = 0;
};

bool isTerminator(const std::string& l)
{
    return l == "OK" || l == "FAIL" || l == "Bad Parameter" || l == "Unknow Error" || l.rfind("Unknown command:", 0) == 0 ||
           l.rfind("Buffer full!", 0) == 0;
}

std::vector<std::string> readLines(Port& port, std::string& rx, std::chrono::milliseconds timeout)
{
    std::vector<std::string> lines;
    const auto deadline = Clock::now() + timeout;
    char buf[1024];
    while (Clock::now() < deadline) {
        const std::size_t n = port.read(buf, sizeof(buf), 20);
        rx.append(buf, n);
        std::size_t lf;
        while ((lf = rx.find('\n')) != std::string::npos) {
            std::string l = rx.substr(0, lf);
            rx.erase(0, lf + 1);
            if (!l.empty() && l.back() == '\r') l.pop_back();
            lines.push_back(l);
            if (isTerminator(l)) return lines;
        }
    }
    return lines;
}

std::string joined(const std::vector<std::string>& lines)
{
    std::string s;
    for (const auto& l : lines) s += (s.empty() ? "" : " / ") + l;
    return s.empty() ? "(nothing)" : s;
}

// HVER を送り、FIRMWARE VER の行の後に OK が来れば答えたとみなす。verbose なら受け取った行を表示する
bool askHver(Port& port, bool verbose)
{
    static const char kCmd[] = "HVER\r\n";
    DWORD err = 0;
    const auto t = Clock::now();
    if (!port.write(kCmd, sizeof(kCmd) - 1, err)) {
        std::printf("  HVER: write failed after %.0f ms (error %lu)\n", msSince(t), err);
        return false;
    }
    std::string rx;
    const auto lines = readLines(port, rx, kResponseTimeout);
    bool sawVersion = false;
    bool answered = false;
    for (const auto& l : lines) {
        if (l.rfind("FIRMWARE VER", 0) == 0) sawVersion = true;
        else if (sawVersion && l == "OK") answered = true;
    }
    if (verbose || !answered) std::printf("  HVER -> %s%s\n", joined(lines).c_str(), answered ? "" : "   [no answer]");
    return answered;
}

// 受信が idleMs 途切れるまで読み捨てる。読み捨てたバイト数を返す
std::size_t drain(Port& port, DWORD idleMs, bool& overrun)
{
    std::size_t total = 0;
    char buf[4096];
    const auto deadline = Clock::now() + kDrainLimit;
    overrun = false;
    while (Clock::now() < deadline) {
        const std::size_t n = port.read(buf, sizeof(buf), idleMs);
        if (n == 0) return total;
        total += n;
    }
    overrun = true;
    return total;
}

// BSND,0,FFFF を送り、kReadBeforeClose バイトだけ読んで閉じる。読めたバイト数を返す
std::size_t interruptBsnd(Port& port)
{
    static const char kCmd[] = "BSND,0,FFFF\r\n";
    DWORD err = 0;
    if (!port.write(kCmd, sizeof(kCmd) - 1, err)) {
        std::printf("  BSND: write failed (error %lu)\n", err);
        port.close();
        return 0;
    }
    std::size_t got = 0;
    char buf[kReadBeforeClose];
    const auto deadline = Clock::now() + kResponseTimeout;
    while (got < kReadBeforeClose && Clock::now() < deadline)
        got += port.read(buf + got, static_cast<DWORD>(kReadBeforeClose - got), 100);
    port.close();
    return got;
}

}  // namespace

int main(int argc, char** argv)
{
    if (argc < 2) {
        std::printf("usage: mga_reopen_repro <COMx> [repetitions (default 20)]\n");
        return 2;
    }
    const std::string portName = argv[1];
    const int reps = (argc >= 3) ? std::max(1, std::atoi(argv[2])) : 20;
    std::setvbuf(stdout, nullptr, _IONBF, 0);

    if (!isMgaPort(portName)) {
        std::printf("%s is not an MGA (VID:PID 0B49:26D2). Nothing was sent.\n", portName.c_str());
        return 2;
    }

    Port port;
    if (!port.open(portName)) {
        std::printf("cannot open %s (error %lu)\n", portName.c_str(), GetLastError());
        return 2;
    }
    bool overrun = false;
    const std::size_t pre = drain(port, kIdleMs, overrun);
    std::printf("before the test: %zu bytes were waiting\n", pre);
    if (!askHver(port, true)) {
        std::printf("the MGA does not answer before the test\n");
        return 2;
    }
    port.close();

    std::printf("\nrep  read_before_close  stale_after_reopen  HVER\n");
    for (int i = 1; i <= reps; ++i) {
        if (!port.open(portName)) {
            std::printf("%3d  cannot open (error %lu)\n", i, GetLastError());
            return 1;
        }
        const std::size_t before = interruptBsnd(port);
        std::this_thread::sleep_for(kReopenDelay);

        if (!port.open(portName)) {
            std::printf("%3d  %17zu  cannot reopen (error %lu)\n", i, before, GetLastError());
            return 1;
        }
        const std::size_t stale = drain(port, kIdleMs, overrun);
        std::printf("%3d  %17zu  %18zu%s  ", i, before, stale, overrun ? "+" : " ");
        if (askHver(port, false)) {
            std::printf("OK\n");
            bool o = false;
            const std::size_t after = drain(port, kIdleMs, o);
            if (after > 0) std::printf("     (%zu more bytes after HVER)\n", after);
            port.close();
            continue;
        }

        std::printf("\nthe MGA stopped answering at repetition %d\n", i);
        std::printf("same handle, after waiting 10 s:\n");
        std::this_thread::sleep_for(10s);
        const std::size_t waited = drain(port, kIdleMs, overrun);
        std::printf("  %zu bytes arrived\n", waited);
        askHver(port, true);
        port.close();

        std::printf("closed, waited 1 s, reopened:\n");
        std::this_thread::sleep_for(1s);
        if (!port.open(portName)) {
            std::printf("  cannot reopen (error %lu)\n", GetLastError());
            return 1;
        }
        const std::size_t reopened = drain(port, kIdleMs, overrun);
        std::printf("  %zu bytes arrived\n", reopened);
        askHver(port, true);
        port.close();
        return 1;
    }
    std::printf("\nthe MGA answered after all %d repetitions\n", reps);
    return 0;
}
