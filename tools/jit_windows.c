/* Windows x64 single-file runner. This is not a general PE loader: it accepts
 * only the small executable format emitted by the installed Zincar assembler.
 * The compiler and assembler run over anonymous pipes. The runner is itself
 * a separate process, so the script's ExitProcess and faults do not hit the CLI.
 */
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0602
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
#include <limits.h>

#ifdef ZINCAR_ARM64_JIT_PORTABLE
#if defined(_M_ARM64EC) || (!defined(_M_ARM64) && !defined(__aarch64__))
#error ARM64 JIT portable requires a classic native ARM64 runner
#endif
#include "jit_windows_arm64.h"
#endif
#ifdef ZINCAR_ARM64_JIT_PORTABLE
#include "jit_windows_arm64_coff.h"
#endif

#define CAP (16U * 1024U * 1024U)
#define PAGE_BYTES 4096U
#define CMD_CAP 32767U
static wchar_t *script_command;
static uintptr_t text_start, text_end;

static int fail(const char *msg) {
    fprintf(stderr, "zincar: Windows run: %s\n", msg);
    return 1;
}

static void close_handle(HANDLE h) {
    if (h && h != INVALID_HANDLE_VALUE) CloseHandle(h);
}

/* Exact inverse of Win32 C argv quoting for argument tails: 2n+1
 * backslashes before a literal quote and 2n at the closing quote. */
static wchar_t *quote(wchar_t *const *argv) {
    wchar_t *line = calloc(CMD_CAP, sizeof *line);
    size_t i = 0;
    if (!line) return NULL;
#define PUSH(c) do { if (i == CMD_CAP - 1) goto long_command; line[i++] = (c); } while (0)
    for (size_t a = 0; argv[a]; ++a) {
        const wchar_t *p = argv[a];
        if (a) PUSH(L' ');
        PUSH(L'"');
        size_t slashes = 0;
        for (;; ++p) {
            if (*p == L'\\') { ++slashes; continue; }
            size_t n = slashes * ((*p == L'"' || !*p) ? 2 : 1);
            if (*p == L'"') ++n;
            while (n--) PUSH(L'\\');
            slashes = 0;
            if (!*p) break;
            PUSH(*p);
        }
        PUSH(L'"');
    }
#undef PUSH
    return line;
long_command:
    free(line);
    return NULL;
}

static wchar_t *path_arg(const wchar_t *prefix, const wchar_t *path) {
    size_t n = wcslen(prefix), m = wcslen(path);
    wchar_t *arg = malloc((n + m + 1) * sizeof *arg);
    if (!arg) return NULL;
    memcpy(arg, prefix, n * sizeof *arg);
    for (size_t i = 0; i <= m; ++i) {
        arg[n + i] = path[i] == L'\\' ? L'/' : path[i];
    }
    return arg;
}

/* No arbitrary inherited handles or DLLs from the script's cwd. The
 * compiler's stdout and the assembler's stdin are one pipe, while the
 * runner's own stdin is never read by either tool. */
