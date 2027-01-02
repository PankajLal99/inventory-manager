# Production Deployment Checklist - Barcode Cache

This is the existing barcode-cache checklist. The
[EC2 Docker plan](../docs/architecture/multi-tenant-plan.md#123-stateful-data-and-connectivity)
requires a successful Redis readiness probe before routing traffic.

## ✅ Pre-Deployment Checklist

### 1. Environment Variables
- [ ] **REDIS_URL** is set in production `.env` file
  ```bash
  REDIS_URL=redis://default:password@host:port
  ```
- [ ] Verify Redis URL is correct for production environment

### 2. Dependencies
- [ ] `django-redis` is installed in production
  ```bash
  pip install django-redis
  ```
- [ ] `django-redis` is in `requirements.txt` (already done ✅)

### 3. Database Cache Table (Only If Selected)
- [ ] If explicitly operating with `DatabaseCache`, create its table:
  ```bash
  python manage.py createcachetable
  ```
  [Settings](../backend/config/settings.py) select `DatabaseCache` when Redis
  is not configured or `django-redis` is missing, not when a running Redis
  connection fails. The Redis backend currently ignores connection errors.

### 4. Verify Cache on Production
- [ ] Run test command after deployment:
  ```bash
  python manage.py test_cache
  ```
- [ ] Check server startup logs for:
  ```
  ✅ Using External Redis Cache (BEST PERFORMANCE)
  ```
- [ ] Confirm an actual write/read/delete through the configured cache. The log
  identifies the selected backend; it does not verify connectivity.

### 5. Code Already in Place ✅
- [x] `barcode_cache.py` - Cache utility module
- [x] `filters.py` - Updated to use cache
- [x] `views.py` - Updated to use cache
- [x] `apps.py` - Signals auto-loaded
- [x] `settings.py` - Cache configuration

---

## 🚀 Deployment Steps

### Step 1: Deploy Code
```bash
# Your normal deployment process
git pull
# or upload files
```

### Step 2: Install Dependencies
```bash
pip install -r requirements.txt
```

### Step 3: Set Environment Variable
```bash
# Add to production .env file
REDIS_URL=redis://default:your_password@your_redis_host:port
```

### Step 4: Create Cache Table (Only If Selected)
```bash
python manage.py createcachetable
```
Skip this for Redis. Creating the table does not enable runtime failover.

### Step 5: Run Migrations (if any)
```bash
python manage.py migrate
```

### Step 6: Restart Application
```bash
# Restart your WSGI/ASGI server
# (Passenger, Gunicorn, uWSGI, etc.)
```

### Step 7: Verify
```bash
# Check startup logs - should see:
✅ Using External Redis Cache (BEST PERFORMANCE)

# Or test cache:
python manage.py test_cache
```

---

## ✅ That's It!

Once deployed:
- ✅ Barcode cache works automatically
- ✅ No code changes needed
- ✅ Cache invalidates on barcode updates
- ✅ Fast lookups across the application

---

## 🔍 Troubleshooting

### If Redis Connection Fails:
- Redis errors may surface as misses. The backend does not switch to the database cache.
- Check Redis URL in `.env`
- Verify Redis service is accessible from production server
- Check firewall/network settings

### If Cache Not Working:
1. Check startup logs for cache backend message
2. Run `python manage.py test_cache`
3. Verify `REDIS_URL` in `.env`
4. Check `django-redis` is installed

---

## 📊 Expected Results

After deployment:
- ✅ Barcode lookups: 1-5ms (vs 50-200ms before)
- ✅ Cache hit rate: 90%+ for active barcodes
- ✅ Database load: Reduced by 80-90% for barcode queries
- ✅ Server startup shows: "✅ Using External Redis Cache"

Treat these as estimates; check live latency, hit rate and PostgreSQL load
against the baseline before promotion.
