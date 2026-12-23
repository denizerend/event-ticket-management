#!/bin/sh
# Azure siteyi bu dosyayla başlatır. Uygulama klasörü her yeniden başlatmada silinir,
# /home kalıcıdır; bu yüzden yüklenen fotoğraflar orada tutulur.
mkdir -p /home/uploads
ln -sfn /home/uploads app/static/uploads
exec python app/main.py
