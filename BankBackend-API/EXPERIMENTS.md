# Deney verisi toplama — kullanım ve veri sözleşmesi

27 Ekim 2026. Beş servisli Bank ortamında tekrarlanabilir pilot trafik üretir, süreli arıza uygular ve ham telemetriyi kalıcı dosyalara aktarır. ML modeli ve tam araştırma deney matrisi sonraki aşamadır. Mimari gerekçe: [Karar 003](docs/architecture/003-experiment-data-pipeline.md).

## Başlangıç

Docker Desktop açıkken depo klasöründe PowerShell kullanın. Ortamı [MICROSERVICES.md](MICROSERVICES.md) ile başlatın. RTK ve Python 3 gerekir; Python paket kurulumu gerekmez. Betikler mevcut Codex Python'ını veya sistem Python'ını bulur; `-PythonPath` ile açık yol verilebilir.

Önce yalnız planı inceleyin, ardından oturumu çalıştırın:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Invoke-Experiment.ps1 -Action Plan
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Invoke-Experiment.ps1 -Action Run
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Invoke-Experiment.ps1 -Action Run -Config experiments/configs/pilot-account-delay.json
```

Sağlıklı ve gecikmeli pilot aynı 70 istek planını kullanır: 10 saniye ısınma, 60 saniye ölçüm, saniyede 1 istek. Gecikme ölçümün 20–35. saniyelerinde Hesap servisinde 700 ms'dir. Oturum hazırlığı ve son veri aktarımı ek süre alır.

Diğer örnekler: `pilot-transfer-error.json` aynı planda Transfer'e 15 saniye hata uygular; `pilot-variable-traffic.json` 90 saniyede 1→2→1 istek/saniye kullanır. `probe-variable-traffic.json` kısa işlev kontrolüdür. Bunlar bilgisayarın düşük/orta/yüksek kapasite sınırlarını belirlemez. Her yeni çalıştırma yeni oturum klasörü ve hesaplar oluşturur.

Ölçüm sırasında banka ekranından işlem göndermeyin, kabul testi/başlatma/derleme çalıştırmayın. Betikler oturum kilidini kontrol eder; dışarıdan yapılan tüm değişiklikleri engellemez. Planlanmamış Gateway trafiği kalite hatası olarak raporlanır. Kaynakları ölçüm sırasında değiştirmeyin; başlangıçtaki kaynak/görüntü kaydı çalıştırılan sürümü temsil etmelidir.

## Çıktılar

`experiments/runs/<UTC>-<ad>-<kimlik>/` her oturum için ayrı oluşur:

| Dosya | Anlamı |
|---|---|
| `manifest.json` | Ayarlar, tohum, plan hash'i, UTC/monotonic zamanlar, servis görüntüleri, kaynak hash'leri, mutabakat ve temizleme |
| `source-snapshot.zip` | Başlangıçta hash'lenen kaynakların aynı baytlarından kopya; bağımlılık önbelleği veya DB yedeği değildir |
| `request-plan.jsonl` | Önceden belirlenmiş eylem, yön, tutar ve göreli gönderim zamanı |
| `requests.jsonl` | Gönderim ve yanıt saatleri, monoton gönderici zamanlaması, HTTP sonucu, trace kimliği ve gönderici kayıpları |
| `raw/traces.otlp.jsonl`, `raw/metrics.otlp.jsonl` | Oturum zaman aralığının özgün OTLP yapısında kayıtları |
| `raw/prometheus-scrapes.json` | Gerçek scrape zamanlarıyla Prometheus örnekleri ve Collector hata sayaçları |
| `normalized/spans.jsonl`, `normalized/metric-points.jsonl` | Tekilleştirilmiş, Unix nanosaniye zamanlı span ve metrik noktaları |
| `labels/` | Planlanan arıza aralığı ve uygulamanın ayrı dosyaya yazdığı ilk/son uygulama zamanı, isabet sayısı |
| `archive-index.json` | Okunan spool önekleri, hash/uzunlukları, yarım satır, tekrar ve çelişki bilgileri |
| `quality.json`, `report.md` | Kalite sonucu ve 10 saniyelik istek/yanıt özeti |
| `checksums.json`, `seal.json` | Arşiv dosyaları ve manifest için SHA256 bütünlük kontrolü |

İstek kayıtlarına parola veya JWT yazılmaz. Kaynak ZIP'i depodaki yerel demo ayarlarını içerir; model girdisi değildir. İlk iki oturum kaynak ZIP'i eklenmeden üretildi; hash'lerle doğrulanan kaynak kopyaları üst klasörde `validation/experiment-pipeline/source-snapshots/` altında, kapsam açıklamalarıyla saklanır. Sonraki oturumlar ZIP'i kendi içinde taşır.

Çıktılar ve sürekli spool Git'e alınmaz, otomatik silinmez. Tamamlanan oturumun içeriğini değiştirmeyin; yeni analiz sonuçlarını ayrı klasöre yazın. SHA256 kazara değişikliği saptar; kriptografik imza veya kötü niyetli yeniden yazmaya karşı koruma değildir. Taşınan tamamlanmış oturum çevrimdışı doğrulanabilir; kurtarma yalnız mevcut deponun oturum diziniyle sınırlıdır.

## Çevrimdışı kontrol

`bank-dispatch-timing/1.0` kaydı aynı monoton saatle planlanan zamanı, kabul denetimini, işçi havuzuna gönderim çağrısını, işçi başlangıcını ve HTTP çağrısının başlangıç ile bitişini tutar. İşçi başlangıcına kadar ölçülen aralık, havuza gönderim işlemini ve işçinin çalışmayı beklediği süreyi kapsar. Kuyruğa girmeden düşen kayıtta yalnız plan ve kabul zamanları vardır. Mevcut okuyucular `dispatch_lag_ns`, `latency_ns` ve duvar saati alanlarını kullanır. Aşama analizi yalnız `bank-dispatch-timing/1.0` kaydını içeren koşularda çalışır.

İki mühürlü koşuyu ortak bir raporda karşılaştırmak için her koşu yolunu `--run` ile ver. Rapor ısınma dahil toplamı, ölçüm bölümünü ve ölçümdeki transferleri gösterir. Kabul anında düşen istekler, kabul edildiği hâlde çalışmaya geç başlayanlardan ayrı sayılır. HTTP çağrısının süresi istemciden bakılarak ölçülür.

```powershell
rtk proxy ..\tmp\ml_venv\Scripts\python.exe -B -X utf8 scripts/evaluate_dispatch_timing.py --run $balancedRun --run $writeHeavyRun --output ../tmp/transfer-dispatch-report.json
```

Komutun sonundaki yolu gerçek oturum klasörüne göre değiştirin:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Invoke-Experiment.ps1 -Action Validate -RunPath experiments/runs/OTURUM_KLASORU
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Test-ExperimentData.ps1
```

