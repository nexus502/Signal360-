#!/usr/bin/env bash
# Signal360 — one-shot VPS setup script
# Run as root on a fresh Ubuntu 22.04 / Debian 12 server.
# Usage: bash setup.sh yourdomain.com your@email.com
set -euo pipefail

DOMAIN=${1:?Usage: bash setup.sh yourdomain.com admin@email.com}
EMAIL=${2:?Usage: bash setup.sh yourdomain.com admin@email.com}
APP_DIR=/opt/signal360
APP_USER=signal360

echo "==> Updating system packages"
apt-get update -q && apt-get upgrade -y -q

echo "==> Installing Python 3.11+, nginx, certbot"
apt-get install -y -q python3 python3-pip nginx certbot python3-certbot-nginx ufw git

echo "==> Creating app user"
id -u $APP_USER &>/dev/null || useradd -r -s /bin/false -d $APP_DIR $APP_USER

echo "==> Copying app files"
mkdir -p $APP_DIR
cp -r . $APP_DIR
chown -R $APP_USER:$APP_USER $APP_DIR

echo "==> Initialising database"
cd $APP_DIR
sudo -u $APP_USER python3 server.py init-db
sudo -u $APP_USER python3 server.py seed

echo "==> Installing systemd service"
cp deploy/signal360.service /etc/systemd/system/signal360.service
sed -i "s/REPLACE_WITH_STRONG_RANDOM_TOKEN/$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')/g" \
    /etc/systemd/system/signal360.service
sed -i "s|https://yourdomain.com|https://$DOMAIN|g" /etc/systemd/system/signal360.service

systemctl daemon-reload
systemctl enable signal360
systemctl start signal360

echo "==> Configuring nginx"
cp deploy/nginx.conf /etc/nginx/sites-available/signal360
sed -i "s/yourdomain.com/$DOMAIN/g" /etc/nginx/sites-available/signal360
ln -sf /etc/nginx/sites-available/signal360 /etc/nginx/sites-enabled/signal360
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx

echo "==> Obtaining SSL certificate (Let's Encrypt)"
certbot --nginx -d "$DOMAIN" -d "www.$DOMAIN" --email "$EMAIL" --agree-tos --non-interactive

echo "==> Configuring firewall"
ufw --force enable
ufw allow 22/tcp    # SSH
ufw allow 80/tcp    # HTTP (certbot renewal)
ufw allow 443/tcp   # HTTPS

echo ""
echo "================================================================"
echo "  Signal360 is live at https://$DOMAIN"
echo ""
echo "  IMPORTANT: Copy your admin token from the service file:"
echo "    grep SIGNAL360_ADMIN_TOKEN /etc/systemd/system/signal360.service"
echo "================================================================"
