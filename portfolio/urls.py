from django.urls import path

from . import views

app_name = "portfolio"

urlpatterns = [
    # Core & static endpoints
    path("", views.home, name="home"),
    path("robots.txt", views.robots_txt, name="robots_txt"),
    path("privacy-policy/", views.privacy_policy, name="privacy_policy"),

    # Blog
    path("blog/", views.blog_list, name="blog_list"),
    path("blog/<slug:slug>/", views.blog_detail, name="blog_detail"),

    # Flutter apps
    path("apps/", views.app_list, name="app_list"),
    path("apps/<slug:slug>/", views.app_detail, name="app_detail"),

    # Contact
    path("contact/submit/", views.contact_submit, name="contact_submit"),
    path(
        "contact/verify/",
        views.verify_contact_email,
        name="verify_contact_email",
    ),
]