# Aşama 9 — Gecikme ve hata deneylerinin ön kaydı

**Güncel:** Bu ön kayıtla altı test tamamlandı ve donmuş modellerle puanlandı.
Sonuçlar ve sonraki öncelik [aşama 10 raporunda](ariza_test_sonuclari_asama10_2026-10-29.md).
Bu dosya planlama/hazırlık anındaki kararların tarihsel kaydıdır; aynı paket yeniden çalıştırılmaz.

29 Ekim 2026, **planlama/hazırlık anındaki durum:** Planlama, toplu çalıştırıcı ve sonuç işlemcisi tamamlandı; yeni arıza verisi henüz
toplanmadı.** Altı oturumun koşulları, sırası, tohumları, süreleri ve değerlendirme
kuralları yazıldı; mevcut donmuş modellerle uyumu doğrulandı. Bu kayıt bir arıza
başarımı sonucu değildir. Sonraki somut iş bu tek ön kaydı çalıştırıp altı yeni oturumu toplamaktır.

## Karar ve iş yükü

Mevcut iki yöntemin sağlıklı sistemdeki sonuçları biliniyor: IF 0/108, temel
yöntem 16/108 yanlış alarm. Şimdi aynı model/ölçek/eşik/özelliklerle kontrollü
gecikme ve hata yanıtlarını tespit etme davranışını ölçeceğiz.

| Sıra | Müdahale | İstek/sn | Tohum |
|---|---|---:|---:|
| 1 | Hesap iş uçlarına +700 ms | 1 | 2026102921 |
| 2 | Transfer yürütme HTTP 503 | 4 | 2026102922 |
| 3 | Hesap iş uçlarına +700 ms | 10 | 2026102923 |
| 4 | Transfer yürütme HTTP 503 | 1 | 2026102921 |
| 5 | Hesap iş uçlarına +700 ms | 4 | 2026102922 |
| 6 | Transfer yürütme HTTP 503 | 10 | 2026102923 |

Her oturumdan önce beş uygulama yeniden başlar; altı ayrı gerçek süreç grubu
kullanılır. Aynı hızdaki iki müdahale aynı tohum/istek dizisini kullanır.
DB/Redis hacimleri korunur; deney hesapları oturuma özeldir. Aynı host, altyapı
ve zaman sırası etkileri sürer. Hücre başına bir oturum vardır; nihai tekrar
yeterliliği veya bağımsız örnek sayısı iddiası yapılmaz.

Oturum zaman çizelgesi: **90 s ısınma → 60 s sağlıklı ölçüm → 60 s arıza →
120 s toparlanma**. Ölçüm 240 s; karışım önceki gibi %60 transfer/%25 bakiye/
%15 geçmiş. Toplam **7.200 ölçüm isteği**, ısınmayla **9.900 planlı istek** ve
**33 dakika trafik**; yeniden başlatma/hazırlık/aktarımı ek süredir. Bunlar
beklenen plan sayılarıdır; gerçek gönderim ve kalite henüz ölçülmedi.

## Neleri ölçeceğiz?

- İki yöntem için oturum, müdahale ve hız bazında yakalanan, kaçırılan ve karar
  verilemeyen pozitif pencereler; en az bir alarm veren arızalı oturumlar.
- Sağlıklı ön bölümde yanlış alarm, servis/sistem karar kapsamı; ilk alarm ve
  ilk skorlama fırsatının ayrı süreleri.
- Herhangi bir gözlenen servis alarmı sistem alarmıdır; alarm yoksa ancak beş
  servis de skorlanmışsa negatif karar verilir. Eksik veri `null` kalır.
- Arıza sonrası **bütün** pencereler mevcut politikadaki `recovery_unknown`
  rolünde kalır; ikili yanlış alarm/başarı paydasına katılmaz. Toparlanma
  gözlemleri ayrı raporlanır.
- İlk alarm zamanı olay zamanındaki pencere sonudur; çevrimiçi aktarım/işleme
  gecikmesi ölçülmüş sayılmaz. Kaynak servis etiketi kök neden sıralaması
  başarısı veya her servisin kesin normal/anormal etiketi değildir.

