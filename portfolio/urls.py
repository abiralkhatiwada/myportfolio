from django.urls import path
from . import views

app_name = "portfolio"

urlpatterns = [
    path("", views.home, name="home"),
    path("robots.txt", views.robots_txt, name="robots_txt"),
    path("blog/", views.blog_list, name="blog_list"),
    path("blog/<slug:slug>/", views.blog_detail, name="blog_detail"),
    path("apps/", views.app_list, name="app_list"),
    path("apps/<slug:slug>/", views.app_detail, name="app_detail"),
    path("contact/submit/", views.contact_submit, name="contact_submit"),
    path("privacy-policy/", views.privacy_policy, name="privacy_policy"),
]
