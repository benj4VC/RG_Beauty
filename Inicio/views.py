import re
from datetime import date, time
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group, User
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from .availability import calcular_horarios_disponibles
from .forms import InicioSesionForm, RegistroClienteForm
from .models import (
    BloqueoHorario,
    ConfiguracionPago,
    Reserva,
    Servicio,
    HorarioAtencion,
)


def inicio(request):
    return render(request, "inicio/Inicio.html")


INFO_CATALOGO_SERVICIOS = {
    "Spa capilar · peinado": {
        "categoria": "Spa capilar",
        "descripcion": "Ritual capilar de cuidado profundo y terminación con peinado.",
        "imagen": "https://images.unsplash.com/photo-1560066984-138dadb4c035?auto=format&fit=crop&w=900&q=82",
    },
    "Corte de cabello hombre": {
        "categoria": "Cortes de cabello",
        "descripcion": "Corte personalizado según estilo y tipo de cabello.",
        "imagen": "https://images.unsplash.com/photo-1503951914875-452162b0f3f1?auto=format&fit=crop&w=900&q=82",
    },
    "Corte de cabello mujer": {
        "categoria": "Cortes de cabello",
        "descripcion": "Diseño de corte personalizado y asesoría de estilo.",
        "imagen": "https://images.unsplash.com/photo-1521590832167-7bcbfaa6381f?auto=format&fit=crop&w=900&q=82",
    },
    "Corte de cabello niños": {
        "categoria": "Cortes de cabello",
        "descripcion": "Atención cuidadosa y cómoda para los más pequeños.",
        "imagen": "https://images.unsplash.com/photo-1599351431202-1e0f0137899a?auto=format&fit=crop&w=900&q=82",
    },
    "Brushing": {
        "categoria": "Peinados y maquillaje",
        "descripcion": "Peinado con movimiento y acabado profesional.",
        "imagen": "https://images.unsplash.com/photo-1560066984-138dadb4c035?auto=format&fit=crop&w=900&q=82",
    },
    "Maquillaje": {
        "categoria": "Peinados y maquillaje",
        "descripcion": "Maquillaje para realzar tus facciones y estilo.",
        "imagen": "https://images.unsplash.com/photo-1571781926291-c477ebfd024b?auto=format&fit=crop&w=900&q=82",
    },
    "Crecimiento": {
        "categoria": "Colorimetría",
        "descripcion": "Retoque de crecimiento con diagnóstico previo.",
        "imagen": "https://images.unsplash.com/photo-1521590832167-7bcbfaa6381f?auto=format&fit=crop&w=900&q=82",
    },
    "Baño de color": {
        "categoria": "Colorimetría",
        "descripcion": "Renovación de tono, brillo y vitalidad del cabello.",
        "imagen": "https://images.unsplash.com/photo-1560066984-138dadb4c035?auto=format&fit=crop&w=900&q=82",
    },
    "Moroccan oil hidratante": {
        "categoria": "Tratamientos capilares",
        "descripcion": "Tratamiento hidratante para suavidad y brillo.",
        "imagen": "https://images.unsplash.com/photo-1503951914875-452162b0f3f1?auto=format&fit=crop&w=900&q=82",
    },
    "Plástica capilar": {
        "categoria": "Tratamientos capilares",
        "descripcion": "Tratamiento intensivo para mejorar la fibra capilar.",
        "imagen": "https://images.unsplash.com/photo-1560066984-138dadb4c035?auto=format&fit=crop&w=900&q=82",
    },
    "Alisado Inoar": {
        "categoria": "Alisados",
        "descripcion": "Alisado profesional sujeto a evaluación capilar.",
        "imagen": "https://images.unsplash.com/photo-1521590832167-7bcbfaa6381f?auto=format&fit=crop&w=900&q=82",
    },
    "Masaje de relajación corporal": {
        "categoria": "Masajes",
        "descripcion": "Experiencia corporal de relajación y bienestar.",
        "imagen": "https://images.unsplash.com/photo-1540555700478-4be289fbecef?auto=format&fit=crop&w=900&q=82",
    },
    "Mentón": {
        "categoria": "Depilación",
        "descripcion": "Depilación facial precisa y cuidadosa.",
        "imagen": "https://images.unsplash.com/photo-1521590832167-7bcbfaa6381f?auto=format&fit=crop&w=900&q=82",
    },
    "Bozo": {
        "categoria": "Depilación",
        "descripcion": "Depilación facial con acabado delicado.",
        "imagen": "https://images.unsplash.com/photo-1560066984-138dadb4c035?auto=format&fit=crop&w=900&q=82",
    },
    "Perfilado de cejas": {
        "categoria": "Depilación",
        "descripcion": "Diseño y definición respetando la forma natural.",
        "imagen": "https://images.unsplash.com/photo-1521590832167-7bcbfaa6381f?auto=format&fit=crop&w=900&q=82",
    },
    "Lifting de pestañas": {
        "categoria": "Pestañas",
        "descripcion": "Curvatura y realce natural de las pestañas.",
        "imagen": "https://images.unsplash.com/photo-1571781926291-c477ebfd024b?auto=format&fit=crop&w=900&q=82",
    },
    "Manicure tradicional": {
        "categoria": "Manicure y pedicure",
        "descripcion": "Cuidado completo y esmaltado tradicional.",
        "imagen": "https://images.unsplash.com/photo-1521590832167-7bcbfaa6381f?auto=format&fit=crop&w=900&q=82",
    },
    "Retiro de esmalte permanente": {
        "categoria": "Manicure y pedicure",
        "descripcion": "Retiro cuidadoso para proteger la uña natural.",
        "imagen": "https://images.unsplash.com/photo-1604654894610-df63bc536371?auto=format&fit=crop&w=900&q=82",
    },
}


