# zincaras — the zincar assembler (S1)

Track B implementation, written in Python. Its only purpose is to **define and fix the semantics of zincar's assembly layer**,
after which Track A rewrites it in machine code.

## Usage

```sh
python3 zincaras.py hello.cas -o hello
./hello
```

## Syntax

```asm
; semicolon comment
    mov rax, 1              ; register / immediate
    mov rdi, msg            ; label -> absolute address (0x400000 + offset)
    mov [rax], rbx          ; memory
    mov [rax+8], rbx        ; with displacement
    lea rsi, [rax+16]
    add r13, r12
    cmp r12, 100
    jge .done               ; conditional jump
    call print
    ret
    syscall

.data
msg: .ascii "hello\n"
buf: .zero 64
```

| Section | Permissions | Location |
|---|---|---|
| `.text` | R+X | right after the ELF header |
| `.data` | same segment (R+X) | after `.text` |

**S1 has only one PT_LOAD segment**, with code and data in the same executable page.
Real read-only/writable separation is left for S6, when the ELF writer is built — data being read-only is enough for now.

## Instruction set (30 instructions)

```
mov                     data transfer
lea                     load address
add sub and or xor cmp  arithmetic/logic (reg,reg / reg,imm)
test                    bit test
imul idiv div           multiply/divide
neg not inc dec         unary
shl shr sar             shifts
jmp je jne jl jle jg jge
call ret
push pop
syscall
```

## Pseudo-instructions

`.text` `.data` `.ascii "..."` `.byte` `.long` `.quad` `.zero N`

## Three key design decisions

**1. All jumps use rel32, never rel8.**
That makes each instruction's length independent of the target address, so the first pass can compute every label address exactly;
no iterative convergence is needed (a traditional assembler runs 2–3 passes until the addresses stabilize).

**2. The base address is fixed at `0x400000`, and labels resolve directly to absolute addresses.**
`mov esi, msg` assembles to `be 97 00 40 00`, with no relocation table.
The cost is that the product cannot be PIE — dealt with after S6.

**3. Instruction length is decided only by "register width + operand kind".**
`mov r64, imm` is always 7 bytes (C7 form) or 10 bytes (B8 form),
`mov r32, imm` is always 5 bytes. That is the premise two-pass scanning rests on.

## Known limitations (deliberately not done in S1)

| Missing | When it gets added |
|---|---|
| SIB indexed addressing `[rax+rbx*8]` | S2 (arrays need it) |
| RIP-relative addressing `[rel label]` | S6 (when doing PIE) |
| 8-bit registers `al/dl/sil` | S5 (byte operations) |
| `movzx` / `movsx` sign extension | S2 (type conversion) |
| `.align` | S2 |
| Multi-segment / multi-file linking | S6 |

## Acceptance

```sh
bin/zincar test    # S1 runs in the serial pre-phase
```

The product of `hello.cas` must be **byte-for-byte identical** to the hand-written `seed0/hello`:

```
aba9bee1b4319d4305059df2438feca769dbf80b043b82a074cc72da0e52ac88
```
