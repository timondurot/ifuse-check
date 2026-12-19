# ifuse-check

Finds files that got silently corrupted when copied off an iPhone or iPad with [ifuse](https://github.com/libimobiledevice/ifuse), and can rebuild them from two or more bad copies.

Without `-s`, ifuse can put a 128K chunk of data in the wrong place in the file ([ifuse#107](https://github.com/libimobiledevice/ifuse/issues/107)). Fixes are open in [ifuse#126](https://github.com/libimobiledevice/ifuse/pull/126) and [libimobiledevice#1771](https://github.com/libimobiledevice/libimobiledevice/pull/1771). Until they land, mount with `ifuse -s`. This tool is for the copies you already made. The full story: [Copying files on Apple in 2026](https://tmon.ch/blog/copying-files-on-apple-in-2026/).

## Usage

Python 3, no dependencies. Run it on the copies on your computer, not through an ifuse mount without `-s`.

```bash
python3 ifuse-check.py ~/Pictures/iphone-backup
python3 ifuse-check.py --repair fixed.mov copy1.mov copy2.mov
```

Damaged files show up as `DAMAGED`. `-q` prints only those.

## How it works

A damaged copy has two 128K-aligned chunks that are identical, because the bug copies data from elsewhere in the same file. In photos, videos and archives that basically never happens on its own. One damaged copy can't be repaired, since the overwritten data is gone, but the damage lands in a different place each time, so two bad copies can usually be merged back into the original.

Files with big repeated sections (disk images, uncompressed formats) can give false alarms. If it flags something it shouldn't, open an issue with the file type.
