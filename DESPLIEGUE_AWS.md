# Docker: prueba local en tu PC y despliegue en AWS (HTTP)

Corre todo en tres contenedores: la base de datos (PostgreSQL), el panel web y el sincronizador que lee
las marcaciones de los dispositivos Hikvision. La base de datos queda dentro del mismo servidor y **no se publica**.

## El camino completo

1. **Probar en tu PC** (Windows con Docker Desktop).
2. **Publicar el biométrico** para que el servidor de AWS pueda alcanzarlo.
3. **Preparar el servidor AWS** (instalar Docker).
4. **Construir la imagen en tu PC, subirla y cargarla en AWS.**
5. **Configurar y levantar** en AWS.
6. **Conectar el dispositivo y enviar al personal.**

---

## 1. Probar en tu PC (Windows)

1. Instala **Docker Desktop** (requiere Windows 10/11 de 64 bits con virtualización activada; usa WSL 2).
   Reinicia la PC y comprueba en PowerShell: `docker version`.
2. Descomprime `RecFacial_docker.zip` en una carpeta, por ejemplo `D:\RecFacial_docker`, y entra a ella:

        cd D:\RecFacial_docker\RecFacial

3. Crea la configuración de prueba (genera las claves por ti):

        python docker\preparar_env.py --local

   El panel quedará en `http://localhost:8080`. Puedes editar el archivo `.env` creado (nombre del colegio, sedes).
4. Construye y levanta (la primera vez tarda varios minutos):

        docker compose up -d --build
        docker compose ps

   Cuando `web` aparezca como `healthy`, crea tu usuario administrador:

        docker compose exec web python manage.py createsuperuser

5. Abre `http://localhost:8080`, inicia sesión y prueba todo:
   - **Dispositivos -> Nuevo dispositivo** con la **IP interna** del equipo (192.168.x.x) si tu PC está en la red del colegio, y **Probar conexión**.
   - Registra una persona con DNI y foto y pulsa 📲 para enviarla al equipo.
   - Haz una marcación real en el equipo y mira que llegue a la Bitácora.
6. Esta prueba **no toca** tu instalación de Windows: tiene su propia base de datos y sus propias fotos dentro de Docker.

Comandos útiles: `docker compose logs -f sync` (ver las marcaciones llegar), `docker compose stop` (pausar),
`docker compose down` (apagar conservando los datos) y `docker compose down -v` (**borra** la base y las fotos de la prueba).

Si el puerto 8080 está ocupado, cambia `PUERTO_WEB` en el `.env` y ejecuta `docker compose up -d`.

---

## 2. Publicar el biométrico para que AWS lo alcance

El sincronizador y el envío de personal consultan al equipo por red. Desde AWS el equipo debe ser alcanzable.
Tu plan (publicar el equipo y registrar su IP pública con el puerto publicado) funciona, si lo haces así:

1. **IP pública del colegio.** Pregunta a tu proveedor de internet si es **fija**. Si es dinámica, usa un nombre DDNS
   (el campo "IP del equipo" del sistema acepta también un nombre). Si el proveedor usa CGNAT, no se puede publicar nada.
2. **Regla de redirección de puerto** en el router o firewall del colegio: un **puerto externo no estándar**
   (por ejemplo 18080) hacia la **IP interna del equipo, puerto 80** (o 443 si usas HTTPS). Con dos sedes, un puerto
   distinto por equipo (18080, 18081) o la IP pública de cada sede.
3. **Restringe el origen: que solo pueda entrar la IP pública del servidor AWS** (su Elastic IP). Es obligatorio.
   Los equipos Hikvision abiertos a todo internet reciben ataques automáticos constantes. Si tu firewall no puede
   limitar el origen, no publiques el equipo: usa una VPN.
4. **En el equipo:** contraseña larga y única, firmware actualizado y deja activado el bloqueo por intentos fallidos.
5. **HTTPS si el equipo lo ofrece.** Con HTTP puro, el usuario y la contraseña viajan protegidos, pero los nombres y las
   fotos del personal viajan sin cifrar por internet. Si el modelo permite HTTPS, actívalo, publica ese puerto y marca
   "Conectar por HTTPS" en las opciones avanzadas del dispositivo en el sistema.
6. **Comprueba desde el servidor de AWS** (cuando lo tengas, ver sección 3), reemplazando IP y puerto:

        timeout 5 bash -c '</dev/tcp/IP_PUBLICA_DEL_COLEGIO/18080' && echo ALCANZABLE || echo NO ALCANZABLE

7. **En el sistema** (en AWS): Dispositivos -> Nuevo dispositivo -> IP = la **IP pública del colegio**,
   Puerto = el **puerto externo** (18080), usuario y contraseña del equipo -> Probar conexión.

