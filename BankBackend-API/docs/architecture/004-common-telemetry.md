# Karar 004 — Ortak okuma, başlangıç kapasitesi ve veri bölmeleri

28 Ekim 2026. Mevcut beş servis korunur. Karar 003'teki deney motorunun üzerine veri okuyucusu eklenir; özgün araştırma kapsamı azaltılmaz.

## Karar ve sınırı

Ortak okuyucu ham Bank/OTLP ve RCAEval dosyalarına farklı adaptörlerle erişir. Çıktı Parquet'tir; her kaynağın kimliği, zaman hassasiyeti, ölçüm tipi ve eksikliği korunur. Aynı sütun isimlerini kullanmak iki sistemin metriklerinin aynı fiziksel anlamı taşıdığı anlamına gelmez. Kaynakta açıklanmayan birim/protokol/kind/sampling bilgileri null veya açıkça bilinmiyor olarak kalır. Birimler tahmin edilmez; aynı model sistemler arasında aktarılmış sayılmaz.

PyArrow 26.0.0 veri katmanının ayrı bağımlılığıdır; uygulama ve standart kütüphaneli deney üretici bu pakete bağlı değildir. Var olan araştırma kurulumu yeniden kullanılır. Span yazımı küçük batch'lerle, parent çözümü disk indeksli yapılır. Ham dosyalar değiştirilmez. Başarısız çıktı yeniden kullanılıp üstüne yazılmaz; yeni dizinde tekrar denenir. Ağdan yeni test telemetrisi indirilmez.

## Veri ve değerlendirme ayrımı

Önce oturumlar ve çakışan zaman grupları ayrılır, sonra pencereler üretilecektir. RE2-OB tekrar 1/2/3 rolleri sabittir; çakışan bir grupta rol uyuşmazsa grup karantinaya alınır. RE2-TT dış değerlendirme protokolü ayrıca netleştirilir. Diğer aileler şekil/kalite incelemesinde kalır. İndeksteki 735 kayıt ile yereldeki altı vaka farklı büyüklüklerdir. Kalite bulgularından tam kümede başarı sonucu çıkarılmaz.

Kapasite pilotu 1/4/10/20 istek/saniye, 30 saniye ölçüm ve önceden yazılmış 1 saniye istemci p95 sınırı kullanır. Kalite bozukluğu veya sınır aşımında yükseltme durur. Doğrulanan en yüksek hızın en fazla yarısıyla ve daha düşük iki gözlenmiş hızla 180 saniyelik ilk sağlıklı oturumlar oluşturulur. Bu etiketler seçilen işletim aralığıdır; doygunluk, donanımın mutlak kapasitesi veya nihai düşük/orta/yüksek tanımı değildir. Sonuçların bağımsız tekrarlarla ve daha uzun süreyle doğrulanması gerekecek.

Yeni sağlıklı kayıtlar yalnız `train_candidate` rolündedir; doğrulama/test için daha sonra yeni oturumlar üretilecektir. Kalibrasyon ve önceki kısa pilotlar geliştirme verisidir. Bu aşamada model yoktur; ilk sağlıklı batch nihai eğitim yeterliliğini garanti etmez. Özellik, ölçek, eşik ve yöntem seçimi tamamlanmadan test rolleriyle oynanmaz.

Etiketler ve gözlenen kullanıcı etkisi ayrı tutulur. Enjeksiyon bitişi bilinmeyen RCAEval vakasında kayıt sonu arıza bitişi olarak doldurulmaz. Scope/instance/counter başlangıcı ve histogram sınırları fark alma sırasında korunmalıdır. 1.0.0 Bank histogramlarını 1.1.0 ile tek kümülatif dağılım gibi birleştirmek doğru değildir.

## Graf ve özellikler

Gözlenen parent kimliği tek bir servisi göstermiyorsa kenar oluşturulmaz. Çözülemeyen referanslar ve korunan tekrarlar raporlanır. Mevcut tüm spanlarla üretilen `topology.json` inceleme içindir; eksik veri deneyine tam graf verilmez. Eğitimdeki sağlıklı graf ile test anında mevcut kayıtlarla üretilen graf ayrı seçenekler olacaktır.

Henüz `features.parquet` veya otomatik model girdisi üretilmez. Sonraki özellik üretici bir izin listesiyle sayısal davranışları seçmelidir. Oturum/vaka/trace kimliği, yol, arıza zamanı/servisi ve etiketi açığa çıkaran yapılandırma alanları özellik olmaz. Trafik yalnız gözlenen istek yoğunluğundan veya açıkça belirtilmiş bir deney varsayımıyla kullanılacaktır; gerçek sistemin yük üretici planını bildiği varsayılmaz.

## Ölçüm iyileştirmesi

`bank.request.duration` saniye kaydediyordu. SDK'nın varsayılan histogram sınırları saniye altı gecikmeler için kaba kaldığından saniye birimine uygun 0.005–10 saniye aralıklarıyla view eklendi. `Bank.Service` Meter sürümü 1.1.0; çalışan görüntü kimliği/source hash de yeni oturumlarda saklanır. Eski kayıtlar korunur; istemci sürelerinden hesaplanan önceki p95 değerleri değiştirilmez.

Kullanım ve dayanak bağlantıları: [DATA.md](../../DATA.md). Kaynak baskısı, gerçek bağımlılık arızası, eksik telemetri, tam bağımsız tekrar matrisi, model ve teşhis ekranı sonraki aşamalarda korunur.
