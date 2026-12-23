# Canlı telemetri adaptörü

`ml_live/` mevcut Collector OTLP dosyalarını ve salt okunur Docker CPU sayaçlarını izler. Aynı özellik hattıyla 10 saniyelik pencereler oluşturup ML API'sine otomatik gönderir. Model/eşik eğitmez. Operasyonel kayıtları `observability/runs/<UTC-live-kimlik>` altında saklar. Bunlar otomatik eğitim kümesine alınmaz.

## Başlatma ve durdurma

Docker ve banka servisleri hazırken `BankBackend-API` dizininden kendi PowerShell pencerende çalıştır.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-LiveMonitor.ps1 -Background -MaxMinutes 60
```

Başlatıcı ML API'sini de açar ve panel adresini yazar. Varsayılan port 18100. Güncel API başka bir portta çalışıyorsa başlatma komutuna örneğin `-Port 18101` ekle ve aynı adresteki paneli aç. Başlatıcı, bu adreste kayıtlı demo ucunu kontrol eder. Panelde **Canlı sonuçları göster** açıkken sonuçlar üç saniyede bir güncellenir. Örnek pencereyi elle analiz etmek canlı görünümü kapatır. Seçeneği açarak canlıya dönebilirsin.

Uygulama kartında **Veri yetersiz** çıktığında, tamamlanan sunucu çağrısı sayımı sıfır olan servisler kartların altında görünür. Çağrı sayımı eksik olan veya mevcut ölçümü uygulama kararına yetmeyen servisler ölçüm yetersizliğiyle gösterilir. Yalnız hesap sorgulandığında Risk ve Transfer bu pencerenin çağrı listesinde yer almayabilir.

Yeni bir canlı pencere göründüğünde tarih ve pencere numarasının yanındaki **Bu pencereyi JSON olarak indir** düğmesi o pencerenin analiz girdisini kaydeder. Dosya adında UTC pencere bitişi ve pencere numarası bulunur. Dosyayı **Tek JSON penceresini incele** bölümünden tekrar yükleyebilirsin. Elle analiz, dosyadaki ölçümler üzerinden uygulama, model ve CPU kararlarını hesaplar. HTTP çağrı zincirini canlı görünümden veya kayıtlı demodan inceleyebilirsin.

**Son analizler** listesinden mevcut izleyicinin son 30 penceresinden birini açabilirsin. **Geçmiş kayıt** görünümü o pencerenin servis ölçümlerini, çağrı zincirini ve JSON indirme düğmesini gösterir. Yeni pencereleri ekranda görmek için **Canlı sonuçları göster** kutusunu yeniden işaretle. İzleyici yeni bir oturum açtığında liste yeni oturumun pencereleriyle dolar.

Canlı görünümde **HTTP çağrı zinciri** bölümü, kapanış anında görülen Gateway 5xx izlerini, servis adaylarına verilen desteği ve varsa kararsızlık nedenlerini gösterir. Bir aday için en az beş güvenilir ve uyumlu iz gerekir. Görünür zincir Transfer’de bitiyorsa canlı izleyici, 503 yanıtının Transfer işleyicisinden önce üretildiğini gösteren sunucu span kaydını da arar. Bu kanıt yoksa panel kararsızlığı ve görünür zincirin sonunu gösterir. Gateway 5xx izi görülmeyen pencerelerde mevcut CPU kaynak adayı görüntülenebilir.

**Kaynak adayı** kartında HTTP kararının kısa gerekçesi bulunur. Örneğin Risk demosunda uyumlu hata izi sayısı, eksik iz demosunda ise eksik servis bağlantısı gösterilir.

`transfer-response-stage-v2` kuralında aynı iz ve span kimliğiyle gelen kayıtlar çelişirse ilgili iz HTTP kaynak hesabından çıkarılır. Gözlenen Gateway 5xx iz sayısı ile çıkarılan iz sayısı panelde görünür. Kalan güvenilir izler tek bir adayı destekliyorsa ve en az beş tane varsa kaynak gösterilir. Çelişki geç ulaşırsa önceki pencerenin kararı kendi kapanışındaki kanıtı yansıtır. Eski canlı kayıtların yeniden oynatılması, kaydın üzerindeki kural sürümünü kullanır.

**Servis kanıtları** tablosu, tamamlanan sunucu çağrılarındaki HTTP 4xx ve HTTP 5xx oranlarını ve durum kodu kapsamını gösterir. Payda, o serviste durum kodu bilinen çağrılardır. Örneğin `9/10` kapsam bir çağrının kodunun bilinmediğini gösterir. Kod bilinmiyorsa veya ilgili servis penceresi geçersizse oran görünmez. Kayıtlı demo sayımları özgün pencereden gelir. **Eksik çağrı izi** örneğindeki çıkarım yalnızca çağrı zinciri değerlendirmesine uygulanır.

Canlı yanıt zarfındaki `http_status_counts` ayrıştırılmış sayımları taşır. Uygulamanın hata eşiği ve donmuş r2 modeli, mevcut `trace_error_fraction` girdisiyle çalışır. [Arşiv karşılaştırması](scripts/evaluate_http_status_split.py), kayıtlı pencereleri yeniden üretir ve aynı eşiklerde yalnızca 5xx oranı kullanıldığında kararların nasıl değiştiğini hesaplar.

Transfer’in yeni sunucu span alanını görmek için Transfer imajını güncel kodla oluştur ve izleyiciyi yeniden başlat. Önceki iz kayıtları bu alanı içermediği için canlı kural onlarda erken yerel 503’ü doğrulayamaz. Kayıtlı deney tekrarları kendi kural sürümlerini kullanır.

### HTTP kaynak kuralı doğrulaması

Docker Desktop Linux motoru açıkken aşağıdaki komut Transfer imajını günceller, çalışan imaj kimliklerini kaydeder ve Account, Risk ile Transfer için birer sağlıklı–503 çifti çalıştırır. Her çift aynı istek planını kullanır. Altı oturum için yaklaşık 45–70 dakika ayır.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Start-GuardedHttpCheck.ps1
```

