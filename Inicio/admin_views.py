from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import (
    login_required,
    permission_required,
)
from django.contrib.auth.models import Group, User
from django.db import transaction
from django.db.models import (
    Q,
    Count,
    IntegerField,
    OuterRef,
    Subquery,
    Value,
)
from django.db.models.functions import Coalesce
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from .models import (
    Reserva,
    ConfiguracionPago,
    PerfilCliente,
    Servicio,
    HorarioAtencion,
    BloqueoHorario,
)

from .admin_forms import (
    BloqueoHorarioForm,
    HorarioAtencionForm,
    ServicioForm,
)


# ==========================================
# RESUMEN DEL PANEL ADMINISTRATIVO
# ==========================================

@login_required(login_url="iniciar_sesion")
@permission_required("Inicio.view_reserva", raise_exception=True)
def panel_administracion(request):

    reservas = Reserva.objects.all()
    hoy = timezone.localdate()

    # La asistente puede consultar indicadores,
    # pero no la información financiera.
    configuracion_pago = (
        ConfiguracionPago.objects.first()
        if request.user.has_perm("Inicio.view_configuracionpago")
        else None
    )

    contexto = {
        "total_reservas": reservas.count(),
        "reservas_pendientes": reservas.filter(
            estado="pendiente"
        ).count(),
        "reservas_confirmadas": reservas.filter(
            estado="confirmada"
        ).count(),
        "reservas_rechazadas": reservas.filter(
            estado="rechazada"
        ).count(),
        "reservas_hoy": reservas.filter(
            fecha=hoy
        ).count(),
        "ultimas_reservas": reservas.order_by(
            "-fecha_creacion"
        )[:8],
        "configuracion_pago": configuracion_pago,
    }

    return render(
        request,
        "administracion/dashboard.html",
        contexto,
    )


# ==========================================
# GESTIÓN DE AGENDA
# ==========================================

@login_required(login_url="iniciar_sesion")
@permission_required("Inicio.view_reserva", raise_exception=True)
def gestion_reservas(request):

    hoy = timezone.localdate()

    busqueda = request.GET.get("q", "").strip()
    estado = request.GET.get("estado", "").strip()
    servicio = request.GET.get("servicio", "").strip()
    vista = request.GET.get("vista", "dia")
    fecha_parametro = request.GET.get("fecha", "")

    if vista not in ["dia", "semana", "mes"]:
        vista = "dia"

    fecha_base = (
        parse_date(fecha_parametro)
        if fecha_parametro
        else hoy
    )

    if not fecha_base:
        fecha_base = hoy

    if vista == "dia":
        inicio = fecha_base
        fin = inicio + timedelta(days=1)

        fecha_anterior = fecha_base - timedelta(days=1)
        fecha_siguiente = fecha_base + timedelta(days=1)

    elif vista == "semana":
        inicio = fecha_base - timedelta(
            days=fecha_base.weekday()
        )
        fin = inicio + timedelta(days=7)

        fecha_anterior = fecha_base - timedelta(days=7)
        fecha_siguiente = fecha_base + timedelta(days=7)

    else:
        inicio = fecha_base.replace(day=1)
        fin = (
            inicio.replace(day=28) + timedelta(days=4)
        ).replace(day=1)

        fecha_anterior = (
            inicio - timedelta(days=1)
        ).replace(day=1)

        fecha_siguiente = fin

    reservas = Reserva.objects.filter(
        fecha__gte=inicio,
        fecha__lt=fin,
    )

    if busqueda:
        reservas = reservas.filter(
            Q(cliente__icontains=busqueda)
            | Q(correo__icontains=busqueda)
            | Q(telefono__icontains=busqueda)
            | Q(servicio__icontains=busqueda)
        )

    estados_validos = dict(Reserva.ESTADOS)

    if estado in estados_validos:
        reservas = reservas.filter(estado=estado)
    else:
        estado = ""

    servicios_disponibles = (
        Reserva.objects.order_by("servicio")
        .values_list("servicio", flat=True)
        .distinct()
    )

    if servicio in servicios_disponibles:
        reservas = reservas.filter(servicio=servicio)
    else:
        servicio = ""

    reservas = reservas.order_by("fecha", "hora")

    seleccion = request.GET.get("seleccion", "")
    reserva_seleccionada = None

    if seleccion.isdigit():
        reserva_seleccionada = reservas.filter(
            id=int(seleccion)
        ).first()

    if reserva_seleccionada is None:
        reserva_seleccionada = reservas.first()

    contexto = {
        "reservas": reservas,
        "estados": Reserva.ESTADOS,
        "busqueda": busqueda,
        "estado_seleccionado": estado,
        "servicio_seleccionado": servicio,
        "servicios_disponibles": servicios_disponibles,
        "vista": vista,
        "fecha_base": fecha_base,
        "fecha_anterior": fecha_anterior,
        "fecha_siguiente": fecha_siguiente,
        "rango_inicio": inicio,
        "rango_fin": fin - timedelta(days=1),
        "total_reservas": reservas.count(),
        "reserva_seleccionada": reserva_seleccionada,
    }

    return render(
        request,
        "administracion/reservas.html",
        contexto,
    )


