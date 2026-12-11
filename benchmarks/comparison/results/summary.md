# Comparison measurements

Each value is the median of three trials. The bracketed interval is the observed throughput range. Latency percentiles are computed within each trial. CPU includes the coordinator, ledger database, Python worker and submitting client. WAL is the workflow ledger’s write-ahead log. Memory is the end-of-cell sum for the coordinator and ledger cgroups, including their cached pages.

## One activity

| Concurrent runs | Engine | Verified runs/s [min–max] | p50 ms | p95 ms | p99 ms | CPU ms/run | WAL KiB/run | End memory MiB |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | CtrlStep | 68.4 [65.9–69.9] | 15.7 | 16.7 | 18.0 | 21.35 | 3.1 | 115 |
| 1 | Hatchet Lite | 29.1 [28.2–29.8] | 34.1 | 43.6 | 46.0 | 56.58 | 27.5 | 547 |
| 1 | Temporal | 15.8 [15.4–17.1] | 61.8 | 72.7 | 76.3 | 65.45 | 91.8 | 372 |
| 8 | CtrlStep | 433.7 [381.2–437.3] | 17.7 | 23.1 | 24.5 | 8.02 | 3.1 | 129 |
| 8 | Hatchet Lite | 91.6 [89.5–91.9] | 78.4 | 142.4 | 199.1 | 34.34 | 18.0 | 733 |
| 8 | Temporal | 38.5 [38.4–42.4] | 183.2 | 318.4 | 370.8 | 61.61 | 93.1 | 461 |
| 32 | CtrlStep | 685.3 [596.6–724.1] | 43.6 | 51.3 | 55.1 | 7.66 | 3.1 | 134 |
| 32 | Hatchet Lite | 81.7 [76.2–82.5] | 385.7 | 475.2 | 505.9 | 33.94 | 19.3 | 831 |
| 32 | Temporal | 42.0 [41.5–53.4] | 336.1 | 2065.3 | 2249.1 | 60.48 | 94.5 | 531 |

## Two parents and a join

| Concurrent runs | Engine | Verified runs/s [min–max] | p50 ms | p95 ms | p99 ms | CPU ms/run | WAL KiB/run | End memory MiB |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | CtrlStep | 37.4 [36.8–39.1] | 27.5 | 29.7 | 31.1 | 39.03 | 6.8 | 137 |
| 1 | Hatchet Lite | 5.8 [5.6–6.1] | 169.5 | 188.8 | 241.0 | 223.72 | 134.0 | 994 |
| 1 | Temporal | 10.0 [9.8–10.2] | 96.1 | 116.3 | 127.1 | 99.98 | 108.4 | 590 |
| 8 | CtrlStep | 226.8 [201.3–234.4] | 36.0 | 41.7 | 43.6 | 15.45 | 6.7 | 138 |
| 8 | Hatchet Lite | 14.0 [12.4–14.2] | 573.3 | 639.4 | 673.6 | 168.67 | 107.7 | 1170 |
| 8 | Temporal | 24.6 [23.3–25.6] | 301.0 | 531.2 | 581.1 | 104.58 | 112.9 | 657 |
| 32 | CtrlStep | 260.6 [245.1–267.5] | 118.4 | 127.9 | 133.8 | 20.65 | 6.9 | 139 |
| 32 | Hatchet Lite | 18.0 [17.5–18.3] | 1738.6 | 2125.8 | 2248.7 | 148.16 | 101.0 | 1350 |
| 32 | Temporal | 24.8 [24.7–26.9] | 943.4 | 2948.9 | 3424.9 | 115.82 | 116.9 | 750 |

## Managed table scan

| Concurrent runs | Engine | Verified runs/s [min–max] | p50 ms | p95 ms | p99 ms | CPU ms/run | WAL KiB/run | End memory MiB |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 8 | CtrlStep | 113.1 [111.0–113.7] | 68.0 | 77.5 | 80.0 | 15.51 | 3.0 | 126 |
| 8 | Hatchet Lite | 61.4 [60.9–62.8] | 127.0 | 156.4 | 199.0 | 49.48 | 21.1 | 573 |
| 8 | Temporal | 35.8 [35.4–37.2] | 206.1 | 291.6 | 347.8 | 70.69 | 93.7 | 357 |