Varsayılan profil 10 istek/sn ve yazma ağırlıklı. Yeni koşuda 8 istek/sn dengeli trafik için komuta `-Balanced` ekle. Başlatıcı paketin klasörünü ve canlı panel adresini yazar. `guarded-http-source-evaluation.json` dosyası ilk tam uygulama alarmında canlı kaynak adayını, Transfer’in sunucu izindeki yanıt aşamasını ve tek veya iki bağlantı ucu çıkarıldığında iki kuralın kararını kaydeder. Teknik kabul ve kaynak kuralının başarı sonucu ayrı raporlanır. Duraklatılan paketi sürdürmek veya tamamlanmış paketin kalan değerlendirmesini üretmek için aynı komuta `-StudyPath` ile ekranda yazan paket yolunu ver.

Bir oturum HTTP kabulünden geçmezse çalıştırıcı aynı anda oturum aralığındaki servis loglarını paket klasöründe `*-services.log` dosyasına alır. Dosya adı veya Docker’dan gelen hata `state.json` içindeki `service_log_capture` alanında görünür. Başarısız oturumun kayıtları korunur.

İlk pencere yaklaşık 25–35 saniyede görünür. Tam ML geçmişi en erken yaklaşık 85–95 saniyede oluşabilir. İstek gelmeyen serviste gecikme/geçmiş gözlemi bulunmadığından daha sonra da `Veri yetersiz` görülebilir. Eksik gözlem doldurulmaz.

### Account CPU baskısı

Panel, **Account CPU baskısı** bölümünde son pencerenin kalıcı baskı skorunu ve teyit eşiğini sn/sn cinsinden gösterir. İlk altı pencerede başlangıç bağlamının kalibre CPU kararı kullanılır. Birinci dakikadan sonra şu durumlar gösterilir.

| Durum | Pencere koşulu |
| --- | --- |
| Baskı belirtisi yok | Kalıcı baskı skoru sıfır. |
| Erken baskı belirtisi | Kalıcı skor sıfırın üzerinde ve 0,003467894305390963 sn/sn teyit eşiğinde veya altında. |
| Baskı teyidi | Kalıcı skor teyit eşiğini aşıyor. |
| Veri yetersiz | Kalıcı skor hesaplanamıyor veya sonuç bu göstergeyle uyumlu CPU kalibrasyonunu tanımlamıyor. |

