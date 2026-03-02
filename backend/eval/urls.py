from django.urls import path
from .views import FeedbackView, QueryFeedbackView, AnalyticsView

urlpatterns = [
    path('feedback/', FeedbackView.as_view(), name='submit-feedback'),
    path('feedback/<uuid:query_id>/', QueryFeedbackView.as_view(), name='query-feedback'),
    path('analytics/', AnalyticsView.as_view(), name='analytics'),
]
