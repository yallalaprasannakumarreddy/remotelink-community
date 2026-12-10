// RemoteLinkCredProv.dll - a Windows Credential Provider that adds an auto-filling tile at the lock screen
// (CPUS_UNLOCK_WORKSTATION) and at the sign-in screen (CPUS_LOGON, e.g. after a restart). It refuses CPUS_CREDUI and
// CPUS_CHANGE_PASSWORD, so it can never answer a UAC / credential prompt or change a password. In both scenarios the ONLY
// account it can submit is the one whose credential the owner stored in the service (it is never typed or chosen here), and
// it submits only while the service holds a live, single-use unlock ticket created by an authenticated phone request.
// How a remote unlock actually happens (every step is a round trip to the RemoteLink service, which runs as SYSTEM):
//   1. The tile's background thread POLLs the service's CredProv pipe (long-poll, ~1 s loop).
//   2. The phone asks the service to unlock -> the poll returns an unlock ticket -> the tile sets itself auto-logon.
//   3. Windows calls GetSerialization(): we FETCH the ticket once (single-use) to get the real Windows username/
//      domain/password, pack it with CredPackAuthenticationBufferW into a KERB_INTERACTIVE_UNLOCK_LOGON, and hand
//      Windows that buffer. This provider NEVER sees or stores the password beyond this one call's stack.
//   4. Windows performs its own authentication. ReportResult() tells the service the NTSTATUS, win or lose - the
//      provider never decides "success" itself.
// If the service or the phone never asks, the tile sits idle and inert next to the normal password tile; the user can
// always sign in locally exactly as before.
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <credentialprovider.h>
#include <wincred.h>
#include <ntsecapi.h>
#include <shlwapi.h>
#include <initguid.h>
#include <new>
#include <atomic>
#include <thread>
#include <mutex>
#include <string>
#include <vector>
#include "protocol.h"

#ifndef CRED_PACK_PROTECTED_CREDENTIALS
#define CRED_PACK_PROTECTED_CREDENTIALS 0x1
#endif
#ifndef CRED_PACK_WOW_BUFFER
#define CRED_PACK_WOW_BUFFER 0x2
#endif

#ifdef _MSC_VER
#pragma comment(lib, "shlwapi")
#endif

// {6C9B6C1E-6B9A-4E3C-9B1D-2F1C6A9D7E41} - fixed CLSID; must match install.ps1's registration
// {A1F2E3D4-5B6C-47D8-9A1B-2C3D4E5F6071}
DEFINE_GUID(CLSID_RemoteLinkCredProv, 0xa1f2e3d4, 0x5b6c, 0x47d8, 0x9a, 0x1b, 0x2c, 0x3d, 0x4e, 0x5f, 0x60, 0x71);

static const wchar_t* kPipeName = L"\\\\.\\pipe\\RemoteLink.CredProv";
static LONG g_lockCount = 0;
static HINSTANCE g_hinst = nullptr;

// ------------------------------------------------------------------------------------------------ broker polling
enum class TileState { Idle, UnlockRequested, Working, Failed };

class Broker {
public:
    static Broker& Instance() { static Broker b; return b; }

    void Start(class Credential* owner) {
        std::lock_guard<std::mutex> lk(m_);
        owner_ = owner;
        if (running_) return;
        running_ = true;
        stop_ = false;
        th_ = std::thread([this] { Loop(); });
    }
    void Stop() {
        {
            std::lock_guard<std::mutex> lk(m_);
            stop_ = true;
            owner_ = nullptr;
        }
        if (th_.joinable()) th_.join();
        running_ = false;
    }
    TileState State() { std::lock_guard<std::mutex> lk(m_); return state_; }
    std::wstring StatusText() { std::lock_guard<std::mutex> lk(m_); return status_; }