En tu prueba local usabas la IP interna; en AWS usarás la pública y el puerto publicado. Todo lo demás es igual.
Una VPN entre el colegio y AWS sigue siendo la opción más segura si en algún momento puedes configurarla.

---

## 3. Preparar el servidor AWS

- Instancia con **2 GB de RAM o más** y 20 GB de disco, con una **Elastic IP**.
- **Grupo de seguridad** (entrada): 22 (SSH) solo tu IP; 80 (HTTP) idealmente solo la IP pública del colegio (sección 8).
- Revisa el sistema y la arquitectura: `cat /etc/os-release` y `uname -m` (anota si dice `x86_64` o `aarch64`).

**Amazon Linux 2023:**

        sudo dnf install -y docker unzip
        sudo systemctl enable --now docker
        sudo usermod -aG docker $USER
        sudo mkdir -p /usr/local/lib/docker/cli-plugins
        sudo curl -SL "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-$(uname -m)" -o /usr/local/lib/docker/cli-plugins/docker-compose
        sudo chmod +x /usr/local/lib/docker/cli-plugins/docker-compose

**CentOS Stream 9 / RHEL 9 / Rocky / AlmaLinux:**

        sudo dnf -y install dnf-plugins-core unzip
        sudo dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo
        sudo dnf -y install docker-ce docker-ce-cli containerd.io docker-compose-plugin
        sudo systemctl enable --now docker
        sudo usermod -aG docker $USER

**CentOS 7 / 8:** ya no tienen soporte ni repositorios activos; crea la instancia con Amazon Linux 2023 o Rocky Linux 9.

Cierra la sesión SSH, vuelve a entrar y verifica: `docker --version` y `docker compose version`.

---

## 4. Construir la imagen en tu PC y llevarla a AWS

**Importante:** la imagen debe ser de la misma arquitectura que el servidor. Tu PC normal es `x86_64`.
- Si el servidor dijo `x86_64`: sigue tal cual.
- Si dijo `aarch64` (instancias Graviton), construye así en lugar de `docker compose build`:

        docker buildx build --platform linux/arm64 -t recfacial:latest --load .

### Opción A: sin registro, gratis (recomendada)

En tu PC (PowerShell, dentro de `D:\RecFacial_docker\RecFacial`):

        docker compose build
        docker save -o recfacial.tar recfacial:latest
        tar -czf recfacial.tar.gz recfacial.tar

Sube la imagen y el proyecto al servidor (reemplaza clave, usuario e IP; el proyecto aporta el compose y los scripts):

        scp -i mi-clave.pem recfacial.tar.gz ..\RecFacial_docker.zip ec2-user@IP_DEL_SERVIDOR:~

En el servidor:

        unzip RecFacial_docker.zip
        cd RecFacial
        docker load -i ~/recfacial.tar.gz

### Opción B: Docker Hub (cuenta gratuita, 1 repositorio privado)

En tu PC:

        docker login
        docker tag recfacial:latest TU_USUARIO/recfacial:1.0
        docker push TU_USUARIO/recfacial:1.0

En el servidor (después de subir y descomprimir `RecFacial_docker.zip`):

        docker login
        docker pull TU_USUARIO/recfacial:1.0
        docker tag TU_USUARIO/recfacial:1.0 recfacial:latest

La imagen no incluye tu `.env` ni datos (el `.dockerignore` los excluye), pero mantén el repositorio privado.

---

## 5. Configurar y levantar en AWS

En el servidor, dentro de la carpeta `RecFacial`:

        ./docker/preparar_env.sh --imagen
        nano .env

- `--imagen` crea el `.env` con claves nuevas y le agrega `COMPOSE_FILE=docker-compose.imagen.yml`, para que use la imagen
  ya cargada en lugar de intentar construirla.
- En el `.env` completa `ALLOWED_HOSTS` con la **IP pública (Elastic IP) del servidor**, el nombre del colegio y las sedes.
- **Guarda una copia del `.env` fuera del servidor**: la `SECRET_KEY` cifra las contraseñas de los dispositivos.

Levanta y crea tu administrador:

        docker compose up -d
        docker compose ps
        docker compose exec web python manage.py createsuperuser

Abre `http://IP_DEL_SERVIDOR`. Se vuelve a levantar solo si el servidor se reinicia.

Los datos de tu prueba local **no viajan** con la imagen: en AWS empiezas con la base vacía (usa Carga masiva para el personal).
Si quieres llevar los datos, mira "Traer los datos desde otra instalación" más abajo.

---

## 6. Conectar el dispositivo y enviar al personal

1. **Dispositivos -> Nuevo dispositivo** (ver sección 2, punto 7) -> **Probar conexión**.
2. **Personas**: registra al personal con **DNI** y **foto** (frontal, nítida, un solo rostro, buena luz), o usa **Carga masiva**.
3. Pulsa **📲 Enviar pendientes al equipo** (o el 📲 de cada fila). Prueba primero con **una sola persona**.
   La columna **En el equipo** muestra *Enviada*, *Pendiente*, *Sin foto* o *Error*.