`Validate` Docker, Jaeger veya Prometheus'a bağlanmaz; dosya hash'lerini ve kaliteyi yeniden hesaplar. Çıkış kodu 0: bütünlük ve pilot kalitesi geçti; 2: kayıtlar mevcut ama kalite geçmedi; 1: çalıştırma/bütünlük hatası. Kalite başarısı ML için yeterli veri olduğu anlamına gelmez; `sufficient_for_ml_training` bu pilotlarda her zaman `false`.

Kontroller: planın tamamlanması, gönderici kaybı, her isteğin Gateway izi, başarılı transferde beş servis, beklenmeyen trafik, saat uyumu, beş servisin CPU/bellek/istek süresi kayıtları, metrik boşlukları, Collector hata artışları, arıza receipt'i, DB mutabakatı ve yalnız oturuma ait kayıtların temizlenmesi. Tamamlanmamış istek veya eksik ölçüm sıfır/sağlıklı doldurulmaz. Kuyruğa alınıp daha sonra yetiştirilmiş trafik üretilmez.

Ham metriklerde sayaç başlangıcı, temporality, scope ve histogram kovaları korunur. Kümülatif sayaçlardan fark/hız üretmek, pencereleme ve eksik veri maskesi gelecekteki özellik okuyucusunun işidir. Sağlıklı kayıtta eğitilecek model için etiket, lease/oturum kimliği, hesap ID'si, trace ID'si ve ham URL özellik olamaz. Arıza etiketleri telemetri attribute'larına eklenmez.

## İptal ve kurtarma

Normal Ctrl+C oturumu iptal edilmiş kaydeder; arızayı kapatır, devam eden istekleri bekler, veriyi saklar ve kendi hesaplarını temizler. Pilot arızalar en çok 180 saniye, denetleyici kalp atışı 15 saniye geçerlidir. Dosya paylaşımındaki geçici Windows kilidi için atomik değiştirme sınırlı sayıda tekrar edilir; kalıcı hatada oturum geçersizdir.

Süreç zorla kapanırsa oturum kilidi kalır. Kaydedilen süreç hâlâ çalışıyorsa kurtarma reddedilir; kilidi elle silip yeni deney başlatmayın:

```powershell
rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Invoke-Experiment.ps1 -Action Recover -RunPath experiments/runs/YARIM_KALAN_OTURUM
```

Kurtarma, yalnız kilidin sahibi olan oturumun arızasını ve geçici verisini temizler. Son satırı yarım kalmış istek dosyasının özgün baytlarını saklar; daha erken bozulmayı otomatik onarmaz. Çıktı `recovered_partial` olur ve eğitim/değerlendirme oturumu sayılmaz. Temizleme başarısızsa kilit korunur; hata incelenmeden devam edilmez.

## Kalıcılık sınırı ve sıradaki iş

Collector `experiments/archive/` altında servis/sinyal başına 32 MB ve 4 döndürülmüş yedek tutar. Bu spool sonsuz süreli arşiv değildir; oturum bitişinde kendi kopyası alınır. Jaeger yeniden başlayınca canlı geçmişi silinir; Prometheus saklama süresi 24 saattir. Tamamlanmış oturumlar ikisinden bağımsızdır. Ani güç kaybında son tamponlar kaybolabilir; sıfır veri kaybı garantisi yoktur.

28 Ekim'de ilk trafik taraması, üç dakikalık üç sağlıklı başlangıç oturumu ve ortak Bank/RCAEval okuyucusu kuruldu; [DATA.md](DATA.md) içindeki komutlarla ilerleyin. Sıradaki işler geçmişi kullanan özellikler, yeterli bağımsız sağlıklı tekrar ve yeni doğrulama/test oturumları, kaynak baskısı/gerçek bağımlılık kesintileri, gerçek toplama kaybı ve çevrimdışı maskelemedir. Ardından Isolation Forest ve kaynak servis sıralaması. Mevcut kısa pilotlardan doğruluk/üstünlük veya özgün katkı sonucu çıkarılmaz.
