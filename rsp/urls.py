"""
URL configuration for rsp project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from rsp.pwa import manifest, service_worker
from django.urls import include, path, re_path
from django.conf import settings
from django.conf.urls.static import static
from .protected_media import MEDIA_DIRECTORIES, protected_media


from core.attachment_views import download_extra, download_bundle, download_bundle_primary, download_document_primary

urlpatterns = [
    path("attachments/documents/<str:kind>/<uuid:object_id>/", download_document_primary, name="download_document_primary"),
    path("attachments/<uuid:attachment_id>/primary/", download_bundle_primary, name="download_bundle_primary"),
    path("attachments/<uuid:attachment_id>/all/", download_bundle, name="download_attachment_bundle"),
    path("attachments/<uuid:attachment_id>/", download_extra, name="download_extra_attachment"),
    path("manifest.webmanifest", manifest, name="pwa_manifest"),
    path("sw.js", service_worker, name="pwa_service_worker"),
    path("admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path( "assignments/",include("assignments.urls"),),
    path("messages/",include("messaging.urls"),),
    path("notifications/",include("notifications.urls"), ),
    path("materials/", include("materials.urls")),
    path("cafeteria/",include("cafeteria.urls"),),
    path("online-classes/",include("online_classes.urls"),),
    path("dashboard/",include("dashboard.urls"),),
    path("exams/", include("online_exams.urls")),
    path("reports/",include("reports.urls"),),
    path("language-unit/", include("language_unit.urls")),



]

media_prefix = settings.MEDIA_URL.strip("/")
protected_directories = "|".join(MEDIA_DIRECTORIES)
urlpatterns += [
    re_path(
        rf"^{media_prefix}/(?P<directory>{protected_directories})/(?P<filename>.+)$",
        protected_media,
        name="protected_media",
    ),
]

urlpatterns += static(
    settings.MEDIA_URL,
    document_root=settings.MEDIA_ROOT
)
