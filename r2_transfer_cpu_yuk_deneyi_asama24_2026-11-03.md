# Aşama 24 · Transfer CPU ve istek hızı

Önceki takip paketindeki iki yanlış alarmın ikisinde de sağlıklı Transfer CPU'su sabit eşiği aşmıştı. Bu deney, Transfer'in anlık CPU üst sınırını gözlenen servis istek hızıyla ilişkilendiren tek bir adayı değerlendirdi. [Protokol](validation/r2-transfer-cpu-20261103/protocol.json) ve [sayısal inceleme](validation/r2-transfer-cpu-20261103/review.json).

Model, iki günlük sağlıklı eğitim verisinden 672 Transfer penceresini kullandı. Süreç grubu medyanlarından yük ve beklenen CPU arasında artan bir doğru hesaplandı. Sağlıklı doğrulamadaki en büyük üst sapma kalibrasyon sınırı oldu. Uygulanan yaklaşık 6,00–8,80 servis isteği/sn aralığında eğitimde 106, doğrulamada 115 pencere vardı. Her rol iki günden yedi ayrı süreç grubu içerdi. Desteklenen hızda eski ve koşullu CPU üst sınırının büyüğü kullanıldı. CPU'nun alt yöndeki kararı, diğer altı özellik ve eksik gözlem davranışı r2 ile aynı kurala bağlı kaldı.

| Arşiv | r2 yanlış alarm | Aday yanlış alarm | Her iki yöntemin arıza alarmı |
| --- | ---: | ---: | ---: |
| Aşama 22, iki sağlam çift | 7/30 | 7/30 | 6/6 |
| Aşama 23, üç takip çifti | 2/45 | 2/45 | 9/9 |

Aday kuralı 86 Transfer penceresinde uygulandı. Sistem ve servis kararları aynı kaldı. İlk alarm süreleri ve karar kapsamı iki arşivde de eşleşti. Adayın kabul ölçütü Aşama 23'te yanlış alarm sayısını azaltmaktı. Bu ölçüt karşılanmadı.

| Aşama 23, Transfer kontrolü | Gözlenen CPU, çekirdek | r2 üst sınırı | Yüke bağlı üst sınır |
| --- | ---: | ---: | ---: |
| Oturum 4, 8,60 istek/sn | 0,11500 | 0,10600 | 0,11187 |
| Oturum 5, 8,00 istek/sn | 0,10799 | 0,10600 | 0,10794 |

İki gözlem de yeni sınırın üzerindeydi. Arşivler daha önce incelenmiş geliştirme kayıtlarıdır. Buradaki arızalar gecikme ve HTTP 503 içerir. CPU baskısı altında duyarlılık ayrı bir deneyle ölçülecek.

İlk yürütme, özgün CPU kuralının iki yönlü olduğunu doğrularken aday hesaplanmadan durdu. Düşük CPU yönünü koruyan sürüm ayrı çıktı klasöründe çalıştırıldı. Altı sentetik karar kontrolü ve tamamlanan çıktı mühürleri geçti.

Sıradaki deney için yönlü r2 referans alınabilir. Eşlenmiş sağlıklı yüksek yük ile kontrollü CPU baskısı altında tespit, yanlış alarm ve kaynak servis sıralaması birlikte ölçülür. Bu, CPU eşiğinde yapılabilecek değişikliklerin kaynak arızasına etkisini de ölçer.
