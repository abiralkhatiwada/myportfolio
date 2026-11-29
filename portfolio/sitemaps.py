from django.contrib import sitemaps
from django.urls import reverse

from .models import BlogPost, FlutterApp


class StaticViewSitemap(sitemaps.Sitemap):
    changefreq = "weekly"
    priority = 0.5

    def items(self):
        return [
            "portfolio:home",
            "portfolio:blog_list",
            "portfolio:app_list",
        ]

    def location(self, item):
        return reverse(item)


class BlogSitemap(sitemaps.Sitemap):
    changefreq = "weekly"
    priority = 0.8

    def items(self):
        return BlogPost.objects.filter(is_published=True)

    def location(self, obj):
        return reverse("portfolio:blog_detail", kwargs={"slug": obj.slug})

    def lastmod(self, obj):
        return obj.updated_at


class AppSitemap(sitemaps.Sitemap):
    changefreq = "monthly"
    priority = 0.7

    def items(self):
        return FlutterApp.objects.filter(is_published=True)

    def location(self, obj):
        return reverse("portfolio:app_detail", kwargs={"slug": obj.slug})