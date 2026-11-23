# Aşama 45 · Canlı tekrarlar ve eksik telemetri

8 Kasım 2026

A ve B paketleri dörder ana oturumla tamamlandı. B’nin mühürleri, dört hazırlık kaydı ve 84 penceresi ham arşivden yeniden doğrulandı. B’nin kullandığı kısa kontrol A’dan devralınmıştı. Birleşik hesap her paketin dört ana oturumunu kapsıyor. Veritabanı başlangıç durumunda, CPU kotaları geri alınmış ve kilitler kapalı. [B değerlendirmesi](validation/ml-live-performance-20261108/package-b-evaluation.json).

Sekiz ana oturumda 21.645 istek HTTP 200, üç istek HTTP 504 döndü. 504’ler B’nin Account müdahalesi sırasında gerçekleşti ve kayıtlı teknik kabulden geçti. 168 ana pencere 108 sağlıklı, 32 tam müdahale, sekiz sınır ve 20 toparlanma penceresine ayrıldı. Müdahale etiketleri gerçek kota başlangıç ve bitiş kayıtlarından geldi. [Birleşik sonuç ve pencere kayıtları](validation/ml-live-performance-20261108/combined-evaluation.json).

| Çift | Kontrol p95 | Müdahale p95 | Kayıtlı uygulama etkisi |
| --- | ---: | ---: | --- |
| A · Account | 64,9 ms | 81,8 ms | Ölçüt altında |
| A · Transfer | 65,1 ms | 150,6 ms | Ölçüt altında |
| B · Account | 112,3 ms | 1.349,4 ms | Ölçütü geçti |
| B · Transfer | 109,1 ms | 1.083,5 ms | Ölçütü geçti |

Her hedefte aynı kota kullanılırken etki tekrarlar arasında değişti. Dört çift de değerlendirmeye girdi.

| Sinyal | Yakalanan müdahale | Tam müdahale alarmı | Sağlıklı alarm / karar | İlk alarmda doğru kaynak |
| --- | ---: | ---: | ---: | ---: |
| r2 | 2/4 | 16/32 | 0/108 | — |
| Uygulama | 3/4 | 15/32 | 0/108 | — |
| Kalibre CPU | 3/4 | 22/32 | 0/107 | 3/3 |
| Uygulama ve CPU | 3/4 | 15/32 | 0/108 | 3/3 |
| r2 ve CPU | 2/4 | 16/32 | 0/108 | 2/2 |

Kalibre CPU bir sağlıklı pencerede kararsız kaldı. r2’nin toparlanma bölümündeki altı alarmı ayrı tutuldu. B’de iki müdahalede de ilk tam alarm yaklaşık 34,5 saniyede teslim edildi. Kaynak doğruluğu yalnız kaynak çıktısı olan sinyallerin ilk tam müdahale alarmında ölçüldü.

## Eksik telemetri deneyi

Donmuş çıkarım 168 kayıtlı girdinin canlı yanıtlarını yeniden üretti. Aynı girdiler Docker CPU sayaçlarının tamamı, Account’un tüm girdi satırı ve Transfer’in tüm girdi satırı ayrı ayrı çıkarılarak çevrimdışı çalıştırıldı. Her maske bütün oturumlara uygulandı. Toplam 672 pencere yanıtı incelendi. [Tekrar üretim betiği](BankBackend-API/scripts/evaluate_live_repeats.py).

- Docker sayaçları çıkarıldığında 168 pencerenin tamamında uygulama ve r2 kararları aynı kaldı. Kalibre CPU kararsız kaldı ve kaynak adayı üretilmedi.
- Account veya Transfer’in tüm girdisi çıkarıldığında 108 sağlıklı pencerenin tamamı kararsız kaldı. Gözlenebilen servislerdeki pozitif uygulama alarmları üç müdahaleyi yakalamaya devam etti. Her iki kayıp senaryosunda da kaynak adayı verilmedi.

Bu geliştirme ölçümü bir makinedeki dört eşlenmiş çifti ve kayıtlı girdilere uygulanan çevrimdışı eksiltmeleri kapsıyor. Sıradaki adım, kaynak adayı üretilemeyen bu pencerelerde gözlenebilen servis bağımlılıklarını ve alarm zamanını kullanarak ayrı bir kaynak sıralaması geliştirmek. Karşılaştırmada mevcut CPU adayı, iz sıralaması ve kararsızlık ayrı raporlanacak.
