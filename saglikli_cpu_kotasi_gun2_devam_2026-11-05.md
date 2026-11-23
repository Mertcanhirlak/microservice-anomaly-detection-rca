# İkinci gün toplama kesintisi ve devam

5 Kasım 2026

`20261105T091231Z-healthy-quota-day-2-6bf82c7d` iki oturumu kabul etti. Üçüncü oturumda, Account sabit 8 istek/sn ve 72 saniye ısınma koşulunda dokuz transfer isteği HTTP 504 döndü. İsteklerin yaklaşık beş saniyelik yanıt süreleri uygulamanın bağımlılık çağrısı zaman aşımıyla uyumlu. Hatalar ölçümden önceki 28,6–25,3 saniye aralığında başladı. Sonraki ölçümün p95'i de yaklaşık 1.009 ms oldu.

Saat farkı yaklaşık 0,17 ms, sayaç pencereleri 105/105 kullanılabilir ve telemetri kalite denetimi geçti. CPU kotası geri yüklendi ve veritabanı temizlendi. Bu kayıt servis davranışının kanıtı olarak saklanır ve sağlıklı doğrulama seçkisine girmez.

Kampanyanın yanıt hataları karşısındaki durma davranışı değiştirildi. Sağlıklı kota modunda yalnız HTTP 500/502/503/504 yanıtlarıyla başarısız olmuş bir oturum, tam istek planı, saat/telemetri bütünlüğü, değişmeyen servis süreçleri, CPU geri alma ve veritabanı temizliği doğrulanırsa karantinada saklanır. Sonraki planlı oturuma geçilebilir. Teknik bütünlük sorunu kampanyayı durdurur. İstekler yeniden gönderilmez ve karantinadaki bir oturum başarılı sayılmaz.

Bağlı devam paketi iki kabulü ve üçüncü oturumun başarısız sonucunu taşır. Kalan dokuz oturum 4. oturumdan başlar. Yük, kota, ısınma, tohumlar ve birinci günden sabitlenen eşikler aynı plandadır. Yeni çıktı hazırlığında kabul edilmiş oturumlar kullanılır. Karantinadaki oturumlar toplam plan ve HTTP hata sayılarıyla ayrıca raporlanır. Kabul sayısı ile tamamlanan planlı deneme sayısı ayrı gösterilir.

Gerçek üçüncü kayıt üzerinde karantina uygunluğu yeniden doğrulandı. Yanıt hatasının maskelediği ek bir teknik hata varsa karantina yolunu reddeden testler ve eski CPU davranış testleri geçti. [Devam kanıtı](validation/healthy-quota-20261105/recovery.json). Tamamlanınca, sağlıklı kabul kapsamı ve başarısız denemeleri birlikte raporlayan [ikinci gün değerlendiricisi](validation/healthy-quota-20261104/validate_day2.py) kullanılır.

## 11. oturumdaki ikinci durma

İlk devam paketi 11. oturumda durdu. Account yine sabit 8 istek/sn, 72 saniye ısınma ve 0,380 çekirdek kotasında çalışıyordu. Ölçümün 30–47. saniyelerinde altı transfer isteği yaklaşık 5,03–5,07 saniye bekleyip 504 döndü. Karşılaştırma aralığında 871 kota periyodunun 868'i kısıtlandı. Ölçüm p95'i 1.535 ms oldu. Saat ve sayaç denetimleri ile temizlik geçti.

İlk düzeltme, ısınmadaki yanıt hatası bulunan kaydı kapsıyordu. Ölçümdeki yanıt hatası arşiv kalitesine `healthy_session_contains_failed_requests` eklediğinden aynı karantina yolu bu oturumu reddetti. Bu eksiklik giderildi. Karantina yalnız bu tek kalite hatası ile diğer bütün teknik kontrollerin geçmesi durumunda genişletildi. Gerçek 3. ve 11. kayıtlar ve ek telemetri hatası içeren olumsuz örnek üzerinde davranış doğrulandı.

İkinci devam paketi dokuz kabulü ve iki karantina sonucunu korur. Son planlı 12. oturum yeni süreçlerle çalışır. [Ölçüm yanıt hatası devam kanıtı](validation/healthy-quota-20261105/measurement-response-recovery.json).

Son oturum kabul edildi ve paket 12 planlı denemeyle tamamlandı. [İkinci günün sabit eşikli doğrulama sonucu](saglikli_cpu_kotasi_gun2_sonuclari_asama33_2026-11-05.md).
