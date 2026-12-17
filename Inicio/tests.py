
from datetime import time, timedelta

from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .admin_forms import BloqueoHorarioForm
from .availability import calcular_horarios_disponibles
from .forms import RegistroClienteForm
from .models import BloqueoHorario, HorarioAtencion, Reserva, Servicio


# ==========================================
# VALIDACIÓN DEL FORMULARIO DE REGISTRO
# ==========================================

class RegistroClienteFormValidationTests(TestCase):

    def build_form(self, nombre, telefono):
        return RegistroClienteForm({
            "nombre": nombre,
            "telefono": telefono,
            "correo": "validacion@example.test",
            "password": "LunarQuartz!7082",
            "confirmar_password": "LunarQuartz!7082",
        })

    def test_nombre_rechaza_numeros(self):
        form = self.build_form("Ana2 María", "56912345678")

        self.assertFalse(form.is_valid())
        self.assertIn("nombre", form.errors)

    def test_telefono_rechaza_caracteres_no_numericos(self):
        form = self.build_form("Ana María", "+56 9 1234 5678")

        self.assertFalse(form.is_valid())
        self.assertIn("telefono", form.errors)

    def test_nombre_con_tildes_y_telefono_numerico_son_validos(self):
        form = self.build_form("María-José O'Connor", "005691234567")

        self.assertTrue(form.is_valid(), form.errors)


# ==========================================
# PRUEBAS DE BLOQUEOS Y DISPONIBILIDAD
# ==========================================

