from functools import wraps
from django.shortcuts import redirect
from django.urls import reverse
from django.contrib import messages

def rol_requerido(*roles):
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                return redirect(reverse("login"))

            if user.is_superuser:
                return view_func(request, *args, **kwargs)

            user_roles = set(user.groups.values_list("name", flat=True))

            # ✅ ADMIN ve todo
            if "ADMIN" in user_roles:
                return view_func(request, *args, **kwargs)

            # roles requeridos
            if user_roles.intersection(set(roles)):
                return view_func(request, *args, **kwargs)

            messages.error(request, "Acceso denegado: no tienes permisos para ver esta sección.")
            return redirect(reverse("acceso_denegado"))
        return _wrapped
    return decorator
