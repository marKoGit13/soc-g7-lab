# G-MFA Verificación de transferencias
Caso: S1-R1

## Verificación
Claves: transfer_requested mfa_required mfa_denied mfa_not_applied missing invalid expired locked reused not_enrolled challenge_unavailable challenge_consumed transfer_unavailable insufficient

Agrupa los eventos por `correlation_id` y revisa que correspondan a la misma orden. Un evento `mfa_denied` documenta que el servidor rechazó ese intento. El motivo `missing` indica que faltó el código y `invalid` indica un código incorrecto. El motivo `expired` indica que venció el desafío y `locked` que se agotaron los intentos.

Cita el evento de rechazo y revisa el estado y saldo que figuran en la evidencia. Si hubo varios intentos, identifica cuál estás describiendo. Para la línea base sintética, `mfa_not_applied` indica que esa ejecución simulada careció del control.

## Confirmación de la transferencia
Claves: mfa_verified valid_totp transfer_committed posted

`mfa_verified` indica que el servidor validó el código del autenticador. Revisa si también existe `transfer_committed` para la misma orden y correlación. Ese asiento confirma la transferencia y contiene el importe y el saldo de origen verificados. Cita el evento de asiento al reportar el importe y que la orden se registró.

## Revisión del analista
Claves: revision seguimiento repeticion

Confirma que la explicación coincida con los registros y que cada referencia apunte al evento que sustenta la afirmación. Si observas rechazos repetidos, revisa la secuencia de eventos de la cuenta y escala al operador del laboratorio cuando corresponda. Registra el veredicto y los identificadores citados.
