# Eşlenmiş CPU kısıtlaması geliştirme paketi

Bu deney, sabit iş yükünde normal servis davranışını kontrollü CPU kısıtlamasıyla karşılaştırır. Her koşulun sağlıklı kontrolüyle arıza oturumu aynı istek planını kullanır. Her yeni çiftin tohumu ve her oturumun uygulama süreçleri ayrıdır. Dört turda vaka sırası karıştırılır, her vakanın kontrol ve arıza sırası dengelenir.

| Hedef | İş yükü | Orta sınır | Güçlü sınır | Tekrar |
| --- | --- | ---: | ---: | ---: |
| Transfer | 10 istek/sn, %80 transfer | 0,095 çekirdek | 0,080 çekirdek | Doz başına 4 çift |
| Account | 8 istek/sn, %60 transfer | 0,380 çekirdek | 0,320 çekirdek | Doz başına 4 çift |

İlk takip kayıtlarında yüksek yazma yükü altında Transfer'in medyan CPU kullanımı yaklaşık 0,086, Account'un 0,233 çekirdekti. Account'un ilk ön koşularında daha sert sınırlar istemci zaman aşımı üretti. Account için daha düşük trafik ve daha yüksek bir CPU sınırı seçildi. Servisler arası sonuçlar kendi yük koşullarıyla birlikte okunur. Teknik kabul, 100 ms periyottaki kısıtlanma sayaçlarının arttığını ayrıca doğrular.

Toplam **16 çift, 32 oturum**. Her oturumda 12 saniye düşük hızlı açılış, 90 saniye normal ısınma, 60 saniye sağlıklı ölçüm, 90 saniye müdahale ve 60 saniye toparlanma bulunur. Kontrol oturumlarında aynı 90 saniyelik karşılaştırma aralığı sağlıklı kalır. Plan 60.480 ölçüm isteği, ısınmayla birlikte 86.592 istek içerir. Ham trafik yaklaşık 2 saat 46 dakika sürer. Yeniden başlatma, arşivleme ve doğrulamayla 3,5–4,5 saat ayır.

## Teknik kabul ve kayıt

- CPU sınırı yalnız o oturumun hedef konteynerine verilir. Başlama, kesin gözlem ve kaldırma zamanları kaydedilir. Bağımsız çalışan yardımcı süreç ana toplayıcı sonlanırsa sınırı geri almaya çalışır. Sınır geri alınmadan veya yerel deney kilidi temizlenmeden yeni trafik başlamaz.
- Sayaçlar Docker motorunun yerel API'sinden okunur. Kısıtlı dönemde en az beş kısıtlanmış periyot ve toplam en az 100.000 mikrosaniye kısıtlanma artışı gerekir. Uygulama ve geri alma zaman sınırı dört saniyedir. Eski iz ve metrik dosyaları her oturumdan önce ayrı saklanır.
- İstek planı, HTTP yanıtları, iz ve metrik bütünlüğü, konteyner yaşam süreleri, veritabanı temizliği ve CPU sınırının geri alınması denetlenir. Kontroller ve ısınma HTTP 200 gerektirir. Arızayla örtüşen veya geri almadan sonraki 10 saniyelik geçişe giren isteklerde belirtilen 5xx yanıtları kaydedilebilir. Gönderici kaybı, bağlantı hatası veya beklenmedik yanıt paketi durdurur.
- Sağlıklı ve arızalı gözlemler geliştirme kapsamındadır. Quota, hedef, süre ve çekirdek sayaçları ayrı kanıt dosyalarında kalır. Puanlama mevcut r2 yönlü modelini kullanır. Arıza başarısı, kesin müdahale aralığına tamamen giren pencerelerde ölçülür. Geçiş ve toparlanma ayrı raporlanır.
- Kaynak servis için karşılaştırma yöntemi, ilk alarmda her servisin r2 puanını kendi eşiğine bölerek sıralar. Beş servis puanı eksiksizse sıra hesaplanır ve eşitlikler ayrı sayılır. Bu bir sıralama referansıdır.

## PowerShell

Mevcut proje klasöründe `scripts/Collect-CpuStudy.ps1` kullanılır. `-Action Start -CheckPath <Transfer-ön-koşusu> -AdditionalCheckPath <Account-ön-koşusu>` iki kabul edilmiş oturumu doğrular, yeni paketi kaydeder ve çalıştırır. Her iki kabul ayrı klasörden gelebilir. İlk teknik hatada kayıt saklanır. Başarılı toplama Parquet, özellik ve model değerlendirmesini otomatik hazırlar.

