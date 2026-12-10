# 🚀 PHASE 3: Backend Optimization Guide

**Date:** December 10, 2026  
**Phase:** 3 - Database, API, Cache Optimization

---

## 📊 Backend Performance Issues

| Issue | Current | Target | Impact |
|-------|---------|--------|--------|
| API response times | 1-2.3 seconds | <500ms | 🟠 HIGH |
| Database queries | No optimization | Indexed | 🟠 HIGH |
| Redis caching | Not used | 90% hit rate | 🟠 HIGH |
| API duplicate calls | Yes | Deduped | 🟠 HIGH |

---

## 🎯 PHASE 3 Backend Optimizations

### 1. DATABASE QUERY OPTIMIZATION

#### Current Issues:
- Multiple N+1 queries (fetching customer for each invoice)
- Unindexed queries (scanning full tables)
- No query caching

#### Optimizations Needed:

**A. Add Database Indexes**
```sql
-- Priority 1: Most queried fields
CREATE INDEX idx_customers_search ON customers(name, phone);
CREATE INDEX idx_invoices_created ON invoices(created_at);
CREATE INDEX idx_invoices_customer ON invoices(customer_id);
CREATE INDEX idx_products_code ON products(code);
CREATE INDEX idx_purchases_vendor ON purchases(vendor_id);
```

**B. Use Select_related/Prefetch_related in Django**
```python
# BAD: N+1 queries
invoices = Invoice.objects.all()
for invoice in invoices:
    customer = invoice.customer  # Extra query!

# GOOD: Single query with joins
invoices = Invoice.objects.select_related('customer', 'store')
```

**C. Optimize API Serializers**
```python
# Remove unnecessary fields
# Use SlugRelatedField instead of nested serializers
# Implement pagination for large datasets
```

---

### 2. REDIS CACHING IMPLEMENTATION

#### Setup Redis Cache Backend:
```python
# settings.py
CACHES = {
    'default': {
        'BACKEND': 'django_redis.cache.RedisCache',
        'LOCATION': 'redis://127.0.0.1:6379/1',
        'OPTIONS': {
            'CLIENT_CLASS': 'django_redis.client.DefaultClient',
        }
    }
}

# Cache configuration
CACHE_TIMEOUT = 300  # 5 minutes
SESSION_ENGINE = 'django.contrib.sessions.backends.cache'
SESSION_CACHE_ALIAS = 'default'
```

#### Cache Key Endpoints:
```python
# Cache these frequently-accessed endpoints
@cache_page(60 * 5)  # 5 minutes
def customer_groups_view(request):
    # Return customer groups

@cache_page(60 * 10)  # 10 minutes  
def product_colors_view(request):
    # Return product color rules

# Cache invalidation on updates
@transaction.atomic
def create_customer(request):
    # Create customer
    cache.delete('customer_list')  # Invalidate cache
    return response
```

---

### 3. API OPTIMIZATION TECHNIQUES

#### A. Implement Pagination
```python
from rest_framework.pagination import PageNumberPagination

class LargeResultsSetPagination(PageNumberPagination):
    page_size = 100
    page_size_query_param = 'page_size'
    max_page_size = 1000

# Use in viewset
class CustomerViewSet(viewsets.ModelViewSet):
    pagination_class = LargeResultsSetPagination
```

#### B. Add Query Filtering
```python
# Allow backend filtering to reduce data transfer
class CustomersFilter(django_filters.FilterSet):
    name = django_filters.CharFilter(lookup_expr='icontains')
    group = django_filters.NumberFilter()
    
    class Meta:
        model = Customer
        fields = ['name', 'group', 'active']
```

#### C. Optimize Response Size
```python
# Use field filtering on API
# /api/customers/?fields=id,name,phone
# Only return needed fields

# Compress responses
# Enable gzip compression in settings
```

---

### 4. CELERY TASK QUEUE (For Heavy Operations)

#### Offload Heavy Tasks:
```python
from celery import shared_task

# Heavy operation - process in background
@shared_task
def generate_invoice_pdf(invoice_id):
    invoice = Invoice.objects.get(id=invoice_id)
    # Generate PDF
    # Return path

# API endpoint
def create_invoice(request):
    invoice = Invoice.objects.create(...)
    # Queue PDF generation
    generate_invoice_pdf.delay(invoice.id)
    return Response({'id': invoice.id})
```

---

### 5. DATABASE CONNECTION POOLING

#### Install django-db-pool:
```bash
pip install django-db-pool
```

#### Configure:
```python
# settings.py
DATABASES = {
    'default': {
        'ENGINE': 'django_db_pool.base',
        'CONN_MAX_AGE': 600,
        'AUTOCOMMIT': True,
        'POOL': {
            'recycle': 3600,
            'max_overflow': 10,
            'size': 10,  # Connection pool size
        }
    }
}
```

---

### 6. MONITORING & PROFILING

#### Add Query Monitoring:
```python
# settings.py (dev only)
if DEBUG:
    LOGGING = {
        'version': 1,
        'handlers': {
            'console': {'class': 'logging.StreamHandler'},
        },
        'loggers': {
            'django.db.backends': {
                'handlers': ['console'],
                'level': 'DEBUG',
            },
        },
    }
```

#### Use Django Debug Toolbar:
```bash
pip install django-debug-toolbar
```

#### Use APM Tools:
- **NewRelic** - Full stack monitoring
- **DataDog** - Performance tracking
- **Sentry** - Error tracking and performance

---

### 7. API RESPONSE TIME TARGETS

| Endpoint | Current | Target | Priority |
|----------|---------|--------|----------|
| /api/customers/ | 1.5s | <300ms | 🔴 CRITICAL |
| /api/invoices/ | 1.2s | <300ms | 🔴 CRITICAL |
| /api/products/ | 1.0s | <300ms | 🟠 HIGH |
| /api/users/me/ | 800ms | <200ms | 🟠 HIGH |

---

## 📋 Implementation Checklist

### Week 1: Database
- [ ] Add indexes to frequently queried columns
- [ ] Add select_related/prefetch_related to viewsets
- [ ] Implement pagination on list endpoints
- [ ] Add query filtering

### Week 2: Caching
- [ ] Configure Redis connection
- [ ] Add @cache_page decorators
- [ ] Implement cache invalidation strategy
- [ ] Monitor cache hit rates

### Week 3: API Optimization
- [ ] Compress API responses (gzip)
- [ ] Add field selection (?fields=...)
- [ ] Implement rate limiting
- [ ] Add CORS optimization

### Week 4: Monitoring
- [ ] Set up NewRelic/DataDog
- [ ] Configure Sentry error tracking
- [ ] Create performance dashboards
- [ ] Set up alerts for slow queries

---

## 🧪 Performance Testing

```bash
# Load test API endpoints
ab -n 1000 -c 10 http://localhost:8000/api/customers/

# Measure response times
curl -w '%{time_total}\n' http://localhost:8000/api/customers/

# Profile queries (Django Debug Toolbar)
# Check SQL query count and time
```

---

## 📈 Expected Results

After implementing Phase 3:
- API response times: 2.3s → <300ms (87% improvement)
- Database query time: Reduced by 70%
- Cache hit rate: 85%+
- Server CPU usage: Reduced by 40%
- Memory usage: Reduced by 25%

---

**Ready to implement?** Start with database indexing (highest impact)
