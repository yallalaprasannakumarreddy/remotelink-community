// KV wire protocol used over the RemoteLink.CredProv named pipe, matching remotelink_agent/service/ipc.py
// (kv_encode/kv_decode) exactly: frame = u32-LE length || payload; payload = "VERB\n" then "key=<base64>\n" lines.
#pragma once
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <string>
#include <map>
#include <vector>
#include <cstring>
#include <cstdint>
#include "kv.h"

namespace rlkv {

// (base64 + frame encode/decode live in kv.h)

// ---- framed named-pipe client -------------------------------------------------------------------------------------
class PipeClient {
public:
    bool Connect(const std::wstring& pipeName, DWORD timeoutMs) {
        Close();
        for (;;) {
            h_ = CreateFileW(pipeName.c_str(), GENERIC_READ | GENERIC_WRITE, 0, nullptr, OPEN_EXISTING, 0, nullptr);
            if (h_ != INVALID_HANDLE_VALUE) return true;
            DWORD err = GetLastError();
            if (err != ERROR_PIPE_BUSY) return false;
            if (!WaitNamedPipeW(pipeName.c_str(), timeoutMs)) return false;
        }
    }

    bool Call(const std::string& request, std::string& response, DWORD ioTimeoutMs = 10000) {
        if (h_ == INVALID_HANDLE_VALUE) return false;
        DWORD mode = PIPE_READMODE_BYTE;
        SetNamedPipeHandleState(h_, &mode, nullptr, nullptr);
        uint32_t n = (uint32_t)request.size();
        if (!WriteAll(reinterpret_cast<const char*>(&n), 4)) return false;
        if (!WriteAll(request.data(), request.size())) return false;
        char hdr[4];
        if (!ReadAll(hdr, 4, ioTimeoutMs)) return false;
        uint32_t rn; memcpy(&rn, hdr, 4);
        if (rn > 1 << 20) return false;
        response.resize(rn);
        return rn == 0 || ReadAll(&response[0], rn, ioTimeoutMs);
    }

    // The process on the other end of the pipe must be running as LocalSystem. A standard user can create a pipe with the
    // same name before the service starts; refusing non-SYSTEM servers means such an impostor is never spoken to.
    bool ServerIsSystem() const {
        ULONG pid = 0;
        if (h_ == INVALID_HANDLE_VALUE || !GetNamedPipeServerProcessId(h_, &pid)) return false;
        HANDLE proc = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
        if (!proc) return false;
        bool ok = false;
        HANDLE tok = nullptr;
        if (OpenProcessToken(proc, TOKEN_QUERY, &tok)) {
            DWORD need = 0;
            GetTokenInformation(tok, TokenUser, nullptr, 0, &need);
            std::vector<BYTE> buf(need ? need : 1);
            if (need && GetTokenInformation(tok, TokenUser, buf.data(), need, &need)) {
                ok = IsWellKnownSid(reinterpret_cast<TOKEN_USER*>(buf.data())->User.Sid, WinLocalSystemSid) != FALSE;
            }
            CloseHandle(tok);
        }
        CloseHandle(proc);
        return ok;
    }

    void Close() {
        if (h_ != INVALID_HANDLE_VALUE) { CloseHandle(h_); h_ = INVALID_HANDLE_VALUE; }
    }

    ~PipeClient() { Close(); }

private:
    HANDLE h_ = INVALID_HANDLE_VALUE;

    bool WriteAll(const char* buf, size_t n) {
        size_t off = 0;
        while (off < n) {
            DWORD w = 0;
            if (!WriteFile(h_, buf + off, (DWORD)(n - off), &w, nullptr) || w == 0) return false;
            off += w;
        }
        return true;
    }
    bool ReadAll(char* buf, size_t n, DWORD timeoutMs) {
        ULONGLONG deadline = GetTickCount64() + timeoutMs;
        size_t off = 0;
        while (off < n) {
            DWORD w = 0;
            if (!ReadFile(h_, buf + off, (DWORD)(n - off), &w, nullptr) || w == 0) return false;
            off += w;
            if (GetTickCount64() > deadline) return false;
        }
        return true;
    }
};

}  // namespace rlkv