    // Called from GetSerialization(): single-use fetch of the pending ticket's credential.
    bool Fetch(std::wstring& domain, std::wstring& user, std::wstring& password, std::wstring& errOut) {
        std::string ticket;
        {
            std::lock_guard<std::mutex> lk(m_);
            if (state_ != TileState::UnlockRequested || ticket_.empty()) {
                errOut = L"No pending unlock request";
                return false;
            }
            ticket = ticket_;
            state_ = TileState::Working;
        }
        rlkv::PipeClient pc;
        if (!pc.Connect(kPipeName, 3000) || !pc.ServerIsSystem()) { errOut = L"RemoteLink service unavailable"; return false; }
        std::string resp;
        if (!pc.Call(rlkv::Encode("FETCH", {{"ticket", ticket}}), resp, 8000)) { errOut = L"RemoteLink service did not respond"; return false; }
        std::string verb; rlkv::Fields f;
        if (!rlkv::Decode(resp, verb, f) || verb != "CRED") { errOut = L"The unlock request is no longer valid"; return false; }
        domain = Widen(f["domain"]);
        user = Widen(f["user"]);
        password = Widen(f["password"]);
        return true;
    }

    void ReportResult(NTSTATUS status, NTSTATUS sub) {
        std::string ticket;
        { std::lock_guard<std::mutex> lk(m_); ticket = ticket_; ticket_.clear(); }
        if (ticket.empty()) return;
        rlkv::PipeClient pc;
        if (!pc.Connect(kPipeName, 2000) || !pc.ServerIsSystem()) return;
        char hs[16], hb[16];
        sprintf_s(hs, "%08X", (unsigned)status);
        sprintf_s(hb, "%08X", (unsigned)sub);
        std::string resp;
        pc.Call(rlkv::Encode("RESULT", {{"ticket", ticket}, {"status", hs}, {"substatus", hb}}), resp, 5000);
    }

private:
    void Loop() {
        for (;;) {
            {
                std::lock_guard<std::mutex> lk(m_);
                if (stop_) return;
            }
            rlkv::PipeClient pc;
            if (!pc.Connect(kPipeName, 1500) || !pc.ServerIsSystem()) {
                std::this_thread::sleep_for(std::chrono::milliseconds(2000));
                continue;
            }
            std::string resp;
            // UnAdvise joins this worker on the LogonUI thread. Keep the
            // blocking poll short so re-enumeration cannot consume a ticket.
            bool ok = pc.Call(rlkv::Encode("POLL", {{"wait", "1"}}), resp, 2500);
            {
                std::lock_guard<std::mutex> lk(m_);
                if (stop_) return;
            }
            if (!ok) { std::this_thread::sleep_for(std::chrono::milliseconds(1000)); continue; }
            std::string verb; rlkv::Fields f;
            if (!rlkv::Decode(resp, verb, f)) continue;
            if (verb == "UNLOCK") {
                bool notify = false;
                {
                    std::lock_guard<std::mutex> lk(m_);
                    const auto ticket = f.find("ticket");
                    if (ticket != f.end() && !ticket->second.empty() &&
                        state_ != TileState::Working && ticket_ != ticket->second) {
                        ticket_ = ticket->second;
                        state_ = TileState::UnlockRequested;
                        status_ = L"Unlock requested from your phone";
                        notify = true;
                    }
                }
                // IMPORTANT: NotifyOwner() must run outside m_. It calls into
                // LogonUI and may re-enter Broker::State()/StatusText().
                if (notify) NotifyOwner();
                else std::this_thread::sleep_for(std::chrono::milliseconds(200));
            } else if (verb == "IDLE") {
                bool expired = false;
                {
                    std::lock_guard<std::mutex> lk(m_);
                    if (state_ == TileState::UnlockRequested) {
                        ticket_.clear();
                        state_ = TileState::Idle;
                        status_ = L"Waiting for an unlock request from your phone";
                        expired = true;
                    }
                }
                if (expired) NotifyOwner();
            }
        }
    }

    void NotifyOwner();  // defined after Credential (needs ICredentialProviderCredentialEvents)

