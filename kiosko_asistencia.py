import os
import logging
import warnings

# ── 1. Variables de entorno ANTES de cualquier importación pesada ──────────────
os.environ['TF_CPP_MIN_LOG_LEVEL'] = '3'
os.environ['TF_ENABLE_ONEDNN_OPTS'] = '0'

# ── 2. Silenciar loggers de TensorFlow/Keras ───────────────────────────────────
logging.getLogger('tensorflow').setLevel(logging.ERROR)
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", module="tensorflow")
warnings.filterwarnings("ignore", module="keras")

# ── 3. Importaciones estándar ──────────────────────────────────────────────────
import cv2
import numpy as np
import time
import pickle
import threading
from datetime import datetime, timedelta
from scipy.spatial import distance

try:
    import pyttsx3
    _TTS_DISPONIBLE = True
except ImportError:
    _TTS_DISPONIBLE = False
    print("⚠️  pyttsx3 no está instalado — no habrá audio de bienvenida. "
          "Instálalo con: pip install pyttsx3")

# ── 4. Configurar e inicializar Django (una sola vez) ─────────────────────────
import django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'sistema_asistencia.settings')
django.setup()

from django.conf import settings
from asistencia.models import Persona, Asistencia
from django.core.files.base import ContentFile

# ── 5. DeepFace AL FINAL — evita que sus warnings salten antes de la config ───
from deepface import DeepFace

# ─────────────────────────────────────────────────────────────────────────────

CACHE_FILE = 'moldes_biometricos.pkl'

# ── Parámetros de ESTE kiosko (se editan en el archivo .env) ─────────────────
#   SEDE_KIOSKO       sede donde está instalado este kiosko (uno de los códigos de SEDES)
#   COOLDOWN_MINUTOS  minutos mínimos entre dos marcaciones de la misma persona
#   UMBRAL_DISTANCIA  distancia coseno máxima para aceptar un rostro como coincidencia
SEDE_ACTUAL = settings.SEDE_KIOSKO
COOLDOWN_MINUTOS = settings.COOLDOWN_MINUTOS
UMBRAL_DISTANCIA = settings.UMBRAL_DISTANCIA

_codigos_validos = [codigo for codigo, _ in Persona.SEDE_CHOICES]
if SEDE_ACTUAL not in _codigos_validos:
    print(f"⚠️  SEDE_KIOSKO='{SEDE_ACTUAL}' no está en SEDES. Revisa el archivo .env. Sedes válidas: {_codigos_validos}")

NOMBRE_INSTITUCION = getattr(settings, 'INSTITUCION_NOMBRE', 'Colegio')


def anunciar_bienvenida(nombre):
    """Reproduce 'Bienvenido, {nombre}' por voz, en un hilo aparte para no
    congelar la cámara mientras habla. Si pyttsx3 no está instalado, no
    hace nada (el kiosko sigue funcionando normal, solo sin audio).
    """
    if not _TTS_DISPONIBLE:
        return

    def _hablar():
        try:
            motor = pyttsx3.init()
            motor.setProperty('rate', 165)
            motor.say(f"Bienvenido, {nombre}")
            motor.runAndWait()
            motor.stop()
        except Exception as e:
            print(f"⚠️  No se pudo reproducir el audio de bienvenida: {e}")

    threading.Thread(target=_hablar, daemon=True).start()


def _generar_embedding(img_path, nombre):
    """Genera un embedding Facenet512 para una imagen. Retorna np.array o None."""
    try:
        res = DeepFace.represent(
            img_path=img_path,
            model_name='Facenet512',
            detector_backend='retinaface'
        )[0]
        return np.array(res["embedding"])
    except Exception as e:
        print(f"❌ Error procesando imagen de {nombre}: {e}")
        return None


