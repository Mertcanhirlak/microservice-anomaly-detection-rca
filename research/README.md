# Veri araştırması dosyaları

Ana sonuç ve kararlar: [veri_arastirmasi_2026-10-27.md](veri_arastirmasi_2026-10-27.md).

28 Ekim devamı: Yerel altı örnek ve geçerli Bank oturumları için ortak Parquet okuyucusu, kalite raporu ve sabit rol kataloğu [DATA.md](../BankBackend-API/DATA.md) içinde hazır. [Aşama 4 raporu](../veri_asama4_2026-10-28.md) gerçek tarama ve çıktı sayılarını içerir. 27 Ekim erişim/hash kanıtları ve ham kaynaklar değiştirilmedi; 735 vaka yalnız indeks, tam telemetri indirmesi değildir.

## Klasörler

- `evidence/`: Kaynak metadata'sı, indeks, sürümler, erişim ve sağlama toplamı kayıtları, veri kalite bulguları.
- `samples/rcaeval/`: İndirilip açılan altı vakanın metrik ve iz dosyaları; `cases.parquet` bütün 735 vakanın küçük indeksidir.
- `samples/alternatives/`: Nezha, GAIA, AD-microservice-app örnekleri ve Eadro TT arşivi. `_prefix` adlı CSV tam dosya değildir.
- `scripts/verify_dataset_access.py`: Sınırlı örnek indiren ve yerel kalite kontrolü yapan araç. Veriyle gelen kodu çalıştırmaz; arşivleri diske açmaz.

Bu dosyalar araştırma örnekleridir. Veri kümesinin tamamı, eğitim/test manifesti veya eğitilmiş model değildir. İndirilen kaynak dosyaları değiştirilmeyecek. Uygulama deposu kurulurken büyük örnekler ve `tmp/` Git dışında tutulmalı; atıf ve metadata kayıtları korunmalıdır.

## Yerelde tamamlanan kontroller

27 Ekim 2026'da Python 3.12 ortamında pandas 3.0.1, NumPy 2.3.5 ve PyArrow 26.0.0 kullanıldı. PyArrow yalnızca `tmp/research_runtime` altına kuruldu; uygulamanın bağımlılıkları değiştirilmedi. Yeni ortamda `requirements-research.txt` kullanılabilir.

Çalışma klasöründen, uygun Python çalıştırıcısıyla:

```powershell
rtk proxy python -m pip install -r research/requirements-research.txt
rtk proxy python research/scripts/verify_dataset_access.py audit
```

`audit` ağ kullanmadan indirilen indeks ve örnekler üzerinde bulguları tekrar hesaplar. Yalnızca planın okunması için bağımlılık kurmak gerekmez.

Erişimi yeniden doğrulamak gerektiğinde aşamalar sırayla çalıştırılır:

```powershell
rtk proxy python research/scripts/verify_dataset_access.py catalog
rtk proxy python research/scripts/verify_dataset_access.py repositories
rtk proxy python research/scripts/verify_dataset_access.py index
rtk proxy python research/scripts/verify_dataset_access.py samples
rtk proxy python research/scripts/verify_dataset_access.py alternatives
rtk proxy python research/scripts/verify_dataset_access.py probes
rtk proxy python research/scripts/verify_dataset_access.py audit
```

`catalog` yeniden çalıştırıldığında o anki depo sürümünü kaydeder; eski kanıtları korumak için yeni tarihli kopyada çalıştırılmalıdır. `index` ve `samples`, metadata'daki sabit Hugging Face sürümünü kullanır. Örnek indirme bütçesi vaka dosyalarında toplam 100 MB, tek dosyada 40 MB olarak sınırlandırılmıştır. `alternatives` aşaması ayrıca yaklaşık 49 MB'lık Eadro TT arşivini indirir. `probes` büyük dosyaların yalnızca ilk 1 KiB'ını okur.

Kullanılan RCAEval sürümü `afeacb11bcc94dadfd1c8f483ee4377b2b8b614e`. Büyük Parquet dosyalarının SHA-256 değerleri Hugging Face LFS metadata'sıyla, Eadro arşivi MD5 değeri Zenodo metadata'sıyla karşılaştırıldı. Küçük dosyalar için yerel SHA-256 erişim kayıtlarında bulunur. Sonraki kullanımda kaynak veri lisansları ve yayın atıfları ayrıca korunmalıdır.
