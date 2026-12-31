from django.urls import path

from . import views


def records(plural, name, prefix):
    """List, add, edit and delete pages for a simple kind of record."""
    return [
        path(f"{plural}/", getattr(views, f"{name}ListPage").as_view(), name=f"{prefix}_list"),
        path(f"{plural}/add/", getattr(views, f"{name}AddPage").as_view(), name=f"{prefix}_add"),
        path(f"{plural}/<int:pk>/", getattr(views, f"{name}EditPage").as_view(), name=f"{prefix}_edit"),
        path(
            f"{plural}/<int:pk>/delete/",
            getattr(views, f"{name}DeletePage").as_view(),
            name=f"{prefix}_delete",
        ),
    ]


urlpatterns = [
    path("products/", views.ProductListPage.as_view(), name="products"),
    path("products/add/", views.ProductAddPage.as_view(), name="product_add"),
    path("products/import/", views.ProductImportPage.as_view(), name="product_import"),
    path(
        "products/import/template/",
        views.ImportTemplateView.as_view(),
        name="product_import_template",
    ),
    path("products/<int:pk>/", views.ProductDetailPage.as_view(), name="product_detail"),
    path("products/<int:pk>/edit/", views.ProductEditPage.as_view(), name="product_edit"),
    path(
        "products/<int:pk>/delete/",
        views.ProductDeletePage.as_view(),
        name="product_delete",
    ),
    *records("categories", "Category", "category"),
    *records("units", "Unit", "unit"),
    *records("warehouses", "Warehouse", "warehouse"),
    path("inventory/", views.StockListPage.as_view(), name="stock_list"),
    path("inventory/movements/", views.MovementListPage.as_view(), name="stock_movements"),
    path("inventory/transfers/", views.TransferListPage.as_view(), name="transfer_list"),
    path("inventory/transfers/add/", views.TransferAddPage.as_view(), name="transfer_add"),
    path(
        "inventory/transfers/<int:pk>/",
        views.TransferDetailPage.as_view(),
        name="transfer_detail",
    ),
    path("inventory/adjust/", views.AdjustmentPage.as_view(), name="adjustment_add"),
]
