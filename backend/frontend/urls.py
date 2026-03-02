from django.urls import path
from .views import LoginView, DashboardView, WorkspaceView

urlpatterns = [
    path('', DashboardView.as_view(), name='dashboard'),
    path('login/', LoginView.as_view(), name='login'),
    path('workspace/<uuid:workspace_id>/', WorkspaceView.as_view(), name='workspace'),
]
