# Benchmarks

This directory contains native Zincar benchmark workloads and generators.
The historical benchmark harnesses and their measurement reports were retired
together with the old toolchain.

Run the native benchmark and correctness suites with:

```sh
./bin/zincar test --trust
```

Standalone workloads remain available for direct builds, for example
`bench/run.zcr`, `bench/developer_input.zcr`, `bench/safe_buffer_copy.zcr`,
`bench/std_json_bench.zcr`, and the generated-input helpers beside them.
Compiler performance work is validated by the native strict suite and the
`experiments/bench` workloads before any timing comparison.
