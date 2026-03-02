from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/auth/', include('accounts.urls')),
    path('api/workspaces/', include('workspace.urls')),
    path('api/documents/', include('documents.urls')),
    path('api/query/', include('search.urls')),
    path('api/eval/', include('eval.urls')),
    path('api/chat/', include('orchestrator.urls')),
    path('', include('frontend.urls')),
]
