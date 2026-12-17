# Windows source-install contract experiment

This supervised Windows x64 job never publishes or restores artifacts and
does not change the ordinary CI policy. The hosted experiment is a push only
to the exact `experiment/windows-contract-parallel` branch (no PR needed),
with reviewed main `72ee023c7887504571576faa60a6c13b087591b6` fixed as its
source base. Alternatively, run it locally from its reviewed checkout on native x64 Windows with Python
3.12, Git and the Windows x64 Clang/SDK:

```powershell
python -I -B tests/ci_snapshot_windows_test.py
python -I -B tests/ci_main_snapshot_native.py --target windows-x86_64 --base-checkout <clean-exact-checkout> --base <exact-sha> --compare-windows-contracts
```

The direct arm is a docs-only merge. The rebuild arm changes actual compiler
help, which its freshly rebuilt compiler must print. Independently cold-built
compiler and assembler must match byte for byte. The reproducible runner is
built twice from that same source and also compared byte for byte; each lane
checks the three digests against a receipt bound to the exact synthetic merge
and native target, publishes once using the normal Windows publisher, then
checks all three installed images. Worker children start behind a Job Object
barrier and use independent canonical stage, cache, TEMP/TMP and log roots.
They do not mutate the source checkout or the other lane's installation.
The lane roots are allocated directly under canonical runner temp, outside the
deeper receipt tree. This preserves the original long-filename zscan growth
fixture without making the experimental path exceed the Win32 path limit.

| Group | Checks |
| --- | --- |
| Core lane | First publication, directory/selector fault fixtures, installed hello, bad app preserving working image, native CLI/cache (including logical imports and source receipts), stdin assembler/parity, real tools, installed native core and the core suite's IR |
| Native lane | Another isolated first publication and hello, installed JIT/no-write behavior, previous generation compatibility and alternate selectors, safe-buffer and borrow rejection/IR, native f64, COFF interoperability, hosted C ABI and byte-exact C ABI strings |
| Full cold control | Original complete native installation contract, seed tamper rejection, deliberately broken compiler recovery preserving prior runnable install, and invalid selector refusal |

Run the same two active lanes serial and concurrently, changing ordering between
direct and rebuild workloads. The measured active window includes worker
startup, source staging and both publications; it excludes baseline artifact
production, independent cold verification, shared preparation, queue, checkout
and full recovery. The logged runner build is part of candidate preparation,
while its independent rebuild is part of the control. Per-worker first install
and the full control's recovery tail are reported separately. The active lanes
do not claim full recovery or end-to-end PR wall time. Separate full control
preserves the expensive recovery checks and is always required by this experiment.
