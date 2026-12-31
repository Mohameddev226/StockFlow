from django.urls import path

from . import views

urlpatterns = [
    path("suppliers/", views.SupplierListPage.as_view(), name="supplier_list"),
    path("suppliers/add/", views.SupplierAddPage.as_view(), name="supplier_add"),
    path("suppliers/<int:pk>/", views.SupplierEditPage.as_view(), name="supplier_edit"),
    path(
        "suppliers/<int:pk>/delete/",
        views.SupplierDeletePage.as_view(),
        name="supplier_delete",
    ),
    path("customers/", views.CustomerListPage.as_view(), name="customer_list"),
    path("customers/add/", views.CustomerAddPage.as_view(), name="customer_add"),
    path("customers/<int:pk>/", views.CustomerEditPage.as_view(), name="customer_edit"),
    path(
        "customers/<int:pk>/delete/",
        views.CustomerDeletePage.as_view(),
        name="customer_delete",
    ),
    path("purchases/", views.PurchaseListPage.as_view(), name="purchase_list"),
    path("purchases/add/", views.PurchaseAddPage.as_view(), name="purchase_add"),
    path("purchases/<int:pk>/", views.PurchaseDetailPage.as_view(), name="purchase_detail"),
    path(
        "purchases/<int:pk>/receive/",
        views.PurchaseReceivePage.as_view(),
        name="purchase_receive",
    ),
    path(
        "purchases/<int:pk>/close/",
        views.PurchaseCloseView.as_view(),
        name="purchase_close",
    ),
    path(
        "purchases/<int:pk>/return/",
        views.PurchaseReturnPage.as_view(),
        name="purchase_return",
    ),
    path("sales/", views.SaleListPage.as_view(), name="sale_list"),
    path("sales/add/", views.SaleAddPage.as_view(), name="sale_add"),
    path("sales/<int:pk>/", views.SaleDetailPage.as_view(), name="sale_detail"),
    path("sales/<int:pk>/pay/", views.SalePayView.as_view(), name="sale_pay"),
    path("sales/<int:pk>/return/", views.SaleReturnPage.as_view(), name="sale_return"),
    path("sales/<int:pk>/invoice/", views.SalePdfView.as_view(), name="sale_invoice"),
    path(
        "sales/<int:pk>/receipt/",
        views.SalePdfView.as_view(kind="receipt"),
        name="sale_receipt",
    ),
    path("returns/", views.ReturnsView.as_view(), name="returns"),
    path("returns/add/", views.ReturnAddPage.as_view(), name="return_add"),
    path("returns/customers/", views.SaleReturnListPage.as_view(), name="return_list"),
    path(
        "returns/suppliers/",
        views.PurchaseReturnListPage.as_view(),
        name="return_supplier_list",
    ),
]