def servicios(request):
    servicios_db = Servicio.objects.filter(
        activo=True
    ).order_by("orden", "nombre")

    servicios_catalogo = []

    for servicio in servicios_db:
        informacion = INFO_CATALOGO_SERVICIOS.get(
            servicio.nombre,
            {}
        )

        servicios_catalogo.append({
            "category": informacion.get(
                "categoria",
                "Otros servicios"
            ),
            "title": servicio.nombre,
            "description": informacion.get(
                "descripcion",
                "Servicio disponible en RG Beauty."
            ),
            "duration": formatear_duracion(
                servicio.duracion_minutos
            ),
            "price": servicio.precio,
            "image": informacion.get("imagen", ""),
        })

    return render(
        request,
        "inicio/index.html",
        {
            "servicios_catalogo": servicios_catalogo,
        },
    )


def sobreNosotros(request):
    return render(request, "inicio/sobre_nosotros.html")


@login_required(login_url="iniciar_sesion")
def MiCuenta(request):
    nombre_cliente = (
        request.user.get_full_name().strip() or request.user.email
    )

    iniciales = "".join(
        palabra[0] for palabra in nombre_cliente.split()[:2]
    ).upper()

    return render(
        request,
        "inicio/mi_cuenta.html",
        {
            "nombre_cliente": nombre_cliente,
            "iniciales_cliente": iniciales or nombre_cliente[:2].upper(),
            "perfil_cliente": getattr(
                request.user,
                "perfil_cliente",
                None,
            ),
            "reservas": Reserva.objects.filter(
                correo__iexact=request.user.email
            ).order_by("fecha", "hora"),
        },
    )


def redireccion_por_rol(usuario):
    if usuario.groups.filter(
        name__in=["Dueña-administradora", "Administradora"]
    ).exists():
        return redirect("panel_administracion")

    if usuario.groups.filter(name="Asistente").exists():
        return redirect("gestion_reservas")

    return redirect("mi_cuenta")