def cargar_moldes_optimizados():
    personas_db = Persona.objects.filter(foto__isnull=False).exclude(foto='')
    moldes_finales = []

    # 1. Intentar cargar caché existente
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, 'rb') as f:
            moldes_finales = pickle.load(f)
        print(f"📦 Caché cargada con {len(moldes_finales)} moldes.")
    else:
        print("📂 No hay caché. Iniciando desde cero...")

    # La caché ahora se indexa por (dni, variante) para soportar dos fotos
    # Variantes: 'normal' y 'lentes'
    cache_dict = {(m['dni'], m['variante']): m for m in moldes_finales}

    # ── Paso 1: decidir qué fotos hay que (re)procesar, SIN generar nada aún ──
    # La identidad de una foto se guarda como su ruta RELATIVA a /media (portátil
    # entre laptops, a diferencia de la ruta absoluta) + su fecha de modificación.
    # Así, mover el proyecto a otra laptop (o cambiar de usuario de Windows) ya
    # NO dispara un reproceso de todas las fotos — solo cambia si la foto en sí
    # cambió de verdad.
    pendientes = []
    moldes_sincronizados = []

    for p in personas_db:
        dni = p.dni
        campos = [('normal', p.foto)]
        if p.foto_con_lentes:
            campos.append(('lentes', p.foto_con_lentes))

        for variante, campo_foto in campos:
            ruta_absoluta = campo_foto.path
            ruta_relativa = campo_foto.name
            try:
                mtime = os.path.getmtime(ruta_absoluta)
            except OSError:
                mtime = None
            firma_actual = (ruta_relativa, mtime)

            en_cache = cache_dict.get((dni, variante))
            firma_en_cache = (en_cache.get('foto_ruta'), en_cache.get('foto_mtime')) if en_cache else None

            if not en_cache or firma_en_cache != firma_actual:
                pendientes.append({
                    'persona': p, 'variante': variante, 'ruta_absoluta': ruta_absoluta,
                    'ruta_relativa': ruta_relativa, 'mtime': mtime, 'en_cache': en_cache,
                })
            else:
                moldes_sincronizados.append(en_cache)

    # ── Paso 2: procesar solo lo pendiente, mostrando avance ──
    actualizado = False
    total_pendientes = len(pendientes)
    if total_pendientes:
        print(f"🔄 {total_pendientes} foto(s) por (re)procesar...")

    for i, tarea in enumerate(pendientes, start=1):
        p = tarea['persona']
        variante = tarea['variante']
        en_cache = tarea['en_cache']
        tipo = "NUEVO" if not en_cache else "ACTUALIZADO"
        print(f"✨ [{i}/{total_pendientes}] {tipo} — {p.nombres} [{variante}]. Procesando...")

        embedding = _generar_embedding(tarea['ruta_absoluta'], p.nombres)

        if embedding is not None:
            moldes_sincronizados.append({
                'dni':       p.dni,
                'nombre':    p.nombres,
                'variante':  variante,
                'embedding': embedding,
                'foto_ruta': tarea['ruta_relativa'],
                'foto_mtime': tarea['mtime'],
            })
            actualizado = True
            print(f"✅ [{i}/{total_pendientes}] Molde [{variante}] generado con éxito.")
        elif en_cache:
            # Si falla el re-procesado conservamos el molde anterior
            moldes_sincronizados.append(en_cache)

    if len(moldes_sincronizados) != len(moldes_finales):
        actualizado = True

    if actualizado:
        with open(CACHE_FILE, 'wb') as f:
            pickle.dump(moldes_sincronizados, f)
        print("💾 Caché actualizada y guardada.")
    else:
        print("🚀 Sin cambios detectados. Uso de caché instantáneo.")

    return moldes_sincronizados


