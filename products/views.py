from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from contracts.services import parse_decimal
from users.decorators import department_required
from users.listing import paginate
from users.models import UserProfile
from users.saving import page_before, save_checked
from . import kinds
from .models import Mahsulot
from django.shortcuts import get_object_or_404, render, redirect
from django.contrib import messages


@department_required
def index(request):
    products = Mahsulot.objects.filter(category=request.profile.department.category)
    query = request.GET.get('q', '').strip()
    for word in query.split():
        products = products.filter(
            Q(item_name__icontains=word) | Q(code__icontains=word) | Q(cypher_code__icontains=word))

    counts = products.aggregate(
        active=Count('id', filter=Q(deleted=False)), archived=Count('id', filter=Q(deleted=True)))
    archived = request.GET.get('status') == 'archived'
    products = products.filter(deleted=archived).order_by('-id')

    return render(request, "products/index.html", {
        "profile": request.profile,
        "page": paginate(request, products, count=counts['archived' if archived else 'active']),
        "query": query,
        "status": 'archived' if archived else 'active',
        "tabs": [('active', _('Sotuvda'), counts['active']), ('archived', _('Arxiv'), counts['archived'])],
    })


@login_required
@require_POST
def archive_product(request, pk):
    """Hide a product from new contracts, or bring it back. Old contracts keep it."""
    product = get_object_or_404(Mahsulot, pk=pk)
    product.deleted = not product.deleted
    product.save(update_fields=['deleted', 'updated_at'])
    if product.deleted:
        messages.success(request, _("%(name)s arxivga olindi.") % {'name': product.item_name})
    else:
        messages.success(request, _("%(name)s yana sotuvda.") % {'name': product.item_name})
    return redirect("products:index")

@login_required
def create_product(request):
    
    profile = get_object_or_404(UserProfile, user=request.user)

    new = Mahsulot(category=profile.department.category if profile.department else None)
    return render(request, "products/detail.html", {
        "profile": profile,
        "category": new.category,
        "kind": kinds.kind_of(new),
        "kinds": kinds.for_script(),
    })


@login_required
def save_product(request):
    if request.method == "POST":
        product_id = request.POST.get("product_id") or None

        if product_id:
            product = get_object_or_404(Mahsulot, pk=product_id)
            created = False
        else:
            # NEW instance, don’t try to look it up by PK
            product = Mahsulot()
            created = True

        # update fields from the form
        product.item_name    = request.POST.get("name")
        product.category     = request.POST.get("category")
        product.code     = request.POST.get("code")
        product.cypher_code     = request.POST.get("cypher_code")
        product.measurement     = request.POST.get("measurement")
        product.default_cost = int(parse_decimal(request.POST.get("cost")))
        picture = request.POST.get("picture", product.picture)
        product.picture = picture if kinds.fits(picture, product.category) else ''
        if not save_checked(request, product):
            return redirect(page_before(request, "products:index"))

        if created:
            messages.success(request, _("Yangi mahsulot saqlandi."))
        else:
            messages.success(request, _("Mahsulot ma'lumotlari yangilandi."))

    return redirect("products:index")

@login_required
def edit_product(request, pk):
    profile = UserProfile.objects.select_related('user', 'department').get(user=request.user)
    product = get_object_or_404(Mahsulot, pk=pk)
    # Order and limit

    return render(request, "products/detail.html", {
        "profile": profile,
        "product": product,
        "category": product.category or (profile.department.category if profile.department else None),
        "kind": kinds.kind_of(product),
        "kinds": kinds.for_script(),
    })
