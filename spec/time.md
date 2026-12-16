# Standard time library design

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

`Timestamp` is a third nominal type for absolute time. Its planned
representation is signed Unix seconds and a normalized subsecond nanosecond
field from 0 through 999,999,999. One nanosecond before the epoch is
`(-1, 999999999)`. A wider seconds representation keeps calendar range
independent of the narrower Duration range. Check timestamp arithmetic and
conversions. Subtracting timestamps can fail if the difference cannot be
represented by Duration. Wall-clock readings can go backward. Use UTC
timestamps for logging and persisted expiration, and monotonic instants for
in-process timeouts.

Use the proleptic Gregorian calendar with RFC 3339 four-digit years
0000–9999. Return a range error for conversions whose local or UTC civil
date falls outside that calendar range. Validate actual day and month
lengths, accept up to nine fractional digits, and reject leap seconds,
24:00, excess fractional precision and malformed offsets. Accept numeric
offsets through ±23:59 and Z. Reject -00:00, whose unknown local offset
cannot be represented as a known numeric offset. Include a zero-based byte
offset with a parse error. The formatter writes into caller-provided storage,
reports required capacity, and leaves the buffer unchanged if capacity is
insufficient. Provide canonical UTC output and explicit fixed-offset output.
Measure parsing and formatting throughput, allocations and executable size.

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
