# Aşama 14: V2 geliştirme protokolü hazır

31 Ekim 2026. İlk V2 denemesi, aday modeller eğitilip puanlanmadan
`20261031-r1` revizyonuyla kaydedildi. Bu bir geliştirme planıdır; V2 modeli
henüz uygulanmadı/eğitilmedi ve nihai model dondurulmadı. Veri ve eski V1
sonuçları daha önce açıldığından kör ön kayıt iddiası yoktur.

Ana çalışma belgesi [V2_DEVELOPMENT.md](BankBackend-API/V2_DEVELOPMENT.md),
makine tarafından okunacak tanım
[v2_development.json](BankBackend-API/ml_models/v2_development.json).

## Kararlar

- Aşama 13'teki 15 kabul edilmiş oturum kullanılır; 16 dışarıda kalır.
- Eğitim 6/8/15, kalibrasyon 1/2/5/7, geliştirme dört tam kontrol/arıza çiftidir.
- İlk iterasyonda yedi özellik, 10 saniye pencere ve önceki 60 saniye aynı kalır.
- İki mevcut yöntemin yeni verideki referansı ve iki aday karşılaştırılır:
  yönlü dayanıklı sapma; Isolation Forest + ayrı güncel gecikme/hata kontrolleri.
- Bütün merkez/ölçekler yalnız aynı sağlıklı eğitim anahtarlarından öğrenilir;
  eşikler yalnız sağlıklı doğrulamadan alınır. Eksik değerler doldurulmaz.
- Birleşik yöntem kullanılabilir başlıklardan alarm üretebilir; eksik bir
  başlığın susması otomatik sağlıklı kararına dönüşmez.
- Adaylar, geliştirmede en çok %5 yanlış alarm ve hem negatif/pozitif
  pencerelerde en az %90 karar kapsamı mühendislik hedefleriyle karşılaştırılır.
  Bütün sonuçlar raporlanır. Hiçbiri geçmezse kazanan ilan edilmez.
- V1 korunur. Nihai V2 dondurmadan önce eksik 1/sn sağlıklı eğitim ve bağımsız
  tekrarlar tamamlanır; eğitim verisi değişirse yeni sürümde yeniden kalibrasyon
  yapılır. Yeni kör testler final dondurma sonrasında toplanır.

## Girdi hazırlığı kontrolü

Hazırlanmış seçki ve özellik bütünlüğü tekrar doğrulandı. Güvenli yükleyiciyle
her servisin gerçek eğitim ve doğrulama anahtarları/sayısal girdileri hash'lendi:

| Servis | Fit satırı | Tam vektör doğrulama | Güncel gecikme/hata kontrolü doğrulama |
|---|---:|---:|---:|
| Account | 87 | 120 | 120 |
| Customer | 87 | 120 | 120 |
| Gateway | 87 | 120 | 120 |
| Risk | 78 | 111 | 119 |
| Transfer | 78 | 111 | 119 |

Kontrol başlıklarının parametreleri de aynı tam eğitim satırlarından
öğrenilecek; güncel değeri geçerli ek doğrulama pencereleri yalnız bu
başlıkların kalibrasyonunda kullanılabilir. Gerçek skor/merkez/eşik hesaplanmadı.
Başlangıç geliştirmesi için veri hazır; nihai model dondurması için hazır değil.
Önceki V1'in 13 model/değerlendirme dosyası ve aşama 13 kanıt ZIP'i aynı.
Deney kilidi yok; yeni trafik veya uzun veri toplama başlatılmadı.

Kanıtlar:

- [Kayıt ve girdi hazırlığı](validation/v2-development-protocol/20261031-r1/registration.json)
- [Plan ve inceleme kodu anlık görüntüsü](validation/v2-development-protocol/20261031-r1/protocol-snapshot.zip)
- [Hash mührü](validation/v2-development-protocol/20261031-r1/seal.json)

## Sıradaki somut iş

Ayrı V2 yöntem kodu, başlık/eksik karar davranışı, güvenli girdi yükleme ve
yapay örnek testleri uygulanacak. Sonrasında dört yöntem beş serviste
eğitilip kalibre edilecek; aday paketleri geliştirme puanlamasından önce
mühürlenecek. En son dört çiftte tahmin ve değerlendirme yapılacak.

Asistan kod/test/eğitim/karşılaştırmayı hazırlayacak. Öğrenci, sonraki
veri toplama paketini uygun bilgisayar koşullarında çalıştıracak; danışman
beklentileri ve teslim takvimini netleştirecek.
