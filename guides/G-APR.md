# G-APR Doble aprobación de planillas
Caso: S2-R1

## Doble aprobación
Claves: approval_accepted approval_denied payroll_denied payroll_committed approval_registered second_approval_registered duplicate_approval preparer_cannot_approve insufficient_approvals executor_conflict role_not_allowed payroll_registered already_posted approval_threshold_not_enforced version_changed

Comprueba el lote y la versión. Las dos firmas deben pertenecer a personas distintas con rol aprobador en la empresa correspondiente. El preparador queda excluido. Un ejecutor habilitado registra el pago.

Un evento `payroll_denied` con motivo `insufficient_approvals` acredita el bloqueo por firmas insuficientes. Usa `distinct_approvals` y `required_approvals` para contrastar los conteos. Un rechazo de ejecución posterior al pago puede corresponder a una repetición. Comprueba el motivo y el estado.

Un evento `payroll_committed` con estado `posted` acredita el asiento simulado. Para atribuir un pago a una versión, comprueba el evento de asiento y el importe. Si falta evidencia, revisa la secuencia de aprobación del mismo lote y versión.