static HANDLE spawn(wchar_t *const *argv, HANDLE in, HANDLE out) {
    HANDLE input[3] = { in, out, GetStdHandle(STD_ERROR_HANDLE) };
    HANDLE handles[3] = { NULL, NULL, NULL };
    wchar_t *line = quote(argv);
    PROCESS_INFORMATION pi = {0};
    STARTUPINFOEXW sx = {0};
    SIZE_T bytes = 0;
    int initialized = 0;
    HANDLE null_device = NULL;
    if (!line) { fail("arguments exceed the Windows command-line limit"); return NULL; }
    HANDLE self = GetCurrentProcess();
    for (size_t i = 0; i < 3; ++i) {
        if (!input[i] || input[i] == INVALID_HANDLE_VALUE) {
            if (!null_device) null_device = CreateFileW(L"\\\\.\\NUL", GENERIC_READ | GENERIC_WRITE,
                        FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
            if (null_device == INVALID_HANDLE_VALUE) goto done;
            input[i] = null_device;
        }
        if (!DuplicateHandle(self, input[i], self, &handles[i], 0, TRUE,
                             DUPLICATE_SAME_ACCESS)) goto done;
    }
    HANDLE list[3];
    size_t n = 0;
    for (size_t i = 0; i < 3; ++i) if (handles[i]) list[n++] = handles[i];
    if (n == 0) goto done;
    InitializeProcThreadAttributeList(NULL, 1, 0, &bytes);
    sx.lpAttributeList = malloc(bytes);
    if (!sx.lpAttributeList ||
        !InitializeProcThreadAttributeList(sx.lpAttributeList, 1, 0, &bytes)) goto done;
    initialized = 1;
    if (!UpdateProcThreadAttribute(sx.lpAttributeList, 0,
                                   PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                                   list, n * sizeof *list, NULL, NULL)) goto done;
    sx.StartupInfo.cb = sizeof sx;
    sx.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
    sx.StartupInfo.hStdInput = handles[0];
    sx.StartupInfo.hStdOutput = handles[1];
    sx.StartupInfo.hStdError = handles[2];
    if (!CreateProcessW(argv[0], line, NULL, NULL, TRUE, EXTENDED_STARTUPINFO_PRESENT,
                        NULL, NULL, &sx.StartupInfo, &pi)) goto done;
    CloseHandle(pi.hThread);
done:
    if (!pi.hProcess) {
        fprintf(stderr, "zincar: Windows run: cannot launch tool (Win32 error %lu)\n",
                (unsigned long)GetLastError());
    }
    if (initialized) DeleteProcThreadAttributeList(sx.lpAttributeList);
    free(sx.lpAttributeList);
    close_handle(null_device);
    for (size_t i = 0; i < 3; ++i) close_handle(handles[i]);
    free(line);
    return pi.hProcess;
}

static DWORD wait_status(HANDLE h) {
    DWORD code = 1;
    if (h && WaitForSingleObject(h, INFINITE) == WAIT_OBJECT_0) {
        GetExitCodeProcess(h, &code);
    }
    close_handle(h);
    return code;
}

#ifdef ZINCAR_ARM64_JIT_PORTABLE
static void arm_timing(const char *phase, ULONGLONG start) {
    if (GetEnvironmentVariableW(L"ZINCAR_ARM64_TIMING", NULL, 0))
        fprintf(stderr, "arm64-jit %s: %llu ms\n", phase,
                (unsigned long long)(GetTickCount64() - start));
}

static int stream_runtime(HANDLE out, const wchar_t *lib) {
    size_t n = wcslen(lib);
    const wchar_t suffix[] = L"\\..\\rt\\windows_aarch64_runtime.s";
    wchar_t *path = malloc(n * sizeof *path + sizeof suffix);
    if (!path) return 0;
    memcpy(path, lib, n * sizeof *path);
    memcpy(path + n, suffix, sizeof suffix);
    HANDLE in = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING,
                            FILE_FLAG_SEQUENTIAL_SCAN, NULL);
    free(path);
    if (in == INVALID_HANDLE_VALUE) return 0;
    uint8_t buf[4096];
    DWORD nread = 0, total = 0;
    int ok = 0;
    for (;;) {
        if (!ReadFile(in, buf, sizeof buf, &nread, NULL)) break;
        if (!nread) { ok = total != 0; break; }
        total += nread;
        DWORD written = 0;
        if (total > 128 * 1024 || !WriteFile(out, buf, nread, &written, NULL) || written != nread) break;
    }
    close_handle(in);
    return ok;
}
#endif