# ==========================================
# ACTUALIZAR ESTADO DE UNA RESERVA
# ==========================================

@login_required(login_url="iniciar_sesion")
@permission_required("Inicio.change_reserva", raise_exception=True)
@require_POST
def actualizar_estado_reserva(request, reserva_id):

    reserva = get_object_or_404(
        Reserva,
        id=reserva_id,
    )

    nuevo_estado = request.POST.get("estado", "")
    estados_validos = dict(Reserva.ESTADOS)

    if nuevo_estado not in estados_validos:
        messages.error(
            request,
            "El estado seleccionado no es válido.",
        )
        return redirect("gestion_reservas")

    reserva.estado = nuevo_estado
    reserva.save(update_fields=["estado"])

    messages.success(
        request,
        f"Se actualizó la reserva de {reserva.cliente}.",
    )

    return redirect("gestion_reservas")


# ==========================================
# GESTIÓN DE CLIENTES
# ==========================================

@login_required(login_url="iniciar_sesion")
@permission_required("Inicio.view_perfilcliente", raise_exception=True)
def gestion_clientes(request):

    reservas_por_cliente = (
        Reserva.objects.filter(
            correo__iexact=OuterRef("usuario__email")
        )
        .order_by()
        .values("correo")
        .annotate(total=Count("id"))
        .values("total")[:1]
    )

    clientes = (
        PerfilCliente.objects
        .select_related("usuario")
        .annotate(
            total_reservas=Coalesce(
                Subquery(
                    reservas_por_cliente,
                    output_field=IntegerField(),
                ),
                Value(0),
            )
        )
        .order_by("usuario__first_name")
    )

    busqueda = request.GET.get("q", "").strip()

    if busqueda:
        clientes = clientes.filter(
            Q(usuario__first_name__icontains=busqueda)
            | Q(usuario__email__icontains=busqueda)
            | Q(telefono__icontains=busqueda)
        )

    estado = request.GET.get("estado", "")

    if estado == "activo":
        clientes = clientes.filter(
            usuario__is_active=True
        )

    elif estado == "inactivo":
        clientes = clientes.filter(
            usuario__is_active=False
        )

    contexto = {
        "clientes": clientes,
        "busqueda": busqueda,
        "estado_seleccionado": estado,
        "total_clientes": clientes.count(),
    }

    return render(
        request,
        "administracion/clientes.html",
        contexto,
    )


# ==========================================
# GESTIÓN DE ABONOS Y PAGOS
# ==========================================

