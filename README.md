# Mikroİz — Telemetry-Based Microservice Anomaly Detection & HTTP Root-Cause Attribution

[![.NET 8](https://img.shields.io/badge/.NET-8.0-512BD4?logo=dotnet&logoColor=white)](https://dotnet.microsoft.com/)
[![Python 3.12.14](https://img.shields.io/badge/Python-3.12.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![OpenTelemetry](https://img.shields.io/badge/Telemetry-OpenTelemetry%20%7C%20Jaeger%20%7C%20Prometheus-000000?logo=opentelemetry&logoColor=white)](https://opentelemetry.io/)
[![Docker Compose](https://img.shields.io/badge/Runtime-Docker%20Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](BankBackend-API/LICENSE)

**Mikroİz** is an undergraduate graduation project (*Gazi University, Faculty of Technology, Department of Computer Engineering — BMT-400*) investigating **telemetry-based anomaly detection** and **service-level HTTP failure source attribution** in a five-service distributed banking application.

When an internal microservice fails (for example, `bank-risk` or `bank-account` returning HTTP `503`), the error propagates upstream through `bank-transfer` to `bank-gateway`, making multiple services look unhealthy at the same time. **Mikroİz** combines causal 10-second telemetry windows (metrics + distributed traces), frozen statistical and ML detectors, and verified parent–child HTTP trace correlation to answer three operational questions:

1. **Detection:** Is there a real service fault vs. healthy traffic jitter?
2. **Attribution:** Which downstream service originated the propagated HTTP `5xx` error?
3. **Abstention:** When distributed trace links are partially missing (~20% loss), should the system guess—or explicitly abstain (`Undecided`)?

> Built on top of the MIT-licensed starter banking application [Mertcanhirlak/BankBackend-API](https://github.com/Mertcanhirlak/BankBackend-API) (its original domain/financial risk UI is kept separate from this telemetry anomaly-detection and RCA research).

---

## System Architecture

```mermaid
flowchart LR
    Client["Synthetic Load / Web Client"] --> GW["bank-gateway\n(.NET 8 / YARP)"]
    GW --> TR["bank-transfer\n(.NET 8)"]
    GW --> CU["bank-customer\n(.NET 8)"]
    GW --> AC["bank-account\n(.NET 8)"]
    TR --> CU
    TR --> RI["bank-risk\n(.NET 8)"]
    TR --> AC

    CU -.-> DB1[("PostgreSQL\ncustomer-db")]
    AC -.-> DB2[("PostgreSQL\naccount-db")]
    RI -.-> DB3[("PostgreSQL\nrisk-db")]
    AC -.-> RD[("Redis")]

    GW & TR & CU & AC & RI -- "OTLP Metrics & Traces" --> OTEL["OpenTelemetry Collector"]
    OTEL --> JAE["Jaeger\n(Distributed Traces)"]
    OTEL --> PROM["Prometheus\n(Metrics)"]
    OTEL -- "Raw JSONL Archive" --> LIVE["Mikroİz Live Monitor\n(10s Causal Windows + 60s History)"]
    LIVE --> API["Mikroİz ML API & Web UI\n(Python 3.12.14 · Port 18100)"]
```

---

## In-App Screenshots

> *Note: The Mikroİz analysis UI is presented in Turkish for the graduation defense; English explanations of each live panel state are provided below.*

### 1. Live Monitoring & Recorded Demo Dashboard (`Mikroservis Analizi`)
The main dashboard displays live stream health (window count & arrival lag), four one-click recorded verification demos (**Healthy Window**, **Risk · HTTP 503**, **Missing Call Trace**, and **Why `r2` Alarmed**), an expandable single-window JSON replay tool, and real-time decision cards across all four channels (**Application Rule**, **ML (`r2`)**, **CPU Pressure**, and **Source Candidate**).

![Mikroİz Live Monitoring and Recorded Demo Panel](docs/screenshots/mikroiz-live-panel.png)

### 2. HTTP 503 Call-Chain Source Attribution (`bank-risk`)
During a controlled `bank-risk` HTTP `503` injection, both the Application Rule and frozen ML detector (`r2`) trigger alarms. Rather than flagging the gateway or transfer orchestrator, the verified HTTP call-chain rule correlates **77 matching Gateway `5xx` traces** (`Gateway → Transfer → Risk`) and pinpoints **`bank-risk`**.

![HTTP 503 Source Attribution Identifying bank-risk](docs/screenshots/risk-503-attribution.png)

### 3. Honest Abstention Under Missing Traces (`Kararsız / Undecided`)
When upstream/downstream trace links are removed from the same fault window, anomaly detection alarms remain active (**Application: Alarm**, **ML: Alarm**), while the attribution card explicitly reports **Undecided (`Kararsız`)** with the diagnostic reason (*missing upstream call links across 77 traces*) instead of guessing the wrong service.

![Controlled Trace-Loss Abstention in Mikroİz](docs/screenshots/missing-trace-abstention.png)

### 4. Single-Window JSON Replay & Offline Audit (`bank-ml-window/1.0`)
Any live or historical window (from the last 30 analyzed windows) can be exported via **Download window as JSON** and re-evaluated offline through the frozen `r2` model (`d36320af3f76`) and CPU pressure detector—shown below identifying **`bank-account`** via CPU evidence.

![Single-Window JSON Upload and Offline Re-evaluation](docs/screenshots/json-window-replay.png)

### 5. Per-Service Telemetry Evidence & Account CPU Pressure Card
Detailed diagnostic breakdown showing per-service `r2` anomaly scores vs. frozen thresholds, `p95` latency, `HTTP 4xx/5xx` separation, and the calibrated **Account CPU Pressure** confirmation state (`0.012368 s/s` vs. `0.003468 s/s` threshold).

![Per-Service Evidence Table and Account CPU Pressure Confirmation](docs/screenshots/account-cpu-evidence.png)

### 6. End-to-End 5-Service Distributed Trace (Jaeger) & Banking Testbed UI
Every synthetic or manual transfer request generates a 5-service distributed trace (`bank-gateway → bank-transfer → bank-customer / bank-risk / bank-account`) captured by OpenTelemetry and visualized in Jaeger alongside the reused BankApp interface.

<table>
  <tr>
    <td width="42%" align="center">
      <img src="validation/service-split/five-service-trace.png" alt="Jaeger Five-Service Distributed Trace" />
      <br /><sub><b>Jaeger:</b> 5-service, 14-span distributed transfer trace (77.7 ms)</sub>
    </td>
    <td width="58%" align="center">
      <img src="BankBackend-API/assets/en/main_dashboard.png" alt="BankApp Banking Testbed Dashboard" />
      <br /><sub><b>BankApp UI:</b> Reused MIT banking frontend driving real multi-service traffic</sub>
    </td>
  </tr>
</table>

---

## Key Experimental Results

All primary findings come from a preregistered, SHA-256-sealed independent evaluation conducted on **19 November 2026** (12 matched healthy/fault pairs across `bank-account` and `bank-risk` under two synthetic traffic profiles — 8 req/s balanced and 10 req/s write-heavy — totaling **24 sessions** and **504 ten-second windows**) plus an independent healthy repeat on **24 November 2026**.

### Anomaly Detection (19 Nov Independent HTTP 503 Study)

| Detector | Fault Episodes Detected | Healthy-Window Alarms | Notes |
| --- | ---: | ---: | --- |
| **Application Rule** | **12 / 12** | **3 / 324** | Lowest false-alarm rate under this workload |
| **Directional Robust Statistical (`r2`)** | **12 / 12** | 43 / 324 | Uses 7 causal features (incl. trace error share); offline ablation zeroing error share drops recall to **2 / 12** |
| **Per-Service Isolation Forest** | 1 / 12 | 50 / 324 | Error share had zero variance in healthy training, so frozen IF models excluded it (6 features) |

### Service-Level Source Attribution & Controlled ~20% Trace Loss

For each of the 12 fault episodes, attribution was evaluated on the first full application-alarm window inside the confirmed injection interval (both complete traces and ~20% equal-quota call-pair masking across 10 seeds = 120 replays per loss regime):

| Attribution Method | Complete Traces (12 Events) | ~20% Random Trace Loss (120 Replays) | ~20% Contiguous Trace Loss (120 Replays) |
| --- | :---: | :---: | :---: |
| **Verified HTTP Call-Chain (`transfer-response-stage-v2`)** | **12 correct / 0 wrong / 0 undecided** | **0 / 0 / 120 undecided** | **0 / 0 / 120 undecided** *(108/108 unique masks)* |
| **Normalized `p95` Latency Ranking** | 4 correct / 3 wrong / 5 undecided | 42 correct / 28 wrong / 50 undecided | 41 correct / 29 wrong / 50 undecided |
| **Service `5xx` Rate Ranking** | 0 correct / 6 wrong / 6 undecided | 0 correct / 60 wrong / 60 undecided | 0 correct / 60 wrong / 60 undecided |

### Independent Healthy Traffic Repeat (24 Nov 2026 — 2 Profiles, 7 Minutes, 42 Windows)

| Detector | Healthy-Window Alarms | Observation |
| --- | ---: | --- |
| **Directional Robust Statistical (`r2`)** | **0 / 42** | Zero false alarms across balanced and write-heavy repeats |
| **Application Rule** | **2 / 42** | Both alarms occurred in the write-heavy profile due to `bank-customer` `p95` latency crossing the 31.90 ms threshold with HTTP `200` |

> **Scope & Limitations:** Results reflect controlled synthetic banking workloads and HTTP `503` / CPU-pressure experiments on a single local Docker workstation (Windows 11, 8 Docker vCPUs, 7.70 GiB RAM). The HTTP attribution rule identifies the deepest verified failing service in the call chain; diagnosing underlying database/infrastructure faults requires additional signals. Full sealed logs and replay commands are documented in [calisma_plani_2026-11-18.md](calisma_plani_2026-11-18.md) and [BankBackend-API/LIVE_VALIDATION.md](BankBackend-API/LIVE_VALIDATION.md).

---

## Student Contribution vs. Starter Repository

| Reused from [BankBackend-API](https://github.com/Mertcanhirlak/BankBackend-API) (MIT) | Built in This Graduation Project (Mikroİz) |
| --- | --- |
| Core banking workflows (accounts, customers, transfers, ATM) and web UI | Decomposition into 5 isolated microservices with per-service databases and YARP gateway |
| Initial domain models and financial risk demo screens | OpenTelemetry instrumentation, Jaeger/Prometheus stack, and raw OTLP JSONL archiving |
| Base ASP.NET Core project structure | Reproducible synthetic load & fault-injection runner, 10s causal windowing, and SHA-256 sealing |
| — | Frozen directional robust (`r2`) & Isolation Forest calibration, HTTP call-chain attribution, trace-loss evaluation, live monitor, and Mikroİz web analysis panel |

---

## Quick Start & Reproducible Demo

### Prerequisites
- **Docker Desktop** (Linux containers) & **.NET 8 SDK**
- **Python `3.12.14`** (*exact patch version checked by `FrozenInference` for frozen scikit-learn / NumPy artifacts*)
- **Windows PowerShell** (*[RTK](https://github.com/rtk-ai/rtk) is optional — all launcher scripts automatically fall back to direct `docker`/`python` execution when `rtk` is not installed*)

### 1. Start the Five-Service Banking Stack & Telemetry Pipeline
From `BankBackend-API/`:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-Microservices.ps1 -Reproduction
```

- **BankApp Gateway UI:** `http://localhost:18081`
- **Jaeger Distributed Tracing UI:** `http://localhost:16686`
- **Prometheus Metrics UI:** `http://localhost:19090`

### 2. Start the Mikroİz ML API & Analysis Dashboard
After extracting the frozen runtime bundle (`bank-ml-runtime-20261123.zip`, ~7.9 MB, SHA-256 `13c5cbd8473994e5116aea888c657751501a14bb745834af116f83d1cddd1368`, inventory in [validation/release-20261123/runtime-inputs.json](validation/release-20261123/runtime-inputs.json)) into the repository root and installing [BankBackend-API/requirements-ml.txt](BankBackend-API/requirements-ml.txt) in Python `3.12.14`:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-MLApi.ps1
```

Open **`http://127.0.0.1:18100/`** in your browser. All four recorded demo scenarios (**Healthy Window → Risk · HTTP 503 → Missing Call Trace → Why `r2` Alarmed**) work immediately—even without running the Docker banking services. To stream live 10-second windows from running Docker containers, also launch:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-LiveMonitor.ps1
```

Full step-by-step clean-checkout instructions are in [BankBackend-API/REPRODUCTION.md](BankBackend-API/REPRODUCTION.md).

### Verification Summary (`68e8a64`)
- **Python test suite:** `245 / 245` passing (`ml_api`: 27, `ml_live`: 61, `scripts`: 48, `ml_data`: 38, `ml_models`: 71)
- **.NET unit tests (Release):** `16 / 16` passing (PostgreSQL integration tests run when `BANK_TEST_CONNECTION` is configured)
- **Clean-extract delivery verification:** `FrozenInference()` + `87 / 87` portable tests passing in isolated checkout

---

## Repository Layout & Documentation

| Path | Description |
| --- | --- |
| [BankBackend-API/](BankBackend-API/) | Five .NET 8 microservices, Docker Compose stacks, OTel/Prometheus/Jaeger configs, and Python ML/live-monitor packages |
| [BankBackend-API/REPRODUCTION.md](BankBackend-API/REPRODUCTION.md) | Clean-checkout setup, runtime bundle SHA-256 verification, and demo walkthrough |
| [BankBackend-API/LIVE_MONITOR.md](BankBackend-API/LIVE_MONITOR.md) | Live 10s window monitor, JSON export/replay, and recorded demo details |
| [BankBackend-API/ML_API.md](BankBackend-API/ML_API.md) | Frozen inference API contract (`bank-ml-window/1.0`) and Python `3.12.14` requirements |
| [BankBackend-API/LIVE_VALIDATION.md](BankBackend-API/LIVE_VALIDATION.md) | Independent HTTP `503` protocol, trace-loss masking, and sealed archive replay commands |
| [BankBackend-API/TWO_DAY_TRAINING.md](BankBackend-API/TWO_DAY_TRAINING.md) | Two-day balanced healthy training/calibration protocol (`20261102-r2`) |
| [proje_teknik_dokumani.md](proje_teknik_dokumani.md) | Full technical architecture & methodology overview *(Turkish)* |
| [calisma_plani_2026-11-18.md](calisma_plani_2026-11-18.md) | Sealed independent study results, banking fixes, and trace-loss verification *(Turkish)* |
| [gelistirme_plani_gecmis_ve_yanlis_alarm_2026-11-24.md](gelistirme_plani_gecmis_ve_yanlis_alarm_2026-11-24.md) | Panel history, JSON replay, and 24 Nov healthy repeat evaluation *(Turkish)* |
| [validation/](validation/) | Compact sealed validation manifests, clean-checkout records, and 24 Nov repeat summaries |
| [docs/screenshots/](docs/screenshots/) | High-resolution Mikroİz web UI screenshots used in this README |
| [research/](research/) | Related microservice RCA literature notes and dataset evaluation tools |

Large raw experiment captures (~1.25 GB), local Python virtual environments, and the binary frozen-model runtime archive are excluded from Git by design and verified via SHA-256 manifests.

---

## Academic Context & License

- **Project Title:** *Mikroservislerde Telemetri Tabanlı Anomali Tespiti ve HTTP Hatalarında Kaynak Servis Belirleme* (Mikroİz)
- **Author:** Mertcan HIRLAK — Gazi University, Faculty of Technology, Department of Computer Engineering
- **Advisor:** Assoc. Prof. Dr. İsmail ATACAK
- **License:** MIT License ([BankBackend-API/LICENSE](BankBackend-API/LICENSE))