static DWORD build_image(wchar_t *const *cc, wchar_t *as, const wchar_t *lib,
                         uint8_t **image, size_t *size) {
    HANDLE ar = NULL, aw = NULL, pr = NULL, pw = NULL, compiler = NULL, assembler = NULL;
    DWORD result = 1;
    uint8_t *buffer = malloc(CAP);
    if (!buffer) return fail("out of memory");
    if (!CreatePipe(&ar, &aw, NULL, 0) || !CreatePipe(&pr, &pw, NULL, 0)) {
        fail("cannot create compiler pipes");
        goto done;
    }
#ifdef ZINCAR_ARM64_JIT_PORTABLE
    wchar_t *aa[] = {as, L"-cc1as", L"-triple", L"aarch64-pc-windows-msvc",
                     L"-filetype", L"obj", L"-o", L"-", L"-", NULL};
#else
    (void)lib;
    wchar_t *aa[] = {as, L"--stdin", L"--target=windows-x86_64", NULL};
#endif
    assembler = spawn(aa, ar, pw);
    if (!assembler) goto done;
#ifdef ZINCAR_ARM64_JIT_PORTABLE
    ULONGLONG started = GetTickCount64();
#endif
    compiler = spawn(cc, NULL, aw);
    if (!compiler) goto done;
    close_handle(ar); ar = NULL;
#ifdef ZINCAR_ARM64_JIT_PORTABLE
    /* clang consumes text concurrently; it only starts writing the object
     * after EOF. Append the installed runtime after the compiler exits. */
    DWORD compiler_code = 1;
    if (WaitForSingleObject(compiler, INFINITE) != WAIT_OBJECT_0 ||
        !GetExitCodeProcess(compiler, &compiler_code)) goto done;
    arm_timing("x64 compiler", started);
    started = GetTickCount64();
    if (compiler_code) { result = compiler_code; goto done; }
    if (!stream_runtime(aw, lib)) { fail("could not stream the bundled ARM64 runtime"); goto done; }
#endif
    close_handle(aw); aw = NULL;
    close_handle(pw); pw = NULL;
    size_t used = 0;
    for (;;) {
        DWORD got = 0;
        if (used == CAP) { fail("assembler image is too large"); goto done; }
        if (!ReadFile(pr, buffer + used, (DWORD)(CAP - used), &got, NULL)) {
            if (GetLastError() == ERROR_BROKEN_PIPE) break;
            fail("cannot read assembler output");
            goto done;
        }
        if (got == 0) break;
        used += got;
    }
    DWORD cr = wait_status(compiler); compiler = NULL;
    DWORD sr = wait_status(assembler); assembler = NULL;
#ifdef ZINCAR_ARM64_JIT_PORTABLE
    arm_timing("runtime assembly tail", started);
#endif
    result = cr ? cr : sr;
    if (!result && !used) result = fail("assembler emitted an empty image");
    if (!result) {
        *image = buffer;
        *size = used;
        buffer = NULL;
    }
done:
    close_handle(ar); close_handle(aw); close_handle(pr); close_handle(pw);
    if (compiler) { TerminateProcess(compiler, 1); wait_status(compiler); }
    if (assembler) { TerminateProcess(assembler, 1); wait_status(assembler); }
    free(buffer);
    return result;
}

typedef struct { uint32_t rva, size, raw, rawsize, pages; } region;

static int within(uint64_t p, uint64_t n, uint64_t lo, uint64_t hi) {
    return p >= lo && p <= hi && n <= hi - p;
}

static int in_region(const region *r, uint64_t p, uint64_t n) {
    return within(p, n, r->rva, (uint64_t)r->rva + r->size);
}

static const char *cstring(const uint8_t *m, const region *r, uint64_t p) {
    if (!in_region(r, p, 1)) return NULL;
    size_t left = (size_t)((uint64_t)r->rva + r->size - p);
    if (left > 128) left = 128;
    return memchr(m + p, 0, left) ? (const char *)(m + p) : NULL;
}

static uint32_t u32(const void *p) { uint32_t v; memcpy(&v, p, 4); return v; }
static uint64_t u64(const void *p) { uint64_t v; memcpy(&v, p, 8); return v; }
static uint16_t u16(const void *p) { uint16_t v; memcpy(&v, p, 2); return v; }

static wchar_t *WINAPI script_get_command(void) { return script_command; }