Yöntem başına 144 sistem penceresi beklenir: 36 sağlıklı ön bölüm, 36 arızayla
kesişen, 72 toparlanma. Beş servis ve iki yöntemle 1.440 tahmin satırı beklenir;
kaçının skorlanabileceği gözlenecektir. Performans sonucu ne olursa olsun
raporlanır; teknik kabul ile yöntem başarımı ayrıdır.

**Bilinen yöntem sınırı:** Sağlıklı eğitimde hata oranı sabit olduğu için IF bu
sütunu kullanmıyor; temel yöntem sabit ölçek tabanıyla koruyor. Testte IF'ye
sütun ekleme, eşiği değiştirme veya yeniden fit yoktur. Transfer 503'ü bağımlı
servislere gitmeden dönebildiğinden Risk trafiğinin azalması bazı özellikleri
kullanılamaz yapabilir. Karar verilemeyen pencereler gizlenmez.

## Oluşturulan ve doğrulanan dosyalar

- [Makinece okunur tasarım](BankBackend-API/experiments/designs/fault-forward-v1.json)
  ve [ayrıntılı protokol](BankBackend-API/FAULT_TESTS.md).
- `experiments/fault_plan.py` ve `scripts/plan_fault_study.py`: `plan`/`verify`
  komutları. Yeni klasör, altı gerçek Runner config'i, config ve deterministik
  istek planı hash'leri; tasarım ve planlama kodu ZIP'i üretir. Trafik başlatmaz.
- Gerçek ön kayıt: `BankBackend-API/experiments/studies/20261029T125927Z-fault-forward`.
  Durum `planned`, `sessions=[]`, `collection_started=false`,
  `collector_implemented=false`.
- [Plan doğrulama kanıtı](validation/fault-plan/acceptance-20261029-v1.json): geçti.
  Model manifesti/ağırlıkları/eğitim özelliği manifesti, özellik kodu/politikası,
  mevcut değerlendirme kodu, paket/Python ortamı ve eğitimdeki uygulama
  görüntüleri ön kayda bağlandı. Model deserileştirilmedi, test X'i/etiketleri
  okunmadı; fit/kalibrasyon yapılmadı.
- [Ön kayıt arşivi](validation/fault-plan/preregistration-20261029-v1.zip):
  dokuz dosya, ZIP bütünlüğü geçti. `study.json` SHA-256:
  `1cb722d2ddf9a7866df4dfda9c855d85625cc92772a412c2c95de18ad4ab24d6`.
  ZIP SHA-256: `9737d74dbde5b8a32b426aeeb5d44db7db41a649092536431408aae876cb831c`.
- **26 deney/tasarım testi geçti; sekizi yeni.** ML ortamında ve standart
  Python'da ayrı ayrı geçti. Değiştirilmiş rol/config, eksilen oturum,
  değiştirilmiş model, bozuk kaynak ZIP'i, aktif kilit ve tekrar yazma reddi
  sınandı. Planlama sırasında gerçek trafik başlatılmadığı da sınandı.

## Çalıştırma altyapısı tamamlandı

Arızaya özgü `experiments/fault_study.py`, `fault_quality.py` ve
`fault_processing.py`; `scripts/fault_study.py` ve `process_fault_study.py`
eklendi. `preflight/run/verify/recover` yolları hazırdır. İlk ön kayıt
**değiştirilmedi**; ilerleme `collection.json` ve ayrı mühürle saklanacaktır.
Özgün planın `collector_implemented=false` alanı tarihsel kalır; güncel
hazırlık kanıtları `validation/fault-runtime/` altındadır.

- Bütün paket için sahiplik kilidi; başka Runner/başlatma/test/elle arıza
  müdahalelerinin reddi, kesinti sonrası ölü sahip kontrolü ve standart kurtarma.
- Her oturumda beş fresh süreç, aynı eğitim görüntüleri; eğitim/doğrulama ve
  önceki sağlıklı test süreçleri ve yakalama zamanlarıyla ayrım.
