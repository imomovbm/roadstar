"""
Django's own admin panel at /apendos/, in the look of the site. Only superusers may open it. Everybody else gets the
usual "page not found", and no page of the site links here. What each list shows is in admin.py, the start page's
checks are in findings.py.
"""
from functools import update_wrapper

from django.contrib.admin import AdminSite
from django.contrib.auth.views import redirect_to_login
from django.http import Http404, HttpResponse, JsonResponse
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.functional import SimpleLazyObject
from django.utils.translation import gettext_lazy as _


class Apendos(AdminSite):
    site_title = site_header = index_title = _("Nazorat paneli")
    empty_value_display = '—'
    enable_nav_sidebar = False
    # The menu: (title, [(model, icon, colour of the icon in app.css)])
    menu = []

    def has_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def admin_view(self, view, cacheable=False):
        allowed = super().admin_view(view, cacheable)

        def inner(request, *args, **kwargs):
            if self.has_permission(request):
                return allowed(request, *args, **kwargs)
            if request.user.is_authenticated:
                raise Http404
            return redirect_to_login(request.get_full_path())  # the usual sign-in page, which then leads here

        return update_wrapper(inner, allowed)

    def get_urls(self):
        own = [
            path('feed/', self.admin_view(self.feed), name='feed'),
            path('search/', self.admin_view(self.search), name='search'),
        ]
        # The site has its own pages for these.
        unused = {'login', 'logout', 'password_change', 'password_change_done', 'view_on_site', 'app_list'}
        return own + [url for url in super().get_urls() if getattr(url, 'name', None) not in unused]

    def each_context(self, request):
        from .models import SiteError
        # Lazy: a list that is reloaded while somebody types does not need the menu.
        unsolved = SimpleLazyObject(lambda: SiteError.objects.filter(solved_at=None).count())
        return {
            'site_title': self.site_title, 'site_header': self.site_header, 'has_permission': True, 'is_popup': False,
            'menu': [(title, [{
                'name': model._meta.verbose_name_plural, 'icon': icon, 'colour': colour,
                'url': reverse(f'admin:{model._meta.app_label}_{model._meta.model_name}_changelist'),
                'count': unsolved if model is SiteError else 0,
            } for model, icon, colour in models]) for title, models in self.menu],
        }

    def index(self, request, extra_context=None):
        from . import overview
        request.current_app = self.name
        return TemplateResponse(request, 'admin/index.html', {
            **self.each_context(request), 'title': self.index_title, **overview.context(request), **(extra_context or {})})

    def feed(self, request):
        """The newest entries of the log. 204: nothing after the one that the page has."""
        from .overview import latest
        entries = latest()
        if str(entries[0].pk if entries else 0) == request.GET.get('after'):
            return HttpResponse(status=204)
        return TemplateResponse(request, 'apendos/_feed.html', {'feed': entries})

    def search(self, request):
        """The search box at the top, in every list that has one."""
        query, results = request.GET.get('q', '').strip(), []
        for _title, models in self.menu if query else []:
            for model, icon, _colour in models:
                model_admin = self.get_model_admin(model)
                if not model_admin.search_fields:
                    continue
                rows, _many = model_admin.get_search_results(request, model_admin.get_queryset(request), query)
                results += [{
                    'group': str(model._meta.verbose_name_plural), 'icon': icon, 'title': model_admin.title_of(row),
                    'text': '', 'note': model_admin.note_of(row), 'url': model_admin.address_of(row),
                } for row in rows.order_by('-pk')[:5]]
        return JsonResponse({'results': results})


site = Apendos()