    static std::wstring Widen(const std::string& s) {
        if (s.empty()) return L"";
        int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), (int)s.size(), nullptr, 0);
        std::wstring w(n, 0);
        MultiByteToWideChar(CP_UTF8, 0, s.data(), (int)s.size(), &w[0], n);
        return w;
    }

    std::mutex m_;
    std::thread th_;
    bool running_ = false, stop_ = false;
    std::string ticket_;
    TileState state_ = TileState::Idle;
    std::wstring status_;
    class Credential* owner_ = nullptr;
    friend class Credential;
};

// ------------------------------------------------------------------------------------------------ field layout
enum FieldID { FID_TILE_IMAGE = 0, FID_LABEL = 1, FID_STATUS = 2, FID_COUNT = 3 };

static const CREDENTIAL_PROVIDER_FIELD_DESCRIPTOR kFields[FID_COUNT] = {
    { FID_TILE_IMAGE, CPFT_TILE_IMAGE, const_cast<LPWSTR>(L"RemoteLink"), GUID_NULL },
    { FID_LABEL, CPFT_LARGE_TEXT, const_cast<LPWSTR>(L"RemoteLink"), GUID_NULL },
    { FID_STATUS, CPFT_SMALL_TEXT, const_cast<LPWSTR>(L"Status"), GUID_NULL },
};

// ------------------------------------------------------------------------------------------------ Credential tile
class Provider;
static std::atomic<Provider*> g_provider{nullptr};
static void NotifyProviderCredentialsChanged();

class Credential : public ICredentialProviderCredential {
public:
    Credential() { InterlockedIncrement(&g_lockCount); }
    ~Credential() { if (events_) events_->Release(); InterlockedDecrement(&g_lockCount); }

    // IUnknown
    IFACEMETHODIMP QueryInterface(REFIID riid, void** ppv) override {
        if (riid == IID_IUnknown || riid == IID_ICredentialProviderCredential) { *ppv = static_cast<ICredentialProviderCredential*>(this); AddRef(); return S_OK; }
        *ppv = nullptr; return E_NOINTERFACE;
    }
    IFACEMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&ref_); }
    // Release owns these concrete objects and deletes them through their concrete static type.
    // COM callers only receive interface pointers and release them through these methods.
#if defined(__GNUC__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wdelete-non-virtual-dtor"
#endif
    IFACEMETHODIMP_(ULONG) Release() override {
        LONG r = InterlockedDecrement(&ref_);
        if (r == 0) delete this;
        return r;
    }