@login_required(login_url="iniciar_sesion")
@permission_required(
    (
        "Inicio.view_reserva",
        "Inicio.view_configuracionpago",
    ),
    raise_exception=True,
)
def gestion_abonos(request):

    if (
        request.method == "POST"
        and not request.user.has_perm(
            "Inicio.change_configuracionpago"
        )
    ):
        return HttpResponseForbidden(
            "No tienes permisos para modificar la configuración de pagos."
        )

    configuracion_pago = ConfiguracionPago.objects.first()

    if request.method == "POST":

        porcentaje = request.POST.get(
            "porcentaje_abono", ""
        ).strip()

        forma_pago = request.POST.get(
            "forma_pago", ""
        ).strip()

        instrucciones = request.POST.get(
            "instrucciones", ""
        ).strip()

        try:
            porcentaje_validado = int(porcentaje)

            if not 1 <= porcentaje_validado <= 100:
                raise ValueError

            if len(forma_pago) > 60:
                raise ValueError

        except (ValueError, TypeError):
            messages.error(
                request,
                "Ingresa un porcentaje entre 1 y 100 y una forma de pago de máximo 60 caracteres.",
            )

        else:
            if configuracion_pago is None:
                configuracion_pago = ConfiguracionPago()

            configuracion_pago.porcentaje_abono = porcentaje_validado
            configuracion_pago.forma_pago = forma_pago
            configuracion_pago.instrucciones = instrucciones

            configuracion_pago.save()

            messages.success(
                request,
                "La configuración de pagos se actualizó correctamente.",
            )

            return redirect("gestion_abonos")

    reservas = Reserva.objects.all().order_by(
        "-fecha",
        "-hora",
    )

    busqueda = request.GET.get("q", "").strip()

    if busqueda:
        reservas = reservas.filter(
            Q(cliente__icontains=busqueda)
            | Q(correo__icontains=busqueda)
            | Q(telefono__icontains=busqueda)
            | Q(servicio__icontains=busqueda)
        )

    estado = request.GET.get("estado", "")
    estados_validos = dict(Reserva.ESTADOS)

    if estado in estados_validos:
        reservas = reservas.filter(estado=estado)
    else:
        estado = ""

    contexto = {
        "configuracion_pago": configuracion_pago,
        "reservas": reservas,
        "busqueda": busqueda,
        "estado_seleccionado": estado,
        "estados": Reserva.ESTADOS,
        "total_abonos_pendientes": Reserva.objects.filter(
            estado="pendiente"
        ).count(),
        "total_reservas": reservas.count(),
    }

    return render(
        request,
        "administracion/abonos.html",
        contexto,
    )


# ==========================================
# CENTRO DE NOTIFICACIONES
# ==========================================

@login_required(login_url="iniciar_sesion")
@permission_required("Inicio.view_reserva", raise_exception=True)
def gestion_notificaciones(request):

    reservas = Reserva.objects.all().order_by(
        "-fecha_creacion"
    )

    estado = request.GET.get("estado", "").strip()
    estados_validos = dict(Reserva.ESTADOS)

    if estado in estados_validos:
        reservas = reservas.filter(estado=estado)
    else:
        estado = ""

    busqueda = request.GET.get("q", "").strip()

    if busqueda:
        reservas = reservas.filter(
            Q(cliente__icontains=busqueda)
            | Q(correo__icontains=busqueda)
            | Q(telefono__icontains=busqueda)
            | Q(servicio__icontains=busqueda)
        )

    contexto = {
        "reservas": reservas[:30],
        "total_notificaciones": reservas.count(),
        "pendientes": Reserva.objects.filter(
            estado="pendiente"
        ).count(),
        "confirmadas": Reserva.objects.filter(
            estado="confirmada"
        ).count(),
        "rechazadas": Reserva.objects.filter(
            estado="rechazada"
        ).count(),
        "estados": Reserva.ESTADOS,
        "estado_seleccionado": estado,
        "busqueda": busqueda,
    }

    return render(
        request,
        "administracion/notificaciones.html",
        contexto,
    )


# ==========================================
# GESTIÓN DE SERVICIOS
# ==========================================

@login_required(login_url="iniciar_sesion")
@permission_required("Inicio.view_servicio", raise_exception=True)
def gestion_servicios(request):

    servicios = Servicio.objects.all()

    busqueda = request.GET.get("q", "").strip()
    estado = request.GET.get("estado", "").strip()

    if busqueda:
        servicios = servicios.filter(
            Q(nombre__icontains=busqueda)
        )

    if estado == "activo":
        servicios = servicios.filter(activo=True)

    elif estado == "inactivo":
        servicios = servicios.filter(activo=False)

    elif estado != "":
        estado = ""

    servicios = servicios.order_by(
        "orden",
        "nombre",
    )

    contexto = {
        "servicios": servicios,
        "busqueda": busqueda,
        "estado_seleccionado": estado,
        "total_servicios": Servicio.objects.count(),
        "servicios_activos": Servicio.objects.filter(
            activo=True
        ).count(),
        "servicios_inactivos": Servicio.objects.filter(
            activo=False
        ).count(),
    }

    return render(
        request,
        "administracion/servicios.html",
        contexto,
    )


