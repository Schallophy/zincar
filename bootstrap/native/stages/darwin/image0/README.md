# Shared Darwin Mach-O image writer

The same Zincar module builds dynamic executable Mach-O images for
Intel x86-64 and Apple Silicon. CPU type/subtype and page size (4 KiB
or 16 KiB) select the architecture. The ordinary dyld load commands,
entry offset, read/execute text and read-only link metadata are shared.
The Apple Silicon layout matches the previously audited image0 pre-sign
image. Native replay compares the new source-written packer with that
earlier path. Normal system code signing remains part of the platform
boundary; this writer does not disable or bypass it.

The Intel seed bundles this writer to avoid an extra historical binary
or packaging anchor. It accepts framed source and raw-byte packing
transport, and checks actual 32-bit Mach-O file-offset ranges.
