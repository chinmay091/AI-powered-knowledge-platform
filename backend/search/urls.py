from django.urls import path
from .views import QueryView, RetrieveView

urlpatterns = [
    path('', QueryView.as_view(), name='query'),
    path('retrieve/', RetrieveView.as_view(), name='retrieve'),
]