#if defined(__GNUC__)
#pragma GCC diagnostic pop
#endif

    // ICredentialProviderCredential
    IFACEMETHODIMP Advise(ICredentialProviderCredentialEvents* pcpce) override {
        if (events_) events_->Release();
        events_ = pcpce;
        if (events_) events_->AddRef();
        if (!CreateNotifyWindow()) {
            if (events_) { events_->Release(); events_ = nullptr; }
            return E_FAIL;
        }
        Broker::Instance().Start(this);
        return S_OK;
    }
    IFACEMETHODIMP UnAdvise() override {
        Broker::Instance().Stop();
        DestroyNotifyWindow();
        if (events_) { events_->Release(); events_ = nullptr; }
        return S_OK;
    }
    IFACEMETHODIMP SetSelected(BOOL* pbAutoLogon) override {
        // Windows calls this after selecting our tile. When a remote unlock ticket is pending,
        // request immediate serialization/authentication.
        *pbAutoLogon = (Broker::Instance().State() == TileState::UnlockRequested);
        return S_OK;
    }
    IFACEMETHODIMP SetDeselected() override { return S_OK; }

    IFACEMETHODIMP GetFieldState(DWORD dwFieldID, CREDENTIAL_PROVIDER_FIELD_STATE* pcpfs,
                                 CREDENTIAL_PROVIDER_FIELD_INTERACTIVE_STATE* pcpfis) override {
        if (dwFieldID >= FID_COUNT) return E_INVALIDARG;
        *pcpfs = (dwFieldID == FID_TILE_IMAGE) ? CPFS_DISPLAY_IN_BOTH : CPFS_DISPLAY_IN_SELECTED_TILE;
        *pcpfis = CPFIS_NONE;
        return S_OK;
    }
    IFACEMETHODIMP GetStringValue(DWORD dwFieldID, LPWSTR* ppsz) override {
        const wchar_t* text = nullptr;
        std::wstring failureStatus;
        TileState st = Broker::Instance().State();
        switch (dwFieldID) {
        case FID_LABEL: text = L"RemoteLink remote unlock"; break;
        case FID_STATUS:
            switch (st) {
            case TileState::Idle: text = L"Waiting for a request from your phone"; break;
            case TileState::UnlockRequested: text = L"Unlock requested - signing in..."; break;
            case TileState::Working: text = L"Verifying with Windows..."; break;
            case TileState::Failed:
                failureStatus = Broker::Instance().StatusText();
                text = failureStatus.c_str();
                break;
            }
            break;
        default: return E_INVALIDARG;
        }
        *ppsz = static_cast<LPWSTR>(CoTaskMemAlloc((wcslen(text) + 1) * sizeof(wchar_t)));
        if (!*ppsz) return E_OUTOFMEMORY;
        wcscpy_s(*ppsz, wcslen(text) + 1, text);
        return S_OK;
    }
    IFACEMETHODIMP GetBitmapValue(DWORD, HBITMAP*) override { return E_NOTIMPL; }
    IFACEMETHODIMP GetCheckboxValue(DWORD, BOOL*, LPWSTR*) override { return E_NOTIMPL; }
    IFACEMETHODIMP GetSubmitButtonValue(DWORD, DWORD*) override { return E_NOTIMPL; }
    IFACEMETHODIMP GetComboBoxValueCount(DWORD, DWORD*, DWORD*) override { return E_NOTIMPL; }
    IFACEMETHODIMP GetComboBoxValueAt(DWORD, DWORD, LPWSTR*) override { return E_NOTIMPL; }
    IFACEMETHODIMP SetStringValue(DWORD, LPCWSTR) override { return E_NOTIMPL; }
    IFACEMETHODIMP SetCheckboxValue(DWORD, BOOL) override { return E_NOTIMPL; }
    IFACEMETHODIMP SetComboBoxSelectedValue(DWORD, DWORD) override { return E_NOTIMPL; }
    IFACEMETHODIMP CommandLinkClicked(DWORD) override { return E_NOTIMPL; }

    IFACEMETHODIMP GetSerialization(CREDENTIAL_PROVIDER_GET_SERIALIZATION_RESPONSE* pcpgsr,
                                    CREDENTIAL_PROVIDER_CREDENTIAL_SERIALIZATION* pcpcs,
                                    LPWSTR* ppszOptionalStatusText, CREDENTIAL_PROVIDER_STATUS_ICON* pcpsi) override {
        *pcpgsr = CPGSR_NO_CREDENTIAL_NOT_FINISHED;
        *ppszOptionalStatusText = nullptr;
        *pcpsi = CPSI_NONE;
        if (Broker::Instance().State() != TileState::UnlockRequested) return S_OK;  // not our moment: let the user tile drive

        std::wstring domain, user, password, err;
        if (!Broker::Instance().Fetch(domain, user, password, err)) {
            SetFailed(err);
            return S_OK;
        }

        // CredPackAuthenticationBufferW takes one user-name string; "DOMAIN\user" (or a bare name / UPN for a
        // local account) is the documented way to carry the domain alongside it.
        std::wstring qualified = domain.empty() ? user : (domain + L"\\" + user);
        DWORD packedSize = 0;
        CredPackAuthenticationBufferW(CRED_PACK_PROTECTED_CREDENTIALS, const_cast<LPWSTR>(qualified.c_str()),
                                      const_cast<LPWSTR>(password.c_str()), nullptr, &packedSize);
        if (packedSize == 0) { SetFailed(L"Could not prepare the credential"); return S_OK; }
        std::vector<BYTE> buf(packedSize);
        if (!CredPackAuthenticationBufferW(CRED_PACK_PROTECTED_CREDENTIALS, const_cast<LPWSTR>(qualified.c_str()),
                                           const_cast<LPWSTR>(password.c_str()), buf.data(), &packedSize)) {
            SecureZeroMemory(&password[0], password.size() * sizeof(wchar_t));
            SetFailed(L"Could not prepare the credential");
            return S_OK;
        }
        SecureZeroMemory(&password[0], password.size() * sizeof(wchar_t));

        pcpcs->ulAuthenticationPackage = NegotiateAuthPackage();
        pcpcs->clsidCredentialProvider = CLSID_RemoteLinkCredProv;
        pcpcs->cbSerialization = packedSize;
        pcpcs->rgbSerialization = static_cast<BYTE*>(CoTaskMemAlloc(packedSize));
        if (!pcpcs->rgbSerialization) return E_OUTOFMEMORY;
        memcpy(pcpcs->rgbSerialization, buf.data(), packedSize);
        SecureZeroMemory(buf.data(), buf.size());

        *pcpgsr = CPGSR_RETURN_CREDENTIAL_FINISHED;
        return S_OK;
    }

    IFACEMETHODIMP ReportResult(NTSTATUS ntsStatus, NTSTATUS ntsSubstatus, LPWSTR* ppszOptionalStatusText,
                                CREDENTIAL_PROVIDER_STATUS_ICON* pcpsi) override {
        Broker::Instance().ReportResult(ntsStatus, ntsSubstatus);
        *ppszOptionalStatusText = nullptr;
        *pcpsi = (ntsStatus == 0) ? CPSI_SUCCESS : CPSI_ERROR;
        { std::lock_guard<std::mutex> lk(Broker::Instance().m_); Broker::Instance().state_ = TileState::Idle; Broker::Instance().ticket_.clear(); }
        return S_OK;
    }

    // The broker runs on a worker thread. LogonUI's credential events must be invoked on
    // the thread/apartment that owns the provider. We therefore post a message to a hidden
    // message-only window created by Advise() on LogonUI's thread.
    void PostNotify();

    void NotifyFieldsChangedOnUiThread() {
        if (events_) {
            events_->SetFieldString(this, FID_STATUS, Broker::Instance().StatusText().c_str());
        }
        // CredentialsChanged is the supported signal for an asynchronous auto-logon.
        NotifyProviderCredentialsChanged();
    }