@login_required(login_url="iniciar_sesion")
@permission_required("Inicio.add_servicio", raise_exception=True)
def crear_servicio(request):

    form = ServicioForm(request.POST or None)

    if request.method == "POST" and form.is_valid():

        servicio = form.save()

        messages.success(
            request,
            f"El servicio '{servicio.nombre}' se creó correctamente.",
        )

        return redirect("gestion_servicios")

    return render(
        request,
        "administracion/servicio_form.html",
        {
            "form": form,
            "titulo": "Agregar servicio",
            "texto_boton": "Guardar servicio",
        },
    )


@login_required(login_url="iniciar_sesion")
@permission_required("Inicio.change_servicio", raise_exception=True)
def editar_servicio(request, servicio_id):

    servicio = get_object_or_404(
        Servicio,
        id=servicio_id,
    )

    form = ServicioForm(
        request.POST or None,
        instance=servicio,
    )

    if request.method == "POST" and form.is_valid():

        servicio = form.save()

        messages.success(
            request,
            f"El servicio '{servicio.nombre}' se actualizó correctamente.",
        )

        return redirect("gestion_servicios")

    return render(
        request,
        "administracion/servicio_form.html",
        {
            "form": form,
            "servicio": servicio,
            "titulo": "Editar servicio",
            "texto_boton": "Guardar cambios",
        },
    )


@login_required(login_url="iniciar_sesion")
@permission_required("Inicio.change_servicio", raise_exception=True)
@require_POST
def cambiar_estado_servicio(request, servicio_id):

    servicio = get_object_or_404(
        Servicio,
        id=servicio_id,
    )

    servicio.activo = not servicio.activo
    servicio.save(update_fields=["activo"])

    if servicio.activo:
        messages.success(
            request,
            f"El servicio '{servicio.nombre}' está activo.",
        )
    else:
        messages.success(
            request,
            f"El servicio '{servicio.nombre}' fue desactivado.",
        )

    return redirect("gestion_servicios")


# ==========================================
# GESTIÓN DE HORARIOS DE ATENCIÓN Y BLOQUEOS
# ==========================================

@login_required(login_url="iniciar_sesion")
@permission_required(
    (
        "Inicio.view_horarioatencion",
        "Inicio.view_bloqueohorario",
    ),
    raise_exception=True,
)
def gestion_horarios(request):

    bloqueo_en_edicion = None

    # Crear o editar un bloqueo.
    if request.method == "POST":

        bloqueo_id = request.POST.get(
            "bloqueo_id", ""
        ).strip()

        permiso_requerido = (
            "Inicio.change_bloqueohorario"
            if bloqueo_id
            else "Inicio.add_bloqueohorario"
        )

        if not request.user.has_perm(permiso_requerido):
            return HttpResponseForbidden(
                "No tienes permisos para modificar los bloqueos."
            )

        if bloqueo_id:
            bloqueo_en_edicion = get_object_or_404(
                BloqueoHorario,
                pk=bloqueo_id,
            )

        form_bloqueo = BloqueoHorarioForm(
            request.POST,
            instance=bloqueo_en_edicion,
        )

        if form_bloqueo.is_valid():

            bloqueo = form_bloqueo.save()

            messages.success(
                request,
                f"Se guardó el bloqueo del {bloqueo.fecha:%d/%m/%Y}.",
            )

            return redirect("gestion_horarios")

    else:

        bloqueo_id = request.GET.get(
            "editar_bloqueo", ""
        ).strip()

        if bloqueo_id:

            if not request.user.has_perm(
                "Inicio.change_bloqueohorario"
            ):
                return HttpResponseForbidden(
                    "No tienes permisos para editar los bloqueos."
                )

            bloqueo_en_edicion = get_object_or_404(
                BloqueoHorario,
                pk=bloqueo_id,
            )

            form_bloqueo = BloqueoHorarioForm(
                instance=bloqueo_en_edicion,
            )

        else:
            form_bloqueo = BloqueoHorarioForm()

    # Consultar los horarios semanales.
    horarios = HorarioAtencion.objects.all().order_by(
        "dia_semana",
        "hora_apertura",
    )

    dia = request.GET.get("dia", "").strip()

    if dia:
        try:
            dia_numero = int(dia)

            if dia_numero not in dict(
                HorarioAtencion.DIAS_SEMANA
            ):
                dia = ""
            else:
                horarios = horarios.filter(
                    dia_semana=dia_numero
                )

        except (TypeError, ValueError):
            dia = ""

    contexto = {
        "horarios": horarios,
        "dias_semana": HorarioAtencion.DIAS_SEMANA,
        "dia_seleccionado": dia,
        "total_horarios": HorarioAtencion.objects.count(),
        "horarios_activos": HorarioAtencion.objects.filter(
            activo=True
        ).count(),
        "horarios_inactivos": HorarioAtencion.objects.filter(
            activo=False
        ).count(),
        "bloqueos_agenda": BloqueoHorario.objects.all(),
        "form_bloqueo": form_bloqueo,
        "bloqueo_en_edicion": bloqueo_en_edicion,
    }

    return render(
        request,
        "administracion/horarios.html",
        contexto,
    )


