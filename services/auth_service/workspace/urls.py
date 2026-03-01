from django.urls import path
from .views import WorkspaceListView, WorkspaceDetailView, WorkspaceMemberListView, WorkspaceMemberDetailView

urlpatterns = [
    path('', WorkspaceListView.as_view(), name='workspace-list'),
    path('<slug:slug>/', WorkspaceDetailView.as_view(), name='workspace-detail'),
    path('<slug:slug>/members/', WorkspaceMemberListView.as_view(), name='workspace-members'),
    path('<slug:slug>/members/<uuid:member_id>/', WorkspaceMemberDetailView.as_view(), name='workspace-member-detail'),
]
