from django.urls import path
from .views import QueryView

urlpatterns = [
    path('', QueryView.as_view(), name='query'),
]
