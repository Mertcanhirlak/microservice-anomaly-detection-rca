# r2 eşlenmiş kontrol ve arıza pilotu

3 Kasım 2026 koşusunda 5/6 oturum teknik kabul aldı. Son arıza oturumu iz arşivi nedeniyle reddedildi. İki sağlam çift ayrı bir geliştirme çıktısında değerlendirildi. [Aşama 22 raporu](../eslenmis_ariza_pilotu_asama22_2026-11-03.md).

Pilot, iki günlük sağlıklı veriyle eğitilen `20261102-v2-two-day-r2` paketini üç trafik koşulunda değerlendirir. Her koşul için bir sağlıklı kontrol ve bir arızalı oturum vardır.

| Trafik | İşlem karışımı | Arıza |
| --- | --- | --- |
| 10 istek/sn | Dengeli | Account servisinde 250 ms gecikme |
| 10 istek/sn | Yazma ağırlıklı | Transfer servisinde HTTP 503 |
| 4 istek/sn | Yazma ağırlıklı | Transfer servisinde 700 ms gecikme |

Bir çiftte iki oturum aynı istek planını kullanır. Beş uygulama servisi her oturum için yeniden başlar. Her oturumda 90 saniye ısınma ve 120 saniye ölçüm vardır. Arıza oturumunda ölçümün 30–60. saniyeleri arasında arıza uygulanır. Son 60 saniye toparlanma olarak ayrı tutulur. Pilotun trafik süresi toplam 21 dakikadır.

`scripts/matched_pilot.py plan` tasarımı ve model dosyalarının özetlerini kaydeder. `run --pilot <klasör>` oturumları başlatır. `status` kabul edilen oturumları gösterir. `stop` talebi çalışmayı mevcut çift bittiğinde duraklatır. Aynı klasörle `run` temiz bir duraklamayı sürdürür. Teknik hata durumunda kayıt ve hata nedeni korunur. `verify`, `prepare` ve `score --output <yeni-klasör>` adımları toplama tamamlanınca çalıştırılır.

Sonuçlar geliştirme verisi olarak kullanılır. Dört yöntemin kararları etiketler okunmadan kaydedilir. Sağlıklı alarm, arıza tespiti, kararsız pencere ve toparlanma ayrı değerlendirilir. Model ve eşikler bu pilot boyunca sabittir. Her senaryonun bir çifti olduğu için sonuçlar sonraki tekrarlı deneyin tasarımına temel oluşturur.
