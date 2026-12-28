"""/admin-panel/, the address where Django's own admin used to be."""
from django.urls import path

from . import panel

app_name = 'panel'

urlpatterns = [
    path('', panel.users, name='users'),
    path('users/new/', panel.create_user, name='create_user'),
    path('users/<int:pk>/', panel.edit_user, name='edit_user'),
    path('users/<int:pk>/password/', panel.set_password, name='set_password'),
    path('users/<int:pk>/active/', panel.set_active, name='set_active'),
    path('companies/', panel.companies, name='companies'),
    path('companies/<int:pk>/number/', panel.contract_number, name='contract_number'),
]
