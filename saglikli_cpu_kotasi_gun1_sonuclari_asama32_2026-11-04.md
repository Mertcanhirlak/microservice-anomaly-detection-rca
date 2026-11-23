# Aşama 32 · Sağlıklı kota birinci gün incelemesi

4 Kasım 2026

`20261104T143233Z-healthy-quota-continuation-e90fe1b7` paketinde 12/12 oturum kabul edildi. İlk yedi oturum aynen devralındı ve yeni 8. oturum kabul edildi. Önceki 8. deneme tek bir ısınma HTTP 504'ü nedeniyle ayrı saklandı. Mühür, hazırlanmış Parquet, sayaç özeti ve donmuş r2 değerlendirmesi doğrulandı.

20.400 ölçüm isteği ve ısınma dahil 27.072 istek HTTP 200 döndü. Beş servisten 6.300 ham sayaç noktası hatasız okundu. 1.260/1.260 servis penceresi kullanılabildi.

## Account'ta iki yüksek gecikme kaydı

| Oturum | İş yükü ve ısınma | Ölçüm istemci p95 |
| --- | --- | ---: |
| 4 | Sabit 8 istek/sn, 72 saniye ısınma | 361,3 ms |
| 8 | Sabit 8 istek/sn, 72 saniye ısınma | 266,3 ms |

İki oturumda da ilk 60 saniyede uzayan gecikme ve yüksek CPU kısıtlanması birlikte görüldü. 4. oturumun 120–150 saniye aralığında ayrı bir gecikme sıçraması da vardı. Kayıtlar geçerli trafik ve telemetri içeriyor. Kalibrasyon için önceden yazılan 250 ms inceleme sınırını aştıkları için eşik seçimine alınmadı ve zor sağlıklı örnekler olarak ayrı raporlandı. Bu ayrım Account sabit 8 istek/sn ve 72 saniye ısınma hücresini kalibrasyon dışında bırakıyor.

Sabit r2, 252 sağlıklı sistem penceresinde 78 alarm verdi. Önceki sağlıklı doğrulama eşiklerini kullanan p95/hata kuralı 26 alarm verdi. Bunların 21'i ilk dakika içindeydi. Bu sayılar aynı günün betimleyici sonuçlarıdır.

## İkinci gün için sabitlenen karşılaştırma

Sayaç adayı, birinci günün gecikme incelemesini geçen 10 oturumunda her servis için ayrı hesaplandı. Puan iki ardışık 10 saniyelik penceredeki kısıtlanma hızı değerlerinin küçüğüdür. İlk 60 saniye ve sonraki pencereler ayrı ele alınır. Eşik, kendi bölümünde sağlıklı kayıtlarda gözlenen en yüksek puandır. Bu süre ayrımı birinci gün bulgularından seçildi ve sonraki gün ölçümüne kadar sabit. Ölçüm başlangıcında ve iki bölüm arasındaki sınırda ardışıklık yeniden başlar.

Birinci gün üzerinde sayaç adayı dört alarm verdi ve 21 pencereyi kararsız bıraktı. Dört alarmın tamamı 4. oturumdaydı. Account başlangıç eşiği, kalibrasyonda kalan sağlıklı örneklerde de yüksek kısıtlanma görüldüğü için yüksek kaldı. İkinci gün yalnız sağlıklı olduğundan negatif alarm ve karar kapsamı ölçülecek. Arıza tespiti ve kök neden sırası ayrı yeni müdahale oturumlarında değerlendirilecek.

Adayın eşikleri ve p95/hata referansı ikinci gün boyunca sabittir. Eksik kalibrasyon hücresi ayrı raporlanır. İlk günün tamamlanmasından sonraki İstanbul takvim gününde 12 yeni oturum, aynı tasarımla ve başka tohumlarla çalıştırılır. [Birinci günün mühürlü kalibrasyon çıktısı](validation/healthy-quota-20261104/day1-calibration.json) · [İkinci gün değerlendirme betiği](validation/healthy-quota-20261104/calibrate.py).
