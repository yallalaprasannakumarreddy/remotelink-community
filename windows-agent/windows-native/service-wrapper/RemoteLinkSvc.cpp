// RemoteLinkSvc.exe - the Windows service shell for RemoteLink.
//
// A real SCM service (installed with `sc create`, starts at boot before anyone signs in, runs as LocalSystem). It does
// exactly three things, so that all RemoteLink logic stays in Python where it is testable:
//   1. speaks the Service Control Manager protocol (start/stop/pre-shutdown/session change/power events),
//   2. runs   <PythonExe> -m remotelink_agent.service.run   as a child in a kill-on-close job object, restarting it if
//      it ever dies, and
//   3. forwards what Windows tells a service to the child as text lines on its stdin:
//        S <wts-event> <session-id>   session change for the CONSOLE session (lock/unlock/logon/logoff/...)
//        P <pbt-event>                power broadcast (suspend/resume)
//        X                            pre-shutdown / shutdown        Q   stop
// Configuration (written by install.ps1, readable only by admins to change): HKLM\SOFTWARE\RemoteLink
//   PythonExe  REG_SZ   full path of the venv's python.exe (inside Program Files, so standard users cannot alter it)
//   WorkDir    REG_SZ   directory containing the remotelink_agent package
//   Args       REG_SZ   optional, default "-m remotelink_agent.service.run"
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wtsapi32.h>
#include <string>
#include <cstdio>

static const wchar_t* kName = L"RemoteLinkService";
static SERVICE_STATUS_HANDLE g_h = nullptr;
static SERVICE_STATUS g_status = {};
static HANDLE g_stopEvt = nullptr, g_stdinW = nullptr, g_job = nullptr;
static CRITICAL_SECTION g_cs;
static volatile LONG g_stopping = 0;
static DWORD g_lastConsole = 0xFFFFFFFF;

static void Report(DWORD state, DWORD wait = 0, DWORD exitCode = NO_ERROR) {
    static DWORD checkpoint = 1;
    g_status.dwServiceType = SERVICE_WIN32_OWN_PROCESS;
    g_status.dwCurrentState = state;
    g_status.dwWin32ExitCode = exitCode;
    g_status.dwWaitHint = wait;
    g_status.dwControlsAccepted = (state == SERVICE_START_PENDING || state == SERVICE_STOP_PENDING) ? 0
        : (SERVICE_ACCEPT_STOP | SERVICE_ACCEPT_SHUTDOWN | SERVICE_ACCEPT_PRESHUTDOWN | SERVICE_ACCEPT_SESSIONCHANGE | SERVICE_ACCEPT_POWEREVENT);
    g_status.dwCheckPoint = (state == SERVICE_RUNNING || state == SERVICE_STOPPED) ? 0 : checkpoint++;
    if (g_h) SetServiceStatus(g_h, &g_status);
}

static std::wstring RegString(const wchar_t* name, const wchar_t* def = L"") {
    wchar_t buf[2048]; DWORD n = sizeof(buf) - sizeof(wchar_t), type = 0;
    HKEY k;
    if (RegOpenKeyExW(HKEY_LOCAL_MACHINE, L"SOFTWARE\\RemoteLink", 0, KEY_READ | KEY_WOW64_64KEY, &k) != ERROR_SUCCESS) return def;
    LONG r = RegQueryValueExW(k, name, nullptr, &type, reinterpret_cast<LPBYTE>(buf), &n);
    RegCloseKey(k);
    if (r != ERROR_SUCCESS || (type != REG_SZ && type != REG_EXPAND_SZ)) return def;
    buf[n / sizeof(wchar_t)] = 0;
    return buf;
}

static void SendLine(const char* line) {
    EnterCriticalSection(&g_cs);
    if (g_stdinW) {
        std::string s = std::string(line) + "\n";
        DWORD w = 0;
        WriteFile(g_stdinW, s.data(), static_cast<DWORD>(s.size()), &w, nullptr);
    }
    LeaveCriticalSection(&g_cs);
}

static HANDLE StartChild() {
    std::wstring py = RegString(L"PythonExe"), dir = RegString(L"WorkDir"), args = RegString(L"Args", L"-m remotelink_agent.service.run");
    if (py.empty() || GetFileAttributesW(py.c_str()) == INVALID_FILE_ATTRIBUTES) return nullptr;

    SECURITY_ATTRIBUTES sa = { sizeof(sa), nullptr, TRUE };
    HANDLE rd = nullptr, wr = nullptr;
    if (!CreatePipe(&rd, &wr, &sa, 0)) return nullptr;
    SetHandleInformation(wr, HANDLE_FLAG_INHERIT, 0);  // the child must not inherit our write end

    SetEnvironmentVariableW(L"PYTHONUNBUFFERED", L"1");
    SetEnvironmentVariableW(L"PYTHONIOENCODING", L"utf-8");
    SetEnvironmentVariableW(L"PYTHONUTF8", L"1");

    STARTUPINFOW si = {}; si.cb = sizeof(si); si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = rd; si.hStdOutput = INVALID_HANDLE_VALUE; si.hStdError = INVALID_HANDLE_VALUE;
    HANDLE nul = CreateFileW(L"NUL", GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, OPEN_EXISTING, 0, nullptr);
    si.hStdOutput = nul; si.hStdError = nul;

    std::wstring cmd = L"\"" + py + L"\" " + args;
    PROCESS_INFORMATION pi = {};
    BOOL ok = CreateProcessW(py.c_str(), &cmd[0], nullptr, nullptr, TRUE, CREATE_NO_WINDOW | CREATE_SUSPENDED,
                             nullptr, dir.empty() ? nullptr : dir.c_str(), &si, &pi);
    CloseHandle(rd);
    if (nul != INVALID_HANDLE_VALUE) CloseHandle(nul);
    if (!ok) { CloseHandle(wr); return nullptr; }
    if (g_job) AssignProcessToJobObject(g_job, pi.hProcess);
    ResumeThread(pi.hThread);
    CloseHandle(pi.hThread);
    EnterCriticalSection(&g_cs);
    if (g_stdinW) CloseHandle(g_stdinW);
    g_stdinW = wr;
    LeaveCriticalSection(&g_cs);
    return pi.hProcess;
}

