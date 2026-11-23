# Sabit alarm ve CPU kanıtı adaptörü

Geliştirme kapsamındaki `ml_models/evidence_fusion.py`, hazır ML/uygulama kararları ile servis CPU kanıtını birleştirir. Etiket veya müdahale metaverisi kabul etmez. Model veya eşik eğitmez. Henüz canlı çıkarım servisi değildir.

## Girdi ve çıktı

`fuse_window` yalnız aynı pencereye ait üç durumlu `ml_alarm`, `application_alarm`, servislerin `alarm` ve `throttled_seconds_per_second` değerleri ile beklenen servis listesini alır. CPU alarmı önceki sağlıklı kalibrasyondan hesaplanır. Çalışma adayı birinci günün sabit eşiklerini kullanır. CPU değeri ve kararının pencereyle eşleştirilmesi çağıranın sorumluluğudur. Tekrar üretim betiği zaman anahtarlarını kontrol eder.

Çıktıda `r2`, `application`, `calibrated_pressure`, `cpu_supported_application` ve `cpu_supported_r2` ayrı sinyallerdir. `None` bilinmeyendir. Destekli sinyal iki kanal da `True` olduğunda `True`, kanallardan biri `False` olduğunda `False` olur. Diğer durumlarda bilinmeyen kalır.

`cpu_source_candidate`, bütün beklenen servis kararları biliniyor ve kalibre-pozitif servisler arasında en yüksek gözlenen kısıtlanma değeri tekse hesaplanır. Kaynak eşitliğinde veya eksik kararda aday boş kalır. Uygulama/ML kaynak alanı yalnız kendi destekli alarmı varsa doldurulur. `causal_proof=false` gözlemsel destek ile nedensellik iddiasını ayırır.

API katmanı doğrudan bu hazır kararları güvenilir gerçek gibi kabul etmek yerine, dondurulmuş model ve telemetriden hesaplayacak. Bu modül kaynak adayını üretir. Normal kotayı veya arıza hedefini kaynak seçmek için kullanmaz.

## Kontroller

```powershell
rtk proxy "..\tmp\ml_venv\Scripts\python.exe" -X utf8 -B -m unittest discover -s ml_models/tests -p test_evidence_fusion.py
```

Sekiz test geçti. [Aşama 40](../account_dogrulama_ve_kanit_birlestirme_asama40_2026-11-06.md) veri ve yöntem sonuçlarını, yanlış alarmları, kaçırılan eski Account olaylarını ve bir sonraki API adımını içerir. CPU desteği uygulama alarmını susturmak için kullanılmaz.

`../validation/evidence-fusion-20261106/build_evidence.py` yeni Account/doz/zayıf müdahale ve eski enjeksiyonsuz gün verilerinde tekrar üretir. Önceki çıktılar korunur. Yeniden çalıştırmak için yeni bir `--output` klasörü gerekir. `review_evidence.py` eski Transfer/Account pilotuna sabit eşikleri uygular ve başarısız denemeleri sayar. Var olan mühürlü çıktı klasörleri yeniden kullanılmaz.
