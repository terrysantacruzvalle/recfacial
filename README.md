# Sistema de asistencia con terminal biométrico Hikvision

Panel web para controlar la asistencia del personal (docentes y administrativos):
marcaciones, horarios, tardanzas, faltas y reportes en Excel y PDF.
La marcación la hace un **terminal biométrico Hikvision** (reconocimiento facial);
este sistema se conecta al equipo por su API (ISAPI), importa las marcaciones y las muestra.

## 1. Requisitos

| Elemento | Detalle |
|---|---|
| PC / servidor | Windows 10/11, siempre encendida en horario de trabajo |
| Python | 3.12 (64 bits). Marca **"Add python.exe to PATH"** al instalar |
| PostgreSQL | 14 o superior. Recuerda la contraseña del usuario `postgres` |
| Terminal Hikvision | Ej. DS-K1T320MFWX, en la misma red que la PC (o alcanzable por VPN) |

## 2. Preparar el terminal Hikvision (una vez)

1. Ponle una **IP fija** en tu red y anota la IP y el puerto (normalmente 80).
2. Verifica que su **fecha, hora y zona horaria** sean correctas (hora de Lima): las marcaciones
   llegan con la hora del equipo.
3. Anota un **usuario y contraseña** del equipo con permiso de acceso remoto (el sistema solo lee marcaciones).
4. Registra al personal en el equipo con su rostro. El **ID de empleado (Employee No.) de cada persona debe ser su DNI**
   (8 dígitos): así el sistema sabe de quién es cada marcación.
5. (Opcional) Activa en el equipo el guardado de la foto de cada marcación, para ver la evidencia en el sistema.

## 3. Instalación

1. Copia esta carpeta a la PC (por ejemplo `C:\asistencia`). No uses OneDrive ni "Documentos".
2. Doble clic en **`instalar.bat`**:
   - Abre el archivo `.env` en el Bloc de notas (ver sección 4). Guarda y cierra.
   - Instala las librerías, crea la base de datos y las tablas.
   - Te pide crear el **usuario administrador** del panel.

Si algo falla, corrige y vuelve a ejecutar `instalar.bat` (los pasos ya hechos no se rompen).

## 4. Configuración (archivo `.env`)

| Variable | Qué es |
|---|---|
| `DB_PASSWORD` | Contraseña de PostgreSQL |
| `INSTITUCION_NOMBRE` / `INSTITUCION_SIGLAS` | Nombre y siglas que se ven en el sistema |
| `SEDES` | Sedes del colegio. Formato: `CODIGO:Nombre\|CODIGO:Nombre` |
| `SYNC_INTERVALO_SEGUNDOS` | Cada cuántos segundos se consultan los equipos (30) |
| `COOLDOWN_MINUTOS` | Si el equipo reconoce varias veces seguidas a la misma persona, solo se guarda una marcación cada N minutos (5) |
| `ALLOWED_HOSTS` | Direcciones desde las que se puede abrir el panel |

Después de cambiar el `.env`, cierra y vuelve a abrir el sistema. No cambies el CODIGO de una sede
una vez que haya marcaciones registradas. La `SECRET_KEY` cifra la contraseña de los equipos:
si la cambias, vuelve a escribir la contraseña de cada dispositivo.

## 5. Uso diario

