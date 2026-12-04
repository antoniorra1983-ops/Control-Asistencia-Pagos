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
Seleccionar trabajador, año y mes. Ingresar valor HH, jornada diaria, estado de asistencia y atrasos en minutos. Los meses nuevos se inicializan con asistencia trabajada de lunes a viernes y descanso no pagado los sábados y domingos, y feriados nacionales de Chile de lunes a viernes pagados a valor HH normal, sin sumarlos a horas efectivas (biblioteca holidays; ajustar feriados excepcionales y regionales manualmente). Los meses guardados no se cambian automáticamente; el botón Corregir feriados pagados de este mes permite convertir feriados de lunes a viernes que estaban como descanso o pendientes, conservando las demás excepciones, y requiere guardar una nueva versión; el botón de completar pendientes solo modifica días sin registrar y requiere guardar. Los días futuros son una estimación. Los descansos deben tener cero horas. Los días pendientes no se incluyen en el pago parcial. Guardar mes al terminar: cada guardado agrega una versión, conserva el valor HH histórico y evita sobrescrituras simultáneas. Los cambios sin guardar no se conservan al cerrar.
La pestaña Descuentos adicionales comparte trabajador, año y mes con Registro mensual y permite guardar descuentos por separado sin cambiar asistencia o valor HH de un registro existente. Para un mes nuevo crea un registro inicial con calendario normal y valor HH anterior (o cero si no existe). Registro mensual muestra los descuentos vinculados y el pago resultante, sin edición de descuentos. La pestaña incluye el historial de descuentos del trabajador. Guarda antes de cambiar de pestaña. La tabla Préstamos y otros descuentos permite ingresar importes mensuales por préstamo, anticipo u otro concepto, con detalle. La modalidad Único se aplica al mes seleccionado. Cuotas usa monto por cuota y número total de cuotas: avanza según mes calendario, incluso si se omite un mes, hasta finalizar. Permanente se repite en meses nuevos hasta eliminarlo de un mes y guardar. Eliminar un descuento recurrente o cambiarlo a Único finaliza la serie desde ese mes; los meses ya guardados no se modifican. Al abrir cualquier mes, incluso uno previamente guardado, se incorporan automáticamente las recurrencias faltantes a la edición; la base de datos y las versiones anteriores no cambian hasta guardar. Un descuento único idéntico se vincula a la recurrencia sin sumar dos veces su monto; coincidencias ambiguas se advierten y requieren revisión. Ingresar número de cuotas convierte la modalidad Único a Cuotas. No se guardan meses automáticamente ni se verifica el cobro real: si los descuentos superan el pago se muestra saldo no descontado sin arrastre automático. Se conserva el historial original y los descuentos se almacenan en el mismo JSON de cada versión, sin migración destructiva. El pago calculado es una estimación, no una liquidación legal completa. No incluye cotizaciones, impuestos, horas extra ni otras reglas contractuales.
Historial permite consultar meses y versiones; Respaldos descarga Excel y JSON completo con todas las versiones. El JSON no tiene importación automática. Conservar respaldos en un lugar independiente y seguro.

## Uso local (opcional)
Instalar las dependencias con `python -m pip install -r requirements.txt`. Establecer la variable de entorno STORAGE_MODE=local y ejecutar `python -m streamlit run app.py`.
SQLite almacena los datos fuera del código en ~/.control_asistencia/asistencia.sqlite3 y genera copias por cada guardado en ~/.control_asistencia/respaldos/. No usar modo local en Streamlit Cloud.