@override_settings(STORAGES={
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
})
class BloqueoHorarioTests(TestCase):

    def setUp(self):
        hoy = timezone.localdate()
        dias_hasta_lunes = (7 - hoy.weekday()) % 7 or 7
        self.fecha = hoy + timedelta(days=dias_hasta_lunes)

        # Configurar horarios de atención de lunes a viernes.
        for dia in range(5):
            HorarioAtencion.objects.create(
                dia_semana=dia,
                hora_apertura=time(8, 0),
                hora_cierre=time(19, 0),
                intervalo_minutos=15,
                activo=True,
            )

        # Crear el grupo Administradora para las pruebas.
        self.grupo_administradora, _ = Group.objects.get_or_create(
            name="Administradora"
        )

        # Obtener los permisos necesarios para gestionar bloqueos.
        permisos_horarios = Permission.objects.filter(
            content_type__app_label="Inicio",
            codename__in=[
                "view_horarioatencion",
                "view_bloqueohorario",
                "add_bloqueohorario",
                "change_bloqueohorario",
                "delete_bloqueohorario",
            ],
        )

        self.grupo_administradora.permissions.set(permisos_horarios)

        # Crear servicio de prueba.
        self.servicio = Servicio.objects.create(
            nombre="Servicio de prueba",
            precio=10000,
            duracion_minutos=60,
        )

    def crear_administradora(self, username):
        """
        Crea un usuario de prueba con el grupo Administradora.
        No necesita ser superusuario ni tener is_staff=True.
        """
        administrador = User.objects.create_user(
            username=username,
            password="TestPassword!4826",
            is_staff=False,
        )

        administrador.groups.add(self.grupo_administradora)

        return administrador

    def test_horario_configurado_esta_activo_de_lunes_a_viernes(self):
        disponibles = calcular_horarios_disponibles(
            self.fecha,
            self.servicio.duracion_minutos,
        )

        self.assertEqual(len(disponibles), 41)
        self.assertEqual(disponibles[0], time(8, 0))
        self.assertEqual(disponibles[-1], time(18, 0))

        sabado = self.fecha + timedelta(
            days=(5 - self.fecha.weekday()) % 7
        )

        self.assertEqual(
            calcular_horarios_disponibles(
                sabado,
                self.servicio.duracion_minutos,
            ),
            [],
        )

    def test_bloqueo_parcial_excluye_citas_que_lo_cruzan(self):
        BloqueoHorario.objects.create(
            fecha=self.fecha,
            hora_inicio=time(10, 0),
            hora_fin=time(11, 0),
            motivo="Papeleo",
        )

        disponibles = calcular_horarios_disponibles(
            self.fecha,
            self.servicio.duracion_minutos,
        )

        self.assertIn(time(9, 0), disponibles)
        self.assertIn(time(11, 0), disponibles)
        self.assertNotIn(time(9, 15), disponibles)
        self.assertNotIn(time(10, 0), disponibles)
        self.assertNotIn(time(10, 45), disponibles)

    def test_bloqueo_de_dia_completo_no_ofrece_horarios(self):
        BloqueoHorario.objects.create(
            fecha=self.fecha,
            todo_el_dia=True,
            motivo="Feriado",
        )

        self.assertEqual(
            calcular_horarios_disponibles(self.fecha, 60),
            [],
        )

    def test_formulario_rechaza_bloqueos_que_se_cruzan(self):
        BloqueoHorario.objects.create(
            fecha=self.fecha,
            hora_inicio=time(10, 0),
            hora_fin=time(11, 0),
        )

        form = BloqueoHorarioForm({
            "fecha": self.fecha.isoformat(),
            "todo_el_dia": "",
            "hora_inicio": "10:30",
            "hora_fin": "11:30",
            "motivo": "Otro trámite",
        })

        self.assertFalse(form.is_valid())
        self.assertIn("hora_inicio", form.errors)

    def test_admin_puede_crear_cierre_de_dia_completo(self):
        administrador = self.crear_administradora("admin-cierres")

        self.client.force_login(administrador)

        response = self.client.post(
            reverse("gestion_horarios"),
            {
                "fecha": self.fecha.isoformat(),
                "todo_el_dia": "on",
                "hora_inicio": "",
                "hora_fin": "",
                "motivo": "Feriado",
            },
        )

        self.assertRedirects(response, reverse("gestion_horarios"))

        self.assertTrue(
            BloqueoHorario.objects.filter(
                fecha=self.fecha,
                todo_el_dia=True,
            ).exists()
        )

    def test_admin_puede_editar_y_eliminar_bloqueo(self):
        administrador = self.crear_administradora("admin-ediciones")

        self.client.force_login(administrador)

        bloqueo = BloqueoHorario.objects.create(
            fecha=self.fecha,
            hora_inicio=time(10, 0),
            hora_fin=time(11, 0),
        )

        response = self.client.get(reverse("gestion_horarios"))

        self.assertContains(response, "Bloquear fecha u horario")
        self.assertContains(response, "Fechas y horarios bloqueados")
        self.assertNotContains(response, "Filtrar horarios")
        self.assertNotContains(response, "Bloques de atención")
        self.assertNotContains(response, "Agregar horario")

        response = self.client.get(
            reverse("gestion_horarios"),
            {"editar_bloqueo": bloqueo.pk},
        )

        self.assertContains(response, "Editar bloqueo")
        self.assertContains(response, "Fechas y horarios bloqueados")

        response = self.client.post(
            reverse("gestion_horarios"),
            {
                "bloqueo_id": bloqueo.pk,
                "fecha": self.fecha.isoformat(),
                "todo_el_dia": "",
                "hora_inicio": "11:00",
                "hora_fin": "12:00",
                "motivo": "Reunión",
            },
        )

        self.assertRedirects(response, reverse("gestion_horarios"))

        bloqueo.refresh_from_db()
        self.assertEqual(bloqueo.hora_inicio, time(11, 0))

        response = self.client.post(
            reverse("eliminar_bloqueo_horario", args=[bloqueo.pk])
        )

        self.assertRedirects(response, reverse("gestion_horarios"))

        self.assertFalse(
            BloqueoHorario.objects.filter(pk=bloqueo.pk).exists()
        )

    def test_post_no_puede_reservar_dentro_de_un_bloqueo(self):
        BloqueoHorario.objects.create(
            fecha=self.fecha,
            hora_inicio=time(10, 0),
            hora_fin=time(11, 0),
            motivo="Papeleo",
        )

        response = self.client.post(
            reverse("agendar"),
            {
                "servicio": self.servicio.nombre,
                "fecha": self.fecha.isoformat(),
                "hora": "10:00",
                "cliente": "Ana María",
                "correo": "ana@example.test",
                "telefono": "912345678",
                "acepta_pendiente": "on",
            },
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "Ese día u horario no está disponible. Elige otro.",
        )

        self.assertEqual(Reserva.objects.count(), 0)

    def test_post_rechaza_nombre_manual_con_numeros(self):
        response = self.client.post(
            reverse("agendar"),
            {
                "servicio": self.servicio.nombre,
                "fecha": self.fecha.isoformat(),
                "hora": "10:00",
                "cliente": "Ana2 María",
                "correo": "ana@example.test",
                "telefono": "912345678",
                "acepta_pendiente": "on",
            },
        )

        self.assertContains(
            response,
            "El nombre solo puede contener letras, espacios, guiones o apóstrofes.",
        )
        self.assertEqual(Reserva.objects.count(), 0)

    def test_post_rechaza_telefono_manual_que_no_tiene_nueve_digitos(self):
        response = self.client.post(
            reverse("agendar"),
            {
                "servicio": self.servicio.nombre,
                "fecha": self.fecha.isoformat(),
                "hora": "10:00",
                "cliente": "Ana María",
                "correo": "ana@example.test",
                "telefono": "9123456780",
                "acepta_pendiente": "on",
            },
        )

        self.assertContains(
            response,
            "El teléfono debe tener exactamente 9 dígitos.",
        )
        self.assertEqual(Reserva.objects.count(), 0)

    def test_post_acepta_nombre_con_guion_y_apostrofe(self):
        response = self.client.post(
            reverse("agendar"),
            {
                "servicio": self.servicio.nombre,
                "fecha": self.fecha.isoformat(),
                "hora": "10:00",
                "cliente": "María-José O'Connor",
                "correo": "maria@example.test",
                "telefono": "912345678",
                "acepta_pendiente": "on",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Reserva.objects.count(), 1)
        self.assertEqual(
            Reserva.objects.get().cliente,
            "María-José O'Connor",
        )

    def test_api_devuelve_solo_horarios_disponibles_para_la_fecha(self):
        BloqueoHorario.objects.create(
            fecha=self.fecha,
            hora_inicio=time(10, 0),
            hora_fin=time(11, 0),
        )

        response = self.client.get(
            reverse("consultar_horarios_disponibles"),
            {
                "fecha": self.fecha.isoformat(),
                "servicio": self.servicio.nombre,
            },
        )

        self.assertEqual(response.status_code, 200)

        horarios = response.json()["horarios"]

        self.assertEqual(horarios[0], "08:00")
        self.assertEqual(horarios[-1], "18:00")
        self.assertIn("09:00", horarios)
        self.assertIn("11:00", horarios)
        self.assertNotIn("10:00", horarios)

    def test_api_devuelve_horas_para_servicio_corto_en_un_martes(self):
        self.servicio.duracion_minutos = 15
        self.servicio.save(update_fields=["duracion_minutos"])

        martes = self.fecha + timedelta(
            days=(1 - self.fecha.weekday()) % 7
        )

        response = self.client.get(
            reverse("consultar_horarios_disponibles"),
            {
                "fecha": martes.isoformat(),
                "servicio": self.servicio.nombre,
            },
        )

        self.assertEqual(response.status_code, 200)

        horarios = response.json()["horarios"]

        self.assertEqual(len(horarios), 44)
        self.assertEqual(horarios[0], "08:00")
        self.assertEqual(horarios[-1], "18:45")

    def test_agenda_publica_entrega_dias_atencion_sin_iniciar_sesion(self):
        response = self.client.get(reverse("agendar"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["dias_atencion"],
            [0, 1, 2, 3, 4],
        )
        self.assertContains(response, 'id="asideAbono"')


# ==========================================
# PRUEBAS DE PERMISOS DE ASISTENTE
# ==========================================

class PermisosAsistenteTests(TestCase):
    """
    Prueba que la Asistente tenga acceso de solo lectura a Resumen,
    Agenda y Notificaciones, sin poder modificar reservas ni entrar
    a módulos de administración restringidos.
    """

    def setUp(self):
        self.grupo_asistente, _ = Group.objects.get_or_create(
            name="Asistente"
        )

        permiso_ver_reservas = Permission.objects.get(
            content_type__app_label="Inicio",
            codename="view_reserva",
        )

        self.grupo_asistente.permissions.set(
            [permiso_ver_reservas]
        )

        self.asistente = User.objects.create_user(
            username="asistente-permisos",
            password="TestPassword!4826",
            is_staff=False,
        )

        self.asistente.groups.add(self.grupo_asistente)

        self.servicio = Servicio.objects.create(
            nombre="Servicio de prueba permisos",
            precio=10000,
            duracion_minutos=60,
        )

        self.fecha = timezone.localdate() + timedelta(days=1)

        self.reserva = Reserva.objects.create(
            cliente="Cliente de prueba",
            correo="cliente-permisos@example.test",
            telefono="912345678",
            servicio=self.servicio.nombre,
            valor_servicio=self.servicio.precio,
            fecha=self.fecha,
            hora=time(10, 0),
            monto_abono=3000,
            estado="pendiente",
        )

        self.client.force_login(self.asistente)

    def test_asistente_puede_consultar_resumen_agenda_y_notificaciones(self):

        for nombre_url in (
            "panel_administracion",
            "gestion_reservas",
            "gestion_notificaciones",
        ):

            with self.subTest(vista=nombre_url):
                response = self.client.get(reverse(nombre_url))
                self.assertEqual(response.status_code, 200)

    def test_asistente_no_ve_datos_ni_enlaces_de_configuracion_de_abonos_en_resumen(self):

        response = self.client.get(
            reverse("panel_administracion")
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(
            response.context["configuracion_pago"]
        )

        self.assertNotContains(
            response,
            "Configuración de abonos",
        )

        self.assertNotContains(
            response,
            "Servicios y horarios",
        )

        self.assertNotContains(
            response,
            "Clientes",
        )

    def test_asistente_ve_agenda_sin_botones_para_confirmar_o_rechazar(self):

        response = self.client.get(
            reverse("gestion_reservas"),
            {
                "fecha": self.fecha.isoformat(),
                "seleccion": self.reserva.pk,
            },
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "Cliente de prueba",
        )

        self.assertNotContains(
            response,
            "Confirmar reserva",
        )

        self.assertNotContains(
            response,
            "Rechazar reserva",
        )

        self.assertContains(
            response,
            "No tienes permisos para cambiar el estado de las reservas.",
        )

    def test_asistente_no_puede_modificar_estado_de_reserva_por_post_directo(self):

        response = self.client.post(
            reverse(
                "actualizar_estado_reserva",
                args=[self.reserva.pk],
            ),
            {"estado": "confirmada"},
        )

        self.assertEqual(response.status_code, 403)

        self.reserva.refresh_from_db()

        self.assertEqual(
            self.reserva.estado,
            "pendiente",
        )

    def test_asistente_no_puede_entrar_a_modulos_restringidos(self):

        rutas_restringidas = (
            "gestion_clientes",
            "gestion_abonos",
            "gestion_servicios",
            "gestion_horarios",
        )

        for nombre_url in rutas_restringidas:

            with self.subTest(vista=nombre_url):
                response = self.client.get(
                    reverse(nombre_url)
                )

                self.assertEqual(response.status_code, 403)


# ==========================================
# PRUEBAS DE PERMISOS DE ADMINISTRADORA
# ==========================================

@override_settings(STORAGES={
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
})
class PermisosAdministradoraTests(TestCase):
    """
    Comprueba que los cambios de permisos no quiten a la Administradora
    las funciones que forman parte de su perfil.
    """

    def setUp(self):
        self.grupo_administradora, _ = Group.objects.get_or_create(
            name="Administradora"
        )

        codigos_permitidos = {
            "view_reserva",
            "change_reserva",
            "view_configuracionpago",
            "change_configuracionpago",
            "view_perfilcliente",
            "view_servicio",
            "add_servicio",
            "change_servicio",
            "view_horarioatencion",
            "view_bloqueohorario",
            "add_bloqueohorario",
            "change_bloqueohorario",
            "delete_bloqueohorario",
        }

        permisos = Permission.objects.filter(
            content_type__app_label="Inicio",
            codename__in=codigos_permitidos,
        )

        self.grupo_administradora.permissions.set(permisos)

        self.administradora = User.objects.create_user(
            username="administradora-permisos",
            password="TestPassword!4826",
            is_staff=False,
        )

        self.administradora.groups.add(
            self.grupo_administradora
        )

        self.servicio = Servicio.objects.create(
            nombre="Servicio administradora",
            precio=10000,
            duracion_minutos=60,
        )

        self.reserva = Reserva.objects.create(
            cliente="Cliente administradora",
            correo="cliente-admin@example.test",
            telefono="912345678",
            servicio=self.servicio.nombre,
            valor_servicio=self.servicio.precio,
            fecha=timezone.localdate() + timedelta(days=2),
            hora=time(11, 0),
            monto_abono=3000,
            estado="pendiente",
        )

        self.client.force_login(self.administradora)

    def test_administradora_conserva_acceso_a_modulos_principales(self):

        for nombre_url in (
            "panel_administracion",
            "gestion_reservas",
            "gestion_notificaciones",
            "gestion_clientes",
            "gestion_abonos",
            "gestion_servicios",
            "gestion_horarios",
        ):

            with self.subTest(vista=nombre_url):
                response = self.client.get(
                    reverse(nombre_url)
                )

                self.assertEqual(
                    response.status_code,
                    200,
                )

    def test_administradora_puede_confirmar_reserva(self):

        response = self.client.post(
            reverse(
                "actualizar_estado_reserva",
                args=[self.reserva.pk],
            ),
            {"estado": "confirmada"},
        )

        self.assertEqual(response.status_code, 302)

        self.reserva.refresh_from_db()

        self.assertEqual(
            self.reserva.estado,
            "confirmada",
        )


# ==========================================
# PRUEBAS DE PROTECCIÓN DEL ROL PROPIETARIO
# ==========================================

@override_settings(STORAGES={
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
})
class ProteccionRolDuenaTests(TestCase):
    """
    Comprueba que el rol Dueña-administradora no se pueda
    asignar, modificar ni desactivar desde Gestión de usuarios.
    """

    def setUp(self):

        self.grupo_duena, _ = Group.objects.get_or_create(
            name="Dueña-administradora"
        )

        permisos_duena = Permission.objects.filter(
            content_type__app_label="auth",
            codename__in=[
                "view_user",
                "change_user",
            ],
        )

        self.grupo_duena.permissions.set(permisos_duena)

        # Cuenta propietaria que realiza las operaciones.
        self.duena = User.objects.create_user(
            username="duena-proteccion",
            password="TestPassword!4826",
        )
        self.duena.groups.add(self.grupo_duena)

        # Otra cuenta propietaria que debe quedar protegida.
        self.otra_duena = User.objects.create_user(
            username="otra-duena-proteccion",
            password="TestPassword!4826",
        )
        self.otra_duena.groups.add(self.grupo_duena)

        # Cuenta normal que intentaremos modificar.
        self.usuario_prueba = User.objects.create_user(
            username="usuario-proteccion",
            password="TestPassword!4826",
        )

        self.client.force_login(self.duena)

    def test_rol_duena_no_aparece_en_roles_asignables(self):

        response = self.client.get(
            reverse("gestion_usuarios")
        )

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            tuple(response.context["roles"]),
            (
                "Administradora",
                "Asistente",
                "Cliente",
            ),
        )

        propietaria = next(
            item
            for item in response.context["usuarios"]
            if item["usuario"].pk == self.otra_duena.pk
        )

        self.assertEqual(
            propietaria["rol_actual"],
            "Dueña-administradora",
        )

        self.assertFalse(
            propietaria["puede_modificar"]
        )

    def test_post_directo_no_puede_asignar_rol_duena(self):

        response = self.client.post(
            reverse(
                "actualizar_rol_usuario",
                args=[self.usuario_prueba.pk],
            ),
            {
                "rol": "Dueña-administradora",
            },
        )

        self.assertEqual(response.status_code, 302)

        self.usuario_prueba.refresh_from_db()

        self.assertFalse(
            self.usuario_prueba.groups.filter(
                name="Dueña-administradora"
            ).exists()
        )

    def test_no_se_puede_modificar_el_rol_de_otra_duena(self):

        response = self.client.post(
            reverse(
                "actualizar_rol_usuario",
                args=[self.otra_duena.pk],
            ),
            {
                "rol": "Cliente",
            },
        )

        self.assertEqual(response.status_code, 302)

        self.otra_duena.refresh_from_db()

        self.assertTrue(
            self.otra_duena.groups.filter(
                name="Dueña-administradora"
            ).exists()
        )

    def test_no_se_puede_desactivar_otra_cuenta_duena(self):

        response = self.client.post(
            reverse(
                "cambiar_estado_usuario",
                args=[self.otra_duena.pk],
            ),
            {
                "estado": "desactivar",
            },
        )

        self.assertEqual(response.status_code, 302)

        self.otra_duena.refresh_from_db()

        self.assertTrue(self.otra_duena.is_active)

        self.assertTrue(
            self.otra_duena.groups.filter(
                name="Dueña-administradora"
            ).exists()
        )
