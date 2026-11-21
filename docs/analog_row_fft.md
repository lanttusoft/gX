<!-- //ai: GX-I122 row-FFT lab; CPU oracle plus GL 4.3 compute parity. -->
# Analog row-scanline FFT

Status: beta lab, GX-I122. The CPU baseline is visible in the analog scene on
the default GL 3.3 build; the GL 4.3 compute path is wired into the same mode
and checked against the CPU oracle.

## Use

```bash
./build/gX_build --analog --analog-mode fft
```

The analog scene processes its testcard input once and displays the filtered
result. The CLI reports `Row FFT (CPU/GPU)`; the run log names the actual path
as `CPU fallback` or `GPU compute`.

## Contract

- Normalize the CPU input to RGBA8; the testcard is a 24-bit PNG.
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

The compute path runs `row_fft_lab.comp` with one 256-thread workgroup per
scanline, reads an `rgba32f` source image, writes an `r32f` luma image, and
composes filtered luma with the original chroma in
`analog_fft_compose.frag`. It is selected only when `gX_GL.hasCompute` and the
compute program compiles; any failure keeps the CPU path.

## Limits

- Chroma bandwidth, chroma delay, ghosting, time-base errors and dropouts are
  not modeled yet.
- Cutoff is fixed in the first slice.
- The effect is one-shot on the testcard, not a per-frame 60 Hz pipeline.
- The compute path is a lab, not a default replacement for `analog.frag` or
  VHS; the existing modes remain unchanged and default.
- No performance threshold has been set yet.

## Gates

```bash
make row-fft-check
make row-fft-compute-check
```

`row-fft-check` checks the CLI mode route, the CPU luma filter log, a real
capture that differs from the raw input, an independent NumPy oracle match
(mean ≤ 0.05, max ≤ 2 LSB, changed ≤ 2%), and the row KAT (constant row, row
independence, high-frequency attenuation). The KAT also runs in `--test-only`
via the renderer suite.

`row-fft-compute-check` builds `build/compute` with `GX_COMPUTE=ON`, requires
the `row_fft_lab` compile/ready/GPU markers, and compares the GPU compose
capture with the CPU oracle (mean ≤ 0.05, max ≤ 2 LSB, changed ≤ 2%). Both
captures must differ from the raw testcard, so a silent CPU fallback cannot
pass.