private:
    static constexpr UINT WM_RL_NOTIFY = WM_APP + 0x471;

    static LRESULT CALLBACK NotifyWndProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam) {
        if (msg == WM_NCCREATE) {
            auto* cs = reinterpret_cast<CREATESTRUCTW*>(lParam);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(cs->lpCreateParams));
            return TRUE;
        }
        auto* self = reinterpret_cast<Credential*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
        if (self && msg == WM_RL_NOTIFY) {
            self->NotifyFieldsChangedOnUiThread();
            return 0;
        }
        return DefWindowProcW(hwnd, msg, wParam, lParam);
    }

    bool CreateNotifyWindow() {
        if (notifyWnd_) return true;
        static const wchar_t* kClass = L"RemoteLinkCredentialNotifyWindow";
        WNDCLASSW wc{};
        wc.lpfnWndProc = &Credential::NotifyWndProc;
        wc.hInstance = g_hinst;
        wc.lpszClassName = kClass;
        if (!GetClassInfoW(g_hinst, kClass, &wc)) {
            if (!RegisterClassW(&wc)) {
                if (GetLastError() != ERROR_CLASS_ALREADY_EXISTS) return false;
            }
        }
        notifyWnd_ = CreateWindowExW(0, kClass, L"", 0, 0, 0, 0, 0, HWND_MESSAGE, nullptr, g_hinst, this);
        return notifyWnd_ != nullptr;
    }

    void DestroyNotifyWindow() {
        if (notifyWnd_) {
            DestroyWindow(notifyWnd_);
            notifyWnd_ = nullptr;
        }
    }

    static ULONG NegotiateAuthPackage() {
        HANDLE lsa;
        LSA_STRING name; name.Buffer = const_cast<char*>("Negotiate"); name.Length = 9; name.MaximumLength = 10;
        if (LsaConnectUntrusted(&lsa) != 0) return 0;
        ULONG pkg = 0;
        LsaLookupAuthenticationPackage(lsa, &name, &pkg);
        LsaDeregisterLogonProcess(lsa);
        return pkg;
    }
    void SetFailed(const std::wstring& msg) {
        std::lock_guard<std::mutex> lk(Broker::Instance().m_);
        Broker::Instance().state_ = TileState::Failed;
        Broker::Instance().status_ = msg;
    }

    LONG ref_ = 1;
    ICredentialProviderCredentialEvents* events_ = nullptr;
    HWND notifyWnd_ = nullptr;
};

