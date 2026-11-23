# Aşama 43 · Canlı eşlenmiş teknik pilot hazır

6 Kasım 2026

**Durum: paket hazır, ön kontrol geçti; dört oturumluk trafik/arıza çalışması başlatılmadı.** [Çalıştırma rehberi](BankBackend-API/LIVE_VALIDATION.md).

Genel deney kilidini kaldırmadan yalnız kayıtlı oturuma özel canlı analiz yolu eklendi. Protokol özeti, deney sahibi, API kimliği ve pencere referansı/aralığı doğrulanıyor. Hedef/arıza bilgisi model girdisine girmiyor. Kontrol ve müdahale aynı izleyici/okuyucu/API'yi kullanıyor.

Pencere başlangıcı ölçüme, geçmiş 102 sn ısınmaya bağlı. Oturum içinde süreç/kaynak değişirse geçmiş sıfırlanıp sessizce devam edilmiyor. 210 sn ölçümün 21 penceresi 15 sn geliş payıyla kapanıyor. Model, yedi özellik, politikalar, kalibrasyon ve eşikler aynı. Bilimsel hesaplama/enjeksiyon kodları değiştirilmedi; yeni runner mevcut kota lease'ini kullanıyor.

Paket: `BankBackend-API/experiments/studies/20261106T164945Z-live-validation-085711dd`. Account kontrol/müdahale ve Transfer müdahale/kontrol; dört oturum. Normal kotalar 0,600/0,200, müdahale kotaları 0,200/0,080 çekirdek. Her çift aynı istek planını kullanır; iki yeni tohum farklıdır ve eski oturum tohumları dışarıdadır. Hedef başına bir çift olduğundan genelleme/sıra etkisi çıkarımı yapılmaz.

## Doğrulama

| Kontrol | Sonuç |
| --- | --- |
| Canlı akış, taşıma, izin, plan, temizlik testleri | 23 geçti |
| Mevcut API ve çıkarım testleri | 24 geçti |
| Gerçek HTTP izin testi | Kayıtlı pencere kabul; yanlış anahtar/zaman/aralık ve etiketli girdi red |
| Gerçek Docker → kayıtlı oturum → HTTP | Bir pencere, temiz kapanış, 15,37 sn teslim gecikmesi |
| Kısa kontrolde veritabanı sayımları | Önce/sonra aynı |
| Yeni inceleme kodunun ham/golden kontrolü | Eski mühürlü kayıtta 21/21 pencere günlükten ve Collector arşivinden eşleşti |
| Yeni paket ön kontrolü | Yerel Linux/cgroup-v2 Docker, doğru görüntüler, temiz fixture, geri alınmış kotalar, API ve saat geçti |

Bir pencerelik kontrolde uygulama trafiği/arıza üretilmedi; ML kapsamı sıfır ve bu model başarısı testi değil. Eski kaydın 21 pencere kontrolünde günlük tam teslimata göre sentetik oluşturuldu; gerçek geliş gecikmesi diye sunulmuyor. Gerçek sıra yeni pakette kaydedilecek.

## Kabul sınırları

Çift sınırında durdurma, mühürlü temiz durumdan devam, boşta uyuma koruması ve ölü sahip için sınırlı kurtarma var. Başarısız kayıt otomatik tekrarlanmaz. Kota geri alma/fixture temizliği mevcut düzen üzerinden sürer. Normal canlı izleyici bu paket öncesi kapanır.

CPU zamanı/örneklenmiş bellek her iki koşulda ölçülür. İzleyicisiz baz koşul yoktur; nedensel ek yük farkı veya tam başlangıç maliyeti iddia edilmez. Teknik kabul, gerçek geliş günlüğü ve bağımsız ham arşiv eşdeğerliği, en az %95 CPU kapsamı, tek dönem, en fazla 25 sn gecikme ve mevcut veri/kota/temizlik denetimlerine bağlıdır. Alarm başarısı ve kontrol gecikmesi iyi sonuç seçmek için kabul filtresi yapılmadı.

## Kanıt ve sonraki işlem

- [Kısa gerçek bağlantı](validation/ml-live-pilot-20261106/20261106T164541Z-wire-check-8cbe1cca.json).
- [Ham inceleme kontrolü](validation/ml-live-pilot-20261106/offline-review-check.json).
- [Hazırlık kaydı](validation/ml-live-pilot-20261106/readiness.json).
- Protokol, kaynak kopyaları, dört yapılandırma ve SHA256 mühürleri paket klasöründe.

Kullanıcı tek komutu çalıştıracak: yaklaşık 30–45 dakika, çift sınırı bütçesi 60 dakika. Sonunda `review.json` otomatik üretilir. Önce 4 oturum/84 pencerenin teknik kabulü incelenecek; sonra yeni tohumlu bağımsız tekrarlar için performans protokolü hazırlanacak. r2 genelleme/yanlış alarm sınırlamaları açık kalır. Eğitim veya başarı iyileşmesi iddiası yoktur.
