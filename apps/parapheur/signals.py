from django.dispatch import Signal

# Envoyé quand toutes les étapes d'un circuit sont signées (argument : circuit)
circuit_termine = Signal()
# Envoyé quand une étape est rejetée (argument : circuit, etape)
circuit_rejete = Signal()