# ==========================================
# ELIMINAR BLOQUEO DE AGENDA
# ==========================================

@login_required(login_url="iniciar_sesion")
@permission_required("Inicio.delete_bloqueohorario", raise_exception=True)
@require_POST
def eliminar_bloqueo_horario(request, bloqueo_id):

    bloqueo = get_object_or_404(
        BloqueoHorario,
        pk=bloqueo_id,
    )

    bloqueo.delete()

    messages.success(
        request,
        "Se eliminó el bloqueo de la agenda.",
    )

    return redirect("gestion_horarios")


# ==========================================
# GUARDAR CONFIGURACIÓN SEMANAL
# ==========================================

def _guardar_horarios_semanales(form):

    dias_guardados = []

    with transaction.atomic():

        for numero_dia, nombre_dia in HorarioAtencion.DIAS_SEMANA:

            horarios_dia = HorarioAtencion.objects.filter(
                dia_semana=numero_dia
            ).order_by("pk")

            # Comprobar si el día está seleccionado.
            if form.cleaned_data.get(f"dia_{numero_dia}"):

                # Buscar un horario activo.
                horario = (
                    horarios_dia.filter(activo=True).first()
                    or horarios_dia.first()
                )

                # Crear si no existe.
                if horario is None:
                    horario = HorarioAtencion(
                        dia_semana=numero_dia
                    )

                # Guardar configuración.
                horario.hora_apertura = form.cleaned_data[
                    f"apertura_{numero_dia}"
                ]

                horario.hora_cierre = form.cleaned_data[
                    f"cierre_{numero_dia}"
                ]

                horario.intervalo_minutos = int(
                    form.cleaned_data[
                        f"intervalo_{numero_dia}"
                    ]
                )

                horario.activo = True
                horario.save()

                # Desactivar horarios antiguos del mismo día.
                horarios_dia.exclude(
                    pk=horario.pk
                ).update(activo=False)

                dias_guardados.append(
                    str(nombre_dia)
                )

            else:

                # Día no seleccionado: desactivar sus horarios.
                horarios_dia.update(
                    activo=False
                )

    return dias_guardados


# ==========================================
# CREAR HORARIOS DE ATENCIÓN
# ==========================================

@login_required(login_url="iniciar_sesion")
@permission_required(
    "Inicio.add_horarioatencion",
    raise_exception=True,
)
def crear_horario(request):

    form = HorarioAtencionForm(
        request.POST or None
    )

    if request.method == "POST" and form.is_valid():

        dias_guardados = _guardar_horarios_semanales(
            form
        )

        if dias_guardados:

            messages.success(
                request,
                "Se actualizaron los horarios de atención para: "
                + ", ".join(dias_guardados)
                + "."
            )

        else:

            messages.warning(
                request,
                "No hay días de atención habilitados. "
                "No se podrán realizar reservas."
            )

        return redirect("gestion_horarios")

    return render(
        request,
        "administracion/horario_form.html",
        {
            "form": form,
            "titulo": "Configurar días de atención",
            "texto_boton": "Guardar horarios",
        },
    )


# ==========================================
# EDITAR HORARIOS DE ATENCIÓN
# ==========================================

