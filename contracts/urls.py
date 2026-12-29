from django.urls import path
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from . import agreement_views, didox_views, message_views, views

app_name = "contracts"

urlpatterns = [
    path("", login_required(views.index), name="index"),
    path("<int:pk>/", login_required(views.contract_detail), name="detail"),

    path("context/<int:pk>/", login_required(views.contract_context), name="context"),

    path("context/<int:pk>/preview/", login_required(views.preview_context), name="preview_context"),
    path("template/<int:pk>/", login_required(views.contract_template), name="template"),
    path("template/<int:pk>/preview/", login_required(views.preview_template), name="preview_template"),
    path("clauses/save/", login_required(views.save_clause), name="save_clause"),
    path("clauses/<int:pk>/delete/", login_required(views.delete_clause), name="delete_clause"),
    # Addresses of the older pages, for bookmarks
    path("context/<int:pk>/change/<int:num>/", lambda request, pk, num: redirect("contracts:context", pk)),
    path("context/new/<int:pk>/", lambda request, pk: redirect("contracts:context", pk)),
    path("additional/<int:pk>/<int:num>/", agreement_views.show_agreement, name="additional"),
    path("add-additional/<int:pk>/", agreement_views.edit_agreement, name="add_additional"),
    path("additional/<int:pk>/<int:num>/edit/", agreement_views.edit_agreement, name="edit_additional"),
    path("additional/<int:pk>/<int:num>/delete/", agreement_views.remove_agreement, name="delete_additional"),

    path("delete/<int:pk>/", login_required(views.delete_contract), name="delete"), 
    path("close/<int:pk>/", login_required(views.close_contract), name="close"),   
    path("cancel/<int:pk>/", login_required(views.cancel_contract), name="cancel"),   

    path("create/withcompany/", login_required(views.create_contract_company), name="create_contract_company"),   
    path("create/with-yatt/", login_required(views.create_contract_yatt), name="create_contract_yatt"),   
    path("create/withperson/", login_required(views.create_contract_person), name="create_contract_person"),   
    
    path("edit/company/<int:pk>/", login_required(views.edit_contract_company), name="edit_contract_company"),
    path("edit/yatt/<int:pk>/", login_required(views.edit_contract_company), name="edit_contract_yatt"),
    path("edit/person/<int:pk>/", login_required(views.edit_contract_person), name="edit_contract_person"),

    path("notifications/", message_views.index, name="messages"),
    path("notifications/read/", message_views.mark_read, name="read_all_messages"),
    path("notifications/<int:pk>/read/", message_views.mark_read, name="read_message"),
    path("notifications/<int:pk>/resend/", login_required(views.resend_notification), name="resend_notification"),

    path("<int:pk>/didox/send/", didox_views.send, name="didox_send"),
    path("<int:pk>/didox/to-sign/", didox_views.to_sign, name="didox_to_sign"),
    path("<int:pk>/didox/sign/", didox_views.sign, name="didox_sign"),
    path("<int:pk>/didox/check/", didox_views.check, name="didox_check"),
    path("<int:pk>/didox/delete-draft/", didox_views.delete_draft, name="didox_delete_draft"),
    path("<int:pk>/didox/pdf/", didox_views.pdf, name="didox_pdf"),

    path("public/<int:pk>/", login_required(views.make_public_contract), name="public_contract"),
    path("public/<int:pk>/agreement/<int:num>", agreement_views.make_public_agreement, name="public_agreement"),
    
    path("pdf/<uuid:token>/", login_required(views.contract_pdf_view), name="pdf"),
    path("docx/<uuid:token>/", login_required(views.contract_docx_view), name="docx"),
    path("public-pdf/<uuid:token>/", views.public_contract_pdf_view, name="public_contract_pdf"),

    path("pdf/<uuid:token>/agreement/<int:num>/", agreement_views.agreement_pdf_view, name="agreement_pdf"),
    path("docx/<uuid:token>/agreement/<int:num>/", agreement_views.agreement_docx_view, name="agreement_docx"),
    path("public-pdf/<uuid:token>/agreement/<int:num>/", agreement_views.public_agreement_pdf_view, name="public_agreement_pdf_view"),
    
    path("canceled-pdf/<uuid:token>/", views.contract_canceled_pdf_view, name="canceled_pdf"),
]


#pip install qrcode[pil]
# pip install reportlab
