// Reads one KV payload from stdin (as produced by Python), prints verb and decoded fields; then prints the C++
// encoding of a fixed message so Python can decode it. Used by windows-agent/tests/test_kv_interop.py.
#include <iostream>
#include <iterator>
#include "../src/kv.h"

int main() {
    std::string in((std::istreambuf_iterator<char>(std::cin)), std::istreambuf_iterator<char>());
    std::string verb; rlkv::Fields f;
    if (!rlkv::Decode(in, verb, f)) { std::cout << "DECODE_FAILED\n"; return 2; }
    std::cout << "VERB=" << verb << "\n";
    for (auto& kv : f) std::cout << kv.first << "=" << rlkv::Base64Encode(kv.second) << "\n";
    std::cout << "---\n" << rlkv::Encode("RESULT", {{"ticket", "t1"}, {"status", "C000006D"}, {"substatus", "C000006A"}, {"unicode", std::string("p\xC3\xA4ss=\n==")}});
    return 0;
}
