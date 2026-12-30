---
name: deploy-backend
description: >-
  Deploy the Django backend to production via SSH (`aio-django`). Use when the
  user asks to "deploy backend", "push backend to server", "restart gunicorn",
  or run backend migrations on production.
---

# Deploy Backend (`aio-django`)

## Server & Paths
- **SSH Host**: `aio-django` (fallback: `aio-django-cf`)
- **App Directory**: `/var/www/django/inventory-manager`
- **Virtualenv**: `/var/www/django/inventory-manager/venv`
- **Service**: `gunicorn.service` (bound to `127.0.0.1:8001`)

## Steps

1. **Pull latest code on `deploy` branch** (ensure local changes are committed and pushed to `origin/deploy` first):
   ```bash
   ssh aio-django "cd /var/www/django/inventory-manager && git pull --ff-only origin deploy"
   ```

2. **Run migrations when models or migrations changed**:
   - Check if migrations are needed, or run `migrate`:
     ```bash
     ssh aio-django "cd /var/www/django/inventory-manager && venv/bin/python manage.py migrate"
     ```
   - Only if ungenerated model changes exist and were intentionally not committed yet:
     ```bash
     ssh aio-django "cd /var/www/django/inventory-manager && venv/bin/python manage.py makemigrations && venv/bin/python manage.py migrate"
     ```

3. **Restart Gunicorn**:
   ```bash
   ssh aio-django "sudo systemctl restart gunicorn.service"
   ```

4. **Verify service & health**:
   ```bash
   ssh aio-django "sudo systemctl status gunicorn.service --no-pager -l | head -n 20 && curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8001/health/"
   ```
   Confirm `gunicorn.service` is `active (running)` and `/health/` returns `200`.