Abre **`iniciar_todo.bat`**: inicia el panel (http://localhost:8000) y el sincronizador (otra ventana).
**Deja ambas ventanas abiertas.** Si el sincronizador se cierra, las marcaciones no llegan al sistema
(quedan guardadas en el equipo y se importan solas al volver a abrirlo).

### Registrar el dispositivo
Panel -> **Dispositivos** -> **Nuevo dispositivo**: nombre, sede donde está instalado, IP, puerto, usuario y
contraseña del equipo. Luego pulsa **Probar conexión**: debe decir "conexión correcta" y mostrar el modelo.
Si el equipo ya tenía marcaciones antiguas, indica desde qué fecha importarlas.
Con dos sedes, registra un dispositivo por sede.

### Primera configuración
1. **Personas**: registra al personal con el **mismo DNI** que usaste como ID de empleado en el equipo.
   Para muchas personas usa **Carga masiva** (plantilla Excel y, opcionalmente, un .zip de fotos nombradas con el DNI).
2. **Plantillas de horario**: crea los horarios tipo y aplícalos a varias personas.
3. **Reportes**: por trabajador o general, con exportación a Excel y PDF.

Las marcaciones llegan solas. Si quieres verlas ya, usa **Sincronizar ahora** en la Bitácora o en Dispositivos.

### Enviar al personal al equipo (opcional)
En lugar de registrar a cada persona en el equipo a mano, puedes hacerlo desde el sistema:
1. Registra a la persona en **Personas** con su **DNI** y su **foto** (frontal, nítida, un solo rostro, buena luz).
2. Pulsa **📲 Enviar pendientes al equipo** (arriba en Personas) o el botón 📲 de su fila.
   También en **Dispositivos**: *Enviar personal* (solo los nuevos o modificados) y *Reenviar todo*.
3. El sistema crea a la persona en el equipo con su DNI como ID de empleado y le sube el rostro. La columna
   **En el equipo** muestra *Enviada*, *Pendiente*, *Sin foto* o *Error* (pasa el cursor sobre *Error* para ver el motivo).

La foto se reduce automáticamente para que el equipo la acepte. Si el equipo rechaza a alguien (por ejemplo por la
calidad del rostro), se muestra el mensaje del propio equipo. Si cambias el nombre, el estado o la foto de una persona,
vuelve a figurar como *Pendiente*. Con muchas personas el envío puede tardar unos minutos: no cierres la página.
Con dos sedes, cada persona se envía a **todos** los dispositivos activos.

## 6. Que arranque solo al prender la PC

Programador de tareas de Windows -> Crear tarea básica:
- Desencadenador: **Al iniciar sesión**.
- Acción: iniciar el programa `iniciar_todo.bat`.

## 7. Copias de seguridad

Ejecuta **`respaldo.bat`**: crea en `respaldos\` la base de datos (`bd.sql`) y las fotos (`media.zip`).
Prográmalo semanalmente y copia la carpeta a otro disco o equipo.

## 8. Si el dispositivo está en otra sede

La PC debe poder llegar a la IP del equipo. Entre sedes distintas se necesita una VPN o una regla
en el router de esa sede que exponga el puerto del equipo **solo a la IP de la PC servidor**.
No publiques el equipo abierto a todo internet.

## 9. Abrir el panel desde otras PCs (opcional)

1. En `iniciar_todo.bat` y `iniciar_web.bat` cambia `127.0.0.1:8000` por `0.0.0.0:8000`.
2. En `.env` agrega la IP de esta PC a `ALLOWED_HOSTS` (ejemplo: `localhost,127.0.0.1,192.168.1.50`).
3. Permite el puerto 8000 en el Firewall de Windows.
4. Se entra con `http://IP-DE-LA-PC:8000`. La conexión no está cifrada: úsalo solo en la red interna.

## 10. Problemas frecuentes

| Problema | Qué hacer |
|---|---|
| "No se pudo conectar con IP:puerto" | Revisa que el equipo esté encendido, la IP/puerto y que la PC lo alcance (prueba abrir `http://IP` en el navegador) |
| "El equipo rechazó el usuario o la contraseña" | Corrígelos en Dispositivos -> Editar. El sistema **pausa los reintentos** para no bloquear la cuenta del equipo (varios intentos fallidos pueden bloquearla un rato) |
| El equipo muestra "sin registrar en Personas: 12345" | Registra a esa persona en Personas con ese mismo DNI. Sus marcaciones anteriores se importan solas en la siguiente sincronización. Si el sistema ya tenía ese DNI antes de actualizar, usa Dispositivos -> Editar -> **Volver a importar desde** |
| Las horas salen corridas | Revisa la fecha, hora y zona horaria del equipo |
| No aparecen fotos de evidencia | Activa el guardado de fotos en el equipo y la opción "Guardar la foto de cada marcación" del dispositivo |
| El envío al equipo da *Error* en una persona | Pasa el cursor sobre *Error* (o mira el aviso) para ver lo que respondió el equipo. Lo más común: foto de baja calidad, de perfil o con más de un rostro. Cámbiala y vuelve a enviar |
| Una persona no aparece en reportes | Su DNI en el sistema debe ser igual al ID de empleado del equipo |
| "Falta SECRET_KEY" | Falta el archivo `.env`: ejecuta `instalar.bat` |

## 11. Kiosko con cámara web (opcional)

Ya no hace falta si usas el terminal Hikvision. Sigue incluido como alternativa: `iniciar_kiosko.bat`
instala sus librerías adicionales (`requirements-kiosko.txt`) y usa `SEDE_KIOSKO` y `UMBRAL_DISTANCIA` del `.env`.

## 12. Instalar en un servidor Linux (AWS) con Docker

Ver **DESPLIEGUE_AWS.md**: contenedores con base de datos incluida, acceso por HTTP, respaldos y migración desde Windows.

## 13. Datos personales

Las fotos y los datos biométricos del personal son datos personales sensibles. Antes de usar el sistema el
colegio debe contar con el **consentimiento informado** de cada persona y cumplir la Ley N.° 29733
(Protección de Datos Personales). Protege la carpeta `media\`, los respaldos y el propio equipo.
