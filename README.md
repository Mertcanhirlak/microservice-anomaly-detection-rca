# Microservice Anomaly Detection and RCA

A solo graduation project investigating telemetry-based anomaly detection and
future root-cause service ranking in a five-service banking application.

The application reuses [Mertcanhirlak/BankBackend-API](https://github.com/Mertcanhirlak/BankBackend-API)
and its existing interface. The research compares a robust statistical baseline
with per-service Isolation Forest models using metrics and distributed traces.
The original application's financial risk features are separate from this
telemetry anomaly-detection research.

## Current state

- Gateway, Customer, Account, Transfer and Risk run as separate services.
- OpenTelemetry, Prometheus and Jaeger capture metrics and traces.
- Reproducible experiment tooling records traffic, injected faults, provenance,
  quality checks and checksums.
- Causal 10-second features use only information available at scoring time;
  training, validation and held-out tests are separated by application lifecycle.
- Six healthy training and six validation sessions produced ten frozen detectors.
- Six subsequent healthy held-out sessions completed with 5,400 successful
  measured requests and no generator drops.

| Healthy held-out result | Robust deviation | Isolation Forest |
|---|---:|---:|
| System windows with a false alarm | 16 / 108 (14.81%) | 0 / 108 |
| Windows without a decision | 0 | 0 |

These are observations on healthy data from one host/day and three process
lifecycle groups. They do not establish general accuracy or fault-detection
sensitivity. The next step is fresh delay/error fault testing with these same
frozen models. Root-cause ranking, resource/dependency faults and missing-telemetry
experiments remain planned work.

## Repository layout

| Path | Contents |
|---|---|
| [plan1.0.md](plan1.0.md) | Main plan and project handover, in Turkish |
| [BankBackend-API/](BankBackend-API/) | .NET application, services, Docker infrastructure, Python experiment/data/model code |
| [research/](research/) | Dataset research, source/access evidence and download tools |
| [validation/](validation/) | Compact validation evidence and source snapshots |
| [Latest report](kor_test_asama8_2026-10-29.md) | Held-out results, interpretation and next steps |

The Git root is this project directory; application commands run from
`BankBackend-API/`. The original BankBackend commit history is retained.

## Run the application

Install .NET 8, Docker Desktop with Linux containers, PowerShell and
[RTK](https://github.com/rtk-ai/rtk). From `BankBackend-API/`:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-Microservices.ps1
```

The application opens at `http://localhost:18081`, Prometheus at
`http://localhost:19090` and Jaeger at `http://localhost:16686`.
Use [MICROSERVICES.md](BankBackend-API/MICROSERVICES.md) for setup and validation.

## Research and saved results

Use Python 3.12 and the pinned requirements in
[requirements-ml.txt](BankBackend-API/requirements-ml.txt).
See [EXPERIMENTS.md](BankBackend-API/EXPERIMENTS.md),
[DATA.md](BankBackend-API/DATA.md), [FEATURES.md](BankBackend-API/FEATURES.md),
[MODELS.md](BankBackend-API/MODELS.md) and
[HEALTHY_HOLDOUT.md](BankBackend-API/HEALTHY_HOLDOUT.md).

The two current frozen model/evaluation directories are included as compact
historical snapshots under `BankBackend-API/models/runs/`. Their manifests retain
the original machine paths and dataset checksums. Large downloaded samples, raw
experiment captures, generated datasets, database dumps and local Python
environments are excluded from Git and remain on the original workstation.
Full validation of those historical snapshots needs those original inputs;
a fresh clone alone does not contain the complete historical experiment data.
Dataset download tools and source citations are in [research/README.md](research/README.md).

The reused application is covered by its [MIT license](BankBackend-API/LICENSE).
