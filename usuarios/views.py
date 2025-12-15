from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect
from django.contrib import messages
from django.urls import reverse


def _get_user_role(user):
    # Orden: ADMIN > AGENCIA > BI
    if user.groups.filter(name="ADMIN").exists():
        return "ADMIN"
    if user.groups.filter(name="AGENCIA").exists():
        return "AGENCIA"
    if user.groups.filter(name="BI").exists():
        return "BI"
    return "NONE"


def _safe_next(request):
    """
    Obtiene ?next=... de forma segura.
    Si no viene, devuelve None.
    """
    nxt = request.GET.get("next") or request.POST.get("next") or ""
    nxt = nxt.strip()
    return nxt or None


def login_view(request):
    # Si ya está logueado -> directo al post login
    if request.user.is_authenticated:
        return redirect("post_login_redirect")

    next_url = _safe_next(request)

    if request.method == "POST":
        username = (request.POST.get("username") or "").strip()
        password = request.POST.get("password") or ""

        user = authenticate(request, username=username, password=password)

        if user is None:
            messages.error(request, "Usuario o contraseña incorrectos.")
            return render(request, "usuarios/login.html", {"next": next_url})

        if not user.is_active:
            messages.error(request, "Tu usuario está desactivado. Contacta al administrador.")
            return render(request, "usuarios/login.html", {"next": next_url})

        login(request, user)

        # Si venía un next (ej: quiso entrar al dashboard), respétalo.
        if next_url:
            return redirect(next_url)

        return redirect("post_login_redirect")

    return render(request, "usuarios/login.html", {"next": next_url})


@login_required
def post_login_redirect(request):
    role = _get_user_role(request.user)

    # ✅ Por ahora: ADMIN y BI entran al BI (dashboard_home)
    # (Admin "ve todo" porque tu decorador permite ADMIN)
    if role in ("ADMIN", "BI"):
        return redirect("dashboard_home")

    # ✅ Por ahora AGENCIA también entra al BI (si luego haces dashboard_agencia, lo cambiamos)
    if role == "AGENCIA":
        return redirect("dashboard_home")

    return redirect("acceso_denegado")


@login_required
def logout_view(request):
    logout(request)
    return redirect("login")


@login_required
def acceso_denegado(request):
    return render(request, "usuarios/acceso_denegado.html", status=403)
