# Servicio de eventos

## Creación y generación de agenda

`POST /api/v1/event/create` requiere `event_name`, `event_date` y `event_end_date`.
`event_date` es la fecha/hora de inicio; su fecha local en Bogotá debe ser de lunes
a viernes. `event_end_date` usa formato `YYYY-MM-DD`, no puede preceder al inicio
y puede incluir sábados o domingos.

Ejemplo:

```json
{
  "event_name": "Encuentro SIGECI",
  "event_date": "2026-12-18T08:00:00-05:00",
  "event_end_date": "2026-12-20"
}
```

La creación del evento y sus horarios es transaccional. Para cada fecha inclusiva
del evento se crea una fila inicial de `schedule` por cada tópico activo y no
eliminado. Esas filas son cabeceras de tópico (`application_id: null`), comienzan
a las 08:00 y avanzan 30 minutos por tópico, ordenado por `topic_id`.

Los horarios ahora tienen `schedule_date`. Al crear un horario o reordenar tópicos
o artículos, se debe especificar la fecha; al actualizarla, también debe estar
dentro del rango del evento. La consulta de horarios admite el filtro
`schedule_date=YYYY-MM-DD`.

Al cambiar el inicio del evento, las fechas de los horarios existentes se desplazan
por la misma cantidad de días. Al ampliar el final se crean cabeceras para los días
y tópicos que falten. Si acortar el rango dejaría horarios existentes fuera del
evento, la actualización responde `409` para evitar pérdida de datos.

## Actualización de una base de datos existente

Antes de desplegar el código que lee `event_end_date` y `schedule_date`, ejecutar
la migración [20261217_event_schedule_dates.sql](../deploy/migrations/20261217_event_schedule_dates.sql)
contra la base de datos de la aplicación. La migración conserva los datos: asigna
a eventos existentes su fecha local como fecha final y a horarios existentes la
fecha local de inicio del evento.
