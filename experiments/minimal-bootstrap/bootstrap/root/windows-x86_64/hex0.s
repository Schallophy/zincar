# Native Windows x86-64 hexadecimal root. Non-normative audit listing
# assembled together with the shared Windows workspace reference.
# Input/output are ordinary redirected byte streams. No output is
# published until every token has validated and the buffer is complete.
.intel_syntax noprefix
.text
    lea r12,[rip-3879]             # IAT 0x10e0; text starts at 0x2000
    xor r13d,r13d
    xor r14d,r14d
    xor r15d,r15d