@login_required(login_url="iniciar_sesion")
@permission_required(
    "Inicio.change_horarioatencion",
    raise_exception=True,
)
def editar_horario(request, horario_id):

    # Mantener compatibilidad con la URL actual.
    get_object_or_404(
        HorarioAtencion,
        pk=horario_id,
    )

    form = HorarioAtencionForm(
        request.POST or None
    )

    if request.method == "POST" and form.is_valid():

        dias_guardados = _guardar_horarios_semanales(
            form
        )

        if dias_guardados:

            messages.success(
                request,
                "Se actualizaron los horarios de atención para: "
                + ", ".join(dias_guardados)
                + "."
            )

        else:

            messages.warning(
                request,
                "No hay días de atención habilitados. "
                "No se podrán realizar reservas."
            )

        return redirect("gestion_horarios")

    return render(
        request,
        "administracion/horario_form.html",
        {
            "form": form,
            "titulo": "Editar horarios de atención",
            "texto_boton": "Guardar cambios",
        },
    )


# ==========================================
# ACTIVAR Y DESACTIVAR HORARIOS
# ==========================================

@login_required(login_url="iniciar_sesion")
@permission_required("Inicio.change_horarioatencion", raise_exception=True)
@require_POST
def cambiar_estado_horario(request, horario_id):

    horario = get_object_or_404(
        HorarioAtencion,
        id=horario_id,
    )

    horario.activo = not horario.activo
    horario.save(update_fields=["activo"])

    if horario.activo:
        messages.success(
            request,
            "El horario fue activado correctamente.",
        )
    else:
        messages.success(
            request,
            "El horario fue desactivado correctamente.",
        )

    return redirect("gestion_horarios")


# ==========================================
# GESTIÓN DE USUARIOS Y ROLES
# ==========================================

# Todos los roles existentes en el sistema.
# Se conserva Dueña-administradora para identificar
# y mostrar correctamente la cuenta propietaria.
ROLES_RG_BEAUTY = (
    "Dueña-administradora",
    "Administradora",
    "Asistente",
    "Cliente",
)

# Roles que se pueden asignar desde Gestión de usuarios.
# Dueña-administradora queda excluida.
ROLES_ASIGNABLES_RG_BEAUTY = (
    "Administradora",
    "Asistente",
    "Cliente",
)


def _es_duena_administradora(usuario, permiso):
    """
    Verifica que el usuario pertenezca al grupo
    Dueña-administradora y tenga el permiso de Django.
    """
    return (
        usuario.is_authenticated
        and usuario.groups.filter(
            name="Dueña-administradora"
        ).exists()
        and usuario.has_perm(permiso)
    )


@login_required(login_url="iniciar_sesion")
def gestion_usuarios(request):

    if not _es_duena_administradora(
        request.user,
        "auth.view_user",
    ):
        return HttpResponseForbidden(
            "No tienes permisos para gestionar usuarios."
        )

    busqueda = request.GET.get("q", "").strip()

    queryset = User.objects.prefetch_related(
        "groups"
    ).order_by(
        "-date_joined",
        "username",
    )

    if busqueda:
        queryset = queryset.filter(
            Q(username__icontains=busqueda)
            | Q(first_name__icontains=busqueda)
            | Q(last_name__icontains=busqueda)
            | Q(email__icontains=busqueda)
        ).distinct()

    usuarios = []

    for cuenta in queryset:

        roles_usuario = [
            grupo.name
            for grupo in cuenta.groups.all()
            if grupo.name in ROLES_RG_BEAUTY
        ]

        rol_actual = (
            roles_usuario[0]
            if len(roles_usuario) == 1
            else ""
        )

        if len(roles_usuario) > 1:
            etiqueta_rol = (
                "Roles múltiples: " + ", ".join(roles_usuario)
            )
        elif len(roles_usuario) == 1:
            etiqueta_rol = roles_usuario[0]
        else:
            etiqueta_rol = "Sin rol asignado"

        es_cuenta_propietaria = (
            "Dueña-administradora" in roles_usuario
        )

        usuarios.append({
            "usuario": cuenta,
            "rol_actual": rol_actual,
            "rol_etiqueta": etiqueta_rol,
            "puede_modificar": (
                cuenta.pk != request.user.pk
                and not cuenta.is_superuser
                and not es_cuenta_propietaria
            ),
        })

    contexto = {
        "usuarios": usuarios,
        "roles": ROLES_ASIGNABLES_RG_BEAUTY,
        "busqueda": busqueda,
    }

    return render(
        request,
        "administracion/usuarios.html",
        contexto,
    )