static bool ForwardSession(DWORD ev, DWORD sid) {
    DWORD console = WTSGetActiveConsoleSessionId();
    if (console != 0xFFFFFFFF) g_lastConsole = console;
    if (sid == console) return true;
    // logoff / disconnect notifications can arrive after the console id already moved on
    return (ev == WTS_SESSION_LOGOFF || ev == WTS_CONSOLE_DISCONNECT) && sid == g_lastConsole;
}

static DWORD WINAPI Handler(DWORD ctl, DWORD evType, LPVOID evData, LPVOID) {
    char line[64];
    switch (ctl) {
    case SERVICE_CONTROL_STOP:
        InterlockedExchange(&g_stopping, 1);
        Report(SERVICE_STOP_PENDING, 15000);
        SendLine("Q");
        SetEvent(g_stopEvt);
        return NO_ERROR;
    case SERVICE_CONTROL_PRESHUTDOWN:
    case SERVICE_CONTROL_SHUTDOWN:
        SendLine("X");
        InterlockedExchange(&g_stopping, 1);
        Report(SERVICE_STOP_PENDING, 15000);
        SetEvent(g_stopEvt);
        return NO_ERROR;
    case SERVICE_CONTROL_SESSIONCHANGE:
        if (evData) {
            DWORD sid = reinterpret_cast<WTSSESSION_NOTIFICATION*>(evData)->dwSessionId;
            if (ForwardSession(evType, sid)) { snprintf(line, sizeof(line), "S %lu %lu", evType, sid); SendLine(line); }
        }
        return NO_ERROR;
    case SERVICE_CONTROL_POWEREVENT:
        snprintf(line, sizeof(line), "P %lu", evType);
        SendLine(line);
        return NO_ERROR;
    case SERVICE_CONTROL_INTERROGATE:
        return NO_ERROR;
    }
    return ERROR_CALL_NOT_IMPLEMENTED;
}

static void WINAPI ServiceMain(DWORD, LPWSTR*) {
    g_h = RegisterServiceCtrlHandlerExW(kName, Handler, nullptr);
    if (!g_h) return;
    InitializeCriticalSection(&g_cs);
    Report(SERVICE_START_PENDING, 10000);
    g_stopEvt = CreateEventW(nullptr, TRUE, FALSE, nullptr);
    g_job = CreateJobObjectW(nullptr, nullptr);
    if (g_job) {
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION li = {};
        li.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        SetInformationJobObject(g_job, JobObjectExtendedLimitInformation, &li, sizeof(li));
    }
    DWORD c = WTSGetActiveConsoleSessionId();
    if (c != 0xFFFFFFFF) g_lastConsole = c;
    Report(SERVICE_RUNNING);

    DWORD backoff = 3000;
    while (!g_stopping) {
        HANDLE child = StartChild();
        if (!child) {
            // misconfigured or python missing: stay alive and retry, the event log / service.log tells the story
            if (WaitForSingleObject(g_stopEvt, backoff) == WAIT_OBJECT_0) break;
            backoff = backoff < 30000 ? backoff * 2 : 30000;
            continue;
        }
        ULONGLONG started = GetTickCount64();
        HANDLE hs[2] = { child, g_stopEvt };
        DWORD w = WaitForMultipleObjects(2, hs, FALSE, INFINITE);
        if (w == WAIT_OBJECT_0 + 1) {  // stopping: give the child a moment to shut down cleanly, then end it
            if (WaitForSingleObject(child, 8000) == WAIT_TIMEOUT) TerminateProcess(child, 0);
            CloseHandle(child);
            break;
        }
        CloseHandle(child);  // the child died by itself: restart (after a short delay; longer if it keeps crashing)
        backoff = (GetTickCount64() - started > 60000) ? 3000 : (backoff < 30000 ? backoff * 2 : 30000);
        if (WaitForSingleObject(g_stopEvt, backoff) == WAIT_OBJECT_0) break;
    }
    EnterCriticalSection(&g_cs);
    if (g_stdinW) { CloseHandle(g_stdinW); g_stdinW = nullptr; }
    LeaveCriticalSection(&g_cs);
    if (g_job) CloseHandle(g_job);
    Report(SERVICE_STOPPED);
}

int wmain(int argc, wchar_t** argv) {
    if (argc > 1 && lstrcmpiW(argv[1], L"--version") == 0) { wprintf(L"RemoteLinkSvc 1.0\n"); return 0; }
    SERVICE_TABLE_ENTRYW table[] = { { const_cast<LPWSTR>(kName), ServiceMain }, { nullptr, nullptr } };
    if (!StartServiceCtrlDispatcherW(table)) {
        fwprintf(stderr, L"RemoteLinkSvc must be started by the Service Control Manager (sc start RemoteLinkService).\n");
        return 1;
    }
    return 0;
}
