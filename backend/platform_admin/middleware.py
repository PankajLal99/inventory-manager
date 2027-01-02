from .context import clear_current_tenant, set_current_tenant


class TenantContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        clear_current_tenant()
        try:
            response = self.get_response(request)
            return response
        finally:
            clear_current_tenant()

    def process_view(self, request, view_func, view_args, view_kwargs):
        tenant = getattr(request, "tenant", None)
        if tenant is not None:
            set_current_tenant(tenant)
