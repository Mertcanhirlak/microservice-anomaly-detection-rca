# Microservice Anomaly Detection and RCA

A solo graduation project investigating telemetry-based anomaly detection and
service-level source attribution in a five-service banking application.

The application reuses [Mertcanhirlak/BankBackend-API](https://github.com/Mertcanhirlak/BankBackend-API)
and its existing interface. The research compares a robust statistical baseline
with per-service Isolation Forest models using metrics and distributed traces.
The original application's financial risk features are separate from this
telemetry anomaly-detection research.

## Güncel sürüm ve demo

**24 Kasım 2026.** Canlı izleme ve kayıtlı demolar panelin ilk alanında. Tek pencere
JSON girişi açılır bir bölümde. Canlı pencerenin analiz girdisini pencerenin
yanındaki **Bu pencereyi JSON olarak indir** düğmesiyle kaydedebilirsin.
**Son analizler** listesinden son 30 pencereyi açıp aynı şekilde indirebilirsin.
Kaynak kartı, destek sayısını veya kararsızlığın kısa gerekçesini gösterir.
Uygulama kararı için veri yetersizse panel,
HTTP çağrısı gözlenmeyen servisleri eldeki çağrı sayımlarından gösterir.
[Kurulum ve demo rehberi](BankBackend-API/REPRODUCTION.md)

- Doğrulanmış temel sürüm `codex/2026-11-23-reproducible-release` dalındaki `b2bc7dd`.
  Temiz kopya kurulumunda beş servis, kayıtlı Risk 503 demosu ve yeni canlı
  pencereler doğrulandı. [Temel sürümün kabul kaydı](validation/release-20261123/clean-checkout.json)
- Donmuş model ve kalibrasyon dosyaları yaklaşık 7,9 MB’lık çalışma paketinde
  (`bank-ml-runtime-20261123.zip`, depo/teslim paketiyle ayrı paylaşılır).
  Kurulum rehberi paketle eşleşen SHA-256 değerini ve bağımlılıkları içerir.
  [Dosya ve SHA-256 envanteri](validation/release-20261123/runtime-inputs.json)
- Demo sırası **Sağlıklı pencere → Risk · HTTP 503 → Eksik çağrı izi** (+ isteğe
  bağlı **r2 uyarısının nedeni**). İkinci örnekte kaynak adayı `bank-risk`.
  Üçüncüde uygulama alarmı sürer ve çağrı zinciri eksik olduğu için kaynak
  kararı **Kararsız** olur. Dördüncü örnekte `bank-gateway` geçmiş p50
  gecikmesinin r2 uyarısını nasıl tetiklediği gösterilir.
  [Kayıtlı demo](BankBackend-API/LIVE_MONITOR.md#kayıtlı-demo)

### Bağımsız HTTP 503 deneyi

Account ve Risk’te iki trafik profiliyle 12 sağlıklı/müdahaleli çift, 24 oturum ve
504 on saniyelik pencere değerlendirildi.

| Tespit yöntemi | Yakalanan olay | Sağlıklı pencerede alarm |
| --- | ---: | ---: |
| Uygulama kuralı | 12/12 | 3/324 |
| Yönlü istatistiksel model (r2) | 12/12 | 43/324 |
| Isolation Forest | 1/12 | 50/324 |

Tam HTTP çağrı zinciri 12 olayda da doğru kaynak servisi gösterdi. Rastgele ve
ardışık iz kaybının her birinde aynı 12 olay on farklı maskeyle yeniden
ölçüldü. Her kayıp biçimindeki 120 tekrarın tamamında kaynak kararı kararsız
kaldı. Sonuçlar yerel Account ve Risk HTTP 503 deneyine ait.
[Mühürlü sonuçların özeti](calisma_plani_2026-11-18.md#bağımsız-veri-setinin-teknik-kapanışı) ·
[Deneyin yeniden oynatma yönergesi](BankBackend-API/LIVE_VALIDATION.md#bağımsız-account-ve-risk-http-503-çalışması)

### Öğrenci katkısı

| Başlangıç projesinden gelen | Mezuniyet projesinde yapılan |
| --- | --- |
| Bankacılık iş akışları ve web arayüzü | Bu iş akışlarının beş servisli deney ortamına ayrılması, servis ve veri sahipliğinin tanımlanması |
| Hesap, müşteri, transfer ve finansal risk işlemleri | Kontrollü trafik ve arıza deneyleri, OpenTelemetry toplama ve zaman pencereleri |
| MIT lisanslı BankBackend-API kodu | Normal trafik kalibrasyonu, model ve kural karşılaştırmaları, HTTP kaynak kararı ve canlı analiz paneli |

Bir transferin yolunu ve teşhis sırasında hangi ölçümün nasıl kullanıldığını
[teknik dokümandaki mimari ve kaynak kararı](proje_teknik_dokumani.md) üzerinden takip edebilirsin.
[Mezuniyet değerlendirmesi](final1.md) · [Başlangıç projesinin lisansı](BankBackend-API/LICENSE)

### Earlier development results

The matched r2 follow-up accepted **all 6 captures** and generated 1,440 service
predictions. Both robust methods flagged all 9 fault windows and raised 2 alarms
in 45 healthy windows. Both false alarms came from Transfer CPU in write-heavy
controls. See the [follow-up report](r2_takip_sonuclari_asama23_2026-11-03.md).

The matched r2 development pilot accepted **5 of 6 captures**. A malformed OTLP
line excluded the Account delay pair from scoring. The two complete Transfer
pairs were evaluated with the frozen r2 models. See the
[pilot report](eslenmis_ariza_pilotu_asama22_2026-11-03.md) and
[pilot guide](BankBackend-API/MATCHED_R2_PILOT.md).

Revision **20261102-r2** is registered and trained: a new two-day input bundle
preserves 48 capture identities and their original roles. The joint study fits
20 models on 3,432 training vectors and calibrates on 3,567 healthy vectors.
A separate 20-model day-1-only bundle was frozen before evaluating day-2
validation: statistical/directional methods produced **1/360** system false
alarms, IF/hybrid **92/360**, with full decision coverage. These are healthy
cross-day development results, not independent performance of the joint bundle
or fault recall. All 97 tests passed during training. See the
[stage 21 report](iki_gun_egitim_asama21_2026-11-02.md) and
[training guide](BankBackend-API/TWO_DAY_TRAINING.md).

Both balanced healthy days are accepted: **48 captures, 24 training candidates
and 24 validation captures**, collected on November 1 and 2. All 71,250 measured
requests succeeded with zero generator drops; 7,117/7,200 service-window vectors
are usable. The 24 process groups keep roles separate, all 24 daily cells are
counterbalanced across days, and runtime/source compatibility passed review.
Day 2 completed 24/24 and prepared its Parquet/features automatically. The two
daily prepared selections are preserved; a separate two-day feature bundle and
training revision have since completed as described above. Earlier frozen
models are unchanged. See the [stage 20 review](dengeli_veri_ikinci_gun_asama20_2026-11-02.md).

The first balanced day is now complete: **16 preserved captures + 8 new
completion captures**, covering all 24 traffic/mix/role cells. All 35,775
measured requests succeeded with zero generator drops; 3,531/3,600 service-window
vectors are usable. Twelve training and twelve validation captures use six
process groups per role. Original failed evidence and frozen models are unchanged.
The user's PowerShell handoff, merged preparation and subsequent independent
verification passed. The second actual day has since completed; the new training
revision is now next. See the
[stage 19 result](dengeli_veri_tamamlama_asama19_2026-11-01.md).

The first balanced day was reviewed: **16 accepted captures; the 24-capture
campaign stopped at capture 17**. A recorded warmup trace crossing onset was
falsely classified as external traffic. The quality checker is fixed; the
original failed campaign is preserved. A separate reviewed subset contains
eight training and eight validation captures, 20,700 successful measured
requests and 2,331/2,400 usable service-window vectors. All 177 tests passed.
At that review four process blocks were still missing; these have since been
completed as described above. The separate actual-day repeat has also completed. No new model was trained.
See the [stage 18 review](dengeli_veri_inceleme_asama18_2026-11-01.md).

Balanced healthy collection **recipe v3** is ready. Each daily package covers
all four traffic families and three operation mixes separately for training and
validation: 24 captures in 12 role-isolated process blocks. Day two reverses each
cell's fresh/continuing assignment; collect on different actual calendar dates.
A real four-capture development-only pilot passed: 660 measured requests,
2,640 including warmup, no drops, clean pause/resume and automatic preparation.
Fifty of 60 service-window vectors were scoreable; missingness was retained.
All 170 experiment/data/model tests passed during setup. At that stage no long
daily package or new model had been collected/trained; the subsequent review is
described above. Use the
[balanced collection guide](BankBackend-API/BALANCED_DATA_COLLECTION.md) and
[stage 17 report](dengeli_veri_toplama_asama17_2026-11-01.md).

The V2 development comparison is complete. Directional robust deviation was the
only eligible candidate under the registered targets: 17/17 injection-overlap
alarms, 6/136 decided-negative false alarms (4.41%), and three cleanly detected
fault episodes. Its system decisions exactly matched the statistical reference;
no improvement over that reference is established. IF alarmed in 11/17 positive
windows; the hybrid reached 17/17 but had 21/136 false alarms (15.44%).
All 4,800 predictions and abstentions are preserved. Forty-five tests passed;
the trained bundle and V1 are unchanged. This is development data, not a blind
test or final ML-success claim. See the
[comparison and diagnosis](v2_degerlendirme_asama16_2026-10-31.md).

The first V2 development candidates are now trained and sealed: four methods
across five services, using 417 healthy training vectors and 582 full validation
vectors. Current latency/error guards use 598 valid validation observations each.
Thirty-six model tests and the 20-model serialization check passed; frozen V1
artifacts are unchanged. The subsequent comparison is described above; training
was not the final V2 freeze or a detection-success result. See the
[V2 training report](v2_egitim_asama15_2026-10-31.md) and
[registered development plan](BankBackend-API/V2_DEVELOPMENT.md).

The first daily campaign was reviewed on 31 October: **15 sessions admitted,
session 16 excluded** after a full-stack restart during warmup. Original evidence
and the failed campaign status are preserved. A separate reviewed selection now
contains 356,827 metrics, 384,733 spans and 2,180/2,250 scoreable service-windows:
three training candidates, four validation sessions and four complete control/fault
pairs. Fixed 1 rps healthy training remains missing. See the
[daily-data analysis and use decisions](veri_toplama_analizi_asama13_2026-10-31.md).
That data-review stage did not fit or score a model; the later V2 work is
described above. Frozen V1 artifacts remain unchanged.

The earlier self-service collector is **recipe v2**: its default daily package
interleaves healthy training/validation with matched control/fault pairs, varied
operation mixes and jittered arrival times. It automatically prepares Parquet,
causal features and coverage/missingness reports. Windows idle-sleep inhibition
and high-resolution client timing are included. See the
[current collection review](veri_toplama_revizyon_asama12_2026-10-30.md) and
[user guide](BankBackend-API/DATA_COLLECTION.md). A four-session pilot and automatic
preparation passed (2,160 measured requests, 102 expected 503, zero drops);
232/240 service-window vectors were scoreable, with missingness retained.
The final code passed 133 tests and a separate high-resolution clock probe.
These are development-data and technical checks; no new model performance is claimed.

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

Those observations cover healthy data from one host/day and three process
lifecycle groups. Six additional, preregistered delay/error sessions have now
completed against the same frozen models: 7,200 measured requests, including
550 expected HTTP 503 responses, with no generator drops.

| Frozen fault-test result | Robust deviation | Isolation Forest |
|---|---:|---:|
| Injection-overlap windows with an alarm | 36 / 36 | 0 / 36 |
| Positive windows without a decision | 0 | 17 |
| Healthy-prefix windows with a false alarm | 12 / 36 | 1 / 36 |

The baseline still has excessive false alarms. IF failed to alarm during these
faults: 19 positive windows were decided negative and 17 were undecided.
Seventy-two recovery windows per method are excluded from binary metrics.
These correlated windows do not establish general accuracy or independent
sample sufficiency. Models and thresholds were not adjusted after testing.
See the [fault results](ariza_test_sonuclari_asama10_2026-10-29.md) for scores,
coverage, diagnosis and limitations. Those results motivated the V2 development
comparison described above. Balanced healthy data collection is now next;
fresh held-out tests follow a new model freeze. Root-cause ranking,
resource/dependency faults and missing-telemetry experiments remain in scope.
The runner and processor passed 106 Python tests before collection; technical
collection/evaluation acceptance passed without a performance acceptance claim.

The initial v1 local collection launcher was documented in
[DATA_COLLECTION.md](BankBackend-API/DATA_COLLECTION.md). It provides healthy
training/validation and fault-development packages, bounded session scheduling,
status, pause/resume at clean session boundaries, crash recovery and integrity
checks. Three real development-only pilot sessions passed: 1,560 measured
requests, 80 expected HTTP 503 responses, zero generator drops. Both session-limit
and operator-requested pauses were resumed without repeating completed sessions.
That historical version passed 118 Python tests. No model fitting or scoring was done;
final blind tests will be collected after the V2 model/policy is frozen.

## Repository layout

| Path | Contents |
|---|---|
| [plan1.0.md](plan1.0.md) | Main plan and project handover, in Turkish |
| [BankBackend-API/](BankBackend-API/) | .NET application, services, Docker infrastructure, Python experiment/data/model code |
| [research/](research/) | Dataset research, source/access evidence and download tools |
| [validation/](validation/) | Compact validation evidence and source snapshots |
| [Latest local results](calisma_plani_2026-11-18.md) | Banking fixes, live telemetry verification and archived pilot replays |
| [First balanced day](dengeli_veri_tamamlama_asama19_2026-11-01.md) | Completed first day, independent verification and next-day handover |
| [Earlier data review](dengeli_veri_inceleme_asama18_2026-11-01.md) | False rejection, preserved evidence, accepted blocks and missing coverage |
| [Collector v3 setup](dengeli_veri_toplama_asama17_2026-11-01.md) | Balanced healthy collection v3, technical pilot and two-day handover |
| [Collector v2 report](veri_toplama_revizyon_asama12_2026-10-30.md) | Earlier matched controls, preparation and verification |
| [First collector report](veri_toplama_asama11_2026-10-30.md) | Historical v1 self-service collector and pilot evidence |
| [Fault results](ariza_test_sonuclari_asama10_2026-10-29.md) | Frozen fault-test results and diagnosis |
| [Healthy test report](kor_test_asama8_2026-10-29.md) | Earlier healthy held-out results |
| [Fault-test plan](ariza_deney_plani_asama9_2026-10-29.md) | Historical preregistration and implementation handover |

The Git root is this project directory; application commands run from
`BankBackend-API/`. The original BankBackend commit history is retained.

## Run the application

Install .NET 8, Docker Desktop with Linux containers and PowerShell ([RTK](https://github.com/rtk-ai/rtk) is optional; scripts automatically fall back to direct `docker`/`python` calls when RTK is absent). From `BankBackend-API/`:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-Microservices.ps1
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
[FAULT_TESTS.md](BankBackend-API/FAULT_TESTS.md).
For the next healthy-data collection, use [BALANCED_DATA_COLLECTION.md](BankBackend-API/BALANCED_DATA_COLLECTION.md).
Earlier mixed/fault packages remain documented in [DATA_COLLECTION.md](BankBackend-API/DATA_COLLECTION.md).

The initially published frozen-model and healthy-evaluation directories are
included as compact historical snapshots under `BankBackend-API/models/runs/`.
The earlier V1 fault evaluation is stored locally at `models/runs/20261029-fault-test-v1`.
Its compact evidence is packaged under `validation/fault-runtime/`.
The manifests retain
the original machine paths and dataset checksums. Large downloaded samples, raw
experiment captures, generated datasets, database dumps and local Python
environments are excluded from Git and remain on the original workstation.
Full validation of those historical snapshots needs those original inputs;
a fresh clone alone does not contain the complete historical experiment data.
Dataset download tools and source citations are in [research/README.md](research/README.md).

The reused application is covered by its [MIT license](BankBackend-API/LICENSE).
