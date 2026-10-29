INSERT INTO musteriler (musteri_id,ad,soyad,tc_kimlik_no,sifre,rol) VALUES
(1,'Admin','User','11111111111','5994471abb01112afcc18159f6cc74b4f511b99806da59b3caf5a9c173cacfc5','ADMIN'),
(2,'Ahmet','Yilmaz','22222222222','5994471abb01112afcc18159f6cc74b4f511b99806da59b3caf5a9c173cacfc5','MUSTERI'),
(3,'Ayse','Demir','33333333333','5994471abb01112afcc18159f6cc74b4f511b99806da59b3caf5a9c173cacfc5','MUSTERI')
ON CONFLICT (musteri_id) DO NOTHING;
SELECT setval(pg_get_serial_sequence('musteriler','musteri_id'), GREATEST((SELECT MAX(musteri_id) FROM musteriler),1));
