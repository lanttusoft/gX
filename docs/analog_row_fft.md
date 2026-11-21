<!-- //ai: GX-I122 CPU row-FFT lab first slice. -->
# Analog row-scanline FFT

Status: first slice, GX-I122. The CPU baseline is visible in the analog
scene; the GL 4.3 compute lab is the next slice.

## Use

```bash
./build/gX_build --analog --analog-mode fft
```

The analog scene processes its testcard input once and displays the filtered
result. The CLI reports `Row FFT (CPU baseline)` and logs the input size.

## Contract

- Convert each scanline from RGB to YIQ.
- FFT luma only; keep I/Q unchanged.
- Zero-pad each row to the next power of two (max 1024).
- Apply a fourth-order low-pass response:
  `1 / (1 + (f / cutoff)^4)`, default cutoff `0.32`.
- Inverse FFT and reconstruct RGB from filtered Y plus original I/Q.
- Rows are independent; no vertical transform.
- Run in the analog display domain, not on linear HDR scene color.

The CPU path is the oracle and GL 3.3 fallback. It is not a performance
claim; the current testcard process is a one-shot lab, not a 60 Hz promise.

## Limits

- Chroma bandwidth, chroma delay, ghosting, time-base errors and dropouts are
  not modeled yet.
- Cutoff is fixed in the first slice.
- The GPU compute FFT lab is not yet wired into the analog renderer.
- The existing `analog.frag`/VHS modes remain unchanged and default.

## Gate

```bash
make row-fft-check
```

It checks the CLI mode route, the CPU luma filter log, a real capture, and the
row KAT (constant row, row independence, high-frequency attenuation). The KAT
also runs in `--test-only` via the renderer suite.