def iniciar_sesion(request):
    if request.user.is_authenticated:
        return redireccion_por_rol(request.user)

    form = InicioSesionForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        correo = form.cleaned_data["correo"].strip().lower()
        password = form.cleaned_data["password"]

        usuario = None
        cuentas = User.objects.filter(email__iexact=correo)

        for cuenta in cuentas:
            usuario = authenticate(
                request,
                username=cuenta.username,
                password=password,
            )

            if usuario is not None:
                break

        if usuario is None:
            form.add_error(
                None,
                "El correo o la contraseña no son correctos."
            )

        else:
            login(request, usuario)

            destino = request.POST.get("next", "")

            if url_has_allowed_host_and_scheme(
                destino,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return redirect(destino)

            return redireccion_por_rol(usuario)

    return render(
        request,
        "inicio/iniciar_sesion.html",
        {"form": form},
    )


def registrarse(request):
    if request.user.is_authenticated:
        return redirect("inicio")

    form = RegistroClienteForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                usuario = form.save()

                grupo_cliente, _ = Group.objects.get_or_create(
                    name="Cliente"
                )

                usuario.groups.add(grupo_cliente)

        except IntegrityError:
            form.add_error(
                "correo",
                "Ya existe una cuenta con este correo."
            )

        else:
            login(request, usuario)
            return redirect("mi_cuenta")

    return render(
        request,
        "inicio/registrarse.html",
        {"form": form},
    )


@require_POST
def cerrar_sesion(request):
    logout(request)
    return redirect("inicio")


def formatear_duracion(minutos):
    horas, minutos_restantes = divmod(minutos, 60)

    if horas and minutos_restantes:
        return f"{horas} h {minutos_restantes} min"

    if horas:
        return f"{horas} h"

    return f"{minutos_restantes} min"


@require_GET
def consultar_horarios_disponibles(request):
    fecha = parse_date(request.GET.get("fecha", ""))
    nombre_servicio = request.GET.get("servicio", "").strip()

    if not fecha or fecha < timezone.localdate():
        return JsonResponse(
            {"error": "La fecha indicada no es válida."},
            status=400,
        )

    servicio = Servicio.objects.filter(
        nombre=nombre_servicio,
        activo=True,
    ).first()

    if servicio is None:
        return JsonResponse(
            {"error": "Selecciona un servicio válido."},
            status=400,
        )

    horarios = calcular_horarios_disponibles(
        fecha,
        servicio.duracion_minutos,
    )

    return JsonResponse({
        "horarios": [
            horario.strftime("%H:%M")
            for horario in horarios
        ],
    })


def agendar(request):

    # Obtener la configuración de pagos.
    configuracion = ConfiguracionPago.objects.first()

    # Porcentaje vigente para esta solicitud.
    porcentaje_abono = (
        configuracion.porcentaje_abono
        if configuracion
        else 30
    )

    usuario_autenticado = request.user.is_authenticated

    perfil_cliente = (
        getattr(request.user, "perfil_cliente", None)
        if usuario_autenticado
        else None
    )
    telefono_de_cuenta = perfil_cliente is not None
    servicios_db = Servicio.objects.filter(
        activo=True
    ).order_by("orden", "nombre")

    servicios_visuales = [
        {
            "nombre": servicio.nombre,
            "precio": servicio.precio,
            "duracion": formatear_duracion(
                servicio.duracion_minutos
            ),
            "imagen": servicio.imagen,
        }
        for servicio in servicios_db
    ]

    contexto = {
        "servicios": servicios_db,
        "servicios_visuales": servicios_visuales,
        "servicio_seleccionado": request.GET.get("servicio", ""),
        "configuracion": configuracion,
        "porcentaje_abono": porcentaje_abono,
        "error": "",
        "usuario_autenticado": usuario_autenticado,
        "telefono_de_cuenta": telefono_de_cuenta,
        "dias_atencion": list(
            HorarioAtencion.objects.filter(
                activo=True
            ).values_list(
                "dia_semana",
                flat=True
            ).distinct()
        ),
        "fechas_bloqueadas": [
            fecha.isoformat()
            for fecha in BloqueoHorario.objects.filter(
                todo_el_dia=True,
                fecha__gte=timezone.localdate(),
            ).values_list("fecha", flat=True)
        ],
    }

    if usuario_autenticado:
        contexto.update({
            "cliente": (
                request.user.get_full_name().strip()
                or request.user.email
            ),
            "correo": request.user.email,
            "telefono": (
                perfil_cliente.telefono
                if perfil_cliente
                else request.POST.get("telefono", "").strip()
            ),
        })

    else:
        contexto.update({
            "cliente": request.POST.get("cliente", "").strip(),
            "correo": request.POST.get("correo", "").strip(),
            "telefono": request.POST.get("telefono", "").strip(),
        })

    if request.method == "GET":
        return render(
            request,
            "inicio/agendar.html",
            contexto,
        )

    datos = request.POST

    cliente = contexto["cliente"]
    correo = contexto["correo"]
    telefono = contexto["telefono"]

    servicio = Servicio.objects.filter(
        nombre=datos.get("servicio", ""),
        activo=True,
    ).first()

    try:
        fecha_reserva = date.fromisoformat(
            datos.get("fecha", "")
        )

        hora_reserva = time.fromisoformat(
            datos.get("hora", "")
        )

    except (ValueError, TypeError):
        fecha_reserva = None
        hora_reserva = None

    if not servicio:
        contexto["error"] = "Selecciona un servicio válido."

    elif not fecha_reserva or not hora_reserva:
        contexto["error"] = "Revisa la fecha y el horario."

    elif fecha_reserva < timezone.localdate():
        contexto["error"] = "La fecha debe ser hoy o posterior."

    elif not cliente:
        contexto["error"] = "Escribe tu nombre."

    elif (
        not usuario_autenticado
        and not re.fullmatch(
            r"[^\W\d_]+(?:[ '\u2019-][^\W\d_]+)*",
            " ".join(cliente.split()),
            flags=re.UNICODE,
            )
        ):
        contexto["error"] = (
        "El nombre solo puede contener letras, espacios, "
        "guiones o apóstrofes."
    )

    elif not correo:
        contexto["error"] = "Escribe tu correo."

    elif not telefono:
        contexto["error"] = "Escribe tu teléfono."

    elif (
        not telefono_de_cuenta
        and (
            len(telefono) != 9
            or not telefono.isascii()
            or not telefono.isdigit()
        )
    ):
        contexto["error"] = "El teléfono debe tener exactamente 9 dígitos."

    elif not datos.get("acepta_pendiente"):
        contexto["error"] = (
            "Confirma que entiendes que la reserva queda pendiente."
        )

    elif hora_reserva not in calcular_horarios_disponibles(
        fecha_reserva,
        servicio.duracion_minutos,
    ):
        contexto["error"] = (
            "Ese día u horario no está disponible. Elige otro."
        )

    if contexto["error"]:
        contexto["servicio_seleccionado"] = datos.get(
            "servicio",
            "",
        )

        return render(
            request,
            "inicio/agendar.html",
            contexto,
        )

    # Calcular el monto con el porcentaje vigente.
    monto_abono = (
        servicio.precio * porcentaje_abono + 50
    ) // 100

    try:
        with transaction.atomic():
            reserva = Reserva.objects.create(
                cliente=cliente,
                correo=correo,
                telefono=telefono,
                servicio=servicio.nombre,
                valor_servicio=servicio.precio,
                fecha=fecha_reserva,
                hora=hora_reserva,
                monto_abono=monto_abono,
            )

    except IntegrityError:
        contexto["error"] = (
            "Ese horario acaba de ocuparse. Elige otro."
        )

        contexto["servicio_seleccionado"] = datos.get(
            "servicio",
            "",
        )

        return render(
            request,
            "inicio/agendar.html",
            contexto,
        )

    return render(
        request,
        "inicio/reserva_recibida.html",
        {"reserva": reserva},
    )