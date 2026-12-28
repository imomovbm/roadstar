from django.contrib.staticfiles.views import serve
from django.shortcuts import redirect


def index(request):
    if not request.user.is_authenticated:
        return redirect("users:login")
    return redirect("users:index")


def uncollected_static(request, path):
    response = serve(request, path, insecure=True)
    response['Cache-Control'] = 'public, max-age=31536000, immutable'  # the URL carries a version
    return response
