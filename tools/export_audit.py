from bank.audit import AUDIT_PATH, export_audit


if __name__ == "__main__":
    count = export_audit()
    print(f"Auditoría exportada: {count} eventos en {AUDIT_PATH}")