void Credential::PostNotify() {
    HWND h = notifyWnd_;
    if (h) PostMessageW(h, WM_RL_NOTIFY, 0, 0);
}

void Broker::NotifyOwner() {
    Credential* owner = nullptr;
    {
        std::lock_guard<std::mutex> lk(m_);
        owner = owner_;
    }
    if (owner) owner->PostNotify();
}

// ------------------------------------------------------------------------------------------------ Provider
class Provider : public ICredentialProvider {
public:
    Provider() { InterlockedIncrement(&g_lockCount); }
    ~Provider() {
        Provider* expected = this;
        g_provider.compare_exchange_strong(expected, nullptr, std::memory_order_acq_rel);
        if (credential_) credential_->Release();
        InterlockedDecrement(&g_lockCount);
    }

    IFACEMETHODIMP QueryInterface(REFIID riid, void** ppv) override {
        if (riid == IID_IUnknown || riid == IID_ICredentialProvider) { *ppv = static_cast<ICredentialProvider*>(this); AddRef(); return S_OK; }
        *ppv = nullptr; return E_NOINTERFACE;
    }
    IFACEMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&ref_); }
#if defined(__GNUC__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wdelete-non-virtual-dtor"
#endif
    IFACEMETHODIMP_(ULONG) Release() override { LONG r = InterlockedDecrement(&ref_); if (r == 0) delete this; return r; }