def iniciar_kiosko():
    db_facial = cargar_moldes_optimizados()

    cap = cv2.VideoCapture(0)
    historial_dnis = []
    mensaje_pantalla = "SISTEMA LISTO"
    color_mensaje = (255, 255, 255)
    foto_referencia = None
    contador_bloqueo = 0
    frame_count = 0

    print(f"🚀 Kiosko {NOMBRE_INSTITUCION} ({SEDE_ACTUAL}) - Auditoría Biométrica Activa")

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        frame_count += 1
        frame_visual = frame.copy()
        frame_limpio = frame.copy()

        if frame_count % 3 == 0 and contador_bloqueo == 0:
            try:
                res = DeepFace.represent(
                    img_path=frame,
                    model_name='Facenet512',
                    enforce_detection=False,
                    detector_backend='opencv'
                )

                if res:
                    emb_actual = np.array(res[0]["embedding"])
                    mejor_dist = 1.0
                    sujeto_detectado = None

                    for sujeto in db_facial:
                        dist = distance.cosine(emb_actual, sujeto['embedding'])
                        if dist < mejor_dist:
                            mejor_dist = dist
                            sujeto_detectado = sujeto

                    if mejor_dist < UMBRAL_DISTANCIA:
                        dni_detectado = sujeto_detectado['dni']
                        historial_dnis.append(dni_detectado)

                        if len(historial_dnis) >= 2 and historial_dnis[-1] == historial_dnis[-2]:
                            docente = Persona.objects.get(dni=dni_detectado)

                            # ── Anti-duplicados: ¿ya marcó hace menos de COOLDOWN_MINUTOS? ──
                            ahora = datetime.now()
                            ultima_marca = (
                                Asistencia.objects
                                .filter(persona=docente)
                                .order_by('-fecha', '-hora')
                                .first()
                            )
                            ya_registrado_reciente = False
                            if ultima_marca:
                                momento_ultima = datetime.combine(ultima_marca.fecha, ultima_marca.hora)
                                if ahora - momento_ultima < timedelta(minutes=COOLDOWN_MINUTOS):
                                    ya_registrado_reciente = True

                            if ya_registrado_reciente:
                                primer_nombre = docente.nombres.split()[0].upper()
                                print(f"⏳ {docente.nombres} ya marcó hace menos de {COOLDOWN_MINUTOS} min. Se ignora.")
                                mensaje_pantalla = f"{primer_nombre} YA REGISTRADO - ESPERA UNOS MINUTOS"
                                color_mensaje = (0, 165, 255)
                                historial_dnis = []
                                contador_bloqueo = 45
                            else:
                                start_time = time.time()

                                nombre_foto = f"EVIDENCIA_{dni_detectado}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
                                _, buffer = cv2.imencode('.jpg', frame_limpio)
                                foto_content = ContentFile(buffer.tobytes(), name=nombre_foto)

                                latencia = int((time.time() - start_time) * 1000)

                                Asistencia.objects.create(
                                    persona=docente,
                                    sede=SEDE_ACTUAL,
                                    foto_evidencia=foto_content,
                                    distancia_biometrica=round(float(mejor_dist), 4),
                                    latencia_ms=latencia,
                                    metodo='Facial'
                                )

                                primer_nombre = docente.nombres.split()[0]
                                print(f"✅ MARCACIÓN: {docente.nombres} | Dist: {mejor_dist:.4f}")
                                mensaje_pantalla = f"ASISTENCIA REGISTRADA - BIENVENIDO {primer_nombre.upper()}"
                                color_mensaje = (0, 255, 0)
                                anunciar_bienvenida(primer_nombre)

                                ruta_molde_absoluta = os.path.join(settings.MEDIA_ROOT, sujeto_detectado['foto_ruta'])
                                img_molde = cv2.imread(ruta_molde_absoluta)
                                if img_molde is not None:
                                    foto_referencia = cv2.resize(img_molde, (100, 120))

                                historial_dnis = []
                                contador_bloqueo = 60
            except Exception as e:
                pass

        if contador_bloqueo > 0:
            contador_bloqueo -= 1
        else:
            if frame_count % 30 == 0:
                mensaje_pantalla = "BUSCANDO PERSONAL..."
                color_mensaje = (255, 255, 255)
                foto_referencia = None

        if foto_referencia is not None and contador_bloqueo > 0:
            frame_visual[70:190, 520:620] = foto_referencia
            cv2.rectangle(frame_visual, (520, 70), (620, 190), (0, 255, 0), 2)

        cv2.rectangle(frame_visual, (0, 0), (640, 60), (0, 0, 0), -1)
        cv2.putText(frame_visual, mensaje_pantalla, (20, 40),
                    cv2.FONT_HERSHEY_DUPLEX, 0.7, color_mensaje, 2)
        cv2.imshow(f"KIOSKO {NOMBRE_INSTITUCION} - {SEDE_ACTUAL}", frame_visual)

        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    iniciar_kiosko()