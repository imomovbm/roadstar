"""
URL configuration for roadstar_project project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.urls import path, include, re_path
from django.views.i18n import set_language

from apendos.admin import site as apendos
from . import language, views

urlpatterns = [
    path('', views.index, name="index"),
    path('admin-panel/', include('users.panel_urls')),
    path('apendos/', apendos.urls),  # Django's own admin panel, for superusers. Nothing on the site links to it.
    path('products/', include('products.urls')),
    path('users/', include("users.urls")),
    path('contracts/', include("contracts.urls")),
    path('sms/', include("sms_gate.urls")),
    path('language/', set_language, name='set_language'),
    path('texts/<str:language>.js', language.js_texts, name='js_texts'),
    # Apache serves /static/ from the collected files. This answers only for our
    # own files that `collectstatic` has not copied there yet.
    re_path(r'^static/(?P<path>roadstar/.+)$', views.uncollected_static),
]
