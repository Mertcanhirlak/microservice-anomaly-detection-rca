# Karar 006 — Ayrı eğitim, kalibrasyon ve sabit test

28 Ekim 2026. Bank üzerinde ilk istatistiksel temel yöntem ve servis bazlı Isolation Forest prototipi kurulur. Beş servis, hazır veriyle ayrı değerlendirme, eksik telemetri, farklı trafik, kaynak sıralaması ve teşhis ekranı kapsamı korunur.

Politika `ml_models/policy.json` test X okunmadan yazılır. Yalnız `bank_partition` izinli X'i alınır. Medyan/robust ölçek ve IF sabit sütun seçimi yalnız eğitimden; eşik ayrı sağlıklı doğrulamadan öğrenilir. 200 ağaç, sabit tohum, fiziksel ölçek alt sınırları ve doğrulama maksimumunu aşma kuralı sabittir; testte parametre araması yapılmaz. İstatistiksel yöntem sabit sütun sapmasını da korur; IF öğrenilemeyen sabit sütunları çıkarır. İki yöntem sonuca göre harmanlanmaz.

Bütün modeller/eşikler hash'li `frozen` manifestine yazıldıktan sonra ayrı komut test X'i okur. Tahminlerin ardından etiketler birleştirilir. Çalışma zamanı ve kaynak kodu kopyası kaydedilir; çıktılar üzerine yazılmaz. Modelin yalnız güvenilir yerel joblib kaynağından yüklenmesi gerekir. RCAEval'in kaynak birimleri Bank modeline doğrudan karıştırılmaz.

Sekiz doğrulama penceresi bir bağımsız oturumdur; maksimum eşik veya tanımlayıcı kuyruk sırası istatistiksel FPR garantisi vermez. Ham servis puanları kök neden sırası değildir. Kaynak servis etiketi, diğer servislerin sağlıklı olduğunu göstermez.

Değerlendirme sistem alarmı ile enjeksiyon aralığının örtüşmesini karşılaştırır. Arıza sonrasındaki toparlanma pencereleri bilinmeyen olarak ayrılır. Yetersiz telemetri/geçmişte karar verilmez; sistemde alarm yok kararı için beş servisin de skorlanması gerekir. Gözlenen alarm ise kısmi kapsamda da raporlanır. Kaçırmalar, karar verilmeyen pozitifler, sağlıklı yanlış alarmlar ve ilk skorlama fırsatı ayrı yazılır. Olay zamanı gecikmesi çevrimiçi teslim gecikmesi değildir.

Bu adım nihai yöntem seçmez. Sonuçlar sonraki bağımsız tekrar protokolünü gerekçelendirir; açılmış test oturumları daha sonraki yöntemler için artık geliştirme bulgusu sayılır, nihai kör test olarak tekrar sunulmaz. Sonraki yöntem/graf sıralaması için yeni doğrulama ve dokunulmamış test oturumları ayrılmalıdır. Rehber: [MODELS.md](../../MODELS.md).
