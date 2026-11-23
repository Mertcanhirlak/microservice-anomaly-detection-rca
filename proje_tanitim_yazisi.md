# Mikroservislerde Anomali Tespiti ve Kök Neden Yerelleştirme

Mezuniyet projemde, bir uygulama yavaşladığında veya hata vermeye başladığında sorunun hangi serviste başladığını anlamaya yardımcı olan bir sistem geliştiriyorum. Deney ortamım, beş mikroservise ayırdığım bir banka uygulaması. Bir para transferi sırasında birden fazla servis birbirini çağırıyor. Account yavaşladığında Transfer ve Gateway de yavaş görünebiliyor. Proje, bu zinciri inceleyerek belirtinin görüldüğü servis ile sorunun başladığı servisi ayırmaya çalışıyor.

Sistem, servislerin normal davranışını sağlıklı çalışma kayıtlarından öğreniyor. İşlem gecikmelerini, hata oranlarını ve kaynak kullanımını izleyip sapma gördüğünde alarm veriyor. Ardından çağrı izlerini takip ederek olası kaynak servisi kanıtlarıyla gösteriyor. İzler eksikse veya farklı servisleri işaret ediyorsa sonucu kararsız bırakıyor.

Projede aynı trafik altında sağlıklı ve arızalı oturumları karşılaştırabiliyorum. Bir deneyde Account’a gecikme ekliyorum, başka bir deneyde Transfer’in HTTP 503 döndürmesini sağlıyorum. Teslimde yerel teşhis ekranı üzerinden **hangi anormalliğin görüldüğünü, kaynağın nerede olabileceğini ve sistemin bu kararı hangi gözleme dayandırdığını** birlikte göstereceğim.
