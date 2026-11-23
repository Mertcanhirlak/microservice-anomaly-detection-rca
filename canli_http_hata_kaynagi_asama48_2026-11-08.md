# Aşama 48 — HTTP hata kaynağını çağrı izlerinden ayırma

Aşama 47’nin sekiz mühürlü oturumu ve 168 penceresi çevrimdışı yeniden işlendi. Yöntem, alarm penceresi kapanana kadar gelmiş ve bitmiş span’ları kullandı. Arızanın bilinen hedefi yalnızca sonucu puanlarken kullanıldı. Bu kayıtlar, HTTP kuralını geliştirmek için incelendi.

Gateway’in 5xx sunucu span’ından başlayıp aynı HTTP kodunu taşıyan istemci ve hedef sunucu span’ları ebeveyn bağlantılarıyla eşleştirildi. İzdeki tek doğrulanmış zincirin son servisi kaynak adayı oldu. Aday için pencerede en az beş Gateway 5xx izi ve bütün bu izlerin aynı servisi göstermesi arandı. Bağlantı kopuksa, sonuçlar çelişiyorsa veya alt HTTP çağrısının sonucu belirsizse kural aday vermedi. [OpenTelemetry HTTP span kuralları](https://opentelemetry.io/docs/specs/semconv/http/http-spans/).

Birleşik kural uygulama alarmı varken çalışır. Gateway 5xx kanıtı bulunan pencerede HTTP dalını kullanır ve bu dalın kararsızlığını korur. Gateway 5xx kanıtı bulunmayan pencerede Aşama 46’daki alt çağrı sürelerini çıkaran gecikme sıralamasını kullanır.

## Sonuçlar

| Yöntem | İlk tam uygulama alarmında doğru | Yanlış | Aday yok |
|---|---:|---:|---:|
| Gecikme sıralaması | 2 | 0 | 2 |
| HTTP hata zinciri | 2 | 0 | 2 |
| Birleşik kural | 4 | 0 | 0 |

- İki HTTP 503 olayının ilk tam alarmında sırasıyla 77 ve 55 iz Transfer’i kaynak gösterdi. Gateway’deki 503 yanıtı, Gateway’in istemci span’ı ve Transfer’in 503 sunucu span’ı aynı zincire bağlıydı. Risk izi oluşmayan bu pencerelerde bağlantı doğrulanabildi.
- HTTP dalı 14 tam müdahale ve 4 sınır penceresinde Transfer’i seçti. Tam müdahalede 891 ve sınırlarda 249 bağlı hata izi bulundu. 108 sağlıklı pencerede ve 24 toparlanma penceresinde HTTP dalı aday vermedi.
- Transfer’in sunucu span’ları çıkarıldığında ve Gateway’in istemci span’ları ayrı ayrı çıkarıldığında 18 pencerenin tamamında HTTP dalı adaydan kaçındı.
- Önceki CPU A/B paketindeki dört olay ayrıca ilk tam uygulama alarmında kontrol edildi. Alarm verilen üç olayda Gateway 5xx izi yoktu ve üç doğru gecikme adayı korundu. Dördüncü olay uygulama alarmı vermedi.

Yedi iz sıralaması testi geçti. Yeni sonuç dosyasının ve değerlendirme kodunun SHA-256 özetleri doğrulandı. [Çevrimdışı sonuçlar](validation/ml-live-performance-20261108/http-error-source-evaluation.json) · [SHA-256 kaydı](validation/ml-live-performance-20261108/http-error-source-evaluation-seal.json) · [Değerlendirme betiği](BankBackend-API/scripts/evaluate_http_error_sources.py).

Yöntem HTTP yanıtının kaynağını gözlenen zincir üzerinden önerir. Bir alt çağrının istemci ve sunucu span’ları birlikte kaybolursa iz, çağrı yapılmadan dönen bir yanıtla aynı görünebilir. HTTP kodunun servisler arasında dönüştürüldüğü ve birden fazla olası kaynağın bulunduğu olaylar bu iki 503 denemesiyle kapsanmadı. Sonraki bağımsız doğrulamada hatanın iki servis çağrısı üzerinden taşındığı bir senaryo ve bir kod dönüşümü veya zaman aşımı kontrolü yer almalı. Birleşik kural çevrimdışı değerlendirildi.
