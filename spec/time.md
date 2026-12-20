# Standard time library design

## Example: normalize an offset timestamp to UTC

`zincar doc std.time` lists the current public declarations. The examples
below use those declarations; this one does not consult the system clock.

```zincar doctest=utc-normalize
use std.io
use std.time

fn print_utc(value: time::Timestamp) i64 {
    var storage: [time::RFC3339_MAX_BYTES]u8 = []
    match (time::format_rfc3339(value, view_mut(storage))) {
        case Written(count) {
            if io::write_bytes_line(io::STDOUT, storage[0..count]) != 0 { return 1; }
            return 0
        }
        case Need(required) { return 1; }
        case Error(code) { return 1; }
    }
}

fn main() i64 {
    let input: []u8 = "1970-01-01T01:00:00+01:00"
    match (time::parse_rfc3339(input)) {
        case Ok(seconds, nanoseconds) {
            return print_utc(time::Timestamp { seconds: seconds, nanoseconds: nanoseconds })
        }
        case Error(code, position) { return 1; }
    }
}
```

It prints `1970-01-01T00:00:00Z` followed by one newline.

## Stage 1 — durations and monotonic deadlines

`Duration` represents whole nanoseconds from 0 through 2^63−1 (approximately
292 years). Zero is valid. Constructors accept integral nanoseconds,
microseconds, milliseconds or seconds. Negative input is invalid and scaling
past the maximum fails. Addition is checked. Subtraction fails if the result
would be negative. Conversion to a coarser unit is explicitly floor-rounded
and has no intermediate multiplication. Precision is one nanosecond in the
representation. Clock resolution and wake-up latency depend on the platform.

`Instant` is a distinct nominal type. It comes from the monotonic clock or
checked arithmetic on an existing instant. Valid readings are nonnegative
i64 values in an unspecified clock domain. They can repeat. Compare instants
only within the same clock invocation domain (same host, boot and backend).
Do not persist them or pass them through a wall-clock protocol. A difference
in reverse order fails. Deadline addition and subtraction check both range
ends. The current Zincar enum representation exposes its cases, so the
library also validates the sign of manually constructed successful payloads.

`sleep_for` takes one starting reading and calculates one deadline.
`sleep_until` returns immediately when the deadline is reached or has
already passed. A zero duration returns immediately without reading the
clock. Waiting parks the calling thread. It rounds each positive remaining
interval up to whole milliseconds and bounds each OS wait to 60 seconds.
After interruption or an early OS wake it reads the clock again and compares
with the same deadline. Success implies the deadline was observed to have
passed. Scheduler delay, suspension and clock granularity can make a wait
return later. Waiting does not wake a suspended machine.

