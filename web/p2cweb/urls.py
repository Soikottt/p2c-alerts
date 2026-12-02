from django.urls import include, path

# portal.urls first: it registers the "rid" converter that the manager portal uses too
urlpatterns = [
    path("", include("portal.urls")),
    path("manager/", include("portal.managerportal.urls")),
]

handler404 = "portal.views.not_found"
handler500 = "portal.views.server_error"