- Beklenen 200/503 kodları, arıza sınırındaki isteklerin gerçek zamanları,
  iç aralıktaki hatalı başarılı transferler, istek kaybı/tekrarı, transport
  hatası, receipt lease/servis/uygulama zamanı ve hit sayısı kontrolü.
- İlk teknik hatada durma; başarısız/kısmi paketin işleme öncesi reddi.
  Altı oturumdan sonra yalnız yeni Bank/test verileriyle ayrı çıktı üretimi.
- Kararsızlıkları koruyan yöntem/müdahale/hız/oturum özetleri; alarm
  başarımından bağımsız teknik kabul, kaynak ZIP'leri ve işleme deneme kaydı.

**106 Python testi geçti:** 45 deney, 24 model/işlemci, 37 veri. Deney testleri
standart Python'da da geçti. Sentetik testlerde altı oturumun sırası, ilk
teknik hatada durma, bozuk/eksik mühür, yeniden mühürlense de eski süreç
kullanımı, canlı sahipten kurtarmanın reddi ve kesinti kurtarma sınandı.
İşlemcinin bütün kararları `null` olan bir modelde bile teknik kabulü
başarım kararıyla karıştırmadığı, model dosyasını koruduğu ve yanlış rolü
skorlamadan reddettiği kontrol edildi. Bunlar gerçek arıza sonuçları değildir.

Docker kapalı bulundu; kullanıcı hesabındaki kurulum arka planda açıldı,
`Start-Microservices.ps1 -NoBuild` ile mevcut görüntüler kullanıldı.
[Canlı ön kontrol](validation/fault-runtime/live-readiness-20261029-v1.json)
geçti: eğitim görüntüleri aynı; 3 hesap/1 seed hareketi/0 makbuz/0 outbox,
3 aktif müşteri, 0 risk alarmı/işlenmiş olay. Önceki 10 donmuş model ve
1.080 sağlıklı tahminin hash kontrolleri de geçti. .NET/gerçek HTTP regresyon
paketi bu Python/araç değişikliği için yeniden çalıştırılmadı; arıza deneyi
başlatılmadı, uygulama görüntüleri yeniden derlenmedi.

Toplu [hazır olma kaydı](validation/fault-runtime/acceptance-20261029-v1.json)
bu kontrolleri, test sayılarıyla birlikte mevcut kaynakların ve önceki model
paketlerinin hash'lerine bağlar. Yanındaki `.sources.zip` kod/test/rehber
kopyasını korur. Bu kayıt modelin arıza yakalama başarısı anlamına gelmez.

## Arşiv: toplama öncesinde izlenen sıra — tamamlandı

1. [FAULT_TESTS.md](BankBackend-API/FAULT_TESTS.md) içindeki `preflight --live`
   ile ortamı yeniden kontrol et; yeni plan oluşturma. Başlatma komutu ayrı
   `scripts/fault_study.py run` yoludur; mevcut sağlıklı batch kullanılmaz.
2. Bu **tek ön kayıt** üzerinden altı oturumu
   topla. Ölçüm sırasında kod değişikliği/test/derleme/analiz yapılmasın.
   Donmuş uygulama görüntüleri korunacak; yeni test süreçleri geçmiş
   eğitim/doğrulama ve sağlıklı test süreçlerinden ayrılacak.
3. Yalnız bu yeni çalışma için ayrı ortak veri/özellik/değerlendirme üret;
   mevcut `evaluate --test-features` yoluyla donmuş iki yöntemi çalıştır.
   Etiketler tahminden sonra katılsın, model dosyaları değişmesin. Gerçek
   sonuçları bu raporun devamında veya yeni tarihli sonuç raporunda kaydet.

Bu adımda kullanıcıdan veri hazırlama veya manuel arıza üretme gerekmiyor.
Toplama sırasında bilgisayarda ağır işlemlerden kaçınmak ve sonrasında
bulguları birlikte yorumlamak öğrencinin katkısı olacaktır.

Kaynak baskısı, gerçek bağımlılık arızaları, kaynak servis sıralaması, eksik
telemetri ve ek tekrarlar ana kapsamda kalır. Bu plan adımında yeni arıza
başarımı hesaplanmadı; mevcut sağlıklı testler tekrar toplanmadı.
