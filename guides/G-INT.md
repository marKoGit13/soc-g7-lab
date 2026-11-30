# G-INT Integridad de planillas
Caso: S2-R2

## Verificación
Claves: integrity_mismatch integrity_verified integrity_missing approval_hash_mismatch integrity_not_verified

Comprueba el lote, la versión y la correlación. Compara `approved_sha256` con `observed_sha256`. El evento `integrity_mismatch` documenta que la operación quedó bloqueada por diferencia de contenido. `approval_hash_mismatch` indica que una firma corresponde a otra huella. `integrity_missing` indica que falta la evidencia necesaria para verificar el lote.

El evento `integrity_verified` acredita la coincidencia de las huellas. Busca también `payroll_committed` en la misma correlación para comprobar el asiento simulado. Si hubo un bloqueo, revisa la versión y las firmas. El origen de la diferencia requiere evidencia adicional.
