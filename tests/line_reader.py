"""Portable native line-reader and caller acceptance."""
from concurrent.futures import ThreadPoolExecutor
import subprocess


def exercise(reader, line_filter, frames, work, env=None):
    def check(label, exe, *args, data=b'', expected=(0, b'', b'')):
        p = subprocess.run([exe, *args], cwd=work, env=env, input=data,
                           capture_output=True, timeout=15)
        actual = (p.returncode, p.stdout, p.stderr)
        if actual != expected:
            raise AssertionError(f'{label}: got {repr(actual)[:300]}, expected {repr(expected)[:300]}')

    # The child must emit its first result before the writer provides any
    # more data or closes the pipe. This forces a short read before EOF.
    with subprocess.Popen([reader], cwd=work, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        with ThreadPoolExecutor(max_workers=1) as executor:
            try:
                child.stdin.write(b"\n\r")
                child.stdin.flush()
                first = executor.submit(child.stdout.readline).result(timeout=10)
                if first != b"LF:\n":
                    raise AssertionError(f"short pipe read: got {first!r}")
                remaining, errors = child.communicate(input=b"\nok", timeout=10)
                if (child.returncode, remaining, errors) != (0, b"CRLF:\nEOF:ok\n", b""):
                    raise AssertionError(f"after short pipe read: {child.returncode}, {remaining!r}, {errors!r}")
            finally:
                if child.poll() is None:
                    child.kill()

    check('empty input', reader)
    check('short read then EOF; empty CRLF record', reader, data=b'\r\n', expected=(0, b'CRLF:\n', b''))
    check('CRLF split at scratch boundary', reader, data=b'ab\r\n\n', expected=(0, b'CRLF:ab\nLF:\n', b''))
    check('exact-fit followed by split CRLF', reader, data=b'\nabcd\r\n', expected=(0, b'LF:\nCRLF:abcd\n', b''))
    check('one CR stays payload; CRLF strips only the last CR', reader,
          data=b'ab\r\r\nx\ry\n', expected=(0, b'CRLF:ab\r\nLF:x\ry\n', b''))
    check('bare CR at EOF is payload', reader, data=b'end\r', expected=(0, b'EOF:end\r\n', b''))
    check('exact-fit without newline', reader, data=b'abcd', expected=(0, b'EOF:abcd\n', b''))
    check('overlong terminated and unterminated; recover within a block', reader,
          data=b'abcde\na\r\nbcde\rx', expected=(0, b'overlong\nCRLF:a\noverlong\n', b''))
    check('zero capacity accepts empty but drains nonempty records', reader, '--zero',
          data=b'\r\nx\n\n\r', expected=(0, b'CRLF:\noverlong\nLF:\noverlong\n', b''))
    check('overlap rejection preserves prefetch, buffers and fd position', reader, '--overlap',
          data=b'!\nab\r\ncd\nX')
    sample = work / 'overlong read error'
    sample.write_bytes(b'\nabcdef')
    check('error while draining wins over Overlong and stays sticky', reader, sample)

    # This CR is the last byte of an 8192-byte refill for both callers.
    boundary = b'a' * 8187 + b'keep'
    long_line = b'x' * (96 * 1024 - 4) + b'keep'
    records = boundary + b'\r\n\r\n' + long_line + b'\nlast keep\r'
    file = work / '\u8fc7\u6ee4 source.txt'
    file.write_bytes(records)
    expected = (0, boundary + b'\n' + long_line + b'\nlast keep\r\n', b'')
    check('filter file', line_filter, 'keep', file, expected=expected)
    check('filter stdin', line_filter, 'keep', '-', data=records, expected=expected)
    check('frame preserves CRLF and completes the final unterminated line', frames, '--frame-only',
          data=records, expected=(0, records + b'\n', b''))
    exact = b'x' * 262144
    check('payload cap excludes CRLF', frames, '--frame-only', data=exact + b'\r\n',
          expected=(0, exact + b'\r\n', b''))
    check('frame physical line over cap', frames, '--frame-only', data=b'{}\n\n' + exact + b'x\n{}\n',
          expected=(1, b'{}\n\n', b'jsonl-transform: line 3: record exceeds 262144 bytes\n'))
