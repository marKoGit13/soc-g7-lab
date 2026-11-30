# C03 Casos técnicos de Banca Personas

## S1-R1 Transferencia con MFA

Referencia: [EV6-01](../fixtures/baseline/EV6-01.jsonl). Datos ficticios: P-01, cuenta C-101 con S/ 350.00 y orden T-001 por S/ 50.00.

| Prueba | Resultado esperado |
|---|---|
| Confirmar sin código, con código erróneo o con desafío vencido | Rechazo, cero asientos y saldo de S/ 350.00. Probar cada condición por separado. |
| Confirmar con código válido y orden vigente | Un asiento y saldo de S/ 300.00. |
| Repetir la confirmación ya procesada | Rechazo, un solo asiento y saldo de S/ 300.00. |

Registrar `transfer_requested` y la decisión de MFA con el mismo `correlation_id`. La confirmación válida genera `transfer_committed`.

## S1-R2 Consulta de movimientos

Referencia: [EV6-02](../fixtures/baseline/EV6-02.jsonl). P-01 es titular de C-101, P-02 es titular de C-202 y cada cuenta tiene tres movimientos.

| Prueba | Resultado esperado |
|---|---|
| P-01 consulta C-101 | Devuelve sus tres movimientos y registra `movements_allowed`. |
| P-01 solicita consultar C-202 | Deniega el acceso, devuelve cero movimientos y registra `movements_denied`. |
