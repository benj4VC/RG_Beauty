from datetime import time, timedelta

from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .admin_forms import BloqueoHorarioForm
from .availability import calcular_horarios_disponibles
from .forms import RegistroClienteForm
from .models import BloqueoHorario, HorarioAtencion, Reserva, Servicio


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
        self.assertEqual(Reserva.objects.get().cliente, "María-José O'Connor")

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