---

## 7. Operación

| Qué | Comando |
|---|---|
| Ver estado | `docker compose ps` |
| Ver marcaciones llegando | `docker compose logs -f sync` |
| Ver errores del panel | `docker compose logs -f web` |
| Detener / iniciar | `docker compose stop` / `docker compose up -d` |

### Actualizar a una versión nueva
En tu PC reconstruye (`docker compose build`), exporta (`docker save` + `tar`), sube el archivo, y en el servidor:

        docker load -i ~/recfacial.tar.gz
        docker compose up -d

`up -d` recrea los contenedores con la imagen nueva; la base de datos y las fotos se conservan (viven en volúmenes).
Si no los recreara, usa `docker compose up -d --force-recreate`.

### Respaldos

        ./respaldo.sh

Crea `respaldos/FECHA/` con la base (`bd.sql`) y las fotos (`media.tar.gz`). Prográmalo cada semana con `crontab -e`:

        0 2 * * 0 /home/ec2-user/RecFacial/respaldo.sh

y **copia la carpeta `respaldos` fuera del servidor** (por ejemplo `aws s3 cp --recursive respaldos s3://tu-bucket/`).

### Restaurar un respaldo

        docker compose stop web sync
        docker compose exec -T db sh -c 'psql -q -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS \"$POSTGRES_DB\"" -c "CREATE DATABASE \"$POSTGRES_DB\""'
        cat respaldos/FECHA/bd.sql | docker compose exec -T db sh -c 'psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
        docker compose run --rm --no-deps -T web tar xzf - -C /app < respaldos/FECHA/media.tar.gz
        docker compose up -d

### Traer los datos desde otra instalación (Windows o tu prueba local)

1. Genera los respaldos en el origen:
   - **Origen Windows:** `pg_dump -U postgres -h localhost -d RecFacial -f bd.sql` (o pgAdmin -> Backup, formato *Plain*) y
     `tar -czf media.tar.gz media` dentro de la carpeta del sistema.
   - **Origen Docker local (PowerShell):** no uses `>` para guardar (genera un archivo dañado). Usa:

            docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -f /tmp/bd.sql "$POSTGRES_DB"'
            docker compose cp db:/tmp/bd.sql bd.sql
            docker compose exec -T web tar czf /tmp/media.tar.gz -C /app media
            docker compose cp web:/tmp/media.tar.gz media.tar.gz
2. **Copia el valor de `SECRET_KEY` del `.env` de origen al `.env` del servidor.** Si no, las contraseñas de los dispositivos no
   se podrán leer y tendrás que volver a escribirlas en Dispositivos -> Editar.
3. Sube `bd.sql` y `media.tar.gz` y sigue los pasos de **Restaurar un respaldo** (usando la ruta de tus archivos).

---

## 8. Seguridad (acceso por HTTP)

Sin certificado, el usuario y la contraseña del panel viajan **sin cifrar**. Para reducir el riesgo sin gastar:

- En el grupo de seguridad, abre el puerto 80 **solo a la IP pública del colegio**, no a todo internet.
- Usa contraseñas largas y únicas en el panel y accede solo desde la red del colegio.
- SSH solo con clave y solo desde tu IP. Mantén el sistema operativo actualizado (`sudo dnf update -y`).
- Cuando tengas un dominio, se puede agregar HTTPS gratuito (Let's Encrypt) con un cambio pequeño.

## 9. Problemas frecuentes

| Problema | Qué hacer |
|---|---|
| El navegador no abre `http://IP` | Revisa el grupo de seguridad (puerto 80 y tu IP) y `docker compose ps` |
| Pantalla 400 / "Invalid HTTP_HOST" | La dirección que escribes en el navegador no está en `ALLOWED_HOSTS` del `.env`. Corrígelo y `docker compose up -d` |
| `exec format error` al arrancar | La imagen es de otra arquitectura que el servidor (sección 4): reconstruye con `--platform` |
| "No se pudo conectar con IP:puerto" al probar el dispositivo | Es un tema de red (sección 2): reglas del router, origen permitido, IP o puerto |
| `docker compose` dice "permission denied" | Cierra la sesión SSH y vuelve a entrar (grupo `docker`) |
| `docker compose up -d` intenta construir y falla | Falta `COMPOSE_FILE=docker-compose.imagen.yml` en el `.env` del servidor (usa `preparar_env.sh --imagen`) |
| `web` no llega a `healthy` | `docker compose logs web` (suele ser un error en el `.env`) |
| Cambié el `.env` y no pasa nada | `docker compose up -d` (recrea los contenedores con la configuración nueva) |
