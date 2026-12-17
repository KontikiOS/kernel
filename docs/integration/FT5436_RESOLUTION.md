# Kon-Tiki 2: FT5436 power and touch validation

## What fixed the NACK

`VERIFIED_DEVICE` on 2026-12-16: run23b got NACK at `0x08`; run24b
read ID `0x5422`, firmware `0x23`, on the first attempt once the stock
3.3 V board rail (`vddio_gpio_regulator`, TLMM 35, parent `onyx-vsys`)
was enabled before RESET and the two controller supplies. Stock Android
already enables the shared rail for the TC358762/MAX17135 I/O supplies.
The physical function of the rail inside the touch circuit was not isolated;
the controller supplies remain enabled in their verified order.

The main-branch port selects the clean driver only in `experimental-touchscreen`.
It reuses the E-Ink regulator node (including its existing 3 ms startup delay)
once in Device Tree, so that a future touch/E-Ink combination cannot request
TLMM 35 via two regulators. The E-Ink-only configuration and historical
touch diagnostics are unchanged. No combined profile is enabled.

## RAM-only evidence

* **Run25**, diagnostic source `2b971077fa2d66058526de59f91b0cd3847ba689`,
  boot SHA-256 `a8764d54b7c4dd41639623bb8063b3b972404cc1d2e901d1d811c915d3752e12`:
  52 touch/release pairs and 60 frames with two simultaneous contacts.
* **Run27**, clean source `696cf166805894e7bbe6a02cf0cd15c4bbffdb9d`
  (`fix/ft5436-clean`), boot SHA-256
  `1757dd5743808f5f92a3066766b1f575f08f577900e13aed27f954e3c2279972`,
  manifest SHA-256 `9071ddc8ec27ce4b5fc1bcb047aecbc6ccb3a5f70ff35e1d46cb32d959134ee7`:
  8 touch/release pairs, two orthogonal swipes, and 28 frames with two
  simultaneous contacts. Android build `13752` and FT5436 ID `0x5422` were
  checked before and after the run. Private evidence manifest SHA-256:
  `440cbbf9e2ab3f7764799de2f3e5febe917bc1238e1f05ef9518c7803f25477e`.

These are device results for the named images, not for the rebuilt main-branch
image. Rebuild with `python3 tools/kbuild/kbuild.py release experimental-touchscreen`;
follow the [hardware validation runbook](HARDWARE_VALIDATION_RUNBOOK.md) for a
supervised RAM-only run. A host USB over-current was recorded again during
run27 recovery; prefer a separately powered hub before repeating.

## Orientation

Run27 used landscape with USB-C **left**: taps at top-left, top-right,
bottom-right, bottom-left were `(1732,1284)`, `(118,1257)`, `(136,141)`,
`(1747,142)`. Raw coordinates fall along `−X` to the right and `−Y` down.

The intended reading orientation is **portrait, USB-C down**. Rotating that
test pose gives an expected raw `−Y` to the right and `+X` down
(`Xportrait = 1403 − Yraw`, `Yportrait = Xraw`). This is derived from the
landscape measurement, not an end-to-end portrait test. Do not change axis
flags until the combined E-Ink/touch test confirms that taps match displayed
targets in portrait. Suspend/resume is also unverified.