#if defined(__GNUC__)
#pragma GCC diagnostic pop
#endif

    IFACEMETHODIMP SetUsageScenario(CREDENTIAL_PROVIDER_USAGE_SCENARIO cpus, DWORD) override {
        // Lock screen and sign-in screen only. Refused for UAC/credential UI and password change, so this provider can
        // never answer an elevation prompt or change a password; the account it submits is fixed by the service.
        enabled_ = (cpus == CPUS_UNLOCK_WORKSTATION || cpus == CPUS_LOGON);
        return enabled_ ? S_OK : E_NOTIMPL;
    }
    IFACEMETHODIMP SetSerialization(const CREDENTIAL_PROVIDER_CREDENTIAL_SERIALIZATION*) override { return E_NOTIMPL; }
    IFACEMETHODIMP Advise(ICredentialProviderEvents* pcpe, UINT_PTR upAdviseContext) override {
        if (events_) events_->Release();
        events_ = pcpe;
        if (events_) events_->AddRef();
        adviseCtx_ = upAdviseContext;
        g_provider.store(this, std::memory_order_release);
        return S_OK;
    }
    IFACEMETHODIMP UnAdvise() override {
        g_provider.store(nullptr, std::memory_order_release);
        if (events_) { events_->Release(); events_ = nullptr; }
        return S_OK;
    }
    IFACEMETHODIMP GetFieldDescriptorCount(DWORD* pdwCount) override { *pdwCount = FID_COUNT; return S_OK; }
    IFACEMETHODIMP GetFieldDescriptorAt(DWORD dwIndex, CREDENTIAL_PROVIDER_FIELD_DESCRIPTOR** ppcpfd) override {
        if (dwIndex >= FID_COUNT) return E_INVALIDARG;
        auto* d = static_cast<CREDENTIAL_PROVIDER_FIELD_DESCRIPTOR*>(CoTaskMemAlloc(sizeof(CREDENTIAL_PROVIDER_FIELD_DESCRIPTOR)));
        if (!d) return E_OUTOFMEMORY;
        *d = kFields[dwIndex];
        d->pszLabel = static_cast<LPWSTR>(CoTaskMemAlloc((wcslen(kFields[dwIndex].pszLabel) + 1) * sizeof(wchar_t)));
        wcscpy_s(d->pszLabel, wcslen(kFields[dwIndex].pszLabel) + 1, kFields[dwIndex].pszLabel);
        *ppcpfd = d;
        return S_OK;
    }
    IFACEMETHODIMP GetCredentialCount(DWORD* pdwCount, DWORD* pdwDefault, BOOL* pbAutoLogonWithDefault) override {
        const bool pending = enabled_ && (Broker::Instance().State() == TileState::UnlockRequested);
        *pdwCount = enabled_ ? 1 : 0;
        if (pending) {
            *pdwDefault = 0;
            *pbAutoLogonWithDefault = TRUE;
        } else {
            *pdwDefault = CREDENTIAL_PROVIDER_NO_DEFAULT;
            *pbAutoLogonWithDefault = FALSE;
        }
        return S_OK;
    }
    IFACEMETHODIMP GetCredentialAt(DWORD dwIndex, ICredentialProviderCredential** ppcpc) override {
        if (!enabled_ || dwIndex != 0) return E_INVALIDARG;
        if (!credential_) credential_ = new (std::nothrow) Credential();
        if (!credential_) return E_OUTOFMEMORY;
        credential_->AddRef();
        *ppcpc = credential_;
        return S_OK;
    }

    void FireCredentialsChanged() { if (events_) events_->CredentialsChanged(adviseCtx_); }

private:
    LONG ref_ = 1;
    bool enabled_ = false;
    ICredentialProviderEvents* events_ = nullptr;
    Credential* credential_ = nullptr;
    UINT_PTR adviseCtx_ = 0;
};

static void NotifyProviderCredentialsChanged() {
    Provider* p = g_provider.load(std::memory_order_acquire);
    if (p) p->FireCredentialsChanged();
}

// ------------------------------------------------------------------------------------------------ class factory
class ClassFactory : public IClassFactory {
public:
    IFACEMETHODIMP QueryInterface(REFIID riid, void** ppv) override {
        if (riid == IID_IUnknown || riid == IID_IClassFactory) { *ppv = static_cast<IClassFactory*>(this); AddRef(); return S_OK; }
        *ppv = nullptr; return E_NOINTERFACE;
    }
    IFACEMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&ref_); }
#if defined(__GNUC__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wdelete-non-virtual-dtor"
#endif
    IFACEMETHODIMP_(ULONG) Release() override { LONG r = InterlockedDecrement(&ref_); if (r == 0) delete this; return r; }
#if defined(__GNUC__)
#pragma GCC diagnostic pop
#endif
    IFACEMETHODIMP CreateInstance(IUnknown* pUnkOuter, REFIID riid, void** ppv) override {
        if (pUnkOuter) return CLASS_E_NOAGGREGATION;
        auto* p = new (std::nothrow) Provider();
        if (!p) return E_OUTOFMEMORY;
        HRESULT hr = p->QueryInterface(riid, ppv);
        p->Release();
        return hr;
    }
    IFACEMETHODIMP LockServer(BOOL bLock) override {
        if (bLock) InterlockedIncrement(&g_lockCount); else InterlockedDecrement(&g_lockCount);
        return S_OK;
    }
