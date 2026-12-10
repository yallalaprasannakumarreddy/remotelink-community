// Pure (platform-independent) part of the RemoteLink KV protocol: base64 + "VERB\nkey=<b64>\n" frames.
// Kept free of <windows.h> so tests/test_kv_interop.py can compile and exercise it on any OS against the Python codec.
#pragma once
#include <string>
#include <map>
#include <vector>

namespace rlkv {

inline std::string Base64Encode(const std::string& in) {
    static const char* tbl = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string out;
    size_t i = 0;
    for (; i + 2 < in.size(); i += 3) {
        unsigned v = (unsigned char)in[i] << 16 | (unsigned char)in[i + 1] << 8 | (unsigned char)in[i + 2];
        out += tbl[(v >> 18) & 0x3F]; out += tbl[(v >> 12) & 0x3F]; out += tbl[(v >> 6) & 0x3F]; out += tbl[v & 0x3F];
    }
    size_t rem = in.size() - i;
    if (rem == 1) {
        unsigned v = (unsigned char)in[i] << 16;
        out += tbl[(v >> 18) & 0x3F]; out += tbl[(v >> 12) & 0x3F]; out += "==";
    } else if (rem == 2) {
        unsigned v = (unsigned char)in[i] << 16 | (unsigned char)in[i + 1] << 8;
        out += tbl[(v >> 18) & 0x3F]; out += tbl[(v >> 12) & 0x3F]; out += tbl[(v >> 6) & 0x3F]; out += "=";
    }
    return out;
}

inline int B64Val(unsigned char c) {
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

inline bool Base64Decode(const std::string& in, std::string& out) {
    out.clear();
    int vals[4], n = 0;
    for (char ch : in) {
        if (ch == '=' || ch == '\r' || ch == '\n') continue;
        int v = B64Val((unsigned char)ch);
        if (v < 0) return false;
        vals[n++] = v;
        if (n == 4) {
            out += (char)((vals[0] << 2) | (vals[1] >> 4));
            out += (char)((vals[1] << 4) | (vals[2] >> 2));
            out += (char)((vals[2] << 6) | vals[3]);
            n = 0;
        }
    }
    if (n == 2) out += (char)((vals[0] << 2) | (vals[1] >> 4));
    else if (n == 3) { out += (char)((vals[0] << 2) | (vals[1] >> 4)); out += (char)((vals[1] << 4) | (vals[2] >> 2)); }
    else if (n == 1) return false;
    return true;
}

using Fields = std::map<std::string, std::string>;

inline std::string Encode(const std::string& verb, const Fields& fields) {
    std::string out = verb + "\n";
    for (auto& kv : fields) out += kv.first + "=" + Base64Encode(kv.second) + "\n";
    return out;
}

inline bool Decode(const std::string& payload, std::string& verb, Fields& fields) {
    fields.clear();
    size_t pos = 0, nl = payload.find('\n');
    if (nl == std::string::npos) return false;
    verb = payload.substr(0, nl);
    pos = nl + 1;
    while (pos < payload.size()) {
        size_t next = payload.find('\n', pos);
        if (next == std::string::npos) next = payload.size();
        std::string line = payload.substr(pos, next - pos);
        pos = next + 1;
        if (line.empty()) continue;
        size_t eq = line.find('=');
        if (eq == std::string::npos) return false;
        std::string val;
        if (!Base64Decode(line.substr(eq + 1), val)) return false;
        fields[line.substr(0, eq)] = val;
    }
    return true;
}


}  // namespace rlkv