Her pencere kendi gözlemiyle değerlendirilir. Toparlanma penceresinde kalıcı skor sıfıra inerse gösterge **Baskı belirtisi yok** durumuna döner. Nominal trafikte de baskı teyidi görülebildiği için müşteri etkisi **Uygulama** kartından ve servis kanıtlarından değerlendirilir. Model, genel kalibre CPU kararı ve HTTP kaynak adayı kendi kartlarında okunur. [Eşik ve yeni koşular](../calisma_plani_2026-11-18.md#22-kasım--erken-cpu-belirtisi-ve-teyidin-yeni-koşularda-doğrulanması)

## Kayıtlı demo

ML API açıkken panelde **Sağlıklı pencere**, **Risk · HTTP 503** ve **Eksik çağrı izi** seçenekleriyle 14 Kasım Risk pilotunun örneklerini; **r2 uyarısının nedeni** seçeneğiyle de 15 Kasım sağlıklı kontrol penceresinde `bank-gateway` geçmiş p50 gecikmesinin r2 uyarısını nasıl tetiklediğini açabilirsin. 503 penceresinde zinciri 77 iz destekler. Eksik iz örneğinde aynı pencerenin alarm kartları gösterilir ve Transfer sunucu kayıtları çıkarılmış çevrimdışı HTTP kanıtı kullanılır. Demo seçimi canlı görünümü kapatır. Canlı izlemeye dönmek için kutuyu yeniden işaretle.

Kayıtlı demo, ML API tarafından panelin yanındaki sabit JSON dosyasından sunulur. 503 örneğini göstermek için Docker, izleyici veya yeni trafik gerekmiyor. Açık API eski sürümse [API başlatma rehberindeki](ML_API.md) durdurma ve başlatma komutlarını kullan.

## İzleyiciyi durdurma

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/Stop-LiveMonitor.ps1
```

Durdurucu izleyiciyi ve CPU okuyucusunu kapatır. ML API ve banka servisleri açık kalır. Yeniden başlatma yeni çalışma ve geçmiş oluşturur. Süre bütçesi 1–300 dakika, varsayılan 60. Bütçe sonunda temiz durur. Uyku, önemli saat kayması veya uzun poll boşluğunda gerekçesi durum dosyasına yazılır. Ön planda çalıştırmak için `-Background` verme.

## Veri ve zaman

- Dosyalar başlangıçta sonundan açılır. Yeni tam satırlar okunur, yarım JSON tamamlanana kadar beklenir. Kimlik ve offset dosya döndürmede korunur. Her turda bütün arşiv taranmaz.
- Normalleştirme mevcut ortak veri semantiğini kullanır. Değişmeyen `EventBins` ve `session_windows` ile yedi özellik, 10 saniye pencere ve önceki 60 saniye bağlam korunur.
- Olaylar zamana göre sıralanır. Pencere bitiminden sonra 15 saniye geliş payı beklenir. Gerçek API teslim zamanı ayrıca kaydedilir.
- Kapanmış pencere geç kayıtla yeniden yazılmaz. Geç/çelişen kayıt olayı saklanır, etkilenen gelecek geçmişi belirsiz bırakılır. Gelecek olay yalnız kendi penceresinde kullanılabilir.
- Kaynak kesilmesi/bozuk satır veya süreç nesli değişmesi yeni akış dönemi açar. Farklı süreçlerin geçmişi birleştirilmez.
- CPU iki saniyede bir ayrı, sonlandırılabilir süreçten okunur. Kota değiştirme/arıza verme yok. Eksik sayaç penceresi bilinmeyen kalır.

Yerel Docker HTTP okumasındaki geçici kesilme/eksik yanıt için en fazla üç taze okuma denenir. Başarılı toparlanma olay kaydına yazılır. Üç deneme de başarısızsa veri bilinmeyen kalır. Şema hatası bu tekrar mekanizmasıyla örtülmez. Panelde CPU kaynağının beklediği görünür.

Bellekte gerekli geçmiş ve sınırlı gelecek/tekrar tamponu tutulur. Bekleyen olay sınırı 50.000, tek okuma sınırı dosya başına 8 MiB. Çalışma JSONL çıktısı 128 MiB'yi geçerse veya boş disk 512 MiB altına düşerse durur. Arayüz son 30 özeti ve son tam yanıtı okur.

## Deney ayrımı

Normal toplama/deney kilidi görülürse izleyici durur. API'nin `experiment_active` koruması korunur. Eski araştırma paketinin yanında otomatik puanlama başlatılmaz. [Kayıtlı birleşik teknik pilot](LIVE_VALIDATION.md), yalnız kendi sahibi/API örneği ve ölçüm pencereleriyle eşleşen izinli yoldan çalışır. Pencere/ısınma referansı ve kaynak ölçümü protokole bağlıdır; kontrol ve müdahale aynı izlemeyi kullanır.

| Yer | İçerik |
| --- | --- |
| `GET /monitor/status` | Süreç, heartbeat, akış dönemi ve bağlantı |
| `GET /monitor/recent` | Son tam yanıt, en fazla 30 özet ve varsa son pencerenin `latest.request_json` analiz girdisi |
| `GET /monitor/window/{izleyici}/{dönem}/{bitiş_ns}` | Seçili son pencerenin sonuç, çağrı zinciri ve analiz girdisi |
| `../tmp/ml-live` | Sahiplik, durdurma isteği, önbellek ve günlük |
| `observability/runs/<çalışma>` | Manifest, durum, istek/yanıt ve olay JSONL dosyaları |

Çıkarım çekirdeği hazırlanmış pencere kabul ettiği için API'nin `live_ingestion=false` alanı korunur. Ham okuma ayrı adaptördedir. Bağlantının gerçekten açık olduğu `/monitor/status.active` ile gösterilir. Yanlış API örneği/bayat heartbeat canlı kabul edilmez.

Yanıt kayıtları `source=live_otlp`, akış dönemi, gerçek teslim zamanı, API süresi ve pencere gecikmesini içerir. [Aşama 42 raporu](../canli_telemetri_asama42_2026-11-06.md) test ve kabul kanıtlarını içerir.
