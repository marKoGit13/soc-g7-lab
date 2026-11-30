# G-ACC Titularidad de cuentas
Caso: S1-R2

## Titularidad
Claves: movements_allowed movements_denied account_owner_verified account_access_denied ownership_not_checked

Agrupa la evidencia por `correlation_id`. Revisa el actor y la cuenta solicitada. El evento `movements_allowed` con motivo `account_owner_verified` documenta una consulta permitida por titularidad. Usa el campo `rows_returned` para comprobar cuántos movimientos devolvió la aplicación.

El evento `movements_denied` con motivo `account_access_denied` documenta el rechazo. Cita el evento y confirma si devolvió cero movimientos. La evidencia de denegación por sí sola no identifica al titular de la cuenta ni distingue una cuenta ajena de una inexistente.

Si hay denegaciones repetidas para el mismo actor, revisa los eventos próximos y contrasta la cuenta solicitada antes de escalar al operador del laboratorio.