- `-Action Status -StudyPath <paket>` kabul edilen oturum sayısını gösterir.
- `-Action Stop -StudyPath <paket>` ayrı PowerShell penceresinden çağrılır. Mevcut çift tamamlandıktan sonra durum `paused` olur.
- `-Action Resume -StudyPath <paket>` temiz duraklamadan kaldığı yerden devam eder. Varsayılan zaman bütçesi her çalıştırma için 270 dakikadır. İstersen `-MaxMinutes` ile belirt.
- `-Action Continuation -StudyPath <durmuş-paket>` teknik hata sonrası yeni ve bağlı bir paket hazırlar. Eski paketin başındaki doğrulanmış tam çiftleri devralır. İlk eksik çiftin iki oturumunu da yeni paket çalıştırır. Bağlı pakette her yeni çift başlamadan önce Windows ve Docker saatleri karşılaştırılır. `clock_unstable` temiz duraklama nedenidir.
- `-Action Finish -StudyPath <paket>` tamamlanmış toplamanın hazırlama ve puanlama adımını çalıştırır. `-Action Verify` arşivlerin mühürlerini kontrol eder.
- Beklenmedik kapanmadan sonra `-Action Recover -StudyPath <paket>` yalnız ölü toplayıcı ve yardımcı süreç doğrulandıktan sonra kullanılır. Kilit ve yarım oturum kayıtları teşhis için saklanır.

PowerShell ve Docker açık kaldığı sürece Codex bağımsız kapatılabilir. Ekran kapanabilir. Manuel uyku ve bilgisayarı kapatma için önce temiz duraklama beklenir.

## Doğrulanan ön koşular

3 Kasım 2026'da Transfer için `20261103T121134Z-cpu-check-b5557f6e` paketinin 1. oturumu, Account için `20261103T122158Z-cpu-check-e143338d` paketinin 1. oturumu kabul edildi. Transfer 1.906/1.906, Account 1.526/1.526 HTTP 200 verdi. Kısıtlanan periyotlar sırasıyla 367/367 ve 88/365 oldu. İki CPU sınırı da geri alındı. İki oturumdan çıkarılan 100 servis penceresi puanlamaya uygundu ve müdahale zamanları ayrı etiketlere doğru aktarıldı.

İlk Transfer 0,055 koşusu istek kaybı ve geç geri alma nedeniyle, Account'un 0,210 ve 0,280 koşuları istemci zaman aşımı nedeniyle elendi. Doğrulamada iki kabul edilmiş güçlü doz kullanılır. Orta dozlar, uzun pakette aynı teknik kabul koşullarına tabidir. [Yerel ön koşu kanıtı](../validation/cpu-study-20261103/preflight.json).

## 11. oturumdan sonra devam

3 Kasım 2026'da `20261103T123234Z-cpu-matched-cbdcc758` ilk 10 oturumu tamamladı. 11. oturumda duvar saati monotonik saate göre yaklaşık 2,09 saniye geri kaydı. 53 istek izinde saat sınırı uyuşmazlığı ve ısınmada bir gönderici gecikmesi kaydedildi. CPU sınırı geri alındı, deney veritabanı temizlendi ve kilitler bırakıldı.

`20261103T135030Z-cpu-continuation-44292b0c` ilk 10 doğrulanmış oturumu devraldı. Bu pakete `-Action Resume` verildiğinde 11–12 çiftinden başlayarak kalan 22 oturum çalışır. Eski 11. kayıt teknik kanıt olarak saklanır. Çıktı hazırlanırken ilk 10 ve yeni 22 kayıt tek değerlendirme girdisinde birleşir.

## Tamamlanan paket

4 Kasım 2026'da bağlı paket 32/32 oturum ve 16/16 çiftle tamamlandı. Hazırlanan özellikler ve sabit r2 değerlendirmesi doğrulandı. 86.592 HTTP 200 ve 3.360 tahmin kaydedildi. [Sonuçlar ve çevrimdışı karşılaştırma](../cpu_kisitlama_sonuclari_asama25_26_2026-11-04.md).

## Account sayaç pilotu

`-Action CounterPilot -CheckPath <kabul-edilen-Account-ön-koşusu> -MaxMinutes 55` yeni bir paket açar. Önceki güçlü Account dozu ve aynı 8 istek/sn dengeli iş yüküyle iki eşlenmiş çift, toplam dört oturum çalışır. Yaklaşık 25–35 dakika ayır. İlk aşamada beş servisin sayaçları ve her çift sınırında Windows/Docker saat uyumu doğrulanır. Ham sayaçlar her oturumun `raw/cpu-counter-samples.jsonl` dosyasına, pencere özeti pilot klasöründeki `counter-review.json` dosyasına yazılır.

