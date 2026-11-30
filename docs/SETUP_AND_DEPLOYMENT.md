# Setup & Production Cloud Deployment Guide

## 1. Local Development on Ubuntu (VirtualBox)

1. **Create an Ubuntu VM in VirtualBox**:
   - Download **Ubuntu 24.04 LTS** (Desktop or Server) ISO.
   - Create a VM with at least 2 CPU cores, 2–4 GB RAM, and 20 GB disk.
   - Set Network Adapter to **NAT** (with Port Forwarding for host `5000` → guest `5000`) or **Bridged Adapter** so Group 2 can reach your backend locally.
2. **Run the setup script**:
   ```bash
   chmod +x scripts/setup_ubuntu.sh
   ./scripts/setup_ubuntu.sh
   ```
3. **Verify OpenWeatherMap API connectivity**:
   ```bash
   source .venv/bin/activate
   python3 scripts/test_api_connection.py --city London
   ```
4. **Run the local dev server**:
   ```bash
   python3 app.py
   ```

---

## 2. Production Deployment on Amazon EC2

### A. EC2 Instance & Security Group Hardening
Launch an **Ubuntu Server 24.04 LTS** (`t2.micro` or `t3.micro`) instance and attach an **Elastic IP**. Configure the **Security Group** inbound rules strictly:

| Port | Protocol | Source | Purpose |
|---|---|---|---|
| `22` (SSH) | TCP | `<YOUR_IP>/32` only | Admin SSH access |
| `80` (HTTP) | TCP | `0.0.0.0/0` | Redirect HTTP → HTTPS & ACME challenges |
| `443` (HTTPS) | TCP | `0.0.0.0/0` | TLS-encrypted API traffic via Nginx |
| `5000` (Gunicorn) | TCP | **Closed (no inbound rule)** | Bound to `127.0.0.1:5000`; only Nginx talks to it |

### B. Install Runtime, Redis, and Nginx
```bash
ssh -i your-key.pem ubuntu@<EC2_PUBLIC_IP>
git clone <your-repo-url> weather-backend
cd weather-backend
chmod +x scripts/setup_ubuntu.sh
./scripts/setup_ubuntu.sh --prod
```

### C. Secret Management (AWS SSM Parameter Store)
Do **not** commit `.env` to Git (verify `.gitignore` includes `.env`). On EC2, store `OPENWEATHER_API_KEY` in **AWS Systems Manager Parameter Store** (Standard tier is free) and attach an IAM Role with `ssm:GetParameter` permission to your EC2 instance:
```bash
aws ssm put-parameter \
  --name "/weather-app/openweather-api-key" \
  --type "SecureString" \
  --value "YOUR_OPENWEATHERMAP_KEY"
```
Configure `.env` on EC2 without storing the plaintext key on disk:
```env
FLASK_ENV=production
HOST=127.0.0.1
PORT=5000
AWS_SSM_PARAM_NAME=/weather-app/openweather-api-key
AWS_REGION=us-east-1
CACHE_TYPE=redis
REDIS_URL=redis://localhost:6379/0
CACHE_TTL_SECONDS=300
RATE_LIMIT_ENABLED=true
RATE_LIMIT_PER_MINUTE=30
REQUEST_TIMEOUT_SECONDS=5
TRUST_PROXY_COUNT=1
```

### D. Gunicorn + systemd Process Supervisor
Install the included unit file [deploy/weather-api.service](file:///Users/mdzayedali/cloud1/deploy/weather-api.service):
```bash
sudo cp deploy/weather-api.service /etc/systemd/system/weather-api.service
sudo systemctl daemon-reload
sudo systemctl enable --now weather-api
sudo systemctl status weather-api
```
This runs `gunicorn -w 4 -b 127.0.0.1:5000 --timeout 30 --access-logfile - --error-logfile - app:app`, shares the Redis cache & rate-limit state across all 4 workers, and restarts automatically on crashes or reboots.

### E. Nginx Reverse Proxy & HTTPS / TLS (Certbot)
Install [deploy/nginx-weather-api.conf](file:///Users/mdzayedali/cloud1/deploy/nginx-weather-api.conf) (replace `your-ec2-domain.com` with your domain or `<ELASTIC_IP>.sslip.io`):
```bash
sudo cp deploy/nginx-weather-api.conf /etc/nginx/sites-available/weather-api
sudo ln -sf /etc/nginx/sites-available/weather-api /etc/nginx/sites-enabled/weather-api
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
```
Enable free HTTPS with Let's Encrypt:
```bash
sudo certbot --nginx -d your-ec2-domain.com
```
Verify the deployment:
```bash
curl -i https://your-ec2-domain.com/health
curl "https://your-ec2-domain.com/api/weather?city=London"
```

### F. Structured JSON Logs & CloudWatch
The backend writes single-line JSON logs (with `timestamp`, `level`, `msg`, `method`, `path`, `status`, `city`, `duration_ms`, `remote_addr`) to `stdout`/`stderr`, captured by `journald`:
```bash
journalctl -u weather-api -f
```
Install the **Amazon CloudWatch Agent** on EC2 to stream `journald` / `/var/log/syslog` to **CloudWatch Logs** for search, dashboards, and alarms.
