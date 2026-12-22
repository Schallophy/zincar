# Native source-only bootstrap

The four native roots decode one restricted seed apiece. The seed compiles
a shared Zincar-authored scalar compiler, which rebuilds itself to a fixed
point. Shared source adapters bridge the live production compiler and
assembler into that subset. The resulting native compiler then builds the
unchanged production sources and verifies reproducibility.

| Native host | Full independent cold replay |
| --- | --- |
| Linux x86-64 | `sh tests/replay.sh` |
| macOS arm64 | `sh tests/replay_seed0_macos_arm64.sh` |
| macOS x86-64 | `sh tests/replay_seed0_macos_x86_64.sh` |
| Windows x64 | `pwsh -File tests/replay_seed0_windows_x64.ps1` |

Run these commands from this directory. The Linux audit also builds cross
artifacts for comparison with actual native executions on other hosts.
Each full native replay verifies independent roots, seed source and shared
compiler fixed points, three byte-identical production compiler generations,
assembler self-reproduction and actual production examples. No historical
source anchors or installed Zincar, Python, host compiler or host assembler
are inputs to executable generation. System code signing on macOS is the
normal declared platform trust boundary.

Source adapters are transitional, not extensions to the public language.
The normal installation path remains separate until equivalent distribution
and recovery are verified.

For the migration only, run `sh tests/compare_legacy_pair.sh` (Git Bash on
Windows) to compare both independently cold-built current tools byte for
byte. The historical verifier retains its existing capacity, stack, frame,
guard and native behavior checks. Its Python requirement belongs only to
this comparison oracle, not to the native source bootstrap. The optional
`compare_legacy` input to the native source bootstrap workflow runs this
comparison on all four hosts; ordinary PRs do not run the extra comparison.
Remove this oracle once its historical source path is retired.
