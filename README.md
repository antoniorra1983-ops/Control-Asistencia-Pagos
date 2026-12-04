# Control de asistencia y pagos

## Streamlit Cloud
1. Crear una base PostgreSQL persistente y activar copias de seguridad independientes.
2. Publicar una aplicación privada en Streamlit Community Cloud con este repositorio, rama main y archivo app.py.
3. En Advanced settings > Secrets, agregar (reemplazar los valores de ejemplo):

```toml
STORAGE_MODE = "cloud"
DATABASE_URL = "postgresql://usuario:clave@servidor:5432/base?sslmode=require"
APP_PASSWORD = "contraseña-larga-aleatoria"
```

No guardar secretos ni registros en GitHub. Mantener el acceso a la aplicación restringido a personas autorizadas. La contraseña compartida es una protección adicional y no sustituye el control de acceso privado de la plataforma. El modo nube no permite acceder a registros si falta la base o la contraseña, y no utiliza SQLite como alternativa. Verificar la conexión, privacidad y copias de seguridad del proveedor antes de ingresar datos reales.

## Uso
Seleccionar trabajador, año y mes. Ingresar valor HH, jornada diaria, estado de asistencia y atrasos en minutos. Los fines de semana parten como descanso, ajustable según los turnos reales. Los descansos deben tener cero horas. Los días pendientes no se incluyen en el pago parcial. Guardar mes al terminar: cada guardado agrega una versión, conserva el valor HH histórico y evita sobrescrituras simultáneas. Los cambios sin guardar no se conservan al cerrar.
El pago calculado es bruto, no una liquidación legal completa. No incluye cotizaciones, impuestos, horas extra ni otras reglas contractuales.
Historial permite consultar meses y versiones; Respaldos descarga Excel y JSON completo con todas las versiones. El JSON no tiene importación automática. Conservar respaldos en un lugar independiente y seguro.

## Uso local (opcional)
Instalar las dependencias con `python -m pip install -r requirements.txt`. Establecer la variable de entorno STORAGE_MODE=local y ejecutar `python -m streamlit run app.py`.
SQLite almacena los datos fuera del código en ~/.control_asistencia/asistencia.sqlite3 y genera copias por cada guardado en ~/.control_asistencia/respaldos/. No usar modo local en Streamlit Cloud.