Linux uses CLOCK_MONOTONIC and macOS uses mach_absolute_time, which exclude
system sleep. Windows QPC includes system sleep. Windows can still return
late after resume because the outstanding OS wait can finish later. The IR
interpreter uses the host Python monotonic clock and blocking sleep. See the
[Linux clock documentation](https://man7.org/linux/man-pages/man2/clock_nanosleep.2.html),
[Darwin Mach time header](https://github.com/apple/darwin-xnu/blob/main/osfmk/mach/mach_time.h),
and [Windows QPC documentation](https://learn.microsoft.com/en-us/windows/win32/sysinfo/acquiring-high-resolution-time-stamps).

Measure first call, hot-loop reads and executable size on the same machine
and target with matched toolchain and workload. Keep the existing clock
read path unless an independent before/after measurement supports changing
it. Any future parameter cache must publish a complete immutable conversion
ratio with thread-safe initialization. Each read still samples the clock.

## Stage 2 — timestamps, Gregorian calendar and RFC 3339

A `Timestamp` is a civil-clock value, not a monotonic `Instant`. It pairs
signed Unix seconds with a normalized subsecond nanosecond field in
0–999,999,999. Negative seconds use floor semantics: one nanosecond before
the epoch is `(-1, 999999999)`, not `(0, -1)`. UTC is interpreted using
the proleptic Gregorian calendar (including leap year 0000) and POSIX-style
86,400-second days. The supported interval is 0000-01-01T00:00:00Z through
9999-12-31T23:59:59.999999999Z inclusive
(`TIMESTAMP_MIN_SECONDS` through `TIMESTAMP_MAX_SECONDS`). Passing
outside that interval returns `TIMESTAMP_RANGE`; callers who construct
records directly still get range and fraction validation at formatting.

Timestamp conversion and formatting are pure and require neither system
calls nor a local time zone. `utc_now()` separately reads the current OS
UTC realtime clock. It returns the same `TimestampResult`, with
`Error(code, -1)` if the OS read fails, the result is invalid, or the build
target has no realtime implementation. It uses fixed local storage and
does not spawn an external process. A wall clock can jump backward/forward
or repeat, including after synchronization and manual clock changes; never
substitute it for `now()`/`Instant` in timeout handling.

| Backend | Realtime source |
| --- | --- |
| Linux x86-64 native/LLVM; Linux arm64 native | `clock_gettime(CLOCK_REALTIME)` |
| macOS arm64 and Intel native/LLVM | Darwin `ntp_gettime` 64-bit time sample |
| Windows x64 native | `GetSystemTimePreciseAsFileTime` |
| IR interpreter | Python `time.time_ns()` |

Darwin's [NTP interface](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/timex.h)
returns a [full-width calendar sample](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/kern_ntptime.c) without the raw
`gettimeofday` seconds truncation. A successfully copied NTP synchronization
state (including unsynchronized) is not an operation error or an assurance
that the machine clock has been externally synchronized. Windows converts
100 ns ticks since 1601 into Unix seconds and nanoseconds by dividing before
subtracting the epoch delta. The nanosecond field is a representation, not
a measure of the OS clock's precision or accuracy. Experimental Windows
ARM64 native currently returns `WALL_CLOCK_UNSUPPORTED` (-95); hosted
Windows LLVM is not a supported runtime.

Timestamp arithmetic and public Gregorian component APIs may be added
independently.

### Supported RFC 3339 profile

The exact input shape is `YYYY-MM-DD[Tt]hh:mm:ss[.fraction](Z|z|±hh:mm)`.
Input is an ASCII byte slice consumed to its end, so no whitespace,
abbreviations, trailing bytes or alternate separators are accepted. Numeric
offsets carry a known signed minute offset up to ±23:59. They convert local
civil time to UTC, with a second range check after carrying across the day or
year. Offset `-00:00` means the local offset is unknown and is rejected
rather than silently interpreted as known zero. Offset `+00:00` is valid.

Actual Gregorian month lengths, Gregorian century rules, and clock field
ranges are checked. Seconds 60 (even on a genuine leap-second date) and
24:00 are unsupported. Fractional seconds optionally contain one through
nine digits; the parser pads to nanoseconds but does not round or truncate.
A parse error denotes the first invalid byte of a digit or separator, the
start of an out-of-range numeric field, the unsupported offset sign, the
first excess fraction digit, the first trailing byte, or input length for
a missing byte. A normalized UTC range error points at the zone designator.
Unix-constructor errors have no byte location and return -1 as the position.

The default formatter emits canonical uppercase `T` and `Z`; it omits
a zero fraction and trims only trailing fractional zeroes. The fixed-offset
formatter uses a signed integral minute offset and always writes the numeric
form, including `+00:00` for zero. It checks both the input UTC timestamp and
the adjusted local year. Neither formatter appends a NUL or modifies bytes
after its reported length. A short or zero-length output slice returns the
exact required size with no write. The maximum is 30 UTC bytes or
`RFC3339_MAX_BYTES` (35) with an explicit numeric offset. Invalid input takes
precedence over insufficient space and also never writes the buffer.

## Stage 3 — named time zones

Use releases from the IANA Time Zone Database. Provide an explicit loader
for a separately distributed, versioned TZif data bundle and test against a
pinned release on all platforms. Applications can ship a selected bundle or
point the loader at an installed one. Package metadata should identify the
IANA release, format version and provenance. An application controls
updates and the bundle lifetime. Unsupported IDs and invalid or out-of-range
data return an error. Time zone lookup does not spawn commands or consult
the host local zone. UTC and duration-only users need no bundle.

UTC-to-local resolves to the applicable offset and civil date. Local-to-UTC
returns a unique timestamp, an ordered pair for an overlap, or a gap with
transition information. An optional caller-selected policy can choose which
overlap occurrence to use or how to resolve a gap. Exercise fixed vectors
covering historical offset changes, non-hour offsets, cross-day transitions
and both sides of DST transitions. Stage 3 follows UTC/calendar support as a
separate PR.
