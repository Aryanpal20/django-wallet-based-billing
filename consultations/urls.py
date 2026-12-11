from django.urls import path

from consultations.views import SessionActionView, SessionBillingListView, SessionDetailView, SessionListCreateView

urlpatterns = [
    path("sessions/", SessionListCreateView.as_view(), name="sessions"),
    path("sessions/<int:session_id>/", SessionDetailView.as_view(), name="session-detail"),
    path("sessions/<int:session_id>/billing/", SessionBillingListView.as_view(), name="session-billing"),
    path("sessions/<int:session_id>/<str:action>/", SessionActionView.as_view(), name="session-action"),
]
