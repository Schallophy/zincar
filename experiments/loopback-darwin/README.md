# Darwin ARM64 loopback probes

Run on Apple Silicon from the repository root:

    python3 -I -B experiments/loopback-darwin/verify.py

This is a hosted native prototype, not a portable socket library. The logic
is Zincar. An isolated ARM64 assembly veneer supplies fixed Darwin kernel
calls using the SDK syscall numbers, with no variadic C calls or C object in
the library. The test verifies SDK layouts/constants, entry points in
checked/raw and default/optimized modes, and real interrupted poll syscalls
under a synthetic timeout.

- loopback_port_bindable(port) returns 1 if binding 127.0.0.1 would succeed
  with SO_REUSEADDR, 0 for EADDRINUSE, or a negative Darwin errno. This does
  not reserve the port.
- loopback_port_listening(port, timeout_ms) returns 1 if a nonblocking TCP
  connection completed, 0 if refused or timed out, or a negative Darwin
  errno. A zero timeout allows initial connect and immediate inspection.
  The monotonic deadline is never reset when poll is interrupted.
- Ports are validated before socket creation. No descriptor or pointer
  escapes. Nonblocking setup must succeed before connect; every acquisition
  path closes its descriptor.
- Darwin sets close-on-exec immediately after socket creation, but not
  atomically against concurrent fork/exec. Callers that spawn concurrently
  must serialize this interval or use explicit inheritance controls.
- No firewall, privilege, system proxy, production server, or DNS is needed.
