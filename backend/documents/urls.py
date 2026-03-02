from django.urls import path
from .views import DocumentUploadView, DocumentListView, DocumentDetailView, DocumentChunksView

urlpatterns = [
    path('upload/', DocumentUploadView.as_view(), name='document-upload'),
    path('', DocumentListView.as_view(), name='document-list'),
    path('<uuid:document_id>/', DocumentDetailView.as_view(), name='document-detail'),
    path('<uuid:document_id>/chunks/', DocumentChunksView.as_view(), name='document-chunks'),
]