static uintptr_t script_import(const char *dll, const char *name) {
    static const char *const kernel[] = {
        "GetStdHandle", "WriteFile", "ReadFile", "CloseHandle", "GetLastError",
        "ExitProcess", "GetCurrentProcessId", "MultiByteToWideChar", "CreateFileW",
        "GetFileAttributesExW", "MoveFileExW", "DeleteFileW", "CreateDirectoryW",
        "SetCurrentDirectoryW", "LockFileEx", "Sleep", "QueryPerformanceCounter",
        "QueryPerformanceFrequency", "GetFileInformationByHandleEx", "VirtualFree",
        "WideCharToMultiByte", "VirtualAlloc", "GetCommandLineW", "VirtualQuery",
        "GetEnvironmentStringsW", "FreeEnvironmentStringsW", "LocalFree",
    };
    if (strcmp(dll, "SHELL32.dll") == 0 && strcmp(name, "CommandLineToArgvW") == 0) {
        HMODULE mod = LoadLibraryExW(L"shell32.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
        return mod ? (uintptr_t)GetProcAddress(mod, name) : 0;
    }
    if (strcmp(dll, "KERNEL32.dll") != 0) return 0;
    if (strcmp(name, "GetCommandLineW") == 0) return (uintptr_t)script_get_command;
    for (size_t i = 0; i < sizeof kernel / sizeof *kernel; ++i) {
        if (strcmp(name, kernel[i]) == 0) return (uintptr_t)GetProcAddress(GetModuleHandleW(L"kernel32.dll"), name);
    }
    return 0;
}

static int directory(const IMAGE_DATA_DIRECTORY *d, const region *s) {
    return d->Size && in_region(s, d->VirtualAddress, d->Size);
}

static int patch_imports(uint8_t *m, const IMAGE_OPTIONAL_HEADER64 *o, const region *data) {
    const IMAGE_DATA_DIRECTORY *d = &o->DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    const IMAGE_DATA_DIRECTORY *iat = &o->DataDirectory[IMAGE_DIRECTORY_ENTRY_IAT];
    if (!directory(d, data) || !directory(iat, data) || d->Size < 40 ||
        d->Size > 60 || (d->Size % 20)) return 0;
    for (uint32_t off = 0; off < d->Size; off += 20) {
        const uint8_t *p = m + d->VirtualAddress + off;
        uint32_t lookup = u32(p), dll = u32(p + 12), slot = u32(p + 16);
        if (!lookup && !slot && !dll && !u32(p + 4) && !u32(p + 8)) {
            return off == d->Size - 20;
        }
        if (off == d->Size - 20 || u32(p + 4) || u32(p + 8) ||
            !in_region(data, lookup, 8) || lookup == slot) return 0;
        const char *module = cstring(m, data, dll);
        if (!module) return 0;
        for (uint64_t i = 0; ; i += 8) {
            uint64_t l = lookup + i, a = slot + i;
            if (!in_region(data, l, 8) || !within(a, 8, iat->VirtualAddress,
                                               (uint64_t)iat->VirtualAddress + iat->Size)) return 0;
            uint64_t symbol = u64(m + l);
            if (symbol != u64(m + a)) return 0;
            if (!symbol) break;
            if (!in_region(data, symbol, 3)) return 0;
            const char *name = cstring(m, data, symbol + 2);
            if (!name) return 0;
            uint64_t target = script_import(module, name);
            if (!target) return 0;
            memcpy(m + a, &target, 8);
        }
    }
    return 0;
}

static int patch_relocs(uint8_t *m, const IMAGE_OPTIONAL_HEADER64 *o,
                        const region *text, const region *reloc, const region *data) {
    const IMAGE_DATA_DIRECTORY *d = &o->DataDirectory[IMAGE_DIRECTORY_ENTRY_BASERELOC];
    if (!reloc->size) return !d->Size && !d->VirtualAddress;
    if (d->VirtualAddress != reloc->rva || d->Size != reloc->size) return 0;
    const uint8_t *p = m + reloc->rva;
    uint32_t off = 0;
    uint64_t previous_end = 0;
    while (off < d->Size) {
        if (d->Size - off < 8) return 0;
        uint32_t page = u32(p + off), size = u32(p + off + 4);
        if ((page % PAGE_BYTES) || size < 8 || (size % 4) || size > d->Size - off) return 0;
        for (uint32_t i = 8; i < size; i += 2) {
            uint16_t entry = u16(p + off + i);
            if (!entry) continue;
            uint64_t site = (uint64_t)page + (entry & 4095);
            if ((entry >> 12) != IMAGE_REL_BASED_DIR64 || site < previous_end ||
                !in_region(text, site, 8)) return 0;
            previous_end = site + 8;
            uint64_t old = u64(m + site);
            if (old < o->ImageBase) return 0;
            uint64_t target = old - o->ImageBase;
            if (!in_region(text, target, 1) && !in_region(data, target, 1)) return 0;
            uint64_t ptr = (uint64_t)(uintptr_t)(m + target);
            memcpy(m + site, &ptr, 8);
        }
        off += size;
    }
    return 1;
}

static DWORD WINAPI call_entry(void *entry) {
    void (*start)(void) = (void (*)(void))entry;
    start();
    return 0;
}

static BOOL WINAPI interrupted(DWORD event) {
    if (event != CTRL_C_EVENT && event != CTRL_BREAK_EVENT) return FALSE;
    ExitProcess(130);
}

/* The small raw image has no Win64 unwind table. Catch its synchronous
 * faults before the OS tries to unwind arbitrary native Zincar frames.
 * Leave first-chance faults inside imported DLLs to their own handlers. */
static LONG WINAPI script_fault(EXCEPTION_POINTERS *ep) {
    uintptr_t pc = (uintptr_t)ep->ExceptionRecord->ExceptionAddress;
    if (pc < text_start || pc >= text_end) return EXCEPTION_CONTINUE_SEARCH;
    DWORD code = ep->ExceptionRecord->ExceptionCode;
    if (code == EXCEPTION_ACCESS_VIOLATION) ExitProcess(139);
    if (code == EXCEPTION_ILLEGAL_INSTRUCTION) ExitProcess(132);
    if (code == EXCEPTION_STACK_OVERFLOW) ExitProcess(139);
    if (code == EXCEPTION_INT_DIVIDE_BY_ZERO || code == EXCEPTION_FLT_DIVIDE_BY_ZERO) ExitProcess(136);
    return EXCEPTION_CONTINUE_SEARCH;
}

static DWORD execute_jit(const uint8_t *file, size_t size) {
    IMAGE_NT_HEADERS64 h;
    IMAGE_SECTION_HEADER sec[3];
    region regs[3] = {{0}};
    static const char names[3][8] = {".text", ".rdata", ".reloc"};
    static const uint32_t flags[] = {0x60000020, 0xc0000040, 0x42000040};
    if (size < 512 || u16(file) != IMAGE_DOS_SIGNATURE || u32(file + 60) != 64) goto bad;
    memcpy(&h, file + 64, sizeof h);
    uint16_t count = h.FileHeader.NumberOfSections;
    const IMAGE_OPTIONAL_HEADER64 *o = &h.OptionalHeader;
    if (h.Signature != IMAGE_NT_SIGNATURE || h.FileHeader.Machine != IMAGE_FILE_MACHINE_AMD64 ||
        h.FileHeader.SizeOfOptionalHeader != sizeof *o || h.FileHeader.Characteristics != 34 ||
        (count != 2 && count != 3) || o->Magic != IMAGE_NT_OPTIONAL_HDR64_MAGIC ||
        o->NumberOfRvaAndSizes != IMAGE_NUMBEROF_DIRECTORY_ENTRIES ||
        o->Subsystem != IMAGE_SUBSYSTEM_WINDOWS_CUI ||
        o->SizeOfHeaders != 512 || o->SizeOfImage > CAP ||
        o->SectionAlignment != PAGE_BYTES || o->FileAlignment != 512 ||
        o->SizeOfStackReserve < 1024U * 1024U || o->SizeOfStackReserve > 1024U * 1024U * 1024U ||
        (o->SizeOfStackReserve % PAGE_BYTES)) goto bad;
    uint32_t rva = PAGE_BYTES, raw = 512;
    memcpy(sec, file + 64 + sizeof h, count * sizeof *sec);
    for (uint16_t i = 0; i < count; ++i) {
        const IMAGE_SECTION_HEADER *s = &sec[i];
        uint32_t bytes = s->Misc.VirtualSize;
        if (memcmp(s->Name, names[i], 8) ||
            s->Characteristics != flags[i] || s->PointerToRawData != raw ||
            s->VirtualAddress != rva || bytes == 0 || bytes > CAP ||
            s->SizeOfRawData != (bytes + 511) / 512 * 512 ||
            !within(raw, s->SizeOfRawData, 512, size)) goto bad;
        uint32_t pages = (bytes + PAGE_BYTES - 1) / PAGE_BYTES * PAGE_BYTES;
        regs[i] = (region){rva, bytes, raw, s->SizeOfRawData, pages};
        rva += pages;
        raw += s->SizeOfRawData;
    }
    if (raw != size || rva != o->SizeOfImage ||
        !in_region(&regs[0], o->AddressOfEntryPoint, 1)) goto bad;
    for (size_t i = 0; i < IMAGE_NUMBEROF_DIRECTORY_ENTRIES; ++i) {
        if (i != IMAGE_DIRECTORY_ENTRY_IMPORT && i != IMAGE_DIRECTORY_ENTRY_IAT &&
            i != IMAGE_DIRECTORY_ENTRY_BASERELOC &&
            (o->DataDirectory[i].Size || o->DataDirectory[i].VirtualAddress)) goto bad;
    }
    SYSTEM_INFO sys;
    GetSystemInfo(&sys);
    if (sys.dwPageSize != PAGE_BYTES) return fail("unsupported host page size");
    uint8_t *m = VirtualAlloc(NULL, rva, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
    if (!m) return fail("cannot allocate JIT image");
    memcpy(m, file, 512);
    for (uint16_t i = 0; i < count; ++i) {
        memcpy(m + regs[i].rva, file + regs[i].raw, regs[i].size);
    }
    if (!patch_relocs(m, o, &regs[0], &regs[2], &regs[1]) ||
        !patch_imports(m, o, &regs[1])) {
        VirtualFree(m, 0, MEM_RELEASE);
        goto bad;
    }
    DWORD old;
    if (!VirtualProtect(m, PAGE_BYTES, PAGE_READONLY, &old) ||
        !VirtualProtect(m + regs[0].rva, regs[0].pages, PAGE_EXECUTE_READ, &old) ||
        (count == 3 && !VirtualProtect(m + regs[2].rva, regs[2].pages, PAGE_READONLY, &old)) ||
        !FlushInstructionCache(GetCurrentProcess(), m + regs[0].rva, regs[0].size)) {
        VirtualFree(m, 0, MEM_RELEASE);
        return fail("cannot finalize JIT page permissions");
    }
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    text_start = (uintptr_t)(m + regs[0].rva);
    text_end = text_start + regs[0].size;
    void *handler = AddVectoredExceptionHandler(1, script_fault);
    if (!handler) {
        VirtualFree(m, 0, MEM_RELEASE);
        return fail("cannot install JIT fault handler");
    }
    SetConsoleCtrlHandler(interrupted, TRUE);
    HANDLE thread = CreateThread(NULL, (SIZE_T)o->SizeOfStackReserve, call_entry,
                                m + o->AddressOfEntryPoint, STACK_SIZE_PARAM_IS_A_RESERVATION, NULL);
    DWORD code = thread ? wait_status(thread) : fail("cannot create script stack");
    SetConsoleCtrlHandler(interrupted, FALSE);
    RemoveVectoredExceptionHandler(handler);
    VirtualFree(m, 0, MEM_RELEASE);
    return code;
bad:
    return fail("unexpected Zincar PE image layout, import or relocation");
}

#ifdef ZINCAR_ARM64_JIT_PORTABLE
static int arm64_protect(uint8_t *image, arm64_jit_region r, DWORD protection) {
    DWORD old;
    return !r.size || VirtualProtect(image + r.rva, r.size, protection, &old);
}

static DWORD arm64_execute(const uint8_t *file, size_t size) {
    arm64_jit_image info;
    if (!arm64_jit_inspect(file, size, &info))
        return fail("unexpected Zincar ARM64 PE layout, relocation or unwind metadata");
    SYSTEM_INFO sys;
    GetNativeSystemInfo(&sys);
    if (sys.wProcessorArchitecture != PROCESSOR_ARCHITECTURE_ARM64 ||
        sys.dwPageSize != ARM64_JIT_PAGE) return fail("requires native Windows ARM64 with 4 KiB pages");
    uint8_t *m = VirtualAlloc(NULL, info.image, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
    if (!m) return fail("cannot allocate ARM64 JIT image");
    memcpy(m, file, info.headers);
    arm64_jit_region secs[] = {info.text, info.ro, info.data, info.pdata};
    for (unsigned i = 0; i < sizeof secs / sizeof *secs; ++i)
        if (secs[i].size) memcpy(m + secs[i].rva, file + secs[i].raw, secs[i].size);
    IMAGE_OPTIONAL_HEADER64 imports = {0};
    imports.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT] =
        (IMAGE_DATA_DIRECTORY){info.imports, info.import_size};
    imports.DataDirectory[IMAGE_DIRECTORY_ENTRY_IAT] =
        (IMAGE_DATA_DIRECTORY){info.iat, info.iat_size};
    region ro = {info.ro.rva, info.ro.size, info.ro.raw, info.ro.rawsize, 0};
    DWORD old, result = 1;
    if (!patch_imports(m, &imports, &ro)) {
        fail("unexpected Zincar ARM64 PE imports");
        goto done;
    }
    if (!VirtualProtect(m, ARM64_JIT_PAGE, PAGE_READONLY, &old) ||
        !arm64_protect(m, info.text, PAGE_EXECUTE_READ) ||
        !arm64_protect(m, info.ro, PAGE_READONLY) ||
        !arm64_protect(m, info.pdata, PAGE_READONLY) ||
        !FlushInstructionCache(GetCurrentProcess(), m + info.text.rva, info.text.size)) {
        fail("cannot finalize ARM64 JIT page permissions");
        goto done;
    }
    PRUNTIME_FUNCTION unwind = (PRUNTIME_FUNCTION)(m + info.pdata.rva);
    if (!RtlAddFunctionTable(unwind, info.unwind_count, (DWORD64)(uintptr_t)m)) {
        fail("cannot register ARM64 JIT unwind data");
        goto done;
    }
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    text_start = (uintptr_t)(m + info.text.rva);
    text_end = text_start + info.text.size;
    void *handler = AddVectoredExceptionHandler(1, script_fault);
    if (!handler) {
        fail("cannot install ARM64 JIT fault handler");
    } else {
        SetConsoleCtrlHandler(interrupted, TRUE);
        HANDLE thread = CreateThread(NULL, info.stack, call_entry, m + info.entry,
                                    STACK_SIZE_PARAM_IS_A_RESERVATION, NULL);
        result = thread ? wait_status(thread) : fail("cannot create ARM64 script stack");
        SetConsoleCtrlHandler(interrupted, FALSE);
        RemoveVectoredExceptionHandler(handler);
    }
    RtlDeleteFunctionTable(unwind);
done:
    VirtualFree(m, 0, MEM_RELEASE);
    return result;
}


#endif

/* Only explicit --native writes an executable. It remains useful when the
 * normal platform loader or stack guard is desired. */
static DWORD execute_native(const uint8_t *file, size_t size, wchar_t **args) {
    wchar_t root[MAX_PATH + 1], dir[MAX_PATH + 1], path[MAX_PATH + 1];
    DWORD n = GetTempPathW(MAX_PATH, root);
    if (!n || n >= MAX_PATH - 70) return fail("cannot select temporary native directory");
    int made = 0;
    for (unsigned i = 0; i < 32 && !made; ++i) {
        if (swprintf(dir, MAX_PATH, L"%lszincar-run-%lu-%llu-%u", root,
                     (unsigned long)GetCurrentProcessId(),
                     (unsigned long long)GetTickCount64(), i) < 0) break;
        made = CreateDirectoryW(dir, NULL);
        if (!made && GetLastError() != ERROR_ALREADY_EXISTS) break;
    }
    if (!made) return fail("cannot create temporary native directory");
    DWORD rc = 1;
    if (swprintf(path, MAX_PATH, L"%ls\\script.exe", dir) >= 0) {
        HANDLE h = CreateFileW(path, GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
        if (h != INVALID_HANDLE_VALUE) {
            DWORD written = 0;
            int ok = WriteFile(h, file, (DWORD)size, &written, NULL) && written == size;
            close_handle(h);
            if (ok) {
                args[0] = path;
                rc = wait_status(spawn(args, GetStdHandle(STD_INPUT_HANDLE),
                                       GetStdHandle(STD_OUTPUT_HANDLE)));
            } else fail("cannot write native executable");
            DeleteFileW(path);
        } else fail("cannot create native executable");
    }
    RemoveDirectoryW(dir);
    return rc;
}

int wmain(int argc, wchar_t **argv) {
    /* The pinned kit paths are prepended by zincar.cmd. The original "run"
     * token remains in %*, avoiding lossy batch argument reconstruction. */
    if (argc < 6 || wcscmp(argv[4], L"run")) goto usage;
    wchar_t *cc = argv[1], *as = argv[2], *lib = argv[3];
    wchar_t *flags[4] = {0};
    int source_i = 0, native = 0, opt = 0, checked = 0, guard = 0;
    wchar_t *stack = NULL;
    int sep = argc;
    for (int i = 5; i < argc; ++i) {
        wchar_t *s = argv[i];
        if (!wcscmp(s, L"--")) { sep = i; break; }
        if (!wcscmp(s, L"--native")) native = 1;
        else if (!wcscmp(s, L"--opt")) opt = 1;
        else if (!wcscmp(s, L"--safe")) checked = 1;
        else if (!wcscmp(s, L"--stack-guard")) guard = 1;
        else if (!wcsncmp(s, L"--stack=", 8) && !stack) stack = s;
        else if (s[0] && s[0] != L'-' && !source_i) source_i = i;
        else goto usage;
    }
#ifdef ZINCAR_ARM64_JIT_PORTABLE
    (void)execute_native; (void)execute_jit;
    if (!source_i || native || stack || guard) goto usage;
#else
    if (!source_i || (!native && (guard || (stack && !wcscmp(stack, L"--stack=auto"))))) goto usage;
#endif
    unsigned f = 0;
    if (opt) flags[f++] = L"--opt";
    if (checked) flags[f++] = L"--safe";
    if (guard) flags[f++] = L"--stack-guard";
    if (stack) flags[f++] = stack;
    DWORD cwd_n = GetCurrentDirectoryW(0, NULL);
    wchar_t *cwd = cwd_n ? malloc(cwd_n * sizeof *cwd) : NULL;
    if (!cwd || GetCurrentDirectoryW(cwd_n, cwd) != cwd_n - 1) return fail("cannot read current directory");
    wchar_t *file = path_arg(L"", argv[source_i]);
    wchar_t *stdlib = path_arg(L"--stdlib-root=", lib);
    wchar_t *cwdarg = path_arg(L"--source-cwd=", cwd);
    free(cwd);
    if (!file || !stdlib || !cwdarg) return fail("out of memory");
#ifdef ZINCAR_ARM64_JIT_PORTABLE
    wchar_t *target = L"--target=windows-aarch64";
#else
    wchar_t *target = L"--target=windows-x86_64";
#endif
    wchar_t *compile[11] = {cc, file, target, L"--emit=coff-asm", stdlib, cwdarg};
    for (unsigned i = 0; i < f; ++i) compile[6 + i] = flags[i];
    uint8_t *image = NULL;
    size_t size = 0;
#ifdef ZINCAR_ARM64_JIT_PORTABLE
    if (!SetConsoleCtrlHandler(interrupted, TRUE)) return fail("cannot install console handler");
#endif
    DWORD result = build_image(compile, as, lib, &image, &size);
    free(file); free(stdlib); free(cwdarg);
    if (result) return (int)result;
    size_t tail = sep < argc ? (size_t)(argc - sep - 1) : 0;
    wchar_t **args = calloc(tail + 2, sizeof *args);
    if (!args) return fail("out of memory");
    args[0] = argv[source_i];
    for (size_t i = 0; i < tail; ++i) args[1 + i] = argv[sep + 1 + (int)i];
#ifdef ZINCAR_ARM64_JIT_PORTABLE
    ULONGLONG link_start = GetTickCount64();
    uint8_t *pe = arm_link_coff(image, size, &size);
    arm_timing("memory link", link_start);
    if (pe) {
        script_command = quote(args);
        result = script_command ? arm64_execute(pe, size) : fail("script arguments are too long");
        free(pe);
    } else result = fail("unsupported Windows ARM64 COFF image");
#else
    if (native) result = execute_native(image, size, args);
    else {
        script_command = quote(args);
        result = script_command ? execute_jit(image, size) : fail("script arguments are too long");
    }
#endif
    free(script_command); free(args); free(image);
    return (int)result;
usage:
#ifdef ZINCAR_ARM64_JIT_PORTABLE
    fputs("usage: zincar run file.zcr [--safe] [--opt] -- [args...]\n"
          "       Windows ARM64 kit supports only in-memory run; no disk fallback\n", stderr);
#else
    fputs("usage: zincar run [--native] file.zcr [--safe] [--opt] [--stack=NMiB|compiler] -- [args...]\n"
          "       --stack-guard and --stack=auto require --native\n", stderr);
#endif
    return 2;
}