@login_required(login_url="iniciar_sesion")
@require_POST
def actualizar_rol_usuario(request, usuario_id):

    if not _es_duena_administradora(
        request.user,
        "auth.change_user",
    ):
        return HttpResponseForbidden(
            "No tienes permisos para modificar roles."
        )

    rol_nuevo = request.POST.get("rol", "").strip()

    # Validar contra los roles asignables.
    # No se permite asignar Dueña-administradora.
    if rol_nuevo not in ROLES_ASIGNABLES_RG_BEAUTY:
        messages.error(
            request,
            "El rol seleccionado no es válido.",
        )
        return redirect("gestion_usuarios")

    with transaction.atomic():

        cuenta = get_object_or_404(
            User.objects.select_for_update(),
            pk=usuario_id,
        )

        if cuenta.pk == request.user.pk:
            messages.error(
                request,
                "No puedes modificar tu propio rol.",
            )
            return redirect("gestion_usuarios")

        if cuenta.is_superuser:
            messages.error(
                request,
                "No puedes modificar una cuenta superusuario desde este módulo.",
            )
            return redirect("gestion_usuarios")

        roles_actuales = list(
            cuenta.groups.filter(
                name__in=ROLES_RG_BEAUTY
            ).values_list(
                "name",
                flat=True,
            )
        )

        # Las cuentas propietarias no pueden cambiar de rol.
        if "Dueña-administradora" in roles_actuales:
            messages.error(
                request,
                "No puedes modificar el rol de una cuenta propietaria desde este módulo.",
            )
            return redirect("gestion_usuarios")

        grupo_nuevo, _ = Group.objects.get_or_create(
            name=rol_nuevo
        )

        grupos_adicionales = list(
            cuenta.groups.exclude(
                name__in=ROLES_RG_BEAUTY
            )
        )

        cuenta.groups.set(
            grupos_adicionales + [grupo_nuevo]
        )

    messages.success(
        request,
        f"El rol de {cuenta.username} se actualizó correctamente.",
    )

    return redirect("gestion_usuarios")


@login_required(login_url="iniciar_sesion")
@require_POST
def cambiar_estado_usuario(request, usuario_id):

    if not _es_duena_administradora(
        request.user,
        "auth.change_user",
    ):
        return HttpResponseForbidden(
            "No tienes permisos para modificar cuentas."
        )

    nuevo_estado = request.POST.get(
        "estado", ""
    ).strip()

    if nuevo_estado not in ("activar", "desactivar"):
        messages.error(
            request,
            "La acción solicitada no es válida.",
        )
        return redirect("gestion_usuarios")

    with transaction.atomic():

        cuenta = get_object_or_404(
            User.objects.select_for_update(),
            pk=usuario_id,
        )

        if cuenta.pk == request.user.pk:
            messages.error(
                request,
                "No puedes desactivar tu propia cuenta.",
            )
            return redirect("gestion_usuarios")

        if cuenta.is_superuser:
            messages.error(
                request,
                "No puedes modificar una cuenta superusuario desde este módulo.",
            )
            return redirect("gestion_usuarios")

        # Proteger cualquier cuenta que tenga el rol propietario.
        if cuenta.groups.filter(
            name="Dueña-administradora"
        ).exists():
            messages.error(
                request,
                "No puedes modificar el estado de una cuenta propietaria desde este módulo.",
            )
            return redirect("gestion_usuarios")

        if nuevo_estado == "desactivar":

            if not cuenta.is_active:
                messages.info(
                    request,
                    "La cuenta ya se encuentra desactivada.",
                )
                return redirect("gestion_usuarios")

            cuenta.is_active = False
            cuenta.save(update_fields=["is_active"])

            messages.success(
                request,
                f"La cuenta de {cuenta.username} fue desactivada.",
            )

        else:

            if cuenta.is_active:
                messages.info(
                    request,
                    "La cuenta ya se encuentra activa.",
                )
                return redirect("gestion_usuarios")

            cuenta.is_active = True
            cuenta.save(update_fields=["is_active"])

            messages.success(
                request,
                f"La cuenta de {cuenta.username} fue activada.",
            )

    return redirect("gestion_usuarios")