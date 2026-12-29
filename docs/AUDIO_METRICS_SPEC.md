# Audio Measurement Definitions & Standards Boundary (`media-intel-toolkit`)

To maintain scientific and broadcast-engineering accuracy, `media-intel-toolkit` explicitly distinguishes between lightweight sample-domain metrics and standards-compliant perceptual loudness measurements:

| Metric | Module | Exact Definition | Standards Status |
|---|---|---|---|
| **Sample Peak (dBFS)** | `mediaintel.qc` | $20 \log_{10}(\max |x[n]| / 32768)$ on 16-bit PCM integer samples | Exact sample-domain peak; **not** oversampled True Peak (`dBTP`) |
| **Unweighted RMS (dBFS)** | `mediaintel.qc`, `mediaintel.loudness` | $20 \log_{10}(\sqrt{\frac{1}{N}\sum x[n]^2} / 32768)$ | Exact unweighted time-domain RMS; **not** K-weighted ITU-R BS.1770-4 / EBU R128 `LUFS` |
| **Peak-Safe RMS Normalization** | `mediaintel.loudness` | Applies linear gain $\min(G_{\text{target RMS}}, G_{\text{max sample peak}})$ | Fast zero-dependency proxy; guarantees `0` sample-domain clips, does **not** claim EBU R128 compliance |
| **Integrated Loudness (LUFS) & True Peak (dBTP)** | External `ffmpeg -af loudnorm` | K-weighted gated loudness (ITU-R BS.1770-4 / EBU R128) + 4x oversampled inter-sample peak | Use FFmpeg's `loudnorm` / `ebur128` filter when strict broadcast EBU R128 / ITU-R BS.1770-4 compliance is required |

> **Engineering Rule:** Never label `plan_wav_normalization()` RMS dBFS outputs as EBU R128 LUFS or dBTP without running FFmpeg `ebur128` / `loudnorm` verification.