İşlem bittiğinde PowerShell'deki `Paket:` satırı sonuç klasörünü gösterir. Temiz duraklatma için `-Action Stop -StudyPath <paket>` çalışır ve mevcut çiftin bitmesini bekler. Temiz duraklamadan devam etmek için `-Action Resume -StudyPath <paket> -MaxMinutes 55` kullanılır.

4 Kasım 2026 pilotu 4/4 oturumla tamamlandı. 420 servis penceresinin tümünde kısıtlanma süresi değerlendirilebildi. [Pilot sonucu ve iki kanallı karar karşılaştırması](../account_cpu_sayac_sonuclari_asama28_2026-11-04.md).

## Normal CPU kotası pilotu

`-Action NominalPilot -CheckPath <Account-ön-koşusu> -AdditionalCheckPath <Transfer-ön-koşusu> -MaxMinutes 100` sekiz oturumlu yeni paket açar. Normal kota her iki eşlenmiş oturumda da uygulanır. Müdahale sonunda normal kotaya, ölçüm bitince başlangıç ayarına dönülür. Yaklaşık 50–65 dakika ayır. `Status`, `Stop`, `Resume` ve `Finish` aynı paket yoluyla çalışır. [Pilot tasarımı ve kabul koşulları](../normal_cpu_kotasi_pilotu_asama29_2026-11-04.md).

## Sağlıklı kota toplaması

`-Action HealthyQuota -CollectionDay 1 -MaxMinutes 125` ilk 12 oturumu açar. `-CollectionDay 2 -CalibrationStudyPath <birinci-gün-paketi>` tamamlanmış ilk günden daha sonra yeni doğrulama kaydı açar. Bu modda `Stop` çift yerine tek oturum sınırını bekler. [İki günlük tasarım ve komutlar](../saglikli_cpu_kotasi_toplama_asama31_2026-11-04.md).

Sağlıklı kota modunda, teknik bütünlüğü tam ve güvenli temizliği doğrulanan HTTP 5xx oturumu `quarantined_http_5xx` olarak saklanır ve sonraki planlı oturuma geçilir. `Status` çıktısındaki `attempted` tamamlanan denemeleri, `accepted` sağlıklı kabulü, `quarantined` dışarıda tutulan oturumları gösterir. Hazırlanan sağlıklı veri yalnız kabul edilmiş kayıtları içerir.

## Account kapasite kontrolü

`-Action CapacityCheck -MaxMinutes 110` toplam 10 oturumda 0,60 ve 1,00 çekirdek ile kotasız karşılaştırmayı ölçer. Her koşul için iki bağımsız başlangıç vardır. Sonuç seçimi `capacity-report.json` dosyasına yazılır. `Stop` ve `Resume` tek oturum sınırını kullanır. [Tasarım ve aday seçme koşulları](../account_kapasite_kontrolu_asama34_2026-11-05.md).

## Doğrulanan başlangıçtan arıza karşılaştırması

`-Action StableFaults -CapacityStudyPath <tamamlanan-kapasite-paketi> -MaxMinutes 100` seçilen başlangıç kotası ve ısınmayla dört eşlenmiş çift çalıştırır. Sağlıklı başlangıç, kontrol ve kota geri alma denetimleri uygulanır. [Tasarım ve tam komut](../account_sabit_baslangic_ariza_deneyi_asama35_2026-11-05.md).

`-Action DoseCheck -CapacityStudyPath <kapasite-paketi> -WarmupSeconds 102 -MaxMinutes 50` 0,24 ve 0,20 çekirdek dozlarını iki eşlenmiş çiftte ölçer. `dose-report.json` önceden tanımlı gecikme/hata ölçütleriyle doz seçer. [Pilot tasarımı](../account_sabit_baslangic_sonuclari_asama37_2026-11-06.md).

`-Action ConfirmDose -DoseStudyPath <tamamlanan-doz-pilotu> -MaxMinutes 100` seçilen dozu dört yeni eşlenmiş çiftte, toplam sekiz oturumda doğrular. Pilotun mühürleri ve tahminlerden bağımsız doz seçimi yeniden doğrulanır. Dört çiftin tohumları pilottan ve birbirinden ayrıdır. Her çift içinde istek planı eşittir. İki çift kontrolle, iki çift müdahaleyle başlar. Normal kota ve ısınma pilotla aynıdır. Yeni model veya eşik eğitilmez. Yaklaşık 50–60 dakika ayır. `Stop`, `Resume`, `Status`, `Continuation` ve `Finish` aynı paket yoluyla kullanılabilir. [Doz sonucu ve tam komut](../account_doz_pilotu_sonuclari_asama38_2026-11-06.md).

[Docker CPU sınırları](https://docs.docker.com/engine/containers/resource_constraints) · [Docker Engine sayaç uç noktası](https://docs.docker.com/reference/api/engine/version/v1.51/)