private:
    LONG ref_ = 1;
};

// ------------------------------------------------------------------------------------------------ DLL exports
extern "C" BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) { g_hinst = h; DisableThreadLibraryCalls(h); }
    return TRUE;
}

STDAPI DllGetClassObject(REFCLSID rclsid, REFIID riid, void** ppv) {
    if (rclsid != CLSID_RemoteLinkCredProv) return CLASS_E_CLASSNOTAVAILABLE;
    auto* f = new (std::nothrow) ClassFactory();
    if (!f) return E_OUTOFMEMORY;
    HRESULT hr = f->QueryInterface(riid, ppv);
    f->Release();
    return hr;
}

STDAPI DllCanUnloadNow() { return g_lockCount == 0 ? S_OK : S_FALSE; }

// Registration is done by install.ps1 with `regsvr32`-equivalent PowerShell (writes the CLSID and the
// HKLM\...\Authentication\Credential Providers key) rather than here, so the installer stays the single source of
// truth for the registry layout and can be idempotent / reversible. DllRegisterServer/DllUnregisterServer are
// provided too, for anyone who prefers classic regsvr32.
static const wchar_t* kClsidStr = L"{A1F2E3D4-5B6C-47D8-9A1B-2C3D4E5F6071}";

STDAPI DllRegisterServer() {
    wchar_t path[MAX_PATH];
    GetModuleFileNameW(g_hinst, path, MAX_PATH);
    std::wstring base = std::wstring(L"Software\\Classes\\CLSID\\") + kClsidStr;
    HKEY k;
    if (RegCreateKeyExW(HKEY_LOCAL_MACHINE, base.c_str(), 0, nullptr, 0, KEY_WRITE, nullptr, &k, nullptr) != ERROR_SUCCESS) return E_FAIL;
    RegSetValueExW(k, nullptr, 0, REG_SZ, (const BYTE*)L"RemoteLink Credential Provider", 62);
    RegCloseKey(k);
    std::wstring inproc = base + L"\\InprocServer32";
    if (RegCreateKeyExW(HKEY_LOCAL_MACHINE, inproc.c_str(), 0, nullptr, 0, KEY_WRITE, nullptr, &k, nullptr) != ERROR_SUCCESS) return E_FAIL;
    RegSetValueExW(k, nullptr, 0, REG_SZ, (const BYTE*)path, (DWORD)((wcslen(path) + 1) * sizeof(wchar_t)));
    RegSetValueExW(k, L"ThreadingModel", 0, REG_SZ, (const BYTE*)L"Apartment", 20);
    RegCloseKey(k);
    std::wstring cp = std::wstring(L"Software\\Microsoft\\Windows\\CurrentVersion\\Authentication\\Credential Providers\\") + kClsidStr;
    if (RegCreateKeyExW(HKEY_LOCAL_MACHINE, cp.c_str(), 0, nullptr, 0, KEY_WRITE, nullptr, &k, nullptr) != ERROR_SUCCESS) return E_FAIL;
    RegSetValueExW(k, nullptr, 0, REG_SZ, (const BYTE*)L"RemoteLink", 22);
    RegCloseKey(k);
    return S_OK;
}

STDAPI DllUnregisterServer() {
    SHDeleteKeyW(HKEY_LOCAL_MACHINE, (std::wstring(L"Software\\Classes\\CLSID\\") + kClsidStr).c_str());
    SHDeleteKeyW(HKEY_LOCAL_MACHINE, (std::wstring(L"Software\\Microsoft\\Windows\\CurrentVersion\\Authentication\\Credential Providers\\") + kClsidStr).c_str());
    return S_OK;
}
