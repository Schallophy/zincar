# seed/ — frozen source snapshot

`seed/` is a frozen subset of the Zincar compiler sources. It is retained as an
independent historical reference for the syntax ladder and for restricted bootstrap
inputs; it is not compiled by any Python program.

The production bootstrap is fully native and lives in [`bootstrap/native/`](../bootstrap/native/).
It decodes a small audited seed image, builds the shared scalar compiler, and verifies
the live compiler and assembler fixed points without Python or a preinstalled Zincar.

## Working with the snapshot

```sh
sh tools/bootstrap.sh              # native source verification, no installed tools
sh tools/bootstrap.sh --install    # build checkout-local tools under .build/
./bin/zincar test --trust          # full native strict suite and trust gates
```

Rules for changes:

- Keep `seed/` small and inside the restricted bootstrap subset.
- Production language changes target `compiler/` and must rebuild through the native
  source root to identical generations.
- Regenerate or adjust `seed/` only when the bootstrap subset itself changes and the
  native audit tests are updated with it.
- Do not add another language implementation or historical Python compiler to the tree.

See [`spec/bootstrap.md`](../spec/bootstrap.md) and [`bootstrap/native/README.md`](../bootstrap/native/README.md).
