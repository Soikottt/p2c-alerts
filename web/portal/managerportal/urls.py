"""Every address of the manager portal (all under /manager/). Namespace: "manager"."""
from django.urls import path

from . import views_alerts, views_auth, views_reports, views_requests, views_search, views_security

app_name = "manager"

urlpatterns = [
    path("", views_reports.home, name="home"),
    path("login/", views_auth.login, name="login"),
    path("login/verify/", views_security.login_verify, name="login_verify"),
    path("security/", views_security.security, name="security"),
    path("logout/", views_auth.logout, name="logout"),
    path("back-to-admin/", views_auth.back_to_admin, name="back_to_admin"),
    path("setup/<slug:token>/", views_auth.setup_link, name="setup_link"),
    path("set-password/", views_auth.set_password, name="set_password"),
    path("account/", views_auth.account, name="account"),
    path("notifications/", views_auth.notifications, name="notifications"),
    path("search/", views_search.search, name="search"),
    path("dashboard/", views_reports.dashboard, name="dashboard"),
    path("publishers/", views_reports.publishers, name="publishers"),
    path("calls/", views_reports.calls, name="calls"),
    path("blacklist/", views_reports.blacklist, name="blacklist"),
    path("dids/", views_reports.dids, name="dids"),
    path("follow-ups/", views_reports.follow_ups, name="follow_ups"),
    path("email-alerts/", views_reports.email_alerts, name="email_alerts"),
    path("email-alerts/<rid:alert_id>/", views_alerts.alert_answer, name="alert_answer"),
    path("reports/", views_reports.reports, name="reports"),
    path("requests/", views_requests.request_list, name="requests"),
    path("requests/new/", views_requests.request_new, name="request_new"),
    path("requests/<slug:reference>/", views_requests.request_detail, name="request_detail"),
    path("requests/<slug:reference>/files/<rid:file_id>/", views_requests.attachment, name="attachment"),
]
