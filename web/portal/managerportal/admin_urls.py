"""The admin's addresses for the manager portal. Included in portal/urls.py (names start with pa_)."""
from django.urls import path

from . import admin_views as v

urlpatterns = [
    path("portal-admin/managers/", v.managers, name="pa_managers"),
    path("portal-admin/managers/new/", v.manager_new, name="pa_manager_new"),
    path("portal-admin/pending/", v.pending_page, name="pa_pending"),
    path("portal-admin/managers/<rid:pk>/login-as/", v.manager_login_as, name="pa_login_as"),
    path("portal-admin/managers/<rid:pk>/", v.manager_detail, name="pa_manager"),
    path("portal-admin/managers/<rid:pk>/email/", v.manager_email, name="pa_manager_email"),
    path("portal-admin/managers/<rid:pk>/active/", v.manager_active, name="pa_manager_active"),
    path("portal-admin/managers/<rid:pk>/permissions/", v.manager_permissions, name="pa_manager_permissions"),
    path("portal-admin/managers/<rid:pk>/publishers/", v.manager_publishers, name="pa_manager_publishers"),
    path("portal-admin/managers/<rid:pk>/password-link/", v.manager_link, name="pa_manager_link"),
    path("portal-admin/managers/<rid:pk>/2fa-reset/", v.manager_2fa_reset, name="pa_manager_2fa_reset"),
    path("portal-admin/managers/<rid:pk>/remove-password/", v.manager_unpassword, name="pa_manager_unpassword"),
    path("portal-admin/requests/", v.requests_list, name="pa_requests"),
    path("portal-admin/requests/read/", v.requests_read, name="pa_requests_read"),
    path("portal-admin/requests/<slug:reference>/", v.request_detail, name="pa_request"),
    path("portal-admin/requests/<slug:reference>/files/<rid:file_id>/", v.request_file, name="pa_request_file"),
    path("portal-admin/requests/<slug:reference>/email/<rid:notice_id>/retry/", v.request_retry, name="pa_request_retry"),
    path("portal-admin/requests/<slug:reference>/do/<slug:action>/", v.request_action, name="pa_request_action"),
    path("portal-admin/categories/", v.categories, name="pa_categories"),
    path("portal-admin/categories/ringba/", v.category_add_ringba, name="pa_category_ringba"),
    path("portal-admin/categories/new/", v.category_edit, name="pa_category_new"),
    path("portal-admin/categories/<rid:pk>/", v.category_edit, name="pa_category"),
    path("portal-admin/settings/", v.settings_page, name="pa_settings"),
    path("portal-admin/buyer-check/", v.exposure, name="pa_exposure"),
]
