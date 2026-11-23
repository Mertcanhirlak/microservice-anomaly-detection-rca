# İkinci gün öncesi kontrol — 2 Kasım 2026

Önceki paketin 17. oturumda durma nedeni bilgisayar veya servis kesintisi
değil, kalite denetimindeki yanlış dış trafik alarmıdır. Aşama 18'de uygulanmış
düzeltme güncel kodda bulunuyor; aynı ham kayıt üzerinde yeniden doğrulandı.
Bu kontrolde ölçüm kaynaklarını değiştirmek gerekmedi.

## Ham kayıtla doğrulama

Eski kayıt:
`BankBackend-API/experiments/runs/20261101T111106Z-balanced-017-fresh-3e86dd57`.

Son ısınma isteği, sıra 899, HTTP 200 döndü. İstek/yanıt iz kimliği ve HTTP
girişinin ebeveyn kimliği eşleşiyor. HTTP girişi ölçüm başlangıcından 6,859 ms
önce, proxy alt spanı 0,735 ms sonra. Eski algoritmanın proxy spanını giriş
yerine seçmesi ve ısınma izlerini beklenenler dışında bırakması yeniden
uygulandığında aynı tek yanlış alarm oluştu.

Güncel `experiments/archive.py` ile aynı ham kaydın kalite sonucu başarılı:
3.000 ölçüm isteğinin tamamı HTTP 200, gönderici kaybı ve bilinmeyen trafik
yok. Gerçek bilinmeyen istekleri reddetme ve gönderilmeyen isteğe muafiyet
vermeme davranışı testlerle korunuyor. Oturum sayacında 17'ye özel sınır yok.

Eski başarısız kayıt yeniden mühürlenmedi veya eğitim verisine alınmadı.
Onun yarım kalan süreç grubu önceki sekiz oturumluk ayrı paketle tamamlanmıştı.

## Kontroller

- Isınma sınırı, iz sırası, gerçek dış trafik, kayıp istek, süreç grupları,
  duraklatma/devam, tamamlama ve Windows başlatıcısını kapsayan **37 test geçti**;
  hata, başarısızlık veya atlanan test yok.
- İkinci gün çalıştırıcısı **sahte ortamda 24/24** tamamlandı. Gerçek trafik,
  Docker veya veri toplama başlatılmadı; bu sonuç ikinci gün verisi değildir.
- Güncel ölçüm kaynaklarının bütün dosya hashleri, sekiz gerçek oturumu
  başarıyla tamamlayan Aşama 19 paketiyle aynı. Kaynak parmak izi:
  `4333c3815f8289fc0ceaace1cef783c02543f2da05982e21ac0f2af57901f986`.
- Önceki kampanya ve oturumlara ait **150 kanıt dosyası değişmedi**.
  Gerçek tamamlama paketinin durumu hâlâ 8/8 başarılı.
- Kontrol öncesinde aktif toplayıcı ve deney kilidi yoktu; Docker motoru kapalıydı.
  Hazır başlatıcı gerektiğinde Docker Desktop'ı açıp mevcut görüntülerle devam eder.

## Sıradaki çalışma

[Toplama rehberindeki](BankBackend-API/BALANCED_DATA_COLLECTION.md)
`-CollectionDay 2` komutu geçerli. Birinci günün tamamlanmış 24 kaydını veya
eski başarısız paketi yeniden çalıştırmayın. Yeni paket farklı gerçek tarihte
24 oturum toplar; terminal ve Docker açık kalmalıdır. Başka bir teknik hata
oluşursa kayıtlar korunur ve neden incelenir; kalite kontrolü kapatılmaz.

Kanıtlar: [verification.json](validation/balanced-boundary-recheck-20261102/verification.json),
[tests.log](validation/balanced-boundary-recheck-20261102/tests.log),
[simulation.log](validation/balanced-boundary-recheck-20261102/simulation.log).
