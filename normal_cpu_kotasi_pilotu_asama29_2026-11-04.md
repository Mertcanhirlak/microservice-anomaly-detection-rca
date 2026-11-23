# Aşama 29 · Normal CPU kotası altında eşlenmiş pilot

4 Kasım 2026

Amaç, sağlıklı bir serviste olağan kota kısıtlanması ile sonradan eklenen CPU baskısını ayırmayı sınamak. Pilot geliştirme kapsamındadır.

| Servis | Normal kota | Müdahale kotası | Sabit trafik | Değişken trafik |
| --- | ---: | ---: | ---: | ---: |
| Account | 0,380 çekirdek | 0,320 çekirdek | 8 istek/sn | 6–8 istek/sn |
| Transfer | 0,120 çekirdek | 0,080 çekirdek | 10 istek/sn | 6–10 istek/sn |

Her satırda bir sabit trafik çifti ve bir değişken trafik çifti vardır. Bir çift aynı tohum, işlem karışımı, istek planı ve normal kotayla başlar. İki koşul için ayrı taze servis süreçleri açılır. Sabit ve değişken çiftte kontrol ile müdahalenin sırası ters çevrilir. Değişken yük 30 saniyelik bölümlerde değişir ve yüksek hızları daha önce teknik olarak kabul edilen seviyelerde tutar.

Sekiz oturumun her biri 12 saniye düşük hızlı açılış, 90 saniye ısınma ve 210 saniye ölçüm içerir. Normal kota ana ısınma başlamadan doğrulanır. Müdahale yalnız 60–150. ölçüm saniyeleri arasındadır. Toparlanma normal kotada ölçülür. Oturum bittikten sonra başlangıçtaki kotasız durum geri yüklenir. Her iki geçiş kaydedilir. Beş servisin sayaçları kontrol ve müdahale boyunca aynı şekilde okunur.

## Sağlıklı kontrol ve kabul

Sağlıklı kontrollerde istek kaybı ve HTTP hatası kabul edilmez. Hesap için 250 ms ve Transfer için 600 ms bütün ölçüm istemci p95 sınırları, önceki kontrollerden hareketle pilot için önceden seçildi. Bunlar toplama kabul sınırlarıdır. Uygulama anomali modelinin eşikleri ayrı kalır. Sayaç artışı kontrolün kabul ölçütü değildir.

Teknik kalite, istek planı, iz ve metrik bütünlüğü, saatler, konteyner yaşam döngüsü, kota geri alma, veritabanı temizliği ve servis başına sayaç pencere kapsamıyla denetlenir. Kısmi veya başarısız denemeler inceleme için saklanır. Önceki dondurulmuş model, veri ve sonuçlar yeniden kullanılabilir durumda kalır.

İki gerçek Docker ön provasında normal kota, düşük kota, normal kotaya dönüş ve deney öncesi ayara dönüş doğrulandı. Bu provalar istek trafiği üretmedi. [Ön prova kanıtı](validation/nominal-cpu-pilot-20261104/preflight.json).

## Kullanım ve sonuç

`Collect-CpuStudy.ps1 -Action NominalPilot` önceki iki kabul edilmiş CPU ön koşusunun klasörlerini alır. Docker ve PowerShell açıkken sekiz oturum yaklaşık 50–65 dakika sürer. Sonuç yolu PowerShell'deki `Paket:` satırında görünür. `counter-review.json` ve sabit r2 değerlendirmesi otomatik hazırlanır. Çift sınırında temiz duraklatma ve devam için önceki `Stop` ve `Resume` işlemleri kullanılır. [Toplama kılavuzu](BankBackend-API/CPU_STUDY.md).

Analizde önce kontrollerdeki olağan kısıtlanma incelenir. Sabit trafikteki sağlıklı kayıt, kaynak baskısı eşiğini denemek için kullanılabilir. Değişken trafik çiftleri aynı eşikle ayrı değerlendirilir. Önceki iki pencere kuralı ve p95/hata sinyali de raporda yer alır. Hedef servis ve müdahale saatleri yalnız değerlendirmede kullanılır. Dörder kontrol ve müdahale oturumu bu ayrımı araştırmak içindir. Nihai performans daha sonra yeni bir testte ölçülecek.

## İlk koşu ve bağlı devam

`20261104T112149Z-cpu-nominal-pilot-f84dde92` ilk Account çiftini kabul etti. İki oturumdaki 4.812 istek HTTP 200 döndü. Üçüncü oturumda Transfer müdahalesi bitip normal kotaya dönüş başlarken yerel Docker sayaç okuması hata verdi. Sonraki trafik ve sayaç kaydı tamamlanmadı. Kısmi oturum değerlendirme dışında saklanır. Veritabanı temizlendi, iki deney kilidi bırakıldı ve her iki serviste kotasız başlangıç durumu çekirdekten doğrulandı.

Transfer'in eski 0,120 normal kotasında müdahaleden önceki 60 saniyede istemci p95'i 711,7 ms idi. Ön gözlemde 1.549 kota periyodunun 1.543'ü kısıtlanmıştı. Sağlıklı karşılaştırma için Transfer'in normal kotası 0,200 çekirdeğe çıkarıldı. Müdahale kotası 0,080, Account ayarları ve istek planları aynı. Yerel Docker okuma hataları için sınırlı tekrar ve daha ayrıntılı hata kaydı eklendi.

`20261104T120209Z-cpu-continuation-525d1680` ilk iki kabulü aynen taşır. `Resume` bu paketi 3. oturumdan başlatır. Kalan altı oturum yaklaşık 40–50 dakika sürer. Yeni Transfer kotasının trafik altında sağlıklı kontrol koşulunu sağlayıp sağlamadığı devam paketinde ölçülür. [Devam paketi kanıtı](validation/nominal-cpu-pilot-20261104/continuation.json).

Devam paketi 8/8 oturumla tamamlandı. [Doğrulama ve karşılaştırma](normal_cpu_kotasi_sonuclari_asama30_2026-11-04.md).
